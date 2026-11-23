#!/usr/bin/env python3
"""Deterministic progress, mastery, unlocked_concepts, and level-up engine for Study Engine (Phase 2).

Manages state/progreso.json strictly conforming to docs/02-SCHEMAS.md Section 4
(schema_version: 1, strict UTF-8 JSON with zero comments, atomic writes).

Subcommands:
- init          : Create a clean GitHub-ready state/progreso.json template.
- select-next   : Read-only deterministic selection of the active or next eligible concept.
- start-lesson  : Register active_concept, theory_file, daily session, and streak.
- record-quiz   : Record mandatory written quiz outcome and sync note frontmatter.
- record-review : Record Sandbox test + senior review outcomes, projects, mastery, and level-up.
- recalculate   : Recompute mastery, unlocked_concepts, and automatic level-up rules.
- close-day     : Persist daily_session.summary_es and next_step_es before /end-day card render.

Uses only the Python standard library (Python 3.9+). Never touches libros_raw/ or practica/.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
LEVEL_ORDER: dict[str, int] = {"basic": 0, "intermediate": 1, "advanced": 2}
VALID_LEVELS: tuple[str, ...] = ("basic", "intermediate", "advanced")
VALID_CONCEPT_STATUSES: frozenset[str] = frozenset({"in_progress", "mastered"})
VALID_PROJECT_TYPES: frozenset[str] = frozenset({"local_project", "github_project"})
VALID_PROJECT_STATUSES: frozenset[str] = frozenset({"in_progress", "completed"})

CONCEPT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PROJECT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

DEFAULT_NEXT_STEP_ES = (
    "Configura tu track con /init-engine, ingesta tus libros con /ingest-books "
    "y comienza tu primera lección con /next-lesson."
)


class StateError(ValueError):
    """Structured error carrying a Spanish message for student-facing diagnostics."""

    def __init__(self, message_es: str, code: str = "state_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _parse_iso_date(raw: str | None) -> date:
    if raw is None:
        return date.today()
    cleaned = raw.strip()
    if not DATE_ISO_RE.match(cleaned):
        raise StateError(
            f"Fecha inválida: {raw!r}. Usa el formato estricto YYYY-MM-DD.",
            code="invalid_date",
        )
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise StateError(
            f"Fecha de calendario inválida: {raw!r} ({exc}).",
            code="invalid_date",
        ) from exc


def _parse_bool(raw: str) -> bool:
    val = raw.strip().lower()
    if val in ("true", "1", "yes", "si", "sí"):
        return True
    if val in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(
        f"Valor booleano inválido: {raw!r}. Usa 'true' o 'false'."
    )


def _atomic_write_text(target_path: Path, text: str) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(str(tmp_path), str(target_path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(target_path, serialized)


def build_initial_progress() -> dict[str, Any]:
    """Return a clean GitHub-ready state/progreso.json dictionary."""
    return {
        "schema_version": SCHEMA_VERSION,
        "current_level": "basic",
        "active_concept": None,
        "unlocked_concepts": [],
        "streak": {
            "current_days": 0,
            "best_days": 0,
            "last_study_date": None,
        },
        "concepts": {},
        "projects": [],
        "daily_session": {
            "date": None,
            "concepts_practiced": [],
            "concepts_mastered_today": [],
            "exercises_completed_today": 0,
            "summary_es": "",
            "next_step_es": DEFAULT_NEXT_STEP_ES,
        },
    }


def _default_concept_entry(theory_file: str = "") -> dict[str, Any]:
    return {
        "status": "in_progress",
        "theory_file": theory_file,
        "written_quiz_passed": False,
        "exercises_passed": 0,
        "senior_review_passed": False,
        "feynman_passed": False,
        "max_hint_level_used": 0,
        "mastery_score": 0,
        "last_practiced": None,
        "srs": {
            "interval_days": 1,
            "ease_factor": 2.5,
            "repetitions": 0,
            "next_review_date": None,
        },
    }


def _validate_progress_schema(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise StateError(
            "state/progreso.json debe ser un objeto JSON en la raíz.",
            code="invalid_progress_schema",
        )
    if data.get("schema_version") != SCHEMA_VERSION:
        raise StateError(
            f"state/progreso.json tiene schema_version={data.get('schema_version')!r} "
            f"(se esperaba {SCHEMA_VERSION}).",
            code="invalid_progress_schema",
        )
    level = data.get("current_level")
    if level not in LEVEL_ORDER:
        raise StateError(
            f"state/progreso.json tiene current_level inválido: {level!r}.",
            code="invalid_progress_schema",
        )
    active = data.get("active_concept")
    if active is not None and not isinstance(active, str):
        raise StateError(
            "state/progreso.json: 'active_concept' debe ser string o null.",
            code="invalid_progress_schema",
        )
    if not isinstance(data.get("unlocked_concepts"), list):
        raise StateError(
            "state/progreso.json: 'unlocked_concepts' debe ser una lista.",
            code="invalid_progress_schema",
        )
    if not isinstance(data.get("streak"), dict):
        raise StateError(
            "state/progreso.json: 'streak' debe ser un objeto.",
            code="invalid_progress_schema",
        )
    if not isinstance(data.get("concepts"), dict):
        raise StateError(
            "state/progreso.json: 'concepts' debe ser un objeto.",
            code="invalid_progress_schema",
        )
    if not isinstance(data.get("projects"), list):
        raise StateError(
            "state/progreso.json: 'projects' debe ser una lista.",
            code="invalid_progress_schema",
        )
    if not isinstance(data.get("daily_session"), dict):
        raise StateError(
            "state/progreso.json: 'daily_session' debe ser un objeto.",
            code="invalid_progress_schema",
        )

    # Normalize optional nested keys defensively without inventing schema fields
    streak = data["streak"]
    streak.setdefault("current_days", 0)
    streak.setdefault("best_days", 0)
    streak.setdefault("last_study_date", None)

    ds = data["daily_session"]
    ds.setdefault("date", None)
    ds.setdefault("concepts_practiced", [])
    ds.setdefault("concepts_mastered_today", [])
    ds.setdefault("exercises_completed_today", 0)
    ds.setdefault("summary_es", "")
    ds.setdefault("next_step_es", "")

    for cid, entry in data["concepts"].items():
        if not isinstance(entry, dict):
            raise StateError(
                f"state/progreso.json: la entrada del concepto '{cid}' debe ser un objeto.",
                code="invalid_progress_schema",
            )
        defaults = _default_concept_entry(str(entry.get("theory_file", "")))
        for k, v in defaults.items():
            if k not in entry:
                entry[k] = v
        if not isinstance(entry.get("srs"), dict):
            entry["srs"] = dict(defaults["srs"])
        else:
            for sk, sv in defaults["srs"].items():
                entry["srs"].setdefault(sk, sv)

    return data


def load_progress(progress_path: Path) -> dict[str, Any]:
    if not progress_path.is_file():
        raise StateError(
            "No se encontró state/progreso.json. Ejecuta 'python3 scripts/update_mastery.py init'.",
            code="missing_progress",
        )
    try:
        raw = progress_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StateError(
            f"No se pudo leer state/progreso.json en UTF-8: {exc}",
            code="unreadable_progress",
        ) from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StateError(
            f"state/progreso.json no es JSON estricto válido: {exc}",
            code="corrupted_progress",
        ) from exc
    return _validate_progress_schema(parsed)


def load_syllabus(syllabus_path: Path) -> dict[str, Any] | None:
    if not syllabus_path.is_file():
        return None
    try:
        raw = syllabus_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StateError(
            f"No se pudo cargar .ai_kb/syllabus.json: {exc}",
            code="invalid_syllabus",
        ) from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise StateError(
            ".ai_kb/syllabus.json no cumple schema_version: 1.",
            code="invalid_syllabus",
        )
    if not isinstance(data.get("concepts"), dict) or not isinstance(data.get("modules"), list):
        raise StateError(
            ".ai_kb/syllabus.json debe contener 'modules' (lista) y 'concepts' (objeto).",
            code="invalid_syllabus",
        )
    return data


def ordered_syllabus_concepts(syllabus: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return syllabus concepts in canonical deterministic progression order."""
    if not syllabus:
        return []

    concepts_map: dict[str, Any] = syllabus.get("concepts", {})
    modules: list[dict[str, Any]] = [
        m for m in syllabus.get("modules", []) if isinstance(m, dict)
    ]
    sorted_modules = sorted(
        modules,
        key=lambda m: (
            LEVEL_ORDER.get(str(m.get("level", "basic")), 99),
            int(m.get("order", 9999)) if isinstance(m.get("order"), int) else 9999,
            str(m.get("id", "")),
        ),
    )

    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()

    for mod in sorted_modules:
        mod_id = str(mod.get("id", ""))
        raw_cids = mod.get("concept_ids", [])
        mod_cids = list(raw_cids) if isinstance(raw_cids, list) else []

        # Also include any concept attached via module_id not explicitly listed in concept_ids
        extra_cids = [
            cid
            for cid, cdata in concepts_map.items()
            if isinstance(cdata, dict)
            and str(cdata.get("module_id", "")) == mod_id
            and cid not in mod_cids
        ]
        extra_cids.sort(
            key=lambda cid: (
                int(concepts_map[cid].get("order", 9999))
                if isinstance(concepts_map[cid].get("order"), int)
                else 9999,
                cid,
            )
        )

        for cid in [*mod_cids, *extra_cids]:
            if cid in seen or cid not in concepts_map:
                continue
            cdata = concepts_map[cid]
            if not isinstance(cdata, dict):
                continue
            seen.add(cid)
            entry = dict(cdata)
            entry.setdefault("id", cid)
            entry.setdefault("level", str(mod.get("level", "basic")))
            entry.setdefault("module_id", mod_id)
            ordered.append(entry)

    # Append any remaining concepts not linked to a module
    remaining = [
        (cid, cdata)
        for cid, cdata in concepts_map.items()
        if cid not in seen and isinstance(cdata, dict)
    ]
    remaining.sort(
        key=lambda pair: (
            LEVEL_ORDER.get(str(pair[1].get("level", "basic")), 99),
            int(pair[1].get("order", 9999))
            if isinstance(pair[1].get("order"), int)
            else 9999,
            pair[0],
        )
    )
    for cid, cdata in remaining:
        entry = dict(cdata)
        entry.setdefault("id", cid)
        entry.setdefault("level", "basic")
        ordered.append(entry)

    return ordered


