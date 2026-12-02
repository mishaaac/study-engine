#!/usr/bin/env python3
"""Deterministic progress, mastery, unlocked_concepts, hints, Feynman, projects, and level-up engine (Phases 2-4).

Manages state/progreso.json strictly conforming to docs/02-SCHEMAS.md Section 4
(schema_version: 1, strict UTF-8 JSON with zero comments, atomic writes).

Subcommands:
- init           : Create a clean GitHub-ready state/progreso.json template.
- select-next    : Read-only deterministic selection of the active or next eligible concept.
- start-lesson   : Register active_concept, theory_file, daily session, and streak.
- record-quiz    : Record mandatory written quiz outcome and sync note frontmatter.
- record-hint    : Record graduated hint level (1..3), mastery impact, and SRS level-3 penalty.
- record-review  : Record Sandbox test + senior review outcomes, SM-2 SRS, projects, and level-up.
- record-project : Register or update a local_project/github_project and evaluate automatic level-up.
- record-feynman : Record Feynman test pass/fail for concepts, module, or level and check level-up.
- recalculate    : Recompute mastery, unlocked_concepts, and automatic level-up rules.
- close-day      : Persist daily_session.summary_es and next_step_es before /end-day card render.

Uses only the Python standard library (Python 3.9+). Never touches libros_raw/ or practica/.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from srs import (  # noqa: E402
    apply_hint_level3_penalty,
    apply_sm2_review,
    hint_level_to_quality,
)

SCHEMA_VERSION = 1
EXPANSION_MASTERY_FLOOR = 80
LEVEL_ORDER: dict[str, int] = {"basic": 0, "intermediate": 1, "advanced": 2}
VALID_LEVELS: tuple[str, ...] = ("basic", "intermediate", "advanced")
VALID_CONCEPT_STATUSES: frozenset[str] = frozenset({"in_progress", "mastered"})
VALID_PROJECT_TYPES: frozenset[str] = frozenset({"local_project", "github_project"})
VALID_PROJECT_STATUSES: frozenset[str] = frozenset({"in_progress", "completed"})
VALID_TIMED_DRILL_TIERS: frozenset[str] = frozenset({"warmup_sprint", "interview_drill", "live_coding"})
VALID_TIMED_DRILL_STATUSES: frozenset[str] = frozenset({"active", "completed", "incomplete", "abandoned"})
VALID_TIMED_DRILL_VERDICTS: frozenset[str] = frozenset({"on_time", "overtime", "incomplete"})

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


def _subtopic_key(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[-_/]+", " ", ascii_only).lower().split())


def normalize_subtopics(raw: Any, label: str = "pending_subtopics") -> list[str]:
    """Validate and deduplicate an optional list of pending delta subtopics."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise StateError(
            f"'{label}' debe ser una lista de textos.",
            code="invalid_pending_subtopics",
        )
    out: list[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, str):
            raise StateError(
                f"Entrada #{idx + 1} inválida en '{label}': se esperaba texto.",
                code="invalid_pending_subtopics",
            )
        cleaned = " ".join(item.split())
        if not cleaned:
            continue
        key = _subtopic_key(cleaned)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out


def concept_needs_expansion(entry: dict[str, Any] | None) -> bool:
    if not isinstance(entry, dict):
        return False
    return bool(entry.get("needs_expansion", False))


def concept_pending_subtopics(
    entry: dict[str, Any] | None,
    syllabus_concept: dict[str, Any] | None = None,
) -> list[str]:
    """Read optional pending_subtopics safely from progress entry with syllabus fallback."""
    if isinstance(entry, dict) and entry.get("pending_subtopics") is not None:
        return normalize_subtopics(entry.get("pending_subtopics"), "pending_subtopics")
    if isinstance(syllabus_concept, dict) and syllabus_concept.get("pending_subtopics") is not None:
        return normalize_subtopics(syllabus_concept.get("pending_subtopics"), "pending_subtopics")
    return []


