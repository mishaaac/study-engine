#!/usr/bin/env python3
"""Deterministic timed interview drill engine for Study Engine (v1.1 Block 5).

Manages gradual eligibility unlocking, an offline UTC clock, verdict
classification (`on_time` | `overtime` | `incomplete`), active-drill hint
tracking, and proactive recommendations strictly via Python 3.9+ standard
library.

State is stored backward-compatibly inside the optional top-level
`timed_drills` list of `state/progreso.json` (omitted in clean template and
v1.0 tracks, read safely as `[]` whenever absent).

Subcommands:
- eligibility : Check gradual unlock rules, tier, time bounds, and foundation pillars.
- status      : Full snapshot (eligibility, active_drill, stats, drills, recommendation).
- recommend   : Proactive suggestion payload for /review-work, /end-day, and /start-day.
- lookup      : Match a practice path (e.g. practica/05-timed-drills/01-slug) to a drill.
- start       : Start the deterministic offline clock (enforces single active drill lock).
- record-hint : Increment hints_used on the active drill without degrading mastered concepts.
- finish      : Compute elapsed_minutes from started_at (--now supported) and classify verdict.

Never touches libros_raw/ or practica/.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from error_patterns import load_error_patterns  # noqa: E402
from rewards import load_rewards  # noqa: E402
from update_mastery import (  # noqa: E402
    SCHEMA_VERSION,
    StateError,
    _atomic_write_json,
    _ensure_daily_session,
    _parse_bool,
    _update_streak,
    compute_level_progress,
    load_progress,
    load_syllabus,
    ordered_syllabus_concepts,
)

TIMED_DRILLS_SUBDIR = "05-timed-drills"
TIMED_DRILLS_REL_PREFIX = f"practica/{TIMED_DRILLS_SUBDIR}/"

BASIC_MIN_MASTERY_PCT = 75
CADENCE_CONCEPTS_THRESHOLD = 3

DRILL_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FOLDER_NAME_RE = re.compile(r"^([0-9]{2})-([a-z0-9]+(?:-[a-z0-9]+)*)$")
CONCEPT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

TIER_SPECS: dict[str, dict[str, Any]] = {
    "warmup_sprint": {
        "tier": "warmup_sprint",
        "level": "basic",
        "label_es": "Warm-up Sprint",
        "default_minutes": 15,
        "min_minutes": 15,
        "max_minutes": 15,
        "focus_es": "1 problema enfocado en lógica limpia y casos borde.",
    },
    "interview_drill": {
        "tier": "interview_drill",
        "level": "intermediate",
        "label_es": "Interview Drill",
        "default_minutes": 25,
        "min_minutes": 20,
        "max_minutes": 30,
        "focus_es": "Problemas integradores con estructuras de datos, errores y código idiomático, sin stubs de ayuda.",
    },
    "live_coding": {
        "tier": "live_coding",
        "level": "advanced",
        "label_es": "Live Coding / Assessment",
        "default_minutes": 40,
        "min_minutes": 30,
        "max_minutes": 45,
        "focus_es": "Diseño, concurrencia, optimización y justificación breve de complejidad temporal/espacial.",
    },
}

LEVEL_TO_TIER: dict[str, str] = {
    "basic": "warmup_sprint",
    "intermediate": "interview_drill",
    "advanced": "live_coding",
}

PILLAR_LABELS_ES: dict[str, str] = {
    "control_flow": "control de flujo",
    "collections": "colecciones",
    "functions": "funciones",
}


def _normalize_words(raw: str) -> str:
    """Normalize text to accent-free lowercase ASCII words separated by single spaces."""
    decomposed = unicodedata.normalize("NFKD", raw or "")
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    spaced = re.sub(r"[^a-z0-9]+", " ", ascii_only.lower())
    return " ".join(spaced.split())


def _compile_strict_word_re(terms: tuple[str, ...]) -> re.Pattern[str]:
    """Compile a strict \\b word-boundary regex to avoid substring false positives."""
    escaped = [re.escape(t) for t in terms]
    return re.compile(r"\b(?:" + "|".join(escaped) + r")\b")


# Strict \b word boundaries prevent substring false positives such as:
# "for" in "formato", "if" in "modificar", "set" in "offset", "def" in "definicion".
CONTROL_FLOW_RE = _compile_strict_word_re(
    (
        "control de flujo",
        "control flujo",
        "control flow",
        "flujo",
        "condicional",
        "condicionales",
        "conditional",
        "conditionals",
        "if",
        "else",
        "elif",
        "switch",
        "match",
        "case",
        "bucle",
        "bucles",
        "loop",
        "loops",
        "for",
        "while",
        "iteracion",
        "iteraciones",
        "pattern matching",
        "narrowing",
    )
)

COLLECTIONS_RE = _compile_strict_word_re(
    (
        "coleccion",
        "colecciones",
        "collection",
        "collections",
        "lista",
        "listas",
        "list",
        "lists",
        "array",
        "arrays",
        "arreglo",
        "arreglos",
        "slice",
        "slices",
        "diccionario",
        "diccionarios",
        "dict",
        "dicts",
        "map",
        "maps",
        "mapa",
        "mapas",
        "hashmap",
        "set",
        "sets",
        "conjunto",
        "conjuntos",
        "tupla",
        "tuplas",
        "tuple",
        "tuples",
        "struct",
        "structs",
        "vec",
        "compuestos",
    )
)

FUNCTIONS_RE = _compile_strict_word_re(
    (
        "funcion",
        "funciones",
        "function",
        "functions",
        "def",
        "metodo",
        "metodos",
        "method",
        "methods",
        "closure",
        "closures",
        "lambda",
    )
)


class TimedDrillError(ValueError):
    """Structured error carrying a Spanish student-facing message."""

    def __init__(self, message_es: str, code: str = "timed_drill_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def parse_iso_utc(raw: str | None = None) -> datetime:
    """Parse an ISO-8601 timestamp into timezone-aware UTC datetime (or return now)."""
    if raw is None or not str(raw).strip():
        return datetime.now(timezone.utc).replace(microsecond=0)
    cleaned = str(raw).strip()
    if cleaned.endswith(("Z", "z")):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise TimedDrillError(
            f"Timestamp ISO inválido: {raw!r}. Usa formato UTC 'YYYY-MM-DDTHH:MM:SSZ'.",
            code="invalid_timestamp",
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def format_iso_utc(dt: datetime) -> str:
    """Format a datetime as canonical ISO-8601 UTC string with trailing 'Z'."""
    utc_dt = dt.astimezone(timezone.utc).replace(microsecond=0)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_drill_path(raw_path: str) -> str:
    cleaned = str(raw_path or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.rstrip("/")
    if not cleaned:
        raise TimedDrillError("La ruta del timed drill no puede estar vacía.", code="invalid_path")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise TimedDrillError(
            f"La ruta del timed drill debe ser relativa al repositorio: {raw_path!r}.",
            code="invalid_path",
        )
    parts = [p for p in cleaned.split("/") if p]
    if any(p in (".", "..", ".git") for p in parts):
        raise TimedDrillError(
            f"Ruta insegura con segmentos prohibidos: {raw_path!r}.",
            code="invalid_path",
        )
    normalized = "/".join(parts)
    if not normalized.startswith(TIMED_DRILLS_REL_PREFIX):
        raise TimedDrillError(
            f"La ruta del timed drill debe ubicarse dentro de '{TIMED_DRILLS_REL_PREFIX}': {raw_path!r}.",
            code="invalid_path",
        )
    remainder = parts[2:]
    if len(remainder) != 1 or not FOLDER_NAME_RE.match(remainder[0]):
        raise TimedDrillError(
            f"Carpeta de timed drill inválida: {raw_path!r}. "
            f"Usa '{TIMED_DRILLS_REL_PREFIX}NN-slug-kebab'.",
            code="invalid_path",
        )
    return normalized


def _get_drills(progress: dict[str, Any]) -> list[dict[str, Any]]:
    raw = progress.get("timed_drills")
    if not isinstance(raw, list):
        return []
    return [d for d in raw if isinstance(d, dict)]


def _detect_unlocked_pillars(
    unlocked_concepts: list[str],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any]:
    """Detect whether control_flow, collections, and functions exist in unlocked_concepts."""
    concepts_meta: dict[str, dict[str, Any]] = {}
    if isinstance(syllabus, dict) and isinstance(syllabus.get("concepts"), dict):
        for cid, entry in syllabus["concepts"].items():
            if isinstance(entry, dict):
                concepts_meta[str(cid)] = entry

    matched: dict[str, list[str]] = {
        "control_flow": [],
        "collections": [],
        "functions": [],
    }

    for cid in unlocked_concepts:
        cid_str = str(cid).strip()
        if not cid_str:
            continue
        meta = concepts_meta.get(cid_str, {})
        text_parts = [cid_str, str(meta.get("title") or "")]
        sources = meta.get("sources")
        if isinstance(sources, list):
            for src in sources:
                if isinstance(src, dict) and src.get("section_hint"):
                    text_parts.append(str(src["section_hint"]))
        normalized = _normalize_words(" ".join(text_parts))

        band_raw = meta.get("pedagogical_band")
        band = band_raw if isinstance(band_raw, int) and not isinstance(band_raw, bool) else None

        if band == 3 or CONTROL_FLOW_RE.search(normalized):
            matched["control_flow"].append(cid_str)
        if band == 4 or COLLECTIONS_RE.search(normalized):
            matched["collections"].append(cid_str)
        if FUNCTIONS_RE.search(normalized):
            matched["functions"].append(cid_str)

    return {
        "control_flow": bool(matched["control_flow"]),
        "collections": bool(matched["collections"]),
        "functions": bool(matched["functions"]),
        "matched_concepts": matched,
    }


def evaluate_eligibility(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any]:
    """Deterministically evaluate gradual unlock rules for /timed-drill."""
    current_level = str(progress.get("current_level", "basic"))
    unlocked = [str(c).strip() for c in progress.get("unlocked_concepts", []) if str(c).strip()]
    level_info = compute_level_progress(progress, syllabus)
    basic_stat = level_info["levels"]["basic"]
    pillars_info = _detect_unlocked_pillars(unlocked, syllabus)
    pillars = {
        "control_flow": pillars_info["control_flow"],
        "collections": pillars_info["collections"],
        "functions": pillars_info["functions"],
    }

    missing_es: list[str] = []
    eligible = False
    tier_spec: dict[str, Any] | None = None

    if current_level == "basic":
        basic_total = int(basic_stat["total"])
        basic_mastered = int(basic_stat["mastered"])
        basic_pct = int(basic_stat["pct"])
        pct_met = basic_total > 0 and (basic_mastered * 100 >= BASIC_MIN_MASTERY_PCT * basic_total)

        if basic_total == 0:
            missing_es.append(
                "Aún no existe un temario con conceptos de nivel básico en .ai_kb/syllabus.json "
                "(ejecuta /ingest-books y domina los fundamentos primero)."
            )
        elif not pct_met:
            required_count = (BASIC_MIN_MASTERY_PCT * basic_total + 99) // 100
            missing_es.append(
                f"Dominio de nivel básico actual: {basic_pct}% ({basic_mastered}/{basic_total}). "
                f"Se requiere al menos {BASIC_MIN_MASTERY_PCT}% ({required_count}/{basic_total}) "
                "para desbloquear el Warm-up Sprint."
            )

        missing_pillars = [
            PILLAR_LABELS_ES[key]
            for key in ("control_flow", "collections", "functions")
            if not pillars[key]
        ]
        if missing_pillars:
            missing_es.append(
                "Faltan pilares fundamentales dominados en unlocked_concepts: "
                + ", ".join(missing_pillars)
                + "."
            )

        if pct_met and not missing_pillars and len(unlocked) >= 1:
            eligible = True
            tier_spec = TIER_SPECS["warmup_sprint"]
    elif current_level in ("intermediate", "advanced"):
        if not unlocked:
            missing_es.append(
                "Se requiere al menos 1 concepto dominado en unlocked_concepts para iniciar un timed drill."
            )
        else:
            eligible = True
            tier_spec = TIER_SPECS[LEVEL_TO_TIER[current_level]]
    else:
        missing_es.append(f"Nivel actual no reconocido: {current_level!r}.")

    return {
        "eligible": eligible,
        "current_level": current_level,
        "tier": tier_spec["tier"] if tier_spec else None,
        "tier_label_es": tier_spec["label_es"] if tier_spec else None,
        "default_time_limit_minutes": tier_spec["default_minutes"] if tier_spec else None,
        "min_minutes": tier_spec["min_minutes"] if tier_spec else None,
        "max_minutes": tier_spec["max_minutes"] if tier_spec else None,
        "focus_es": tier_spec["focus_es"] if tier_spec else "",
        "unlocked_count": len(unlocked),
        "basic_mastered": int(basic_stat["mastered"]),
        "basic_total": int(basic_stat["total"]),
        "basic_pct": int(basic_stat["pct"]),
        "basic_required_pct": BASIC_MIN_MASTERY_PCT,
        "pillars": pillars,
        "pillars_matched": pillars_info["matched_concepts"],
        "missing_requirements_es": missing_es,
    }


def _find_active_drill(drills: list[dict[str, Any]]) -> dict[str, Any] | None:
    for drill in drills:
        if drill.get("status") == "active":
            return drill
    return None


def _compute_stats(
    drills: list[dict[str, Any]],
    unlocked_count: int,
) -> dict[str, Any]:
    completed = [d for d in drills if d.get("status") == "completed"]
    on_time = sum(1 for d in completed if d.get("verdict") == "on_time")
    overtime = sum(1 for d in completed if d.get("verdict") == "overtime")
    incomplete = sum(1 for d in drills if d.get("status") == "incomplete")
    abandoned = sum(1 for d in drills if d.get("status") == "abandoned")
    active = sum(1 for d in drills if d.get("status") == "active")
    hints_total = sum(int(d.get("hints_used", 0) or 0) for d in drills)

    last_completed = completed[-1] if completed else None
    last_completed_at = last_completed.get("finished_at") if last_completed else None
    if last_completed is not None:
        last_snapshot = int(last_completed.get("unlocked_count_snapshot", 0) or 0)
        mastered_since_last_drill = max(0, unlocked_count - last_snapshot)
    else:
        mastered_since_last_drill = unlocked_count

    return {
        "total": len(drills),
        "active": active,
        "completed": len(completed),
        "on_time": on_time,
        "overtime": overtime,
        "incomplete": incomplete,
        "abandoned": abandoned,
        "hints_total": hints_total,
        "last_completed_at": last_completed_at,
        "mastered_since_last_drill": mastered_since_last_drill,
    }


def _select_suggested_concepts(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    error_patterns: dict[str, Any] | None,
    max_items: int = 3,
) -> list[str]:
    """Pick 2-4 deterministic concept IDs strictly from unlocked_concepts."""
    unlocked = [str(c).strip() for c in progress.get("unlocked_concepts", []) if str(c).strip()]
    if not unlocked:
        return []
    unlocked_set = set(unlocked)
    current_level = str(progress.get("current_level", "basic"))

    # Prioritize unlocked concepts tied to active/improving error patterns, then current-level recent ones.
    picked: list[str] = []
    if isinstance(error_patterns, dict):
        for pat in error_patterns.get("patterns", []):
            if not isinstance(pat, dict):
                continue
            if pat.get("status") not in ("active", "improving"):
                continue
            for rel in pat.get("related_concepts", []):
                cid = str(rel).strip()
                if cid in unlocked_set and cid not in picked:
                    picked.append(cid)
                    if len(picked) >= max_items:
                        return picked

    ordered = ordered_syllabus_concepts(syllabus)
    level_unlocked = [
        str(c["id"])
        for c in reversed(ordered)
        if str(c.get("level")) == current_level and str(c.get("id")) in unlocked_set
    ]
    for cid in level_unlocked:
        if cid not in picked:
            picked.append(cid)
            if len(picked) >= max_items:
                return picked

    for cid in reversed(unlocked):
        if cid not in picked:
            picked.append(cid)
            if len(picked) >= max_items:
                return picked

    return picked


def recommend_timed_drill(
    repo_root: Path,
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compute proactive /timed-drill recommendation for /review-work, /end-day, and /start-day."""
    eligibility = evaluate_eligibility(progress, syllabus)
    drills = _get_drills(progress)
    active_drill = _find_active_drill(drills)
    stats = _compute_stats(drills, eligibility["unlocked_count"])

    try:
        rewards = load_rewards(repo_root / "state" / "rewards.json", allow_missing=True)
    except Exception:  # noqa: BLE001 — graceful fallback for v1.0 repos
        rewards = {"boss_fights": {}}

    try:
        err_patterns = load_error_patterns(
            repo_root / "state" / "error_patterns.json", allow_missing=True
        )
    except Exception:  # noqa: BLE001 — graceful fallback
        err_patterns = {"patterns": []}

    available_boss_fights = [
        str(mid)
        for mid, entry in sorted((rewards.get("boss_fights") or {}).items())
        if isinstance(entry, dict) and entry.get("status") == "available"
    ]

    suggested_concepts = (
        _select_suggested_concepts(progress, syllabus, err_patterns)
        if eligibility["eligible"]
        else []
    )

    if not eligibility["eligible"]:
        return {
            "should_suggest": False,
            "available_alternative": False,
            "priority": "none",
            "reason_code": "locked_early_basic",
            "message_es": "",
            "available_boss_fights": available_boss_fights,
            "mastered_since_last_drill": stats["mastered_since_last_drill"],
            "suggested_concepts": [],
        }

    tier_label = eligibility["tier_label_es"]
    default_min = eligibility["default_time_limit_minutes"]

    if active_drill is not None:
        return {
            "should_suggest": False,
            "available_alternative": False,
            "priority": "medium",
            "reason_code": "active_drill_in_progress",
            "message_es": (
                f"Tienes un timed drill activo en '{active_drill['path']}' "
                f"(límite: {active_drill.get('time_limit_minutes')} min). "
                "Entrégalo con /review-work o márcalo como abandonado antes de abrir otro."
            ),
            "available_boss_fights": available_boss_fights,
            "mastered_since_last_drill": stats["mastered_since_last_drill"],
            "suggested_concepts": suggested_concepts,
        }

    if available_boss_fights:
        return {
            "should_suggest": True,
            "available_alternative": True,
            "priority": "high",
            "reason_code": "before_boss_fight",
            "message_es": (
                f"Tienes un Boss Fight disponible ({available_boss_fights[0]}). "
                f"Buen momento para calentar bajo presión con /timed-drill ({tier_label}, {default_min} min) antes de enfrentarlo."
            ),
            "available_boss_fights": available_boss_fights,
            "mastered_since_last_drill": stats["mastered_since_last_drill"],
            "suggested_concepts": suggested_concepts,
        }

    current_level = eligibility["current_level"]
    if current_level in ("intermediate", "advanced"):
        # Count concepts mastered in intermediate/advanced when no drill completed yet,
        # or total newly unlocked concepts since last completed drill.
        if stats["completed"] == 0:
            level_info = compute_level_progress(progress, syllabus)
            level_mastered = int(level_info["levels"][current_level]["mastered"])
            # Also trigger if mastered_since_last_drill >= threshold and level_mastered >= threshold
            # (or if syllabus has no concepts in current_level, fall back to mastered_since_last_drill).
            cadence_count = (
                level_mastered
                if int(level_info["levels"][current_level]["total"]) > 0
                else stats["mastered_since_last_drill"]
            )
        else:
            cadence_count = stats["mastered_since_last_drill"]

        if cadence_count >= CADENCE_CONCEPTS_THRESHOLD:
            return {
                "should_suggest": True,
                "available_alternative": True,
                "priority": "high",
                "reason_code": "cadence_milestone",
                "message_es": (
                    f"Llevas {cadence_count} conceptos dominados desde tu último simulacro cronometrado. "
                    f"Te recomiendo ejecutar /timed-drill ({tier_label}, {default_min} min) para consolidar velocidad y casos borde."
                ),
                "available_boss_fights": available_boss_fights,
                "mastered_since_last_drill": cadence_count,
                "suggested_concepts": suggested_concepts,
            }

    if current_level == "basic" and stats["completed"] == 0:
        return {
            "should_suggest": True,
            "available_alternative": True,
            "priority": "medium",
            "reason_code": "first_warmup_available",
            "message_es": (
                "Ya desbloqueaste tu primer Warm-up Sprint opcional (15 min) con /timed-drill "
                "para practicar lógica limpia y casos borde contra reloj."
            ),
            "available_boss_fights": available_boss_fights,
            "mastered_since_last_drill": stats["mastered_since_last_drill"],
            "suggested_concepts": suggested_concepts,
        }

    return {
        "should_suggest": False,
        "available_alternative": True,
        "priority": "low",
        "reason_code": "available_optional",
        "message_es": (
            f"Alternativa disponible cuando quieras entrenar presión de entrevista: "
            f"/timed-drill ({tier_label}, {default_min} min)."
        ),
        "available_boss_fights": available_boss_fights,
        "mastered_since_last_drill": stats["mastered_since_last_drill"],
        "suggested_concepts": suggested_concepts,
    }