def _validate_rel_posix_path(raw_path: str, required_prefix: str, label: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned:
        raise StateError(f"{label} no puede estar vacío.", code="invalid_path")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise StateError(
            f"{label} debe ser una ruta relativa al repositorio: {raw_path!r}.",
            code="invalid_path",
        )
    parts = [p for p in cleaned.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise StateError(
            f"{label} contiene segmentos de escape no permitidos: {raw_path!r}.",
            code="invalid_path",
        )
    normalized = "/".join(parts)
    if not normalized.startswith(required_prefix):
        raise StateError(
            f"{label} debe ubicarse dentro de '{required_prefix}': {raw_path!r}.",
            code="invalid_path",
        )
    return normalized


def _ensure_daily_session(progress: dict[str, Any], today_str: str) -> dict[str, Any]:
    ds = progress["daily_session"]
    if ds.get("date") != today_str:
        prev_next_step = str(ds.get("next_step_es", ""))
        progress["daily_session"] = {
            "date": today_str,
            "concepts_practiced": [],
            "concepts_mastered_today": [],
            "exercises_completed_today": 0,
            "summary_es": "",
            "next_step_es": prev_next_step,
        }
    return progress["daily_session"]


def _append_unique(items: list[str], value: str) -> None:
    if value not in items:
        items.append(value)


def _update_streak(progress: dict[str, Any], today: date) -> None:
    streak = progress["streak"]
    today_str = today.isoformat()
    last_raw = streak.get("last_study_date")
    current_days = int(streak.get("current_days", 0) or 0)
    best_days = int(streak.get("best_days", 0) or 0)

    if not last_raw:
        current_days = 1
        best_days = max(best_days, current_days)
        streak["current_days"] = current_days
        streak["best_days"] = best_days
        streak["last_study_date"] = today_str
        return

    try:
        last_date = date.fromisoformat(str(last_raw))
    except ValueError:
        current_days = 1
        best_days = max(best_days, current_days)
        streak["current_days"] = current_days
        streak["best_days"] = best_days
        streak["last_study_date"] = today_str
        return

    delta = (today - last_date).days
    if delta == 0:
        if current_days == 0:
            current_days = 1
        best_days = max(best_days, current_days)
    elif delta == 1:
        current_days = current_days + 1 if current_days > 0 else 1
        best_days = max(best_days, current_days)
        streak["last_study_date"] = today_str
    elif delta > 1:
        current_days = 1
        best_days = max(best_days, current_days)
        streak["last_study_date"] = today_str
    # If delta < 0 (clock skew), preserve existing streak untouched.

    streak["current_days"] = current_days
    streak["best_days"] = best_days


def compute_level_progress(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compute exact per-level mastery counts, percentages, and project gates."""
    ordered = ordered_syllabus_concepts(syllabus)
    concepts_state = progress.get("concepts", {})

    by_level_ids: dict[str, list[str]] = {lvl: [] for lvl in VALID_LEVELS}
    for c in ordered:
        lvl = str(c.get("level", "basic"))
        if lvl in by_level_ids:
            by_level_ids[lvl].append(str(c["id"]))

    levels_summary: dict[str, dict[str, int]] = {}
    for lvl in VALID_LEVELS:
        ids = by_level_ids[lvl]
        total = len(ids)
        mastered = sum(
            1
            for cid in ids
            if isinstance(concepts_state.get(cid), dict)
            and concepts_state[cid].get("status") == "mastered"
        )
        pct = (mastered * 100) // total if total > 0 else 0
        levels_summary[lvl] = {
            "mastered": mastered,
            "total": total,
            "pct": pct,
        }

    projects = progress.get("projects", [])
    local_completed = sum(
        1
        for p in projects
        if isinstance(p, dict)
        and p.get("type") == "local_project"
        and p.get("status") == "completed"
    )
    github_completed = sum(
        1
        for p in projects
        if isinstance(p, dict)
        and p.get("type") == "github_project"
        and p.get("status") == "completed"
    )

    basic_stat = levels_summary["basic"]
    inter_stat = levels_summary["intermediate"]

    basic_gate_pct_met = (
        basic_stat["total"] > 0 and basic_stat["mastered"] * 100 >= 85 * basic_stat["total"]
    )
    basic_gate_project_met = local_completed >= 1

    inter_gate_pct_met = (
        inter_stat["total"] > 0 and inter_stat["mastered"] * 100 >= 85 * inter_stat["total"]
    )
    inter_gate_project_met = github_completed >= 1

    return {
        "levels": levels_summary,
        "local_projects_completed": local_completed,
        "github_projects_completed": github_completed,
        "total_syllabus_concepts": len(ordered),
        "gates": {
            "basic_to_intermediate": {
                "pct_required": 85,
                "pct_met": basic_gate_pct_met,
                "local_projects_required": 1,
                "project_met": basic_gate_project_met,
                "ready": basic_gate_pct_met and basic_gate_project_met,
            },
            "intermediate_to_advanced": {
                "pct_required": 85,
                "pct_met": inter_gate_pct_met,
                "github_projects_required": 1,
                "project_met": inter_gate_project_met,
                "ready": inter_gate_pct_met and inter_gate_project_met,
            },
        },
    }


def recalculate_progress(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    today: date,
) -> dict[str, Any]:
    """Deterministically apply docs/02-SCHEMAS.md mastery, unlock, and level-up rules."""
    today_str = today.isoformat()
    previous_level = str(progress["current_level"])
    previous_unlocked = list(progress["unlocked_concepts"])

    newly_mastered: list[str] = []
    concepts_state: dict[str, dict[str, Any]] = progress["concepts"]
    ds = progress["daily_session"]
    ds_is_today = ds.get("date") == today_str

    for cid, entry in concepts_state.items():
        was_mastered = entry.get("status") == "mastered"
        quiz_ok = bool(entry.get("written_quiz_passed", False))
        ex_count = int(entry.get("exercises_passed", 0) or 0)
        senior_ok = bool(entry.get("senior_review_passed", False))
        hint_level = max(0, int(entry.get("max_hint_level_used", 0) or 0))
        entry["max_hint_level_used"] = hint_level

        srs = entry.setdefault(
            "srs",
            {
                "interval_days": 1,
                "ease_factor": 2.5,
                "repetitions": 0,
                "next_review_date": None,
            },
        )

        if quiz_ok and ex_count >= 1 and senior_ok:
            entry["status"] = "mastered"
            if hint_level <= 1:
                entry["mastery_score"] = 100
            elif hint_level == 2:
                entry["mastery_score"] = 85
            else:
                entry["mastery_score"] = 70
                srs["interval_days"] = 1

            if not was_mastered:
                newly_mastered.append(cid)
                srs["repetitions"] = max(1, int(srs.get("repetitions", 0) or 0))
                interval = 1 if hint_level >= 3 else max(1, int(srs.get("interval_days", 1) or 1))
                srs["interval_days"] = interval
                srs["next_review_date"] = (today + timedelta(days=interval)).isoformat()
                if ds_is_today:
                    _append_unique(ds["concepts_mastered_today"], cid)
            elif hint_level >= 3:
                srs["interval_days"] = 1
                if entry.get("last_practiced") == today_str or srs.get("next_review_date") is None:
                    srs["next_review_date"] = (today + timedelta(days=1)).isoformat()
        else:
            entry["status"] = "in_progress"
            entry["mastery_score"] = 0

    # Rebuild unlocked_concepts strictly from mastered concepts (preserve prior order + syllabus order)
    mastered_set = {
        cid for cid, entry in concepts_state.items() if entry.get("status") == "mastered"
    }
    ordered_ids = [str(c["id"]) for c in ordered_syllabus_concepts(syllabus)]
    new_unlocked: list[str] = []
    for cid in previous_unlocked:
        if cid in mastered_set and cid not in new_unlocked:
            new_unlocked.append(cid)
    for cid in ordered_ids:
        if cid in mastered_set and cid not in new_unlocked:
            new_unlocked.append(cid)
    for cid in sorted(mastered_set):
        if cid not in new_unlocked:
            new_unlocked.append(cid)
    progress["unlocked_concepts"] = new_unlocked

    newly_unlocked = [cid for cid in new_unlocked if cid not in previous_unlocked]

    # Automatic level-up evaluation (never downgrades)
    level_info = compute_level_progress(progress, syllabus)
    current_level = previous_level

    if current_level == "basic" and level_info["gates"]["basic_to_intermediate"]["ready"]:
        current_level = "intermediate"
    if current_level == "intermediate" and level_info["gates"]["intermediate_to_advanced"]["ready"]:
        current_level = "advanced"

    progress["current_level"] = current_level
    leveled_up = current_level != previous_level

    return {
        "previous_level": previous_level,
        "current_level": current_level,
        "leveled_up": leveled_up,
        "newly_mastered": newly_mastered,
        "newly_unlocked": newly_unlocked,
        "unlocked_concepts": list(progress["unlocked_concepts"]),
        "level_progress": level_info,
    }


def _sync_theory_frontmatter(
    repo_root: Path,
    theory_file_rel: str,
    entry: dict[str, Any],
) -> bool:
    """Safely update status, mastery, and last_practiced in an Obsidian note's YAML frontmatter."""
    if not theory_file_rel:
        return False
    try:
        clean_rel = _validate_rel_posix_path(
            theory_file_rel, "vault/01-Bloques-Teoricos/", "theory_file"
        )
    except StateError:
        return False

    note_path = repo_root / clean_rel
    if not note_path.is_file() or note_path.is_symlink():
        return False

    vault_dir = (repo_root / "vault" / "01-Bloques-Teoricos").resolve()
    try:
        resolved_note = note_path.resolve()
        resolved_note.relative_to(vault_dir)
    except (OSError, ValueError):
        return False

    try:
        raw = note_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False

    lines = raw.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return False

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return False

    status_val = f'"{entry.get("status", "in_progress")}"'
    mastery_val = str(int(entry.get("mastery_score", 0) or 0))
    last_p = entry.get("last_practiced")
    last_p_val = f'"{last_p}"' if last_p else "null"

    updates = {
        "status": status_val,
        "mastery": mastery_val,
        "last_practiced": last_p_val,
    }
    found: set[str] = set()
    new_frontmatter: list[str] = []

    for line in lines[1:end_idx]:
        newline = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        stripped = line.strip()
        replaced = False
        if not line.startswith((" ", "\t")) and ":" in stripped:
            key = stripped.split(":", 1)[0].strip()
            if key in updates:
                new_frontmatter.append(f"{key}: {updates[key]}{newline}")
                found.add(key)
                replaced = True
        if not replaced:
            new_frontmatter.append(line)

    for key, val in updates.items():
        if key not in found:
            new_frontmatter.append(f"{key}: {val}\n")

    updated_content = "".join([lines[0], *new_frontmatter, *lines[end_idx:]])
    if updated_content != raw:
        _atomic_write_text(note_path, updated_content)
        return True
    return False


def cmd_init(repo_root: Path, *, if_missing: bool, force: bool) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    if progress_path.exists():
        if if_missing and not force:
            existing = load_progress(progress_path)
            return {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "created": False,
                "already_exists": True,
                "path": "state/progreso.json",
                "current_level": existing["current_level"],
                "active_concept": existing["active_concept"],
            }
        if not force:
            raise StateError(
                "state/progreso.json ya existe. Usa --if-missing para conservar el progreso "
                "o --force para reinicializar la plantilla.",
                code="progress_exists",
            )

    payload = build_initial_progress()
    _atomic_write_json(progress_path, payload)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "created": True,
        "already_exists": False,
        "path": "state/progreso.json",
        "current_level": payload["current_level"],
        "active_concept": payload["active_concept"],
    }


def cmd_select_next(repo_root: Path) -> dict[str, Any]:
    progress = load_progress(repo_root / "state" / "progreso.json")
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    if syllabus is None:
        raise StateError(
            "No existe .ai_kb/syllabus.json. Ejecuta /ingest-books primero para ingestar tus libros.",
            code="missing_syllabus",
        )

    ordered = ordered_syllabus_concepts(syllabus)
    if not ordered:
        raise StateError(
            ".ai_kb/syllabus.json no contiene conceptos todavía.",
            code="empty_syllabus",
        )

    index_by_id: dict[str, tuple[int, dict[str, Any]]] = {
        str(c["id"]): (idx, c) for idx, c in enumerate(ordered, start=1)
    }
    concepts_state = progress["concepts"]
    unlocked_set = set(progress["unlocked_concepts"])
    current_level = str(progress["current_level"])

    # 1. Resume active_concept if still in progress
    active_id = progress.get("active_concept")
    if active_id and active_id in index_by_id:
        active_state = concepts_state.get(active_id, {})
        if active_state.get("status") != "mastered":
            idx, cdata = index_by_id[active_id]
            theory_file = (
                str(active_state.get("theory_file") or "")
                or f"vault/01-Bloques-Teoricos/{idx:02d}-{active_id}.md"
            )
            return {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "all_concepts_mastered": False,
                "concept_id": active_id,
                "concept": cdata,
                "already_started": active_id in concepts_state,
                "theory_file": theory_file,
                "theory_file_exists": (repo_root / theory_file).is_file(),
                "written_quiz_passed": bool(active_state.get("written_quiz_passed", False)),
                "current_level": current_level,
                "unlocked_concepts": list(progress["unlocked_concepts"]),
                "missing_prerequisites": [],
            }

    # 2. Pick next unmastered eligible concept (prioritize <= current_level, then higher)
    unmastered = [
        (idx, c)
        for idx, c in enumerate(ordered, start=1)
        if concepts_state.get(str(c["id"]), {}).get("status") != "mastered"
    ]
    if not unmastered:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "all_concepts_mastered": True,
            "concept_id": None,
            "concept": None,
            "already_started": False,
            "theory_file": None,
            "theory_file_exists": False,
            "written_quiz_passed": False,
            "current_level": current_level,
            "unlocked_concepts": list(progress["unlocked_concepts"]),
            "missing_prerequisites": [],
        }

    def _prereqs_met(concept: dict[str, Any]) -> bool:
        prereqs = concept.get("prerequisites", [])
        if not isinstance(prereqs, list):
            return True
        return all(str(p) in unlocked_set for p in prereqs)

    curr_rank = LEVEL_ORDER.get(current_level, 0)
    preferred = [
        pair
        for pair in unmastered
        if LEVEL_ORDER.get(str(pair[1].get("level", "basic")), 0) <= curr_rank
        and _prereqs_met(pair[1])
    ]
    any_eligible = [pair for pair in unmastered if _prereqs_met(pair[1])]

    missing_prereqs: list[str] = []
    if preferred:
        idx, chosen = preferred[0]
    elif any_eligible:
        idx, chosen = any_eligible[0]
    else:
        idx, chosen = unmastered[0]
        raw_prereqs = chosen.get("prerequisites", [])
        if isinstance(raw_prereqs, list):
            missing_prereqs = [str(p) for p in raw_prereqs if str(p) not in unlocked_set]

    cid = str(chosen["id"])
    c_state = concepts_state.get(cid, {})
    theory_file = (
        str(c_state.get("theory_file") or "")
        or f"vault/01-Bloques-Teoricos/{idx:02d}-{cid}.md"
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "all_concepts_mastered": False,
        "concept_id": cid,
        "concept": chosen,
        "already_started": cid in concepts_state,
        "theory_file": theory_file,
        "theory_file_exists": (repo_root / theory_file).is_file(),
        "written_quiz_passed": bool(c_state.get("written_quiz_passed", False)),
        "current_level": current_level,
        "unlocked_concepts": list(progress["unlocked_concepts"]),
        "missing_prerequisites": missing_prereqs,
    }


def _ensure_valid_concept_id(concept_id: str, syllabus: dict[str, Any] | None) -> str:
    cid = concept_id.strip()
    if not CONCEPT_ID_RE.match(cid):
        raise StateError(
            f"ID de concepto inválido: {concept_id!r}. Debe estar en kebab-case ASCII.",
            code="invalid_concept_id",
        )
    if syllabus is not None and cid not in syllabus.get("concepts", {}):
        raise StateError(
            f"El concepto '{cid}' no existe en .ai_kb/syllabus.json.",
            code="unknown_concept",
        )
    return cid


def cmd_start_lesson(
    repo_root: Path,
    *,
    concept_id: str,
    theory_file: str,
    today: date,
) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    cid = _ensure_valid_concept_id(concept_id, syllabus)
    clean_theory = _validate_rel_posix_path(
        theory_file, "vault/01-Bloques-Teoricos/", "theory_file"
    )
    today_str = today.isoformat()

    entry = progress["concepts"].get(cid)
    if entry is None:
        entry = _default_concept_entry(clean_theory)
        progress["concepts"][cid] = entry
    else:
        entry["theory_file"] = clean_theory

    progress["active_concept"] = cid
    ds = _ensure_daily_session(progress, today_str)
    _append_unique(ds["concepts_practiced"], cid)
    _update_streak(progress, today)

    title = cid
    if syllabus and cid in syllabus["concepts"]:
        title = str(syllabus["concepts"][cid].get("title") or cid)

    if not entry.get("written_quiz_passed"):
        ds["next_step_es"] = (
            f"Completar el test escrito de '{title}' y luego ejecutar /create-practice."
        )
    elif entry.get("status") != "mastered":
        ds["next_step_es"] = f"Crear y resolver una práctica de '{title}' con /create-practice."

    recalc = recalculate_progress(progress, syllabus, today)
    _atomic_write_json(progress_path, progress)
    frontmatter_synced = _sync_theory_frontmatter(repo_root, clean_theory, entry)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "start-lesson",
        "concept_id": cid,
        "theory_file": clean_theory,
        "frontmatter_synced": frontmatter_synced,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_record_quiz(
    repo_root: Path,
    *,
    concept_id: str,
    passed: bool,
    today: date,
) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    cid = _ensure_valid_concept_id(concept_id, syllabus)
    if cid not in progress["concepts"]:
        raise StateError(
            f"El concepto '{cid}' no ha sido iniciado aún. Ejecuta /next-lesson primero.",
            code="concept_not_started",
        )

    today_str = today.isoformat()
    entry = progress["concepts"][cid]
    if passed:
        entry["written_quiz_passed"] = True
    entry["last_practiced"] = today_str

    ds = _ensure_daily_session(progress, today_str)
    _append_unique(ds["concepts_practiced"], cid)
    _update_streak(progress, today)

    title = cid
    if syllabus and cid in syllabus["concepts"]:
        title = str(syllabus["concepts"][cid].get("title") or cid)

    if entry["written_quiz_passed"]:
        ds["next_step_es"] = (
            f"Ejecuta /create-practice para practicar '{title}' con código."
        )
    else:
        ds["next_step_es"] = (
            f"Repasar la nota teórica de '{title}' y completar el test escrito en /next-lesson."
        )

    recalc = recalculate_progress(progress, syllabus, today)
    _atomic_write_json(progress_path, progress)
    frontmatter_synced = _sync_theory_frontmatter(
        repo_root, str(entry.get("theory_file", "")), entry
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-quiz",
        "concept_id": cid,
        "written_quiz_passed": bool(entry["written_quiz_passed"]),
        "status": entry["status"],
        "mastery_score": entry["mastery_score"],
        "frontmatter_synced": frontmatter_synced,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_record_review(
    repo_root: Path,
    *,
    concept_id: str,
    tests_passed: bool,
    senior_passed: bool,
    hint_level: int,
    project_id: str | None,
    project_type: str | None,
    project_path: str | None,
    today: date,
) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    cid = _ensure_valid_concept_id(concept_id, syllabus)
    if cid not in progress["concepts"]:
        raise StateError(
            f"El concepto '{cid}' no ha sido iniciado aún. Ejecuta /next-lesson primero.",
            code="concept_not_started",
        )
    if hint_level < 0 or hint_level > 3:
        raise StateError(
            f"hint_level fuera de rango: {hint_level}. Debe estar entre 0 y 3.",
            code="invalid_hint_level",
        )

    # Validate optional project tuple all-or-nothing
    proj_fields = [project_id, project_type, project_path]
    if any(proj_fields) and not all(proj_fields):
        raise StateError(
            "Si registras un proyecto debes indicar --project-id, --project-type y --project-path.",
            code="incomplete_project_args",
        )
    clean_proj_path: str | None = None
    if project_id is not None and project_type is not None and project_path is not None:
        if not PROJECT_ID_RE.match(project_id.strip()):
            raise StateError(
                f"project_id inválido: {project_id!r}. Usa kebab-case ASCII.",
                code="invalid_project_id",
            )
        if project_type not in VALID_PROJECT_TYPES:
            raise StateError(
                f"project_type inválido: {project_type!r}. Usa 'local_project' o 'github_project'.",
                code="invalid_project_type",
            )
        expected_prefix = (
            "practica/03-proyectos-locales/"
            if project_type == "local_project"
            else "practica/04-proyectos-github/"
        )
        clean_proj_path = _validate_rel_posix_path(project_path, expected_prefix, "project_path")

    today_str = today.isoformat()
    entry = progress["concepts"][cid]
    entry["max_hint_level_used"] = max(int(entry.get("max_hint_level_used", 0) or 0), hint_level)
    entry["last_practiced"] = today_str

    ds = _ensure_daily_session(progress, today_str)
    _append_unique(ds["concepts_practiced"], cid)
    _update_streak(progress, today)

    # Senior review can only pass if tests pass in Sandbox
    effective_senior = bool(tests_passed and senior_passed)
    if tests_passed and effective_senior:
        entry["exercises_passed"] = int(entry.get("exercises_passed", 0) or 0) + 1
        entry["senior_review_passed"] = True
        ds["exercises_completed_today"] = int(ds.get("exercises_completed_today", 0) or 0) + 1
    elif tests_passed:
        entry["exercises_passed"] = max(1, int(entry.get("exercises_passed", 0) or 0))

    # Upsert completed project if applicable
    project_recorded: dict[str, Any] | None = None
    if project_id and project_type and clean_proj_path and tests_passed and effective_senior:
        proj_level = str(progress["current_level"])
        if syllabus and cid in syllabus["concepts"]:
            proj_level = str(syllabus["concepts"][cid].get("level") or proj_level)
        project_obj = {
            "id": project_id.strip(),
            "type": project_type,
            "level": proj_level,
            "path": clean_proj_path,
            "status": "completed",
            "completed_at": today_str,
        }
        updated_existing = False
        for idx, existing_p in enumerate(progress["projects"]):
            if isinstance(existing_p, dict) and existing_p.get("id") == project_obj["id"]:
                progress["projects"][idx] = project_obj
                updated_existing = True
                break
        if not updated_existing:
            progress["projects"].append(project_obj)
        project_recorded = project_obj

    recalc = recalculate_progress(progress, syllabus, today)

    title = cid
    if syllabus and cid in syllabus["concepts"]:
        title = str(syllabus["concepts"][cid].get("title") or cid)

    if entry["status"] == "mastered":
        ds["next_step_es"] = (
            "Ejecuta /next-lesson para avanzar al siguiente concepto o /end-day para cerrar la jornada."
        )
    elif not tests_passed:
        ds["next_step_es"] = (
            f"Corrige los tests fallidos de '{title}' y vuelve a ejecutar /review-work."
        )
    elif not effective_senior:
        ds["next_step_es"] = (
            f"Aplica las mejoras de la revisión senior en '{title}' y vuelve a ejecutar /review-work."
        )
    elif not entry.get("written_quiz_passed"):
        ds["next_step_es"] = (
            f"Completa el test escrito pendiente de '{title}' en /next-lesson para dominar el tema."
        )

    _atomic_write_json(progress_path, progress)
    frontmatter_synced = _sync_theory_frontmatter(
        repo_root, str(entry.get("theory_file", "")), entry
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-review",
        "concept_id": cid,
        "tests_passed": bool(tests_passed),
        "senior_review_passed": bool(entry["senior_review_passed"]),
        "exercises_passed": int(entry["exercises_passed"]),
        "status": entry["status"],
        "mastery_score": int(entry["mastery_score"]),
        "max_hint_level_used": int(entry["max_hint_level_used"]),
        "srs": dict(entry["srs"]),
        "project_recorded": project_recorded,
        "frontmatter_synced": frontmatter_synced,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_recalculate(repo_root: Path, *, today: date) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    recalc = recalculate_progress(progress, syllabus, today)
    _atomic_write_json(progress_path, progress)

    synced_notes: list[str] = []
    for entry in progress["concepts"].values():
        tf = str(entry.get("theory_file", ""))
        if _sync_theory_frontmatter(repo_root, tf, entry):
            synced_notes.append(tf)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "recalculate",
        "synced_notes": synced_notes,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_close_day(
    repo_root: Path,
    *,
    summary_es: str,
    next_step_es: str,
    today: date,
) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    clean_summary = summary_es.strip()
    clean_next = next_step_es.strip()
    if not clean_summary:
        raise StateError(
            "--summary-es no puede estar vacío al cerrar la jornada.",
            code="empty_summary",
        )
    if not clean_next:
        raise StateError(
            "--next-step-es no puede estar vacío al cerrar la jornada.",
            code="empty_next_step",
        )

    today_str = today.isoformat()
    ds = _ensure_daily_session(progress, today_str)
    ds["summary_es"] = clean_summary
    ds["next_step_es"] = clean_next

    had_study_activity = bool(
        ds.get("concepts_practiced")
        or ds.get("concepts_mastered_today")
        or int(ds.get("exercises_completed_today", 0) or 0) > 0
    )
    if had_study_activity:
        _update_streak(progress, today)

    recalc = recalculate_progress(progress, syllabus, today)
    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "close-day",
        "daily_session": dict(progress["daily_session"]),
        "streak": dict(progress["streak"]),
        **recalc,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Motor determinista de progreso, dominio y subida de nivel (Study Engine Fase 2)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Inicializa la plantilla limpia de state/progreso.json.")
    p_init.add_argument("--if-missing", action="store_true", help="No falla si ya existe.")
    p_init.add_argument("--force", action="store_true", help="Sobrescribe state/progreso.json.")
    p_init.add_argument("--json", action="store_true", dest="as_json")

    p_sel = sub.add_parser("select-next", help="Selecciona el concepto activo o siguiente elegible.")
    p_sel.add_argument("--json", action="store_true", dest="as_json")

    p_start = sub.add_parser("start-lesson", help="Registra el inicio de un bloque teórico.")
    p_start.add_argument("--concept", required=True)
    p_start.add_argument("--theory-file", required=True)
    p_start.add_argument("--date", default=None)
    p_start.add_argument("--json", action="store_true", dest="as_json")

    p_quiz = sub.add_parser("record-quiz", help="Registra el resultado del test escrito.")
    p_quiz.add_argument("--concept", required=True)
    p_quiz.add_argument("--passed", required=True, type=_parse_bool)
    p_quiz.add_argument("--date", default=None)
    p_quiz.add_argument("--json", action="store_true", dest="as_json")

    p_rev = sub.add_parser("record-review", help="Registra evidencia de tests y revisión senior.")
    p_rev.add_argument("--concept", required=True)
    p_rev.add_argument("--tests-passed", required=True, type=_parse_bool)
    p_rev.add_argument("--senior-passed", required=True, type=_parse_bool)
    p_rev.add_argument("--hint-level", type=int, default=0)
    p_rev.add_argument("--project-id", default=None)
    p_rev.add_argument("--project-type", default=None)
    p_rev.add_argument("--project-path", default=None)
    p_rev.add_argument("--date", default=None)
    p_rev.add_argument("--json", action="store_true", dest="as_json")

    p_rec = sub.add_parser("recalculate", help="Recalcula dominio, desbloqueos y nivel.")
    p_rec.add_argument("--date", default=None)
    p_rec.add_argument("--json", action="store_true", dest="as_json")

    p_close = sub.add_parser("close-day", help="Guarda resumen y siguiente paso del día.")
    p_close.add_argument("--summary-es", required=True)
    p_close.add_argument("--next-step-es", required=True)
    p_close.add_argument("--date", default=None)
    p_close.add_argument("--json", action="store_true", dest="as_json")

    return parser


def _render_human(result: dict[str, Any]) -> str:
    if not result.get("ok"):
        return f"[ERROR] {result.get('error_es', 'Error desconocido.')}"
    action = result.get("action") or "init"
    if action == "start-lesson":
        return (
            f"[OK] Lección iniciada: {result['concept_id']} "
            f"({result['theory_file']}) | nivel={result['current_level']}"
        )
    if action == "record-quiz":
        return (
            f"[OK] Test escrito de {result['concept_id']}: "
            f"passed={result['written_quiz_passed']} | status={result['status']}"
        )
    if action == "record-review":
        lvl_msg = (
            f" | ¡SUBIDA DE NIVEL: {result['previous_level']} -> {result['current_level']}!"
            if result.get("leveled_up")
            else f" | nivel={result['current_level']}"
        )
        return (
            f"[OK] Revisión de {result['concept_id']}: status={result['status']} "
            f"(score={result['mastery_score']}){lvl_msg}"
        )
    if action == "close-day":
        return (
            f"[OK] Jornada cerrada ({result['daily_session']['date']}) | "
            f"racha={result['streak']['current_days']} día(s)"
        )
    return json.dumps(result, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    try:
        if args.command == "init":
            result = cmd_init(repo_root, if_missing=args.if_missing, force=args.force)
        elif args.command == "select-next":
            result = cmd_select_next(repo_root)
        elif args.command == "start-lesson":
            result = cmd_start_lesson(
                repo_root,
                concept_id=args.concept,
                theory_file=args.theory_file,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "record-quiz":
            result = cmd_record_quiz(
                repo_root,
                concept_id=args.concept,
                passed=args.passed,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "record-review":
            result = cmd_record_review(
                repo_root,
                concept_id=args.concept,
                tests_passed=args.tests_passed,
                senior_passed=args.senior_passed,
                hint_level=args.hint_level,
                project_id=args.project_id,
                project_type=args.project_type,
                project_path=args.project_path,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "recalculate":
            result = cmd_recalculate(repo_root, today=_parse_iso_date(args.date))
        elif args.command == "close-day":
            result = cmd_close_day(
                repo_root,
                summary_es=args.summary_es,
                next_step_es=args.next_step_es,
                today=_parse_iso_date(args.date),
            )
        else:  # pragma: no cover
            raise StateError(f"Comando no soportado: {args.command}", code="unknown_command")
    except StateError as exc:
        err_payload = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "code": exc.code,
            "error_es": exc.message_es,
        }
        if getattr(args, "as_json", False):
            sys.stdout.write(json.dumps(err_payload, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stderr.write(f"[ERROR] {exc.message_es}\n")
        return 1

    if getattr(args, "as_json", False):
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(_render_human(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
