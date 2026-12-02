#!/usr/bin/env python3
"""Deterministic read-only daily briefing engine for Study Engine (/start-day, v1.1 Block 6).

Aggregates all deterministic state sources into a single scannable Spanish terminal
briefing (or strict UTF-8 JSON with `--json`) without ever mutating repository files:
1. Last completed/recorded activity (concept, project, or timed drill)
2. Current level progress, next ascent gate, and active streak
3. Due SRS reviews classified into priority (`mastery < 80%` or `overdue >= 3d`) vs non-blocking
4. Open/unapproved practices in `practica/` (including active timed drills in `05-timed-drills/`)
5. Multi-book delta expansions (`needs_expansion: true` + `pending_subtopics`, Block 3)
6. Ready Labyrinth rewards (`unlocked` cards, `outdated` cards, `available` Boss Fights, etc., Block 4)
7. Proactive `/timed-drill` suggestion (Block 5 — strictly silent in early `basic`)
8. Deterministic single recommended next command (priority table P1-P13)

Strict v1.0 backward compatibility: works cleanly even if `state/progreso.json`,
`state/rewards.json`, `state/error_patterns.json`, or `.ai_kb/syllabus.json` are
absent, or if optional v1.1 fields (`timed_drills`, `needs_expansion`,
`pending_subtopics`, `outdated`) are omitted.

Uses only the Python 3.9+ standard library. Never writes to any file.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from doctor import parse_simple_yaml  # noqa: E402
from rewards import build_initial_rewards, load_rewards, summarize_rewards  # noqa: E402
from srs import get_due_reviews, get_upcoming_reviews  # noqa: E402
from timed_drill import (  # noqa: E402
    TimedDrillError,
    _find_active_drill,
    _get_drills,
    parse_iso_utc,
    recommend_timed_drill,
)
from update_mastery import (  # noqa: E402
    LEVEL_ORDER,
    SCHEMA_VERSION,
    StateError,
    _parse_iso_date,
    build_initial_progress,
    compute_level_progress,
    concept_needs_expansion,
    concept_pending_subtopics,
    list_pending_expansions,
    load_progress,
    load_syllabus,
    ordered_syllabus_concepts,
)

LEVEL_LABELS_ES: dict[str, str] = {
    "basic": "Básico",
    "intermediate": "Intermedio",
    "advanced": "Avanzado",
}

PRACTICA_SCAN_DIRS: tuple[tuple[str, str], ...] = (
    ("01-ejercicios", "exercise"),
    ("02-algoritmos", "algorithm"),
    ("03-proyectos-locales", "local_project"),
    ("04-proyectos-github", "github_project"),
)

IGNORED_DIR_NAMES: frozenset[str] = frozenset({"__pycache__", "node_modules", "target"})
NUMBERED_FOLDER_RE = re.compile(r"^([0-9]+)-(.+)$")
DELTA_SLUG_RE = re.compile(r"(?:^|[-_])(?:delta|expansion|profundizacion)(?:$|[-_])", re.IGNORECASE)
DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

PRIORITY_MASTERY_THRESHOLD = 80
PRIORITY_OVERDUE_DAYS = 3
CARD_RECOVERY_THRESHOLD = 90


def _format_days_es(days: int) -> str:
    return f"{days} día" if days == 1 else f"{days} días"


def _progress_bar(pct: int, slots: int = 10) -> str:
    clamped = max(0, min(100, int(pct)))
    filled = (clamped * slots) // 100
    return "[" + ("█" * filled) + ("░" * (slots - filled)) + "]"


def _safe_load_track(repo_root: Path) -> dict[str, Any]:
    track_path = repo_root / "track.yaml"
    raw = parse_simple_yaml(track_path) if track_path.is_file() else {}
    technology = str(raw.get("technology", "") or "").strip()
    technology_slug = str(raw.get("technology_slug", "") or "").strip()
    target_version = str(raw.get("target_version", "") or "").strip()
    focus = str(raw.get("focus", "") or "").strip()
    source_mode = str(raw.get("source_mode", "books") or "books").strip() or "books"
    return {
        "initialized": bool(technology and technology_slug),
        "technology": technology,
        "technology_slug": technology_slug,
        "target_version": target_version,
        "focus": focus,
        "source_mode": source_mode,
    }


def _safe_load_progress(repo_root: Path) -> tuple[dict[str, Any], bool]:
    progress_path = repo_root / "state" / "progreso.json"
    if not progress_path.is_file():
        return build_initial_progress(), False
    return load_progress(progress_path), True


def _safe_load_rewards(repo_root: Path) -> tuple[dict[str, Any], bool]:
    rewards_path = repo_root / "state" / "rewards.json"
    if not rewards_path.is_file():
        return build_initial_rewards(), False
    try:
        return load_rewards(rewards_path, allow_missing=True), True
    except Exception:  # noqa: BLE001 — graceful fallback for legacy/corrupt optional rewards
        return build_initial_rewards(), False


def _folder_sort_key(folder_name: str) -> tuple[int, str]:
    match = NUMBERED_FOLDER_RE.match(folder_name)
    if match:
        return int(match.group(1)), folder_name
    return -1, folder_name


def _extract_folder_slug(folder_name: str) -> str:
    match = NUMBERED_FOLDER_RE.match(folder_name)
    if match:
        return match.group(2).lower()
    return folder_name.lower()


def _read_readme_header(folder_path: Path, max_lines: int = 30) -> str:
    readme = folder_path / "README.md"
    if not readme.is_file() or readme.is_symlink():
        return ""
    try:
        lines = readme.read_text(encoding="utf-8", errors="ignore").splitlines()[:max_lines]
    except OSError:
        return ""
    return "\n".join(lines).lower()


def _match_concept_id(folder_name: str, folder_path: Path, sorted_concept_ids: list[str]) -> str | None:
    if not sorted_concept_ids:
        return None
    slug = _extract_folder_slug(folder_name)
    for cid in sorted_concept_ids:
        if re.search(rf"(?:^|[-_]){re.escape(cid)}(?:$|[-_])", slug):
            return cid
    header = _read_readme_header(folder_path)
    if header:
        for cid in sorted_concept_ids:
            if re.search(rf"(?:^|[^a-z0-9-]){re.escape(cid)}(?:$|[^a-z0-9-])", header):
                return cid
    return None


def classify_srs_reviews(
    due_reviews: list[dict[str, Any]],
) -> dict[str, Any]:
    """Classify due SRS reviews into priority vs non-blocking without hard-locking the student."""
    enriched: list[dict[str, Any]] = []
    for item in due_reviews:
        mastery = int(item.get("mastery_score", 0) or 0)
        overdue = int(item.get("overdue_days", 0) or 0)
        reasons_es: list[str] = []
        if mastery < PRIORITY_MASTERY_THRESHOLD:
            reasons_es.append(f"maestría {mastery}% (< {PRIORITY_MASTERY_THRESHOLD}%)")
        if overdue >= PRIORITY_OVERDUE_DAYS:
            reasons_es.append(f"atraso de +{overdue}d")
        is_priority = bool(reasons_es)
        enriched.append(
            {
                **item,
                "is_priority": is_priority,
                "priority_level": "priority" if is_priority else "non_blocking",
                "priority_reasons_es": reasons_es,
                "can_recover_card": mastery < CARD_RECOVERY_THRESHOLD,
            }
        )

    enriched.sort(
        key=lambda x: (
            not x["is_priority"],
            -int(x.get("overdue_days", 0) or 0),
            int(x.get("mastery_score", 0) or 0),
            str(x.get("concept_id", "")),
        )
    )
    priority_count = sum(1 for item in enriched if item["is_priority"])
    return {
        "due_count": len(enriched),
        "priority_count": priority_count,
        "non_blocking_count": len(enriched) - priority_count,
        "has_priority_due": priority_count > 0,
        "due_reviews": enriched,
    }


def detect_last_activity(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Deterministically detect the most recent completed/recorded learning activity."""
    ordered = ordered_syllabus_concepts(syllabus)
    concept_meta: dict[str, dict[str, Any]] = {str(c["id"]): c for c in ordered}
    concept_order: dict[str, int] = {str(c["id"]): idx for idx, c in enumerate(ordered, start=1)}

    # Candidates: (sort_key, activity_dict)
    candidates: list[tuple[tuple[str, int, int, str], dict[str, Any]]] = []

    # 1. Evaluated timed drills (status != "active")
    for idx, drill in enumerate(_get_drills(progress)):
        if drill.get("status") == "active":
            continue
        ts_raw = str(drill.get("finished_at") or drill.get("started_at") or "").strip()
        dt_iso = ts_raw[:10] if len(ts_raw) >= 10 and DATE_ISO_RE.match(ts_raw[:10]) else ""
        if not dt_iso:
            continue
        verdict = str(drill.get("verdict") or drill.get("status") or "completado")
        elapsed = drill.get("elapsed_minutes")
        limit_min = drill.get("time_limit_minutes")
        title = str(drill.get("title_es") or drill.get("id") or "Timed Drill")
        timing_str = f" ({elapsed}/{limit_min} min)" if elapsed is not None and limit_min else ""
        candidates.append(
            (
                (dt_iso, 3, idx, str(drill.get("id", ""))),
                {
                    "type": "timed_drill",
                    "id": str(drill.get("id", "")),
                    "title": title,
                    "date": dt_iso,
                    "status": str(drill.get("status", "")),
                    "verdict": verdict,
                    "elapsed_minutes": elapsed,
                    "time_limit_minutes": limit_min,
                    "summary_es": f"Timed Drill: {title} — {verdict}{timing_str} ({dt_iso})",
                },
            )
        )

    # 2. Completed projects
    for idx, proj in enumerate(progress.get("projects", [])):
        if not isinstance(proj, dict) or proj.get("status") != "completed":
            continue
        dt_iso = str(proj.get("completed_at") or "").strip()
        if not DATE_ISO_RE.match(dt_iso):
            continue
        ptype = str(proj.get("type", "local_project"))
        ptype_es = "Proyecto GitHub" if ptype == "github_project" else "Proyecto local"
        pid = str(proj.get("id", ""))
        candidates.append(
            (
                (dt_iso, 2, idx, pid),
                {
                    "type": "project",
                    "id": pid,
                    "title": pid,
                    "project_type": ptype,
                    "path": str(proj.get("path", "")),
                    "date": dt_iso,
                    "status": "completed",
                    "summary_es": f"{ptype_es}: {pid} — completado ({dt_iso})",
                },
            )
        )

    # 3. Practiced / mastered concepts
    concepts_state = progress.get("concepts", {})
    if isinstance(concepts_state, dict):
        for cid, entry in concepts_state.items():
            if not isinstance(entry, dict):
                continue
            dt_iso = str(entry.get("last_practiced") or "").strip()
            if not DATE_ISO_RE.match(dt_iso):
                continue
            c_meta = concept_meta.get(cid, {})
            title = str(c_meta.get("title") or cid)
            status = str(entry.get("status", "in_progress"))
            mastery = int(entry.get("mastery_score", 0) or 0)
            priority_rank = 1 if status == "mastered" else 0
            order_rank = concept_order.get(cid, 0)
            if status == "mastered":
                summary_es = f"Concepto: {title} ({cid}) — {mastery}% dominado ({dt_iso})"
            else:
                quiz_txt = "quiz aprobado" if entry.get("written_quiz_passed") else "quiz pendiente"
                summary_es = f"Clase en curso: {title} ({cid}) — {quiz_txt} ({dt_iso})"
            candidates.append(
                (
                    (dt_iso, priority_rank, order_rank, cid),
                    {
                        "type": "concept",
                        "id": cid,
                        "title": title,
                        "date": dt_iso,
                        "status": status,
                        "mastery_score": mastery,
                        "summary_es": summary_es,
                    },
                )
            )

    if candidates:
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        return candidates[0][1]

    # Fallback: check daily_session if a lesson was started before last_practiced was stamped
    ds = progress.get("daily_session", {})
    if isinstance(ds, dict):
        ds_date = str(ds.get("date") or "").strip()
        practiced = [str(c) for c in ds.get("concepts_practiced", []) if str(c).strip()]
        if practiced:
            cid = practiced[-1]
            c_meta = concept_meta.get(cid, {})
            entry = concepts_state.get(cid, {}) if isinstance(concepts_state, dict) else {}
            title = str(c_meta.get("title") or cid)
            status = str(entry.get("status", "in_progress"))
            mastery = int(entry.get("mastery_score", 0) or 0)
            date_suffix = f" ({ds_date})" if DATE_ISO_RE.match(ds_date) else ""
            return {
                "type": "concept",
                "id": cid,
                "title": title,
                "date": ds_date if DATE_ISO_RE.match(ds_date) else None,
                "status": status,
                "mastery_score": mastery,
                "summary_es": f"Clase en curso: {title} ({cid}){date_suffix}",
            }

    return None