def _resolve_target_drill(
    drills: list[dict[str, Any]],
    *,
    drill_id: str | None = None,
    path_str: str | None = None,
    allowed_statuses: tuple[str, ...] = ("active",),
) -> dict[str, Any]:
    if drill_id:
        for d in drills:
            if d.get("id") == drill_id.strip():
                return d
        raise TimedDrillError(
            f"No se encontró ningún timed drill con id '{drill_id.strip()}'.",
            code="drill_not_found",
        )

    if path_str:
        norm = _normalize_drill_path(path_str)
        for d in reversed(drills):
            if d.get("path") == norm:
                return d
        raise TimedDrillError(
            f"No se encontró ningún timed drill registrado para la ruta '{norm}'.",
            code="drill_not_found",
        )

    candidates = [d for d in drills if d.get("status") in allowed_statuses]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise TimedDrillError(
            "No hay ningún timed drill activo en este momento.",
            code="no_active_drill",
        )
    raise TimedDrillError(
        "Existen múltiples timed drills candidatos; especifica --id o --path.",
        code="ambiguous_drill",
    )


def lookup_drill(
    progress: dict[str, Any],
    path_str: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Check whether a given practice path corresponds to a registered timed drill."""
    cleaned = str(path_str or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.rstrip("/")

    drills = _get_drills(progress)
    matched: dict[str, Any] | None = None
    for d in reversed(drills):
        if d.get("path") == cleaned:
            matched = d
            break

    if matched is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "found": False,
            "is_timed_drill_path": cleaned.startswith(TIMED_DRILLS_REL_PREFIX),
            "path": cleaned,
            "drill": None,
        }

    now_dt = now or parse_iso_utc(None)
    elapsed_so_far: float | None = None
    if matched.get("started_at"):
        try:
            started_dt = parse_iso_utc(str(matched["started_at"]))
            elapsed_so_far = round(max(0.0, (now_dt - started_dt).total_seconds()) / 60.0, 2)
        except TimedDrillError:
            elapsed_so_far = None

    limit_min = int(matched.get("time_limit_minutes", 0) or 0)
    within_limit_so_far = (
        elapsed_so_far <= float(limit_min)
        if elapsed_so_far is not None and limit_min > 0
        else None
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "found": True,
        "is_timed_drill_path": True,
        "path": cleaned,
        "drill": matched,
        "elapsed_minutes_so_far": elapsed_so_far,
        "within_limit_so_far": within_limit_so_far,
    }


def start_drill(
    repo_root: Path,
    *,
    path_str: str,
    target_concepts: list[str],
    title_es: str = "",
    drill_id: str | None = None,
    time_limit_minutes: int | None = None,
    now_raw: str | None = None,
) -> dict[str, Any]:
    """Deterministically register a new timed drill and start its offline UTC clock."""
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    eligibility = evaluate_eligibility(progress, syllabus)
    if not eligibility["eligible"]:
        reasons = " ".join(eligibility["missing_requirements_es"])
        raise TimedDrillError(
            f"/timed-drill aún está bloqueado para tu progreso actual. {reasons}",
            code="timed_drill_locked",
        )

    drills = progress.get("timed_drills")
    if drills is None:
        drills = []
    elif not isinstance(drills, list):
        raise TimedDrillError("Campo timed_drills corrupto en state/progreso.json.", code="invalid_state")

    # Single active clock lock: refuse starting a second drill while one is active.
    existing_active = _find_active_drill(drills)
    if existing_active is not None:
        raise TimedDrillError(
            f"Ya existe un timed drill activo ('{existing_active['id']}' en '{existing_active['path']}'). "
            "Evalúalo con /review-work o márcalo como abandonado (finish --abandoned true) "
            "antes de iniciar otro reloj.",
            code="active_drill_exists",
        )

    norm_path = _normalize_drill_path(path_str)
    folder_name = norm_path.split("/")[-1]
    resolved_id = (drill_id.strip() if drill_id else f"drill-{folder_name}")
    if not DRILL_ID_RE.match(resolved_id):
        raise TimedDrillError(
            f"ID de timed drill inválido: {resolved_id!r} (usa kebab-case ASCII).",
            code="invalid_drill_id",
        )

    for existing in drills:
        if existing.get("id") == resolved_id:
            raise TimedDrillError(
                f"Ya existe un timed drill registrado con id '{resolved_id}'.",
                code="duplicate_drill_id",
            )
        if existing.get("path") == norm_path:
            raise TimedDrillError(
                f"Ya existe un timed drill registrado en la ruta '{norm_path}'.",
                code="duplicate_drill_path",
            )

    # Validate target_concepts strictly subset of unlocked_concepts
    unlocked = [str(c).strip() for c in progress.get("unlocked_concepts", []) if str(c).strip()]
    unlocked_set = set(unlocked)
    clean_concepts: list[str] = []
    seen: set[str] = set()
    for raw_cid in target_concepts:
        cid = str(raw_cid).strip()
        if not cid:
            continue
        if not CONCEPT_ID_RE.match(cid):
            raise TimedDrillError(
                f"concept_id inválido en target_concepts: {cid!r}.",
                code="invalid_concept_id",
            )
        if cid not in unlocked_set:
            raise TimedDrillError(
                f"El concepto '{cid}' no está en unlocked_concepts. "
                "Los timed drills solo pueden evaluar conceptos ya dominados.",
                code="concept_not_unlocked",
            )
        if cid not in seen:
            seen.add(cid)
            clean_concepts.append(cid)

    if not clean_concepts:
        raise TimedDrillError(
            "Debes especificar al menos 1 concepto objetivo perteneciente a unlocked_concepts.",
            code="empty_target_concepts",
        )

    tier = str(eligibility["tier"])
    spec = TIER_SPECS[tier]
    resolved_minutes = (
        int(time_limit_minutes)
        if time_limit_minutes is not None
        else int(spec["default_minutes"])
    )
    if resolved_minutes < int(spec["min_minutes"]) or resolved_minutes > int(spec["max_minutes"]):
        raise TimedDrillError(
            f"Límite de tiempo inválido ({resolved_minutes} min) para tier '{tier}' "
            f"({spec['label_es']}). Rango permitido: {spec['min_minutes']}–{spec['max_minutes']} minutos.",
            code="invalid_time_limit",
        )

    now_dt = parse_iso_utc(now_raw)
    started_at = format_iso_utc(now_dt)

    entry: dict[str, Any] = {
        "id": resolved_id,
        "path": norm_path,
        "tier": tier,
        "level": str(eligibility["current_level"]),
        "title_es": title_es.strip() or f"{spec['label_es']} ({folder_name})",
        "started_at": started_at,
        "finished_at": None,
        "time_limit_minutes": resolved_minutes,
        "elapsed_minutes": None,
        "target_concepts": clean_concepts,
        "hints_used": 0,
        "max_hint_level_used": 0,
        "status": "active",
        "verdict": None,
        "tests_passed": None,
        "senior_review_passed": None,
        "complexity_question_es": "",
        "notes_es": "",
        "unlocked_count_snapshot": len(unlocked),
    }

    drills.append(entry)
    progress["timed_drills"] = drills
    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "start",
        "drill": entry,
        "tier_label_es": spec["label_es"],
    }


def record_drill_hint(
    repo_root: Path,
    *,
    level: int,
    drill_id: str | None = None,
    path_str: str | None = None,
) -> dict[str, Any]:
    """Record a /hint invocation on an active timed drill without degrading mastered concepts."""
    if level not in (1, 2, 3):
        raise TimedDrillError(
            f"Nivel de pista inválido: {level!r}. Usa 1, 2 o 3.",
            code="invalid_hint_level",
        )

    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    drills = _get_drills(progress)
    drill = _resolve_target_drill(
        drills,
        drill_id=drill_id,
        path_str=path_str,
        allowed_statuses=("active",),
    )

    if drill.get("status") != "active":
        raise TimedDrillError(
            f"El timed drill '{drill['id']}' tiene estado '{drill.get('status')}' y no está activo.",
            code="drill_not_active",
        )

    drill["hints_used"] = int(drill.get("hints_used", 0) or 0) + 1
    drill["max_hint_level_used"] = max(int(drill.get("max_hint_level_used", 0) or 0), int(level))
    progress["timed_drills"] = drills
    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-hint",
        "drill_id": drill["id"],
        "path": drill["path"],
        "hint_level": level,
        "hints_used": drill["hints_used"],
        "max_hint_level_used": drill["max_hint_level_used"],
        "drill": drill,
    }


def finish_drill(
    repo_root: Path,
    *,
    tests_passed: bool,
    senior_passed: bool,
    abandoned: bool = False,
    drill_id: str | None = None,
    path_str: str | None = None,
    now_raw: str | None = None,
    complexity_question_es: str = "",
    notes_es: str = "",
) -> dict[str, Any]:
    """Stop/evaluate the offline clock and deterministically classify the drill verdict."""
    progress_path = repo_root / "state" / "progreso.json"
    progress = load_progress(progress_path)
    drills = _get_drills(progress)
    drill = _resolve_target_drill(
        drills,
        drill_id=drill_id,
        path_str=path_str,
        allowed_statuses=("active", "incomplete"),
    )

    current_status = drill.get("status")
    if current_status == "completed":
        raise TimedDrillError(
            f"El timed drill '{drill['id']}' ya fue completado (veredicto: {drill.get('verdict')}).",
            code="drill_already_completed",
        )
    if current_status == "abandoned":
        raise TimedDrillError(
            f"El timed drill '{drill['id']}' ya fue marcado como abandonado.",
            code="drill_already_abandoned",
        )

    started_dt = parse_iso_utc(str(drill.get("started_at", "")))
    now_dt = parse_iso_utc(now_raw)
    elapsed_seconds = max(0.0, (now_dt - started_dt).total_seconds())
    elapsed_minutes = round(elapsed_seconds / 60.0, 2)
    time_limit_minutes = int(drill.get("time_limit_minutes", 0) or 0)

    effective_tests = False if abandoned else bool(tests_passed)
    effective_senior = False if (abandoned or not effective_tests) else bool(senior_passed)

    if abandoned:
        verdict = "incomplete"
        new_status = "abandoned"
    elif not effective_tests or not effective_senior:
        verdict = "incomplete"
        new_status = "incomplete"
    elif elapsed_seconds <= float(time_limit_minutes) * 60.0:
        verdict = "on_time"
        new_status = "completed"
    else:
        verdict = "overtime"
        new_status = "completed"

    drill["finished_at"] = format_iso_utc(now_dt)
    drill["elapsed_minutes"] = elapsed_minutes
    drill["tests_passed"] = effective_tests
    drill["senior_review_passed"] = effective_senior
    drill["verdict"] = verdict
    drill["status"] = new_status
    if complexity_question_es.strip():
        drill["complexity_question_es"] = complexity_question_es.strip()
    if notes_es.strip():
        drill["notes_es"] = notes_es.strip()

    if new_status == "completed":
        unlocked = [str(c).strip() for c in progress.get("unlocked_concepts", []) if str(c).strip()]
        drill["unlocked_count_snapshot"] = len(unlocked)
        today = now_dt.date()
        _update_streak(progress, today)
        ds = _ensure_daily_session(progress, today.isoformat())
        ds["exercises_completed_today"] = int(ds.get("exercises_completed_today", 0) or 0) + 1

    progress["timed_drills"] = drills
    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "finish",
        "drill_id": drill["id"],
        "path": drill["path"],
        "tier": drill["tier"],
        "status": new_status,
        "verdict": verdict,
        "started_at": drill["started_at"],
        "finished_at": drill["finished_at"],
        "time_limit_minutes": time_limit_minutes,
        "elapsed_minutes": elapsed_minutes,
        "hints_used": int(drill.get("hints_used", 0) or 0),
        "max_hint_level_used": int(drill.get("max_hint_level_used", 0) or 0),
        "drill": drill,
    }


def build_status_report(repo_root: Path) -> dict[str, Any]:
    """Return full deterministic timed drill status report."""
    progress = load_progress(repo_root / "state" / "progreso.json")
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    eligibility = evaluate_eligibility(progress, syllabus)
    drills = _get_drills(progress)
    active_drill = _find_active_drill(drills)
    stats = _compute_stats(drills, eligibility["unlocked_count"])
    recommendation = recommend_timed_drill(repo_root, progress, syllabus)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "status",
        "eligibility": eligibility,
        "active_drill": active_drill,
        "stats": stats,
        "recommendation": recommendation,
        "drills": drills,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Motor determinista de ejercicios cronometrados estilo entrevista (/timed-drill)."
    )
    parser.add_argument("--repo-root", type=Path, default=None)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo-root", type=Path, default=argparse.SUPPRESS)
    common.add_argument("--json", action="store_true", dest="as_json")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("eligibility", parents=[common], help="Verifica desbloqueo gradual y tier disponible.")
    sub.add_parser("status", parents=[common], help="Resumen completo de timed drills y recomendación.")
    sub.add_parser("recommend", parents=[common], help="Recomendación proactiva para /review-work y /end-day.")

    p_lookup = sub.add_parser("lookup", parents=[common], help="Busca un timed drill por ruta en practica/.")
    p_lookup.add_argument("--path", required=True, help="Ruta relativa en practica/05-timed-drills/...")
    p_lookup.add_argument("--now", default=None, help="Timestamp ISO UTC opcional para pruebas deterministas.")

    p_start = sub.add_parser("start", parents=[common], help="Inicia el reloj determinista de un timed drill.")
    p_start.add_argument("--path", required=True, help="Ruta relativa en practica/05-timed-drills/NN-slug.")
    p_start.add_argument("--concepts", required=True, help="Lista coma-separada de target_concepts en unlocked_concepts.")
    p_start.add_argument("--title-es", default="", help="Título en español del reto.")
    p_start.add_argument("--id", default=None, dest="drill_id", help="ID opcional en kebab-case.")
    p_start.add_argument("--minutes", type=int, default=None, help="Límite en minutos dentro del rango del tier.")
    p_start.add_argument("--now", default=None, help="Timestamp ISO UTC opcional para pruebas deterministas.")

    p_hint = sub.add_parser("record-hint", parents=[common], help="Registra una pista usada en el drill activo.")
    p_hint.add_argument("--id", default=None, dest="drill_id")
    p_hint.add_argument("--path", default=None)
    p_hint.add_argument("--level", type=int, required=True, choices=(1, 2, 3))

    p_finish = sub.add_parser("finish", parents=[common], help="Finaliza/evalúa el reloj y clasifica veredicto.")
    p_finish.add_argument("--id", default=None, dest="drill_id")
    p_finish.add_argument("--path", default=None)
    p_finish.add_argument("--tests-passed", type=_parse_bool, default=False)
    p_finish.add_argument("--senior-passed", type=_parse_bool, default=False)
    p_finish.add_argument("--abandoned", type=_parse_bool, default=False)
    p_finish.add_argument("--now", default=None, help="Timestamp ISO UTC opcional para pruebas deterministas.")
    p_finish.add_argument("--complexity-question-es", default="")
    p_finish.add_argument("--notes-es", default="")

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
        if args.command == "eligibility":
            progress = load_progress(repo_root / "state" / "progreso.json")
            syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
            elig = evaluate_eligibility(progress, syllabus)
            result: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "eligibility",
                **elig,
            }
        elif args.command == "status":
            result = build_status_report(repo_root)
        elif args.command == "recommend":
            progress = load_progress(repo_root / "state" / "progreso.json")
            syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
            elig = evaluate_eligibility(progress, syllabus)
            rec = recommend_timed_drill(repo_root, progress, syllabus)
            result = {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "recommend",
                "eligible": elig["eligible"],
                "tier": elig["tier"],
                "tier_label_es": elig["tier_label_es"],
                "recommendation": rec,
            }
        elif args.command == "lookup":
            progress = load_progress(repo_root / "state" / "progreso.json")
            now_dt = parse_iso_utc(args.now)
            result = lookup_drill(progress, args.path, now=now_dt)
        elif args.command == "start":
            concepts = [c.strip() for c in str(args.concepts).split(",") if c.strip()]
            result = start_drill(
                repo_root,
                path_str=args.path,
                target_concepts=concepts,
                title_es=args.title_es,
                drill_id=args.drill_id,
                time_limit_minutes=args.minutes,
                now_raw=args.now,
            )
        elif args.command == "record-hint":
            result = record_drill_hint(
                repo_root,
                level=args.level,
                drill_id=args.drill_id,
                path_str=args.path,
            )
        elif args.command == "finish":
            result = finish_drill(
                repo_root,
                tests_passed=args.tests_passed,
                senior_passed=args.senior_passed,
                abandoned=args.abandoned,
                drill_id=args.drill_id,
                path_str=args.path,
                now_raw=args.now,
                complexity_question_es=args.complexity_question_es,
                notes_es=args.notes_es,
            )
        else:  # pragma: no cover
            raise TimedDrillError(f"Subcomando no soportado: {args.command}", code="unknown_command")
    except (TimedDrillError, StateError) as exc:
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
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        cmd = args.command
        if cmd == "eligibility":
            if result["eligible"]:
                sys.stdout.write(
                    f"[OK] /timed-drill desbloqueado: {result['tier_label_es']} "
                    f"({result['default_time_limit_minutes']} min, nivel {result['current_level']}).\n"
                )
            else:
                sys.stdout.write("[BLOQUEADO] /timed-drill aún no está desbloqueado:\n")
                for req in result["missing_requirements_es"]:
                    sys.stdout.write(f"  - {req}\n")
        elif cmd == "start":
            d = result["drill"]
            sys.stdout.write(
                f"[OK] Reloj iniciado para '{d['id']}' ({result['tier_label_es']}, "
                f"{d['time_limit_minutes']} min, inicio: {d['started_at']}).\n"
            )
        elif cmd == "record-hint":
            sys.stdout.write(
                f"[OK] Pista nivel {result['hint_level']} registrada en '{result['drill_id']}' "
                f"(total pistas: {result['hints_used']}).\n"
            )
        elif cmd == "finish":
            sys.stdout.write(
                f"[OK] Drill '{result['drill_id']}' evaluado: veredicto={result['verdict']} "
                f"({result['elapsed_minutes']} / {result['time_limit_minutes']} min, pistas={result['hints_used']}).\n"
            )
        elif cmd == "lookup":
            if result["found"]:
                d = result["drill"]
                sys.stdout.write(
                    f"[OK] Timed drill encontrado: {d['id']} (status={d['status']}, tier={d['tier']}).\n"
                )
            else:
                sys.stdout.write(f"[INFO] '{result['path']}' no corresponde a un timed drill registrado.\n")
        else:
            rec = result["recommendation"]
            sys.stdout.write(
                f"[OK] timed_drill {cmd}: reason={rec['reason_code']} suggest={rec['should_suggest']}\n"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