def _clear_syllabus_pending_subtopics(
    repo_root: Path,
    syllabus: dict[str, Any] | None,
    concept_id: str,
) -> bool:
    """Atomically clear pending_subtopics in .ai_kb/syllabus.json when an expansion closes."""
    if not isinstance(syllabus, dict):
        return False
    concepts = syllabus.get("concepts")
    if not isinstance(concepts, dict):
        return False
    cdata = concepts.get(concept_id)
    if not isinstance(cdata, dict):
        return False
    existing_pending = normalize_subtopics(cdata.get("pending_subtopics"), "pending_subtopics")
    if not existing_pending:
        return False
    cdata["pending_subtopics"] = []
    _atomic_write_json(repo_root / ".ai_kb" / "syllabus.json", syllabus)
    return True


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
        if "needs_expansion" in entry and not isinstance(entry["needs_expansion"], bool):
            raise StateError(
                f"state/progreso.json: 'needs_expansion' en '{cid}' debe ser booleano.",
                code="invalid_progress_schema",
            )
        if "pending_subtopics" in entry and entry["pending_subtopics"] is not None:
            entry["pending_subtopics"] = normalize_subtopics(
                entry["pending_subtopics"], f"concepts.{cid}.pending_subtopics"
            )

    # Optional v1.1 Block 5 timed_drills array (backward-compatible: omitted in v1.0/clean template)
    if "timed_drills" in data:
        drills = data["timed_drills"]
        if not isinstance(drills, list):
            raise StateError(
                "state/progreso.json: 'timed_drills' debe ser una lista.",
                code="invalid_progress_schema",
            )
        for idx, drill in enumerate(drills):
            if not isinstance(drill, dict):
                raise StateError(
                    f"state/progreso.json: timed_drills[{idx}] debe ser un objeto.",
                    code="invalid_progress_schema",
                )
            did = drill.get("id")
            if not isinstance(did, str) or not did.strip():
                raise StateError(
                    f"state/progreso.json: timed_drills[{idx}].id debe ser un string no vacío.",
                    code="invalid_progress_schema",
                )
            dpath = drill.get("path")
            if not isinstance(dpath, str) or not dpath.strip():
                raise StateError(
                    f"state/progreso.json: timed_drills[{idx}].path debe ser un string no vacío.",
                    code="invalid_progress_schema",
                )
            dtier = drill.get("tier")
            if dtier not in VALID_TIMED_DRILL_TIERS:
                raise StateError(
                    f"state/progreso.json: timed_drills[{idx}].tier inválido: {dtier!r}.",
                    code="invalid_progress_schema",
                )
            dstatus = drill.get("status")
            if dstatus not in VALID_TIMED_DRILL_STATUSES:
                raise StateError(
                    f"state/progreso.json: timed_drills[{idx}].status inválido: {dstatus!r}.",
                    code="invalid_progress_schema",
                )
            dverdict = drill.get("verdict")
            if dverdict is not None and dverdict not in VALID_TIMED_DRILL_VERDICTS:
                raise StateError(
                    f"state/progreso.json: timed_drills[{idx}].verdict inválido: {dverdict!r}.",
                    code="invalid_progress_schema",
                )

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
    """Compute exact per-level mastery counts, Feynman gates, and project gates."""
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
        feynman_passed = sum(
            1
            for cid in ids
            if isinstance(concepts_state.get(cid), dict)
            and concepts_state[cid].get("status") == "mastered"
            and bool(concepts_state[cid].get("feynman_passed", False))
        )
        pct = (mastered * 100) // total if total > 0 else 0
        feynman_pct = (feynman_passed * 100) // total if total > 0 else 0
        levels_summary[lvl] = {
            "mastered": mastered,
            "total": total,
            "pct": pct,
            "feynman_passed": feynman_passed,
            "feynman_pct": feynman_pct,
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
    basic_gate_feynman_met = (
        basic_stat["total"] > 0 and basic_stat["feynman_passed"] * 100 >= 85 * basic_stat["total"]
    )

    inter_gate_pct_met = (
        inter_stat["total"] > 0 and inter_stat["mastered"] * 100 >= 85 * inter_stat["total"]
    )
    inter_gate_project_met = github_completed >= 1
    inter_gate_feynman_met = (
        inter_stat["total"] > 0 and inter_stat["feynman_passed"] * 100 >= 85 * inter_stat["total"]
    )

    # Identify modules whose concepts are all mastered yet still lack Feynman validation
    feynman_pending_modules: list[dict[str, Any]] = []
    if syllabus and isinstance(syllabus.get("modules"), list):
        for mod in syllabus["modules"]:
            if not isinstance(mod, dict):
                continue
            mod_cids = [str(c) for c in mod.get("concept_ids", []) if str(c).strip()]
            if not mod_cids:
                continue
            all_mastered = all(
                isinstance(concepts_state.get(cid), dict)
                and concepts_state[cid].get("status") == "mastered"
                for cid in mod_cids
            )
            any_missing_feynman = any(
                not bool((concepts_state.get(cid) or {}).get("feynman_passed", False))
                for cid in mod_cids
            )
            if all_mastered and any_missing_feynman:
                feynman_pending_modules.append(
                    {
                        "module_id": str(mod.get("id", "")),
                        "title": str(mod.get("title") or mod.get("id", "")),
                        "level": str(mod.get("level", "basic")),
                        "concept_ids": mod_cids,
                    }
                )

    current_level = str(progress.get("current_level", "basic"))
    if current_level == "basic":
        feynman_required_for_levelup = (
            basic_gate_pct_met and basic_gate_project_met and not basic_gate_feynman_met
        )
    elif current_level == "intermediate":
        feynman_required_for_levelup = (
            inter_gate_pct_met and inter_gate_project_met and not inter_gate_feynman_met
        )
    else:
        feynman_required_for_levelup = False

    return {
        "levels": levels_summary,
        "local_projects_completed": local_completed,
        "github_projects_completed": github_completed,
        "total_syllabus_concepts": len(ordered),
        "feynman_pending_modules": feynman_pending_modules,
        "feynman_required_for_levelup": feynman_required_for_levelup,
        "gates": {
            "basic_to_intermediate": {
                "pct_required": 85,
                "pct_met": basic_gate_pct_met,
                "local_projects_required": 1,
                "project_met": basic_gate_project_met,
                "feynman_pct_required": 85,
                "feynman_met": basic_gate_feynman_met,
                "ready": basic_gate_pct_met and basic_gate_project_met and basic_gate_feynman_met,
            },
            "intermediate_to_advanced": {
                "pct_required": 85,
                "pct_met": inter_gate_pct_met,
                "github_projects_required": 1,
                "project_met": inter_gate_project_met,
                "feynman_pct_required": 85,
                "feynman_met": inter_gate_feynman_met,
                "ready": inter_gate_pct_met and inter_gate_project_met and inter_gate_feynman_met,
            },
        },
    }


def sync_expansions_in_memory(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any]:
    """Deterministically sync syllabus pending_subtopics into mastered concepts with 80% safe floor.

    Invariants:
    - Never changes `status` out of `mastered` or removes any concept from `unlocked_concepts`.
    - Only flags concepts whose `status == "mastered"` and whose syllabus entry has non-empty
      `pending_subtopics`.
    - Safe mastery floor of 80: lowers `mastery_score` to `min(prev_score, 80)` only when
      `prev_score > 80`; NEVER raises a lower score (e.g. 70 stays 70).
    - Minor nuances (empty `pending_subtopics`) leave `mastery_score` and `needs_expansion` intact.
    """
    newly_flagged: list[dict[str, Any]] = []
    updated_expansions: list[dict[str, Any]] = []
    unchanged_mastered: list[str] = []

    if not isinstance(syllabus, dict):
        return {
            "newly_flagged": newly_flagged,
            "updated_expansions": updated_expansions,
            "unchanged_mastered": unchanged_mastered,
        }

    concepts_state: dict[str, dict[str, Any]] = progress.get("concepts", {})
    for cdata in ordered_syllabus_concepts(syllabus):
        cid = str(cdata["id"])
        entry = concepts_state.get(cid)
        if not isinstance(entry, dict) or entry.get("status") != "mastered":
            continue

        syl_pending = normalize_subtopics(
            cdata.get("pending_subtopics"), f"syllabus.concepts.{cid}.pending_subtopics"
        )
        if not syl_pending:
            unchanged_mastered.append(cid)
            continue

        prev_needs = concept_needs_expansion(entry)
        prev_score = int(entry.get("mastery_score", 0) or 0)
        new_score = min(prev_score, EXPANSION_MASTERY_FLOOR) if prev_score > EXPANSION_MASTERY_FLOOR else prev_score

        entry["needs_expansion"] = True
        entry["pending_subtopics"] = list(syl_pending)
        entry["mastery_score"] = new_score

        info = {
            "concept_id": cid,
            "title": str(cdata.get("title") or cid),
            "previous_mastery_score": prev_score,
            "mastery_score": new_score,
            "pending_subtopics": list(syl_pending),
            "newly_flagged": not prev_needs,
        }
        updated_expansions.append(info)
        if not prev_needs:
            newly_flagged.append(info)

    return {
        "newly_flagged": newly_flagged,
        "updated_expansions": updated_expansions,
        "unchanged_mastered": unchanged_mastered,
    }


def list_pending_expansions(
    repo_root: Path,
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Return mastered concepts currently needing delta expansion in canonical syllabus order."""
    ordered = ordered_syllabus_concepts(syllabus)
    meta_by_id: dict[str, tuple[int, dict[str, Any]]] = {
        str(c["id"]): (idx, c) for idx, c in enumerate(ordered, start=1)
    }
    concepts_state: dict[str, dict[str, Any]] = progress.get("concepts", {})

    seen: set[str] = set()
    ordered_cids: list[str] = [str(c["id"]) for c in ordered]
    for cid in sorted(concepts_state):
        if cid not in meta_by_id:
            ordered_cids.append(cid)

    items: list[dict[str, Any]] = []
    for cid in ordered_cids:
        if cid in seen:
            continue
        seen.add(cid)
        entry = concepts_state.get(cid)
        if not isinstance(entry, dict) or entry.get("status") != "mastered":
            continue
        if not concept_needs_expansion(entry):
            continue
        idx_meta = meta_by_id.get(cid)
        cdata = idx_meta[1] if idx_meta else {}
        idx = idx_meta[0] if idx_meta else 0
        subtopics = concept_pending_subtopics(entry, cdata)
        theory_file = (
            str(entry.get("theory_file") or "")
            or (f"vault/01-Bloques-Teoricos/{idx:02d}-{cid}.md" if idx else "")
        )
        items.append(
            {
                "concept_id": cid,
                "title": str(cdata.get("title") or cid),
                "level": str(cdata.get("level") or progress.get("current_level", "basic")),
                "mastery_score": int(entry.get("mastery_score", 0) or 0),
                "theory_file": theory_file,
                "theory_file_exists": bool(theory_file and (repo_root / theory_file).is_file()),
                "pending_subtopics": subtopics,
            }
        )
    return items


def recalculate_progress(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    today: date,
) -> dict[str, Any]:
    """Deterministically apply docs/02-SCHEMAS.md mastery, unlock, SM-2 bootstrap, and level-up rules."""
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
        hint_level = max(0, min(3, int(entry.get("max_hint_level_used", 0) or 0)))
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
                hint_base_score = 100
            elif hint_level == 2:
                hint_base_score = 85
            else:
                hint_base_score = 70

            prev_score = int(entry.get("mastery_score", 0) or 0)
            reps = int(srs.get("repetitions", 0) or 0)
            if was_mastered and prev_score in (95, 100) and prev_score > hint_base_score and reps >= 1:
                computed_score = prev_score
            else:
                computed_score = hint_base_score

            if concept_needs_expansion(entry):
                # Safe mastery floor during pending multi-book delta expansion:
                # cap at 80 without ever raising a lower score (e.g. 70 stays 70).
                entry["mastery_score"] = min(computed_score, EXPANSION_MASTERY_FLOOR)
            else:
                entry["mastery_score"] = computed_score

            if not was_mastered:
                newly_mastered.append(cid)
                entry["srs"] = apply_sm2_review(
                    srs,
                    quality=hint_level_to_quality(hint_level),
                    today=today,
                    force_interval_one=(hint_level >= 3),
                )
                if ds_is_today:
                    _append_unique(ds["concepts_mastered_today"], cid)
            elif srs.get("next_review_date") is None:
                entry["srs"] = apply_sm2_review(
                    srs,
                    quality=hint_level_to_quality(hint_level),
                    today=today,
                    force_interval_one=(hint_level >= 3),
                )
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
        progress["current_level"] = current_level
        level_info = compute_level_progress(progress, syllabus)
    if current_level == "intermediate" and level_info["gates"]["intermediate_to_advanced"]["ready"]:
        current_level = "advanced"
        progress["current_level"] = current_level
        level_info = compute_level_progress(progress, syllabus)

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


def cmd_select_next(
    repo_root: Path,
    *,
    prefer_expansion: bool = False,
    expansion_concept: str | None = None,
) -> dict[str, Any]:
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
    level_info = compute_level_progress(progress, syllabus)
    pending_expansions = list_pending_expansions(repo_root, progress, syllabus)
    pending_exp_by_id = {item["concept_id"]: item for item in pending_expansions}

    def _build_expansion_response(exp_item: dict[str, Any], *, mode: str, all_mastered: bool) -> dict[str, Any]:
        exp_cid = exp_item["concept_id"]
        _, cdata = index_by_id[exp_cid]
        c_state = concepts_state.get(exp_cid, {})
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "all_concepts_mastered": all_mastered,
            "has_pending_expansions": bool(pending_expansions),
            "pending_expansions": pending_expansions,
            "selection_mode": mode,
            "is_expansion": True,
            "pending_subtopics": list(exp_item["pending_subtopics"]),
            "concept_id": exp_cid,
            "concept": cdata,
            "already_started": True,
            "theory_file": exp_item["theory_file"],
            "theory_file_exists": exp_item["theory_file_exists"],
            "written_quiz_passed": bool(c_state.get("written_quiz_passed", False)),
            "current_level": current_level,
            "unlocked_concepts": list(progress["unlocked_concepts"]),
            "missing_prerequisites": [],
            "feynman_pending_modules": level_info["feynman_pending_modules"],
            "feynman_required_for_levelup": level_info["feynman_required_for_levelup"],
        }

    # 0. Explicit expansion selection requested by user/skill
    if expansion_concept is not None:
        exp_cid = expansion_concept.strip()
        if exp_cid not in pending_exp_by_id or exp_cid not in index_by_id:
            raise StateError(
                f"El concepto '{exp_cid}' no tiene una expansión delta pendiente en state/progreso.json.",
                code="no_pending_expansion",
            )
        all_mastered = all(
            concepts_state.get(str(c["id"]), {}).get("status") == "mastered" for c in ordered
        )
        return _build_expansion_response(
            pending_exp_by_id[exp_cid],
            mode="selected_expansion",
            all_mastered=all_mastered,
        )

    # 1. Resume active_concept if still in progress OR in active delta expansion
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
                "has_pending_expansions": bool(pending_expansions),
                "pending_expansions": pending_expansions,
                "selection_mode": "resume_active",
                "is_expansion": False,
                "pending_subtopics": [],
                "concept_id": active_id,
                "concept": cdata,
                "already_started": active_id in concepts_state,
                "theory_file": theory_file,
                "theory_file_exists": (repo_root / theory_file).is_file(),
                "written_quiz_passed": bool(active_state.get("written_quiz_passed", False)),
                "current_level": current_level,
                "unlocked_concepts": list(progress["unlocked_concepts"]),
                "missing_prerequisites": [],
                "feynman_pending_modules": level_info["feynman_pending_modules"],
                "feynman_required_for_levelup": level_info["feynman_required_for_levelup"],
            }
        if active_id in pending_exp_by_id:
            all_mastered = all(
                concepts_state.get(str(c["id"]), {}).get("status") == "mastered" for c in ordered
            )
            return _build_expansion_response(
                pending_exp_by_id[active_id],
                mode="resume_expansion",
                all_mastered=all_mastered,
            )

    # 1b. Optional preference for pending delta expansions before starting a new concept
    if prefer_expansion and pending_expansions:
        all_mastered = all(
            concepts_state.get(str(c["id"]), {}).get("status") == "mastered" for c in ordered
        )
        first_exp = pending_expansions[0]
        if first_exp["concept_id"] in index_by_id:
            return _build_expansion_response(
                first_exp,
                mode="preferred_expansion",
                all_mastered=all_mastered,
            )

    # 2. Pick next unmastered eligible concept (prioritize <= current_level, then higher)
    unmastered = [
        (idx, c)
        for idx, c in enumerate(ordered, start=1)
        if concepts_state.get(str(c["id"]), {}).get("status") != "mastered"
    ]
    if not unmastered:
        if pending_expansions and pending_expansions[0]["concept_id"] in index_by_id:
            return _build_expansion_response(
                pending_expansions[0],
                mode="expansion_only",
                all_mastered=True,
            )
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "all_concepts_mastered": True,
            "has_pending_expansions": False,
            "pending_expansions": [],
            "selection_mode": "all_completed",
            "is_expansion": False,
            "pending_subtopics": [],
            "concept_id": None,
            "concept": None,
            "already_started": False,
            "theory_file": None,
            "theory_file_exists": False,
            "written_quiz_passed": False,
            "current_level": current_level,
            "unlocked_concepts": list(progress["unlocked_concepts"]),
            "missing_prerequisites": [],
            "feynman_pending_modules": level_info["feynman_pending_modules"],
            "feynman_required_for_levelup": level_info["feynman_required_for_levelup"],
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
        "has_pending_expansions": bool(pending_expansions),
        "pending_expansions": pending_expansions,
        "selection_mode": "new_concept",
        "is_expansion": False,
        "pending_subtopics": [],
        "concept_id": cid,
        "concept": chosen,
        "already_started": cid in concepts_state,
        "theory_file": theory_file,
        "theory_file_exists": (repo_root / theory_file).is_file(),
        "written_quiz_passed": bool(c_state.get("written_quiz_passed", False)),
        "current_level": current_level,
        "unlocked_concepts": list(progress["unlocked_concepts"]),
        "missing_prerequisites": missing_prereqs,
        "feynman_pending_modules": level_info["feynman_pending_modules"],
        "feynman_required_for_levelup": level_info["feynman_required_for_levelup"],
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
    syl_concept = syllabus["concepts"].get(cid) if syllabus and isinstance(syllabus.get("concepts"), dict) else None
    if isinstance(syl_concept, dict):
        title = str(syl_concept.get("title") or cid)

    is_expansion = concept_needs_expansion(entry)
    if is_expansion:
        ds["next_step_es"] = (
            f"Completar la profundización delta y el quiz de '{title}' y luego ejecutar /create-practice."
        )
    elif not entry.get("written_quiz_passed"):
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
        "needs_expansion": is_expansion,
        "pending_subtopics": concept_pending_subtopics(entry, syl_concept),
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
    syl_concept = syllabus["concepts"].get(cid) if syllabus and isinstance(syllabus.get("concepts"), dict) else None
    if isinstance(syl_concept, dict):
        title = str(syl_concept.get("title") or cid)

    is_expansion = concept_needs_expansion(entry)
    if is_expansion:
        if passed:
            ds["next_step_es"] = (
                f"Ejecuta /create-practice para practicar los subtemas de profundización de '{title}'."
            )
        else:
            ds["next_step_es"] = (
                f"Repasar la sección de profundización de '{title}' y completar el quiz delta en /next-lesson."
            )
    elif entry["written_quiz_passed"]:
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
        "needs_expansion": is_expansion,
        "pending_subtopics": concept_pending_subtopics(entry, syl_concept),
        "frontmatter_synced": frontmatter_synced,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_record_hint(
    repo_root: Path,
    *,
    concept_id: str,
    level: int,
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
    if level not in (1, 2, 3):
        raise StateError(
            f"Nivel de pista inválido: {level}. Debe ser 1, 2 o 3.",
            code="invalid_hint_level",
        )

    today_str = today.isoformat()
    entry = progress["concepts"][cid]
    prev_hint = int(entry.get("max_hint_level_used", 0) or 0)
    new_hint = max(prev_hint, level)
    entry["max_hint_level_used"] = new_hint
    entry["last_practiced"] = today_str

    prev_srs = dict(entry.get("srs", {})) if isinstance(entry.get("srs"), dict) else {}
    prev_interval = int(prev_srs.get("interval_days", 1) or 1)
    srs_shortened = False
    if level == 3:
        entry["srs"] = apply_hint_level3_penalty(prev_srs, today)
        srs_shortened = True
        if entry.get("status") == "mastered":
            entry["mastery_score"] = 70
    elif level == 2 and entry.get("status") == "mastered":
        cur_score = int(entry.get("mastery_score", 85) or 85)
        entry["mastery_score"] = min(cur_score, 85)

    ds = _ensure_daily_session(progress, today_str)
    _append_unique(ds["concepts_practiced"], cid)
    _update_streak(progress, today)

    recalc = recalculate_progress(progress, syllabus, today)
    _atomic_write_json(progress_path, progress)
    frontmatter_synced = _sync_theory_frontmatter(
        repo_root, str(entry.get("theory_file", "")), entry
    )

    projected_score = 100 if new_hint <= 1 else (85 if new_hint == 2 else 70)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-hint",
        "concept_id": cid,
        "hint_level_requested": level,
        "previous_max_hint": prev_hint,
        "max_hint_level_used": new_hint,
        "status": entry["status"],
        "mastery_score": int(entry["mastery_score"]),
        "projected_mastery_score": projected_score,
        "previous_interval_days": prev_interval,
        "srs_shortened": srs_shortened,
        "srs": dict(entry["srs"]),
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
    keep_expansion: bool = False,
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
    syl_concept = syllabus["concepts"].get(cid) if syllabus and isinstance(syllabus.get("concepts"), dict) else None
    was_mastered_before = entry.get("status") == "mastered"
    was_needs_expansion = concept_needs_expansion(entry)
    entry["max_hint_level_used"] = max(int(entry.get("max_hint_level_used", 0) or 0), hint_level)
    entry["last_practiced"] = today_str

    ds = _ensure_daily_session(progress, today_str)
    _append_unique(ds["concepts_practiced"], cid)
    _update_streak(progress, today)

    # Senior review can only pass if tests pass in Sandbox
    effective_senior = bool(tests_passed and senior_passed)
    expansion_completed = False
    completed_subtopics: list[str] = []
    syllabus_synced = False

    if tests_passed and effective_senior:
        entry["exercises_passed"] = int(entry.get("exercises_passed", 0) or 0) + 1
        entry["senior_review_passed"] = True
        ds["exercises_completed_today"] = int(ds.get("exercises_completed_today", 0) or 0) + 1
        if was_mastered_before:
            entry["srs"] = apply_sm2_review(
                entry.get("srs"),
                quality=hint_level_to_quality(hint_level),
                today=today,
                force_interval_one=(hint_level >= 3),
            )
            if was_needs_expansion and not keep_expansion:
                completed_subtopics = concept_pending_subtopics(entry, syl_concept)
                entry["needs_expansion"] = False
                entry["pending_subtopics"] = []
                expansion_completed = True
                syllabus_synced = _clear_syllabus_pending_subtopics(repo_root, syllabus, cid)
            cur_score = int(entry.get("mastery_score", 0) or 0)
            if hint_level <= 1:
                recovered_target = 100 if hint_level == 0 else 95
                if concept_needs_expansion(entry):
                    recovered_target = min(recovered_target, EXPANSION_MASTERY_FLOOR)
                if cur_score < recovered_target:
                    entry["mastery_score"] = recovered_target
            elif hint_level == 2 and cur_score > 85:
                entry["mastery_score"] = 85
            elif hint_level >= 3:
                entry["mastery_score"] = 70
    elif tests_passed:
        entry["exercises_passed"] = max(1, int(entry.get("exercises_passed", 0) or 0))
        if hint_level >= 3:
            entry["srs"] = apply_hint_level3_penalty(entry.get("srs"), today)
    elif hint_level >= 3:
        entry["srs"] = apply_hint_level3_penalty(entry.get("srs"), today)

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

    # If a brand-new concept just transitioned to mastered for the first time,
    # it already absorbed any pre-merged multi-book subtopics: clear stale syllabus pending_subtopics.
    if not was_mastered_before and entry.get("status") == "mastered":
        if _clear_syllabus_pending_subtopics(repo_root, syllabus, cid):
            syllabus_synced = True

    title = cid
    if isinstance(syl_concept, dict):
        title = str(syl_concept.get("title") or cid)

    if recalc["level_progress"].get("feynman_required_for_levelup"):
        ds["next_step_es"] = (
            "Ejecuta /feynman para completar la prueba Feynman del bloque y desbloquear tu ascenso de nivel."
        )
    elif expansion_completed:
        ds["next_step_es"] = (
            f"Expansión delta de '{title}' completada ({entry['mastery_score']}%). "
            "Ejecuta /labyrinth si deseas recompilar su carta actualizada, o /next-lesson para continuar."
        )
    elif concept_needs_expansion(entry) and not (tests_passed and effective_senior):
        if not tests_passed:
            ds["next_step_es"] = (
                f"Corrige los tests fallidos de la expansión delta de '{title}' y vuelve a ejecutar /review-work."
            )
        else:
            ds["next_step_es"] = (
                f"Aplica las mejoras de la revisión senior en la expansión delta de '{title}' y vuelve a ejecutar /review-work."
            )
    elif entry["status"] == "mastered":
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
        "needs_expansion": concept_needs_expansion(entry),
        "pending_subtopics": concept_pending_subtopics(entry, syl_concept),
        "expansion_completed": expansion_completed,
        "completed_subtopics": completed_subtopics,
        "syllabus_synced": syllabus_synced,
        "card_recompile_recommended": bool(expansion_completed),
        "srs": dict(entry["srs"]),
        "project_recorded": project_recorded,
        "frontmatter_synced": frontmatter_synced,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_record_project(
    repo_root: Path,
    *,
    project_id: str,
    project_type: str,
    project_path: str,
    level: str | None,
    status: str,
    today: date,
) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    pid = project_id.strip()
    if not PROJECT_ID_RE.match(pid):
        raise StateError(
            f"project_id inválido: {project_id!r}. Usa kebab-case ASCII (ej. 'proj-01-cli-tareas').",
            code="invalid_project_id",
        )
    ptype = project_type.strip()
    if ptype not in VALID_PROJECT_TYPES:
        raise StateError(
            f"project_type inválido: {project_type!r}. Usa 'local_project' o 'github_project'.",
            code="invalid_project_type",
        )
    pstatus = status.strip()
    if pstatus not in VALID_PROJECT_STATUSES:
        raise StateError(
            f"status de proyecto inválido: {status!r}. Usa 'in_progress' o 'completed'.",
            code="invalid_project_status",
        )

    expected_prefix = (
        "practica/03-proyectos-locales/"
        if ptype == "local_project"
        else "practica/04-proyectos-github/"
    )
    clean_path = _validate_rel_posix_path(project_path, expected_prefix, "project_path")
    if len(clean_path.split("/")) < 3:
        raise StateError(
            f"project_path debe señalar una carpeta de proyecto dentro de '{expected_prefix}': {project_path!r}.",
            code="invalid_path",
        )

    resolved_level = level.strip() if level else str(progress["current_level"])
    if resolved_level not in LEVEL_ORDER:
        raise StateError(
            f"Nivel de proyecto inválido: {resolved_level!r}. Usa basic, intermediate o advanced.",
            code="invalid_level",
        )

    today_str = today.isoformat()
    project_obj: dict[str, Any] = {
        "id": pid,
        "type": ptype,
        "level": resolved_level,
        "path": clean_path,
        "status": pstatus,
        "completed_at": today_str if pstatus == "completed" else None,
    }

    created = True
    for idx, existing_p in enumerate(progress["projects"]):
        if isinstance(existing_p, dict) and existing_p.get("id") == pid:
            progress["projects"][idx] = project_obj
            created = False
            break
    if created:
        progress["projects"].append(project_obj)

    ds = _ensure_daily_session(progress, today_str)
    if pstatus == "completed":
        _update_streak(progress, today)

    recalc = recalculate_progress(progress, syllabus, today)

    if recalc["leveled_up"]:
        ds["next_step_es"] = (
            f"¡Nivel {recalc['current_level']} desbloqueado tras completar '{pid}'! "
            "Ejecuta /next-lesson para iniciar el nuevo bloque o /end-day para ver tu DNI."
        )
    elif recalc["level_progress"].get("feynman_required_for_levelup"):
        ds["next_step_es"] = (
            "Proyecto registrado con éxito. Ejecuta /feynman para completar la prueba Feynman "
            "y desbloquear tu ascenso de nivel."
        )
    elif pstatus == "completed":
        ds["next_step_es"] = (
            f"Proyecto '{pid}' completado. Ejecuta /end-day para actualizar tu Dashboard o /next-lesson para continuar."
        )

    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-project",
        "created": created,
        "project": project_obj,
        "projects_count": len(progress["projects"]),
        "streak": dict(progress["streak"]),
        **recalc,
    }


def _parse_csv_concepts(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return []
    out: list[str] = []
    for raw in raw_values:
        for item in raw.split(","):
            cid = item.strip()
            if cid and cid not in out:
                out.append(cid)
    return out


def cmd_record_feynman(
    repo_root: Path,
    *,
    concepts: list[str] | None,
    module_id: str | None,
    level: str | None,
    passed: bool,
    today: date,
) -> dict[str, Any]:
    selectors = sum(bool(x) for x in (concepts, module_id, level))
    if selectors != 1:
        raise StateError(
            "Debes especificar exactamente un alcance: --concepts, --module o --level.",
            code="invalid_feynman_scope",
        )

    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    concepts_state = progress["concepts"]

    target_cids: list[str] = []
    unmastered_in_scope: list[str] = []
    scope_desc = ""

    if concepts:
        scope_desc = f"concepts:{','.join(concepts)}"
        for raw_cid in concepts:
            cid = _ensure_valid_concept_id(raw_cid, syllabus)
            c_entry = concepts_state.get(cid)
            if not isinstance(c_entry, dict) or c_entry.get("status") != "mastered":
                raise StateError(
                    f"El concepto '{cid}' aún no está en estado 'mastered'. "
                    "Debes dominarlo antes de aprobar su prueba Feynman.",
                    code="concept_not_mastered",
                )
            target_cids.append(cid)
    elif module_id:
        if syllabus is None:
            raise StateError(
                "Se requiere .ai_kb/syllabus.json para registrar Feynman por --module.",
                code="missing_syllabus",
            )
        mod_clean = module_id.strip()
        scope_desc = f"module:{mod_clean}"
        matched_mod = next(
            (m for m in syllabus.get("modules", []) if isinstance(m, dict) and m.get("id") == mod_clean),
            None,
        )
        if matched_mod is None:
            raise StateError(
                f"El módulo '{mod_clean}' no existe en .ai_kb/syllabus.json.",
                code="unknown_module",
            )
        for raw_cid in matched_mod.get("concept_ids", []):
            cid = str(raw_cid).strip()
            if not cid:
                continue
            c_entry = concepts_state.get(cid)
            if isinstance(c_entry, dict) and c_entry.get("status") == "mastered":
                target_cids.append(cid)
            else:
                unmastered_in_scope.append(cid)
        if not target_cids:
            raise StateError(
                f"El módulo '{mod_clean}' no tiene conceptos en estado 'mastered' todavía.",
                code="no_mastered_in_scope",
            )
    else:
        assert level is not None
        lvl = level.strip()
        if lvl not in LEVEL_ORDER:
            raise StateError(
                f"Nivel inválido para --level: {level!r}. Usa basic, intermediate o advanced.",
                code="invalid_level",
            )
        if syllabus is None:
            raise StateError(
                "Se requiere .ai_kb/syllabus.json para registrar Feynman por --level.",
                code="missing_syllabus",
            )
        scope_desc = f"level:{lvl}"
        for cdata in ordered_syllabus_concepts(syllabus):
            if str(cdata.get("level", "")) != lvl:
                continue
            cid = str(cdata["id"])
            c_entry = concepts_state.get(cid)
            if isinstance(c_entry, dict) and c_entry.get("status") == "mastered":
                target_cids.append(cid)
            else:
                unmastered_in_scope.append(cid)
        if not target_cids:
            raise StateError(
                f"No hay conceptos dominados en nivel '{lvl}' para registrar la prueba Feynman.",
                code="no_mastered_in_scope",
            )

    today_str = today.isoformat()
    ds = _ensure_daily_session(progress, today_str)
    updated_concepts: list[str] = []

    for cid in target_cids:
        entry = concepts_state[cid]
        if passed:
            entry["feynman_passed"] = True
        entry["last_practiced"] = today_str
        _append_unique(ds["concepts_practiced"], cid)
        updated_concepts.append(cid)

    _update_streak(progress, today)
    recalc = recalculate_progress(progress, syllabus, today)

    if recalc["leveled_up"]:
        ds["next_step_es"] = (
            f"¡Nivel {recalc['current_level']} desbloqueado! Ejecuta /next-lesson para iniciar el nuevo bloque."
        )
    elif passed:
        ds["next_step_es"] = (
            "Prueba Feynman aprobada. Ejecuta /next-lesson para continuar o /end-day para cerrar la jornada."
        )
    else:
        ds["next_step_es"] = (
            "Repasa las conexiones clave del bloque en tu bóveda y vuelve a intentar /feynman."
        )

    _atomic_write_json(progress_path, progress)

    synced_notes: list[str] = []
    for cid in updated_concepts:
        tf = str(concepts_state[cid].get("theory_file", ""))
        if _sync_theory_frontmatter(repo_root, tf, concepts_state[cid]):
            synced_notes.append(tf)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-feynman",
        "scope": scope_desc,
        "passed": bool(passed),
        "updated_concepts": updated_concepts,
        "unmastered_in_scope": unmastered_in_scope,
        "synced_notes": synced_notes,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_sync_expansions(repo_root: Path, *, today: date) -> dict[str, Any]:
    """Synchronize multi-book pending_subtopics from syllabus.json into state/progreso.json."""
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    if syllabus is None:
        raise StateError(
            "No existe .ai_kb/syllabus.json. Ejecuta /ingest-books primero.",
            code="missing_syllabus",
        )

    sync_info = sync_expansions_in_memory(progress, syllabus)
    recalc = recalculate_progress(progress, syllabus, today)
    _atomic_write_json(progress_path, progress)

    # Tolerant frontmatter sync: skip cleanly if a theory_file does not exist on disk
    synced_notes: list[str] = []
    skipped_missing_notes: list[str] = []
    for item in sync_info["updated_expansions"]:
        cid = item["concept_id"]
        entry = progress["concepts"].get(cid, {})
        tf = str(entry.get("theory_file", ""))
        if not tf:
            continue
        if _sync_theory_frontmatter(repo_root, tf, entry):
            synced_notes.append(tf)
        elif not (repo_root / tf).is_file():
            skipped_missing_notes.append(tf)

    pending_expansions = list_pending_expansions(repo_root, progress, syllabus)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "sync-expansions",
        "newly_flagged": sync_info["newly_flagged"],
        "updated_expansions": sync_info["updated_expansions"],
        "unchanged_mastered": sync_info["unchanged_mastered"],
        "pending_expansions": pending_expansions,
        "unlocked_concepts_preserved": True,
        "synced_notes": synced_notes,
        "skipped_missing_notes": skipped_missing_notes,
        "streak": dict(progress["streak"]),
        **recalc,
    }


def cmd_recalculate(repo_root: Path, *, today: date) -> dict[str, Any]:
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    sync_info = sync_expansions_in_memory(progress, syllabus) if syllabus is not None else {
        "newly_flagged": [],
        "updated_expansions": [],
        "unchanged_mastered": [],
    }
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
        "newly_flagged_expansions": sync_info["newly_flagged"],
        "pending_expansions": list_pending_expansions(repo_root, progress, syllabus),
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
        description="Motor determinista de progreso, dominio, pistas, Feynman y subida de nivel (Fases 2-3)."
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
    p_sel.add_argument(
        "--prefer-expansion",
        action="store_true",
        help="Prioriza una expansión delta pendiente sobre el siguiente concepto nuevo.",
    )
    p_sel.add_argument(
        "--expansion",
        default=None,
        help="Selecciona explícitamente un concepto ya dominado con expansión delta pendiente.",
    )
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

    p_hint = sub.add_parser(
        "record-hint",
        help="Registra el uso de una pista graduada (nivel 1..3) y su impacto en mastery y SRS.",
    )
    p_hint.add_argument("--concept", required=True)
    p_hint.add_argument("--level", required=True, type=int, choices=(1, 2, 3))
    p_hint.add_argument("--date", default=None)
    p_hint.add_argument("--json", action="store_true", dest="as_json")

    p_rev = sub.add_parser("record-review", help="Registra evidencia de tests y revisión senior.")
    p_rev.add_argument("--concept", required=True)
    p_rev.add_argument("--tests-passed", required=True, type=_parse_bool)
    p_rev.add_argument("--senior-passed", required=True, type=_parse_bool)
    p_rev.add_argument("--hint-level", type=int, default=0)
    p_rev.add_argument(
        "--keep-expansion",
        action="store_true",
        help="Mantiene abierta la expansión delta pendiente aunque apruebe la revisión.",
    )
    p_rev.add_argument("--project-id", default=None)
    p_rev.add_argument("--project-type", default=None)
    p_rev.add_argument("--project-path", default=None)
    p_rev.add_argument("--date", default=None)
    p_rev.add_argument("--json", action="store_true", dest="as_json")

    p_proj = sub.add_parser(
        "record-project",
        help="Registra o actualiza un proyecto (local_project o github_project) y evalúa ascenso de nivel.",
    )
    p_proj.add_argument("--id", required=True, dest="project_id")
    p_proj.add_argument("--type", required=True, choices=sorted(VALID_PROJECT_TYPES), dest="project_type")
    p_proj.add_argument("--path", required=True, dest="project_path")
    p_proj.add_argument("--level", choices=VALID_LEVELS, default=None)
    p_proj.add_argument("--status", choices=sorted(VALID_PROJECT_STATUSES), default="completed")
    p_proj.add_argument("--date", default=None)
    p_proj.add_argument("--json", action="store_true", dest="as_json")

    p_feyn = sub.add_parser(
        "record-feynman",
        help="Registra el resultado de la prueba Feynman por conceptos, módulo o nivel.",
    )
    p_feyn.add_argument("--concepts", action="append", default=None)
    p_feyn.add_argument("--module", dest="module_id", default=None)
    p_feyn.add_argument("--level", choices=VALID_LEVELS, default=None)
    p_feyn.add_argument("--passed", required=True, type=_parse_bool)
    p_feyn.add_argument("--date", default=None)
    p_feyn.add_argument("--json", action="store_true", dest="as_json")

    p_sync_exp = sub.add_parser(
        "sync-expansions",
        help="Sincroniza pending_subtopics de syllabus.json hacia state/progreso.json con piso seguro del 80%%.",
    )
    p_sync_exp.add_argument("--date", default=None)
    p_sync_exp.add_argument("--json", action="store_true", dest="as_json")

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
    if action == "record-hint":
        srs_note = (
            f" | SRS acortado a {result['srs']['interval_days']}d (próximo: {result['srs']['next_review_date']})"
            if result.get("srs_shortened")
            else ""
        )
        return (
            f"[OK] Pista nivel {result['hint_level_requested']} registrada en {result['concept_id']} "
            f"(max_hint={result['max_hint_level_used']}, mastery proyectado={result['projected_mastery_score']}%)"
            f"{srs_note}"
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
    if action == "record-project":
        lvl_msg = (
            f" | ¡SUBIDA DE NIVEL: {result['previous_level']} -> {result['current_level']}!"
            if result.get("leveled_up")
            else f" | nivel={result['current_level']}"
        )
        proj = result["project"]
        return (
            f"[OK] Proyecto registrado: {proj['id']} ({proj['type']}, status={proj['status']}){lvl_msg}"
        )
    if action == "record-feynman":
        lvl_msg = (
            f" | ¡SUBIDA DE NIVEL: {result['previous_level']} -> {result['current_level']}!"
            if result.get("leveled_up")
            else f" | nivel={result['current_level']}"
        )
        return (
            f"[OK] Prueba Feynman ({result['scope']}): passed={result['passed']} "
            f"| conceptos={len(result['updated_concepts'])}{lvl_msg}"
        )
    if action == "sync-expansions":
        return (
            f"[OK] Expansiones delta sincronizadas: {len(result['newly_flagged'])} nuevas, "
            f"{len(result['pending_expansions'])} pendientes totales "
            f"(unlocked_concepts intactos: {len(result['unlocked_concepts'])})."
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
            result = cmd_select_next(
                repo_root,
                prefer_expansion=bool(args.prefer_expansion),
                expansion_concept=args.expansion,
            )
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
        elif args.command == "record-hint":
            result = cmd_record_hint(
                repo_root,
                concept_id=args.concept,
                level=args.level,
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
                keep_expansion=bool(args.keep_expansion),
            )
        elif args.command == "record-project":
            result = cmd_record_project(
                repo_root,
                project_id=args.project_id,
                project_type=args.project_type,
                project_path=args.project_path,
                level=args.level,
                status=args.status,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "record-feynman":
            result = cmd_record_feynman(
                repo_root,
                concepts=_parse_csv_concepts(args.concepts) or None,
                module_id=args.module_id,
                level=args.level,
                passed=args.passed,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "sync-expansions":
            result = cmd_sync_expansions(repo_root, today=_parse_iso_date(args.date))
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