def detect_open_practices(
    repo_root: Path,
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    rewards: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Scan practica/01..04 real subdirectories and active timed drills without false positives."""
    concepts_state: dict[str, dict[str, Any]] = progress.get("concepts", {})
    ordered = ordered_syllabus_concepts(syllabus)
    all_concept_ids = sorted(
        {str(cid) for cid in concepts_state.keys()} | {str(c["id"]) for c in ordered},
        key=lambda s: (-len(s), s),
    )

    active_id = progress.get("active_concept")
    active_state = concepts_state.get(active_id, {}) if isinstance(active_id, str) else {}
    active_needs_practice = bool(
        active_id
        and isinstance(active_state, dict)
        and active_state.get("written_quiz_passed")
        and (active_state.get("status") != "mastered" or concept_needs_expansion(active_state))
    )

    # 1. Active timed drill in state/progreso.json (practica/05-timed-drills/...)
    active_drill_raw = _find_active_drill(_get_drills(progress))
    active_drill_info: dict[str, Any] | None = None
    if active_drill_raw is not None:
        now_dt = now or parse_iso_utc(None)
        elapsed_so_far: float | None = None
        if active_drill_raw.get("started_at"):
            try:
                started_dt = parse_iso_utc(str(active_drill_raw["started_at"]))
                elapsed_so_far = round(max(0.0, (now_dt - started_dt).total_seconds()) / 60.0, 2)
            except TimedDrillError:
                elapsed_so_far = None
        limit_min = int(active_drill_raw.get("time_limit_minutes", 0) or 0)
        within_limit = (
            elapsed_so_far <= float(limit_min)
            if elapsed_so_far is not None and limit_min > 0
            else None
        )
        drill_path = str(active_drill_raw.get("path", ""))
        active_drill_info = {
            "id": str(active_drill_raw.get("id", "")),
            "path": drill_path,
            "tier": str(active_drill_raw.get("tier", "")),
            "title_es": str(active_drill_raw.get("title_es") or active_drill_raw.get("id", "")),
            "started_at": active_drill_raw.get("started_at"),
            "time_limit_minutes": limit_min,
            "elapsed_minutes_so_far": elapsed_so_far,
            "within_limit_so_far": within_limit,
            "target_concepts": list(active_drill_raw.get("target_concepts", [])),
            "folder_exists": bool(drill_path and (repo_root / drill_path).is_dir()),
        }

    # 2. Known completed / active paths from projects & rewards
    completed_project_paths: set[str] = {
        str(p.get("path", "")).strip().rstrip("/")
        for p in progress.get("projects", [])
        if isinstance(p, dict) and p.get("status") == "completed" and p.get("path")
    }
    completed_boss_paths: set[str] = set()
    active_boss_paths: dict[str, str] = {}
    for mid, b in (rewards.get("boss_fights") or {}).items():
        if not isinstance(b, dict):
            continue
        cpath = str(b.get("challenge_path") or "").strip().rstrip("/")
        if not cpath:
            continue
        if b.get("status") in ("defeated", "cheat_sheet_compiled"):
            completed_boss_paths.add(cpath)
        else:
            active_boss_paths[cpath] = str(mid)

    completed_sq_paths: set[str] = set()
    active_sq_paths: dict[str, str] = {}
    for qid, r in (rewards.get("secret_rooms") or {}).items():
        if not isinstance(r, dict):
            continue
        spath = str(r.get("side_quest_path") or "").strip().rstrip("/")
        if not spath:
            continue
        if r.get("side_quest_status") == "completed":
            completed_sq_paths.add(spath)
        elif r.get("side_quest_status") == "in_progress":
            active_sq_paths[spath] = str(qid)

    open_items: list[dict[str, Any]] = []
    expansion_candidates: dict[str, list[dict[str, Any]]] = {}
    unmatched_ex_folders: list[dict[str, Any]] = []
    total_ex_folders_seen = 0
    completed_special_in_ex_dirs = 0

    practica_root = repo_root / "practica"
    if practica_root.is_dir() and not practica_root.is_symlink():
        for subdir_name, kind in PRACTICA_SCAN_DIRS:
            cat_dir = practica_root / subdir_name
            if not cat_dir.is_dir() or cat_dir.is_symlink():
                continue

            # Strictly real non-hidden subdirectories only (ignore .gitkeep, .DS_Store, stray files)
            subdirs = sorted(
                (
                    p
                    for p in cat_dir.iterdir()
                    if p.is_dir()
                    and not p.is_symlink()
                    and not p.name.startswith(".")
                    and p.name not in IGNORED_DIR_NAMES
                ),
                key=lambda p: _folder_sort_key(p.name),
            )

            for folder in subdirs:
                rel_path = f"practica/{subdir_name}/{folder.name}"
                is_ex_dir = kind in ("exercise", "algorithm")
                if is_ex_dir:
                    total_ex_folders_seen += 1

                if rel_path in completed_project_paths:
                    continue
                if rel_path in completed_boss_paths or rel_path in completed_sq_paths:
                    if is_ex_dir:
                        completed_special_in_ex_dirs += 1
                    continue

                if rel_path in active_boss_paths:
                    open_items.append(
                        {
                            "kind": "boss_fight",
                            "path": rel_path,
                            "folder": folder.name,
                            "concept_id": None,
                            "module_id": active_boss_paths[rel_path],
                            "reason_es": f"Boss Fight pendiente del módulo '{active_boss_paths[rel_path]}'.",
                        }
                    )
                    continue

                if rel_path in active_sq_paths:
                    open_items.append(
                        {
                            "kind": "side_quest",
                            "path": rel_path,
                            "folder": folder.name,
                            "concept_id": None,
                            "quest_id": active_sq_paths[rel_path],
                            "reason_es": f"Side Quest en curso ('{active_sq_paths[rel_path]}').",
                        }
                    )
                    continue

                if kind == "local_project":
                    open_items.append(
                        {
                            "kind": "local_project",
                            "path": rel_path,
                            "folder": folder.name,
                            "concept_id": None,
                            "reason_es": "Proyecto local en curso sin registrar como completado.",
                        }
                    )
                    continue

                if kind == "github_project":
                    open_items.append(
                        {
                            "kind": "github_project",
                            "path": rel_path,
                            "folder": folder.name,
                            "concept_id": None,
                            "reason_es": "Proyecto de portafolio GitHub pendiente de revisión/publicación.",
                        }
                    )
                    continue

                # Exercise or algorithm folder
                matched_cid = _match_concept_id(folder.name, folder, all_concept_ids)
                slug = _extract_folder_slug(folder.name)
                is_delta = bool(DELTA_SLUG_RE.search(slug))
                if matched_cid is not None:
                    c_state = concepts_state.get(matched_cid, {})
                    if c_state.get("status") == "mastered":
                        if concept_needs_expansion(c_state):
                            item_obj = {
                                "kind": "delta_exercise",
                                "path": rel_path,
                                "folder": folder.name,
                                "concept_id": matched_cid,
                                "reason_es": f"Práctica delta pendiente para '{matched_cid}'.",
                            }
                            if is_delta:
                                open_items.append(item_obj)
                            else:
                                expansion_candidates.setdefault(matched_cid, []).append(item_obj)
                        # Mastered without expansion => historical completed practice, skip.
                    else:
                        open_items.append(
                            {
                                "kind": kind,
                                "path": rel_path,
                                "folder": folder.name,
                                "concept_id": matched_cid,
                                "reason_es": f"Práctica abierta para el concepto '{matched_cid}'.",
                            }
                        )
                else:
                    unmatched_ex_folders.append(
                        {
                            "kind": kind,
                            "path": rel_path,
                            "folder": folder.name,
                            "concept_id": active_id if active_needs_practice else None,
                            "reason_es": (
                                f"Práctica abierta en curso para '{active_id}'."
                                if active_needs_practice and active_id
                                else "Práctica abierta en practica/ pendiente de revisión."
                            ),
                        }
                    )

    # Resolve non-delta-named expansion folders if folder count exceeds prior exercises_passed
    already_open_paths = {it["path"] for it in open_items}
    for cid, cand_list in expansion_candidates.items():
        c_state = concepts_state.get(cid, {})
        passed_for_cid = int(c_state.get("exercises_passed", 0) or 0)
        if len(cand_list) > passed_for_cid:
            newest = cand_list[-1]
            if newest["path"] not in already_open_paths:
                open_items.append(newest)
                already_open_paths.add(newest["path"])

    # Resolve unmatched domain-slug folders deterministically without flagging historical exercises
    total_passed_ex = (
        sum(
            int(e.get("exercises_passed", 0) or 0)
            for e in concepts_state.values()
            if isinstance(e, dict)
        )
        + completed_special_in_ex_dirs
    )
    surplus = total_ex_folders_seen - total_passed_ex - sum(
        1 for it in open_items if it["kind"] in ("exercise", "algorithm", "delta_exercise")
    )
    if unmatched_ex_folders and surplus > 0 and (active_needs_practice or total_passed_ex == 0):
        unmatched_sorted = sorted(
            unmatched_ex_folders,
            key=lambda it: _folder_sort_key(it["folder"]),
            reverse=True,
        )
        for item in unmatched_sorted[:surplus]:
            if item["path"] not in already_open_paths:
                open_items.append(item)
                already_open_paths.add(item["path"])

    # Stable display order: projects/boss/side_quest/exercises sorted by path
    open_items.sort(key=lambda it: it["path"])

    needs_practice_creation = bool(
        active_id
        and isinstance(active_state, dict)
        and active_state.get("status") != "mastered"
        and active_state.get("written_quiz_passed")
        and not open_items
        and active_drill_info is None
    )

    return {
        "has_active_drill": active_drill_info is not None,
        "active_drill": active_drill_info,
        "has_open_practice": bool(open_items),
        "open_practices": open_items,
        "needs_practice_creation": needs_practice_creation,
    }


def extract_actionable_rewards(
    rewards_raw: dict[str, Any],
    syllabus: dict[str, Any] | None,
    technology_slug: str,
    *,
    rewards_file_present: bool,
) -> dict[str, Any]:
    """Extract actionable Labyrinth items ready to compile, recompile, or challenge."""
    summary = summarize_rewards(rewards_raw, syllabus, technology_slug)

    cards_pending_compile: list[dict[str, Any]] = []
    cards_outdated: list[dict[str, Any]] = []
    for cid, card in sorted((rewards_raw.get("cards") or {}).items()):
        if not isinstance(card, dict):
            continue
        status = card.get("status")
        if status == "unlocked":
            cards_pending_compile.append(
                {
                    "concept_id": str(cid),
                    "title_es": str(card.get("title_es") or cid),
                    "mastery_score": int(card.get("mastery_score", 0) or 0),
                }
            )
        elif status == "compiled" and bool(card.get("outdated", False)):
            cards_outdated.append(
                {
                    "concept_id": str(cid),
                    "title_es": str(card.get("title_es") or cid),
                    "reason_es": str(card.get("outdated_reason_es") or ""),
                }
            )

    boss_fights_available: list[dict[str, Any]] = []
    cheatsheets_pending_compile: list[dict[str, Any]] = []
    for mid, boss in sorted((rewards_raw.get("boss_fights") or {}).items()):
        if not isinstance(boss, dict):
            continue
        status = boss.get("status")
        if status == "available":
            boss_fights_available.append(
                {
                    "module_id": str(mid),
                    "title_es": str(boss.get("title_es") or mid),
                    "level": str(boss.get("level") or "basic"),
                }
            )
        elif status == "defeated":
            cheatsheets_pending_compile.append(
                {
                    "module_id": str(mid),
                    "title_es": str(boss.get("title_es") or mid),
                }
            )

    secret_rooms_pending: list[dict[str, Any]] = []
    for qid, room in sorted((rewards_raw.get("secret_rooms") or {}).items()):
        if not isinstance(room, dict):
            continue
        if room.get("status") == "unlocked":
            secret_rooms_pending.append(
                {
                    "quest_id": str(qid),
                    "title_es": str(room.get("title_es") or qid),
                }
            )

    dossiers_pending_compile: list[dict[str, Any]] = []
    for lvl, dossier in sorted((rewards_raw.get("level_dossiers") or {}).items()):
        if not isinstance(dossier, dict):
            continue
        if dossier.get("status") == "unlocked":
            dossiers_pending_compile.append(
                {
                    "level": str(lvl),
                    "title_es": str(dossier.get("title_es") or lvl),
                }
            )

    has_actionable = bool(
        cards_pending_compile
        or cards_outdated
        or boss_fights_available
        or cheatsheets_pending_compile
        or secret_rooms_pending
        or dossiers_pending_compile
    )

    return {
        "rewards_file_present": rewards_file_present,
        "has_actionable_rewards": has_actionable,
        "cards_pending_compile": cards_pending_compile,
        "cards_outdated": cards_outdated,
        "boss_fights_available": boss_fights_available,
        "cheatsheets_pending_compile": cheatsheets_pending_compile,
        "secret_rooms_pending": secret_rooms_pending,
        "dossiers_pending_compile": dossiers_pending_compile,
        "cards_draft_locked": int(summary.get("cards_draft_locked", 0) or 0),
        "summary": summary,
    }


def _find_next_eligible_concept(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Pure read-only lookup of the next unmastered eligible concept (mirrors update_mastery.select_next)."""
    ordered = ordered_syllabus_concepts(syllabus)
    if not ordered:
        return None
    concepts_state = progress.get("concepts", {})
    unlocked_set = set(progress.get("unlocked_concepts", []))
    current_level = str(progress.get("current_level", "basic"))
    curr_rank = LEVEL_ORDER.get(current_level, 0)

    unmastered = [
        c for c in ordered if concepts_state.get(str(c["id"]), {}).get("status") != "mastered"
    ]
    if not unmastered:
        return None

    def _prereqs_met(concept: dict[str, Any]) -> bool:
        prereqs = concept.get("prerequisites", [])
        if not isinstance(prereqs, list):
            return True
        return all(str(p) in unlocked_set for p in prereqs)

    preferred = [
        c
        for c in unmastered
        if LEVEL_ORDER.get(str(c.get("level", "basic")), 0) <= curr_rank and _prereqs_met(c)
    ]
    if preferred:
        chosen = preferred[0]
    else:
        any_eligible = [c for c in unmastered if _prereqs_met(c)]
        chosen = any_eligible[0] if any_eligible else unmastered[0]

    return {
        "concept_id": str(chosen["id"]),
        "title": str(chosen.get("title") or chosen["id"]),
        "level": str(chosen.get("level") or current_level),
    }


def determine_next_step(
    *,
    track: dict[str, Any],
    syllabus_present: bool,
    total_concepts: int,
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    level_info: dict[str, Any],
    pending_practice: dict[str, Any],
    expansions: dict[str, Any],
    labyrinth: dict[str, Any],
    timed_drill_rec: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic priority engine (P1-P13) returning a single recommended command."""
    alternatives: list[dict[str, str]] = []

    def _add_alt(cmd: str, reason_es: str) -> None:
        if len(alternatives) < 2 and all(a["command"] != cmd for a in alternatives):
            alternatives.append({"command": cmd, "reason_es": reason_es})

    # P1: Uninitialized track.yaml
    if not track["initialized"]:
        _add_alt("/doctor", "Verificar entorno, Python, sandbox y guardia anti-trampa.")
        return {
            "priority": "P1",
            "command": "/init-engine",
            "reason_code": "track_uninitialized",
            "reason_es": (
                "El track aún no está configurado; inicializa tu tecnología, nivel 'basic' "
                "y modo de fuentes (books u official_only)."
            ),
            "target_path": None,
            "target_concept": None,
            "alternatives": alternatives,
        }

    # P2: Missing syllabus or 0 concepts
    if not syllabus_present or total_concepts == 0:
        _add_alt("/doctor", "Confirmar modo de fuentes, adaptador y runtime del lenguaje.")
        mode_hint = (
            "desde official_sources.yaml + Context7"
            if track["source_mode"] == "official_only"
            else "procesando tus capítulos en libros_raw/"
        )
        return {
            "priority": "P2",
            "command": "/ingest-books",
            "reason_code": "missing_syllabus",
            "reason_es": (
                f"El track está listo pero aún falta el temario en .ai_kb/syllabus.json "
                f"({mode_hint})."
            ),
            "target_path": None,
            "target_concept": None,
            "alternatives": alternatives,
        }

    # P3: Active timed drill (single active clock lock)
    active_drill = pending_practice.get("active_drill")
    if active_drill is not None:
        _add_alt("/hint", "Pedir pista sin degradar conceptos ya dominados si estás bloqueado.")
        return {
            "priority": "P3",
            "command": "/review-work",
            "reason_code": "active_timed_drill",
            "reason_es": (
                f"Tienes un timed drill activo en '{active_drill['path']}' "
                f"(límite: {active_drill['time_limit_minutes']} min); entrégalo para evaluación y cierre del reloj."
            ),
            "target_path": active_drill["path"],
            "target_concept": None,
            "alternatives": alternatives,
        }

    # P4: Open practice in practica/01..04
    open_practices = pending_practice.get("open_practices", [])
    if open_practices:
        primary_open = open_practices[0]
        if primary_open["kind"] == "github_project":
            _add_alt(
                "/publish-project",
                f"Auditar y generar el kit de portafolio de '{primary_open['path']}'.",
            )
        _add_alt("/hint", "Solicitar una pista graduada (niveles 1–3) si estás atascado.")
        return {
            "priority": "P4",
            "command": "/review-work",
            "reason_code": "open_practice_pending",
            "reason_es": (
                f"Tienes una práctica abierta en '{primary_open['path']}' "
                "pendiente de pruebas y revisión senior en Sandbox."
            ),
            "target_path": primary_open["path"],
            "target_concept": primary_open.get("concept_id"),
            "alternatives": alternatives,
        }

    concepts_state: dict[str, dict[str, Any]] = progress.get("concepts", {})
    ordered = ordered_syllabus_concepts(syllabus)
    concept_meta = {str(c["id"]): c for c in ordered}
    active_id = progress.get("active_concept")
    active_state = concepts_state.get(active_id, {}) if isinstance(active_id, str) else {}
    active_title = str(concept_meta.get(active_id or "", {}).get("title") or active_id or "")

    # P5: Active concept (not mastered) with quiz passed, no open practice yet
    if (
        active_id
        and isinstance(active_state, dict)
        and active_state.get("status") != "mastered"
        and active_state.get("written_quiz_passed")
    ):
        if progress.get("unlocked_concepts"):
            _add_alt("/debug-kata", "Practicar depuración solo-síntoma sobre lo desbloqueado.")
        if timed_drill_rec.get("should_suggest"):
            _add_alt("/timed-drill", "Entrenar velocidad y casos borde contra reloj.")
        return {
            "priority": "P5",
            "command": "/create-practice",
            "reason_code": "quiz_passed_needs_practice",
            "reason_es": (
                f"Ya aprobaste el test escrito de '{active_id}' ({active_title}); "
                "genera tu práctica guiada para consolidarlo y desbloquearlo."
            ),
            "target_path": None,
            "target_concept": active_id,
            "alternatives": alternatives,
        }

    # P6: Active concept (not mastered) with quiz pending
    if active_id and isinstance(active_state, dict) and active_state.get("status") != "mastered":
        return {
            "priority": "P6",
            "command": "/next-lesson",
            "reason_code": "resume_active_lesson",
            "reason_es": (
                f"Retoma '{active_id}' ({active_title}): completa la nota teórica "
                "y aprueba el test escrito obligatorio."
            ),
            "target_path": None,
            "target_concept": active_id,
            "alternatives": alternatives,
        }

    # P7: Active concept is a mastered concept in active delta expansion
    if (
        active_id
        and isinstance(active_state, dict)
        and active_state.get("status") == "mastered"
        and concept_needs_expansion(active_state)
    ):
        sub_count = len(concept_pending_subtopics(active_state, concept_meta.get(active_id)))
        _add_alt("/create-practice", "Ir directo a la práctica delta si ya leíste la profundización.")
        return {
            "priority": "P7",
            "command": "/next-lesson",
            "reason_code": "resume_delta_expansion",
            "reason_es": (
                f"Retoma la profundización delta de '{active_id}' ({sub_count} subtema(s) nuevos) "
                "y su quiz delta para recuperar el 100%."
            ),
            "target_path": None,
            "target_concept": active_id,
            "alternatives": alternatives,
        }

    # P8: Feynman required to unlock automatic level-up
    if level_info.get("feynman_required_for_levelup"):
        if labyrinth.get("has_actionable_rewards"):
            _add_alt("/labyrinth", "Compilar o reclamar tus recompensas listas.")
        next_concept = _find_next_eligible_concept(progress, syllabus)
        if next_concept is not None:
            _add_alt("/next-lesson", f"Seguir con '{next_concept['concept_id']}' antes del ascenso.")
        return {
            "priority": "P8",
            "command": "/feynman",
            "reason_code": "feynman_levelup_gate",
            "reason_es": (
                "Ya cumpliste maestría y proyecto de tu nivel; supera la prueba Feynman "
                "(compatible con /voice) para ascender automáticamente."
            ),
            "target_path": None,
            "target_concept": None,
            "alternatives": alternatives,
        }

    # P9: Next unmastered concept in syllabus
    next_concept = _find_next_eligible_concept(progress, syllabus)
    if next_concept is not None:
        if timed_drill_rec.get("should_suggest"):
            _add_alt("/timed-drill", "Entrenar bajo reloj con conceptos ya desbloqueados.")
        if labyrinth.get("has_actionable_rewards"):
            _add_alt("/labyrinth", "Reclamar cartas, recompilar desactualizadas o enfrentar Boss Fight.")
        if level_info.get("feynman_pending_modules"):
            _add_alt("/feynman", f"Cerrar módulo '{level_info['feynman_pending_modules'][0]}' con Feynman.")
        exp_note = (
            f" (o elige profundizar una de tus {expansions['count']} expansión(es) delta)."
            if expansions["count"] > 0
            else "."
        )
        return {
            "priority": "P9",
            "command": "/next-lesson",
            "reason_code": "next_new_concept",
            "reason_es": (
                f"Avanza al siguiente concepto del plan: '{next_concept['concept_id']}' "
                f"— {next_concept['title']}{exp_note}"
            ),
            "target_path": None,
            "target_concept": next_concept["concept_id"],
            "alternatives": alternatives,
        }

    # P10: All base concepts mastered, delta expansions pending
    if expansions["count"] > 0:
        first_exp = expansions["items"][0]
        if labyrinth.get("has_actionable_rewards"):
            _add_alt("/labyrinth", "Compilar o recompilar cartas y recompensas listas.")
        if timed_drill_rec.get("should_suggest"):
            _add_alt("/timed-drill", "Entrenar velocidad estilo entrevista contra reloj.")
        return {
            "priority": "P10",
            "command": "/next-lesson",
            "reason_code": "pending_delta_expansions",
            "reason_es": (
                f"Dominaste el temario base y tienes {expansions['count']} expansión(es) delta "
                f"pendiente(s) (siguiente: '{first_exp['concept_id']}')."
            ),
            "target_path": None,
            "target_concept": first_exp["concept_id"],
            "alternatives": alternatives,
        }

    # P11: Curriculum completed, Labyrinth rewards ready
    if labyrinth.get("has_actionable_rewards"):
        if timed_drill_rec.get("should_suggest"):
            _add_alt("/timed-drill", "Hacer un simulacro cronometrado de entrevista.")
        if level_info.get("feynman_pending_modules"):
            _add_alt("/feynman", f"Completar Feynman de '{level_info['feynman_pending_modules'][0]}'.")
        return {
            "priority": "P11",
            "command": "/labyrinth",
            "reason_code": "labyrinth_rewards_ready",
            "reason_es": (
                "Temario completado al 100%; tienes recompensas listas para compilar, "
                "recompilar o desafiar en El Laberinto."
            ),
            "target_path": None,
            "target_concept": None,
            "alternatives": alternatives,
        }

    # P12: Curriculum completed, proactive timed drill recommended
    if timed_drill_rec.get("should_suggest"):
        _add_alt("/ingest-books", "Añadir nuevos capítulos o un segundo libro en libros_raw/.")
        return {
            "priority": "P12",
            "command": "/timed-drill",
            "reason_code": "timed_drill_recommended",
            "reason_es": (
                "Temario al día; buen momento para entrenar velocidad y casos borde "
                "con un simulacro cronometrado."
            ),
            "target_path": None,
            "target_concept": None,
            "alternatives": alternatives,
        }

    # P13: Fallback — everything completed and up to date
    if timed_drill_rec.get("available_alternative"):
        _add_alt("/timed-drill", "Hacer un simulacro cronometrado opcional.")
    _add_alt("/end-day", "Cerrar sesión y sincronizar tu DNI de progreso.")
    return {
        "priority": "P13",
        "command": "/ingest-books",
        "reason_code": "curriculum_completed",
        "reason_es": (
            "Completaste el temario actual sin pendientes; agrega nuevos capítulos o libros "
            "para seguir profundizando."
        ),
        "target_path": None,
        "target_concept": None,
        "alternatives": alternatives,
    }


def build_briefing(
    repo_root: Path,
    *,
    today: date,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the complete read-only deterministic daily briefing payload."""
    track = _safe_load_track(repo_root)
    progress, progress_file_present = _safe_load_progress(repo_root)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    syllabus_present = syllabus is not None
    rewards_raw, rewards_file_present = _safe_load_rewards(repo_root)

    level_info = compute_level_progress(progress, syllabus)
    current_level = str(progress.get("current_level", "basic"))
    current_level_es = LEVEL_LABELS_ES.get(current_level, current_level)
    cur_lvl_stats = level_info["levels"][current_level]

    streak_raw = progress.get("streak", {})
    current_days = int(streak_raw.get("current_days", 0) or 0)
    best_days = int(streak_raw.get("best_days", 0) or 0)
    last_study_date = streak_raw.get("last_study_date")
    streak_status = "new"
    if isinstance(last_study_date, str) and DATE_ISO_RE.match(last_study_date):
        try:
            last_dt = date.fromisoformat(last_study_date)
            if last_dt == today:
                streak_status = "active_today"
            elif last_dt == today - timedelta(days=1):
                streak_status = "active_yesterday"
            elif current_days > 0:
                streak_status = "broken"
        except ValueError:
            streak_status = "new"

    if current_level == "basic":
        b = level_info["levels"]["basic"]
        b_gate = level_info["gates"]["basic_to_intermediate"]
        feyn_tag = "OK" if b_gate["feynman_met"] else f"{b['feynman_pct']}%/85%"
        next_gate_es = (
            f"Ascenso a intermediate: {b['pct']}%/85% básico ({b['mastered']}/{b['total']}) "
            f"+ {level_info['local_projects_completed']}/1 local_project + Feynman: {feyn_tag}"
        )
    elif current_level == "intermediate":
        inter = level_info["levels"]["intermediate"]
        i_gate = level_info["gates"]["intermediate_to_advanced"]
        feyn_tag = "OK" if i_gate["feynman_met"] else f"{inter['feynman_pct']}%/85%"
        next_gate_es = (
            f"Ascenso a advanced: {inter['pct']}%/85% intermedio ({inter['mastered']}/{inter['total']}) "
            f"+ {level_info['github_projects_completed']}/1 github_project + Feynman: {feyn_tag}"
        )
    else:
        next_gate_es = "Nivel máximo alcanzado (advanced)."

    # Section 1: Last activity
    last_activity = detect_last_activity(progress, syllabus)
    ds = progress.get("daily_session", {}) if isinstance(progress.get("daily_session"), dict) else {}

    # Section 3: SRS due reviews + priority triage
    raw_due = get_due_reviews(progress, syllabus, today)
    upcoming_7d = get_upcoming_reviews(progress, syllabus, today, window_days=7)
    srs_triage = classify_srs_reviews(raw_due)
    srs_triage["upcoming_7d_count"] = len(upcoming_7d)

    # Section 4: Open practices & active timed drill
    pending_practice = detect_open_practices(
        repo_root, progress, syllabus, rewards_raw, now=now
    )

    # Section 5: Multi-book delta expansions
    pending_expansions = list_pending_expansions(repo_root, progress, syllabus)
    expansions_payload = {
        "count": len(pending_expansions),
        "items": pending_expansions,
    }

    # Section 6: Labyrinth actionable rewards
    labyrinth_payload = extract_actionable_rewards(
        rewards_raw,
        syllabus,
        track["technology_slug"],
        rewards_file_present=rewards_file_present,
    )

    # Section 7: Timed drill recommendation
    if track["initialized"] and syllabus_present:
        try:
            timed_drill_rec = recommend_timed_drill(repo_root, progress, syllabus)
        except Exception:  # noqa: BLE001 — graceful fallback for legacy/partial states
            timed_drill_rec = {
                "should_suggest": False,
                "available_alternative": False,
                "priority": "none",
                "reason_code": "locked_early_basic",
                "message_es": "",
                "available_boss_fights": [],
                "mastered_since_last_drill": 0,
                "suggested_concepts": [],
            }
    else:
        timed_drill_rec = {
            "should_suggest": False,
            "available_alternative": False,
            "priority": "none",
            "reason_code": "locked_early_basic",
            "message_es": "",
            "available_boss_fights": [],
            "mastered_since_last_drill": 0,
            "suggested_concepts": [],
        }

    # Section 8: Single deterministic next command
    recommended_next_step = determine_next_step(
        track=track,
        syllabus_present=syllabus_present,
        total_concepts=level_info["total_syllabus_concepts"],
        progress=progress,
        syllabus=syllabus,
        level_info=level_info,
        pending_practice=pending_practice,
        expansions=expansions_payload,
        labyrinth=labyrinth_payload,
        timed_drill_rec=timed_drill_rec,
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "date": today.isoformat(),
        "progress_file_present": progress_file_present,
        "syllabus_present": syllabus_present,
        "track": track,
        "last_activity": last_activity,
        "last_session": {
            "date": ds.get("date"),
            "summary_es": str(ds.get("summary_es") or ""),
            "next_step_es": str(ds.get("next_step_es") or ""),
        },
        "progress_summary": {
            "current_level": current_level,
            "current_level_es": current_level_es,
            "level_mastered": int(cur_lvl_stats["mastered"]),
            "level_total": int(cur_lvl_stats["total"]),
            "level_pct": int(cur_lvl_stats["pct"]),
            "unlocked_count": len(progress.get("unlocked_concepts", [])),
            "total_concepts": int(level_info["total_syllabus_concepts"]),
            "streak": {
                "current_days": current_days,
                "best_days": best_days,
                "last_study_date": last_study_date,
                "status": streak_status,
            },
            "next_level_gate_es": next_gate_es,
        },
        "srs": srs_triage,
        "pending_practice": pending_practice,
        "expansions": expansions_payload,
        "labyrinth": labyrinth_payload,
        "timed_drill": timed_drill_rec,
        "recommended_next_step": recommended_next_step,
    }


def render_briefing_text(briefing: dict[str, Any]) -> str:
    """Render a clean, compact, scannable Spanish terminal briefing."""
    track = briefing["track"]
    if track["initialized"]:
        tech_label = track["technology"]
        if track["target_version"]:
            tech_label += f" {track['target_version']}"
    else:
        tech_label = "Track sin configurar"

    bar = "=" * 68
    sep = "-" * 68
    lines: list[str] = [
        bar,
        f"STUDY ENGINE — BRIEFING DIARIO  |  {tech_label}  |  {briefing['date']}",
        bar,
    ]

    # 1. Última actividad
    last_act = briefing.get("last_activity")
    lines.append("1. ÚLTIMA ACTIVIDAD")
    if last_act is None:
        if not track["initialized"]:
            lines.append("   • ¡Bienvenido a Study Engine! Configura tu track para comenzar.")
        else:
            lines.append("   • ¡Bienvenido! Aún no tienes clases ni prácticas registradas en este track.")
    else:
        lines.append(f"   • {last_act['summary_es']}")
    last_summary = briefing.get("last_session", {}).get("summary_es", "").strip()
    if last_summary:
        lines.append(f"   • Último cierre (/end-day): {last_summary}")

    # 2. Progreso y racha
    prog = briefing["progress_summary"]
    streak = prog["streak"]
    streak_note = ""
    if streak["status"] == "active_yesterday":
        streak_note = " (estudia hoy para mantenerla)"
    elif streak["status"] == "broken":
        streak_note = " (racha pausada: vuelve hoy)"
    lines.extend(
        [
            "",
            "2. PROGRESO Y RACHA",
            (
                f"   • Nivel actual : {prog['current_level_es']} ({prog['current_level']}) — "
                f"{_progress_bar(prog['level_pct'])} {prog['level_pct']}% "
                f"({prog['level_mastered']}/{prog['level_total']} dominados)"
            ),
            (
                f"   • Plan global  : {prog['unlocked_count']}/{prog['total_concepts']} conceptos desbloqueados"
                f"  |  Racha: {_format_days_es(streak['current_days'])} "
                f"(mejor: {_format_days_es(streak['best_days'])}){streak_note}"
            ),
            f"   • Meta ascenso : {prog['next_level_gate_es']}",
        ]
    )

    # 3. Repasos SRS hoy
    srs_info = briefing["srs"]
    lines.extend(["", "3. REPASOS SRS HOY"])
    if srs_info["due_count"] == 0:
        lines.append(
            f"   • Al día: 0 repasos vencidos hoy (próximos 7 días: {srs_info['upcoming_7d_count']})."
        )
    else:
        lines.append(
            f"   • {srs_info['due_count']} vencido(s): "
            f"{srs_info['priority_count']} prioritario(s) | "
            f"{srs_info['non_blocking_count']} opcional(es) no bloqueante(s)"
        )
        for item in srs_info["due_reviews"][:5]:
            tag = "[PRIORITARIO]" if item["is_priority"] else "[Opcional]"
            atraso = "vence hoy" if item["overdue_days"] == 0 else f"+{item['overdue_days']}d"
            extra = (
                f" — {', '.join(item['priority_reasons_es'])}"
                if item["priority_reasons_es"]
                else ""
            )
            recover = " · recupera carta >=90%" if item.get("can_recover_card") else ""
            lines.append(
                f"     - {tag} {item['concept_id']} ({item['title']}): "
                f"{atraso}, mastery {item['mastery_score']}%{extra}{recover}"
            )
        if srs_info["due_count"] > 5:
            lines.append(f"     - ... y {srs_info['due_count'] - 5} repaso(s) adicional(es).")
        lines.append(
            "   • Puedes hacer un calentamiento rápido (2 min) ahora o saltarlo e ir directo al siguiente paso."
        )

    # 4. Práctica en curso o pendiente
    pp = briefing["pending_practice"]
    lines.extend(["", "4. PRÁCTICA EN CURSO"])
    if pp["has_active_drill"]:
        ad = pp["active_drill"]
        elapsed_txt = (
            f"{ad['elapsed_minutes_so_far']} min transcurridos / límite {ad['time_limit_minutes']} min"
            if ad.get("elapsed_minutes_so_far") is not None
            else f"límite {ad['time_limit_minutes']} min"
        )
        lines.append(
            f"   • [TIMED DRILL ACTIVO] {ad['path']} ({ad['tier']} — {elapsed_txt}) -> entrega con /review-work."
        )
    if pp["has_open_practice"]:
        for item in pp["open_practices"]:
            extra_cmd = (
                " (o /publish-project al cerrar)"
                if item["kind"] == "github_project"
                else ""
            )
            lines.append(
                f"   • [ABIERTA] {item['path']} — {item['reason_es']} Usa /review-work{extra_cmd}."
            )
    if not pp["has_active_drill"] and not pp["has_open_practice"]:
        if pp["needs_practice_creation"]:
            lines.append(
                "   • Quiz escrito aprobado sin carpeta aún en practica/ -> listo para /create-practice."
            )
        else:
            lines.append("   • Sin prácticas abiertas pendientes en practica/.")

    # 5. Expansiones delta (Libro nuevo — Bloque 3, solo si hay pendientes)
    exp = briefing["expansions"]
    if exp["count"] > 0:
        lines.extend(["", f"5. EXPANSIONES DISPONIBLES (LIBRO NUEVO — {exp['count']})"])
        for item in exp["items"][:5]:
            subs = "; ".join(item.get("pending_subtopics", [])) or "profundización pendiente"
            lines.append(
                f"   • {item['concept_id']} (maestría {item['mastery_score']}%): {subs}"
            )
        if exp["count"] > 5:
            lines.append(f"   • ... y {exp['count'] - 5} expansión(es) adicional(es).")
        lines.append("   • Intercálalas cuando quieras ejecutando /next-lesson.")

    # 6. El Laberinto (Bloque 4 — solo si hay recompensas listas)
    lab = briefing["labyrinth"]
    if lab["has_actionable_rewards"]:
        lines.extend(["", "6. EL LABERINTO (RECOMPENSAS LISTAS)"])
        if lab["cards_pending_compile"]:
            ids = ", ".join(c["concept_id"] for c in lab["cards_pending_compile"][:4])
            lines.append(
                f"   • Cartas listas para compilar ({len(lab['cards_pending_compile'])}): {ids}"
            )
        if lab["cards_outdated"]:
            ids = ", ".join(c["concept_id"] for c in lab["cards_outdated"][:4])
            lines.append(
                f"   • Cartas desactualizadas para recompilar ({len(lab['cards_outdated'])}): {ids}"
            )
        if lab["boss_fights_available"]:
            ids = ", ".join(b["module_id"] for b in lab["boss_fights_available"][:3])
            lines.append(
                f"   • Boss Fights disponibles ({len(lab['boss_fights_available'])}): {ids}"
            )
        if lab["cheatsheets_pending_compile"]:
            ids = ", ".join(b["module_id"] for b in lab["cheatsheets_pending_compile"][:3])
            lines.append(
                f"   • Cheat Sheets listas para compilar ({len(lab['cheatsheets_pending_compile'])}): {ids}"
            )
        if lab["secret_rooms_pending"]:
            ids = ", ".join(r["quest_id"] for r in lab["secret_rooms_pending"][:3])
            lines.append(
                f"   • Salas Secretas listas ({len(lab['secret_rooms_pending'])}): {ids}"
            )
        if lab["dossiers_pending_compile"]:
            lvls = ", ".join(d["level"] for d in lab["dossiers_pending_compile"])
            lines.append(f"   • Dossiers de nivel listos: {lvls}")
        lines.append("   • Reclámalas o recompílalas en /labyrinth.")

    # 7. Entrenamiento cronometrado (/timed-drill — Bloque 5, silencioso en basic temprano)
    td = briefing["timed_drill"]
    if td.get("should_suggest") and td.get("message_es"):
        lines.extend(
            [
                "",
                "7. ENTRENAMIENTO CRONOMETRADO (/timed-drill)",
                f"   • {td['message_es']}",
            ]
        )

    # 8. Siguiente paso recomendado
    rec = briefing["recommended_next_step"]
    lines.extend(
        [
            sep,
            f"▶ SIGUIENTE PASO RECOMENDADO: {rec['command']}",
            f"  {rec['reason_es']}",
        ]
    )
    if rec.get("alternatives"):
        alt_txt = "  |  ".join(f"{a['command']} ({a['reason_es']})" for a in rec["alternatives"])
        lines.append(f"  Alternativas: {alt_txt}")
    lines.append(bar)

    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Genera el briefing diario determinista de solo lectura para /start-day."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Fecha YYYY-MM-DD opcional para ejecución determinista.",
    )
    parser.add_argument(
        "--now",
        default=None,
        help="Timestamp UTC ISO-8601 opcional (YYYY-MM-DDTHH:MM:SSZ) para reloj de timed drills.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite el briefing completo en JSON UTF-8 estricto.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    try:
        today = _parse_iso_date(args.date)
        now_dt = parse_iso_utc(args.now) if args.now else None
        briefing = build_briefing(repo_root, today=today, now=now_dt)
    except (StateError, TimedDrillError) as exc:
        err_payload = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "code": exc.code,
            "error_es": exc.message_es,
        }
        if args.as_json:
            sys.stdout.write(json.dumps(err_payload, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stderr.write(f"[ERROR] {exc.message_es}\n")
        return 1

    if args.as_json:
        sys.stdout.write(json.dumps(briefing, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_briefing_text(briefing) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
