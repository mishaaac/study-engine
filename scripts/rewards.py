#!/usr/bin/env python3
"""Deterministic Labyrinth rewards engine for Study Engine (Phase 5).

Manages `state/rewards.json` strictly conforming to docs/02-SCHEMAS.md Section 8
(`schema_version: 1`, English snake_case keys, Spanish student-facing labels,
strict UTF-8 JSON with zero comments, atomic writes).

Evaluates 4 deterministic unlock tiers from state/progreso.json, .ai_kb/syllabus.json,
state/error_patterns.json, and track.yaml:
1. Level 1 — Collectible Concept Cards (`mastery_score >= 90`; `< 90` stays `draft_locked`
   until recovered to `95`/`100` via an independent SRS review).
2. Level 2 — Module Boss Fights & 1-page printable Cheat Sheets (opens when 100% of a
   module's concepts are `mastered`; defeating the Boss unlocks the Cheat Sheet).
3. Level 3 — Secret Rooms / Side Quests & Deep Dives ("Bajo el Capó"), evaluated from
   curated technology catalogs (`go`, `python`, `typescript`, `rust`) when canonical IDs
   exist in the syllabus, plus deterministic cross-module synthesis for custom books or
   any other language.
4. Level 4 — Level Ascent Visual Dossier & Technical Interview Simulation (`basic`,
   `intermediate`, `advanced`).

Uses only the Python standard library (Python 3.9+). Never touches libros_raw/ or practica/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from error_patterns import load_error_patterns, summarize_error_patterns  # noqa: E402
from update_mastery import (  # noqa: E402
    LEVEL_ORDER,
    SCHEMA_VERSION,
    VALID_LEVELS,
    compute_level_progress,
    load_progress,
    load_syllabus,
    ordered_syllabus_concepts,
)

DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

CARD_STATUSES: frozenset[str] = frozenset({"draft_locked", "unlocked", "compiled"})
BOSS_STATUSES: frozenset[str] = frozenset({"available", "defeated", "cheat_sheet_compiled"})
BOSS_CHALLENGE_TYPES: tuple[str, ...] = ("debug_kata", "mini_service")
SECRET_STATUSES: frozenset[str] = frozenset({"unlocked", "deep_dive_compiled", "completed"})
SIDE_QUEST_STATUSES: tuple[str, ...] = ("available", "in_progress", "completed")
DOSSIER_STATUSES: frozenset[str] = frozenset({"unlocked", "compiled"})
INTERVIEW_STATUSES: frozenset[str] = frozenset({"available", "completed"})

LEVEL_LABELS_ES: dict[str, str] = {
    "basic": "Básico",
    "intermediate": "Intermedio",
    "advanced": "Avanzado",
}

CARD_UNLOCK_MIN_MASTERY = 90
INTERVIEW_MAX_SCORE = 5
INTERVIEW_PASS_SCORE = 4

# Curated Secret Room / Side Quest catalog for bundled canonical tracks (official_sources.yaml)
SECRET_ROOM_CATALOG: dict[str, list[dict[str, Any]]] = {
    "go": [
        {
            "quest_id": "go-bajo-el-capo-memoria",
            "title_es": "Bajo el Capó: Cabecera de Slices, Backing Array y Escape Analysis",
            "required_concepts": ["slices-y-maps-go", "structs-y-metodos-go"],
            "mascot_pose": "pointer",
            "teaser_es": "Descubre cómo el runtime de Go asigna slices y punteros entre stack y heap.",
        },
        {
            "quest_id": "go-contratos-y-errores",
            "title_es": "Bajo el Capó: Interfaces (itable/eface) y Cadena de Errores",
            "required_concepts": ["interfaces-y-composicion-go", "errores-envueltos-y-sentinel"],
            "mascot_pose": "professor",
            "teaser_es": "Explora la representación interna de dos palabras de las interfaces y nil tipado.",
        },
        {
            "quest_id": "go-scheduler-gmp",
            "title_es": "Bajo el Capó: Scheduler G-M-P, Channels y Cancelación",
            "required_concepts": ["goroutines-y-canales", "contexto-y-cancelacion-go"],
            "mascot_pose": "concurrency",
            "teaser_es": "Entiende cómo el planificador M:N multiplexa goroutines y sincroniza channels.",
        },
    ],
    "python": [
        {
            "quest_id": "python-modelo-objetos",
            "title_es": "Bajo el Capó: Referencias, Mutabilidad y Ámbito LEGB en CPython",
            "required_concepts": ["tipos-basicos-y-colecciones-py", "funciones-y-alcance-py"],
            "mascot_pose": "pointer",
            "teaser_es": "Inspecciona cómo CPython enlaza nombres a objetos, conteo de referencias y closures.",
        },
        {
            "quest_id": "python-protocolo-iteracion",
            "title_es": "Bajo el Capó: Protocolo Iterador, Generadores y Memoria Perezosa",
            "required_concepts": ["clases-y-dataclasses-py", "comprensiones-y-generadores"],
            "mascot_pose": "dataflow",
            "teaser_es": "Analiza el ciclo __iter__/__next__ y cómo yield suspende frames en memoria.",
        },
        {
            "quest_id": "python-event-loop",
            "title_es": "Bajo el Capó: Closures, Corrutinas y el Event Loop de asyncio",
            "required_concepts": ["decoradores-y-closures-py", "asyncio-y-concurrencia-py"],
            "mascot_pose": "async",
            "teaser_es": "Observa cómo asyncio coordina tareas cooperativas sin hilos del sistema operativo.",
        },
    ],
    "typescript": [
        {
            "quest_id": "ts-narrowing-y-estructural",
            "title_es": "Bajo el Capó: Tipado Estructural y Análisis de Flujo de Control",
            "required_concepts": ["objetos-interfaces-y-alias-ts", "funciones-y-narrowing-ts"],
            "mascot_pose": "professor",
            "teaser_es": "Comprende cómo el compilador descarta ramas imposibles y borra tipos en runtime.",
        },
        {
            "quest_id": "ts-algebra-de-tipos",
            "title_es": "Bajo el Capó: Genéricos, Mapped Types y Distributividad",
            "required_concepts": ["genericos-y-restricciones-ts", "utility-types-y-mapped-types"],
            "mascot_pose": "pointer",
            "teaser_es": "Domina el álgebra de tipos detrás de Partial, Pick, Omit y claves remapeadas.",
        },
        {
            "quest_id": "ts-inferencia-avanzada",
            "title_es": "Bajo el Capó: infer, Awaited y Compilación Estricta",
            "required_concepts": ["asincronia-promises-async-ts", "tipos-condicionales-e-inferencia"],
            "mascot_pose": "professor",
            "teaser_es": "Desmonta cómo TypeScript resuelve tipos condicionales diferidos en promesas.",
        },
    ],
    "rust": [
        {
            "quest_id": "rust-ownership-y-memoria",
            "title_es": "Bajo el Capó: Stack, Heap, Drop y Niche Optimization en Enums",
            "required_concepts": ["ownership-y-borrowing-rust", "enums-y-pattern-matching-rust"],
            "mascot_pose": "pointer",
            "teaser_es": "Ve por qué Option<&T> ocupa el mismo tamaño que un puntero crudo sin GC.",
        },
        {
            "quest_id": "rust-traits-y-dispatch",
            "title_es": "Bajo el Capó: Monomorfización vs Dynamic Dispatch (dyn Trait)",
            "required_concepts": ["result-option-y-errores-rust", "traits-y-genericos-rust"],
            "mascot_pose": "professor",
            "teaser_es": "Compara coste cero en compilación frente a tablas virtuales (vtable) en runtime.",
        },
        {
            "quest_id": "rust-concurrencia-send-sync",
            "title_es": "Bajo el Capó: Borrow Checker, Send/Sync y Concurrencia sin Data Races",
            "required_concepts": ["lifetimes-y-testing-rust", "concurrencia-segura-y-async-rust"],
            "mascot_pose": "warning",
            "teaser_es": "Entiende cómo los marker traits garantizan seguridad entre hilos al compilar.",
        },
    ],
}


class RewardsError(ValueError):
    """Structured error carrying a Spanish diagnostic message."""

    def __init__(self, message_es: str, code: str = "rewards_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _read_track_slug(track_path: Path) -> str:
    """Read technology_slug from track.yaml without importing doctor.py (avoids cycles)."""
    if not track_path.is_file():
        return ""
    try:
        for raw_line in track_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("technology_slug:"):
                val = stripped.split(":", 1)[1].split("#", 1)[0].strip()
                return val.strip('"').strip("'").strip().lower()
    except OSError:
        return ""
    return ""


def _parse_iso_date(raw: str | None) -> date:
    if raw is None:
        return date.today()
    cleaned = raw.strip()
    if not DATE_ISO_RE.match(cleaned):
        raise RewardsError(
            f"Fecha inválida: {raw!r}. Usa formato estricto YYYY-MM-DD.",
            code="invalid_date",
        )
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise RewardsError(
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


def _atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
        os.replace(str(tmp_path), str(target_path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _slugify_kebab(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    return cleaned or "quest"


def _validate_practica_rel_path(raw_path: str, label: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned:
        raise RewardsError(f"{label} no puede estar vacío.", code="invalid_path")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise RewardsError(
            f"{label} debe ser una ruta relativa al repositorio: {raw_path!r}.",
            code="invalid_path",
        )
    parts = [p for p in cleaned.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise RewardsError(
            f"{label} contiene segmentos no permitidos: {raw_path!r}.",
            code="invalid_path",
        )
    normalized = "/".join(parts)
    if not normalized.startswith("practica/") or len(parts) < 3:
        raise RewardsError(
            f"{label} debe apuntar a una carpeta de reto dentro de 'practica/': {raw_path!r}.",
            code="invalid_path",
        )
    return normalized


def build_initial_rewards() -> dict[str, Any]:
    """Return a clean GitHub-ready state/rewards.json dictionary."""
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": None,
        "cards": {},
        "boss_fights": {},
        "secret_rooms": {},
        "level_dossiers": {},
        "interviews": {},
    }


def validate_rewards_schema(data: Any) -> dict[str, Any]:
    """Validate state/rewards.json strictly against docs/02-SCHEMAS.md Section 8."""
    if not isinstance(data, dict):
        raise RewardsError(
            "state/rewards.json debe ser un objeto JSON en la raíz.",
            code="invalid_rewards_schema",
        )
    if data.get("schema_version") != SCHEMA_VERSION:
        raise RewardsError(
            f"state/rewards.json tiene schema_version={data.get('schema_version')!r} "
            f"(se esperaba {SCHEMA_VERSION}).",
            code="invalid_rewards_schema",
        )

    updated_at = data.get("updated_at")
    if updated_at is not None and (
        not isinstance(updated_at, str) or not DATE_ISO_RE.match(updated_at)
    ):
        raise RewardsError(
            f"state/rewards.json: 'updated_at' inválido ({updated_at!r}).",
            code="invalid_rewards_schema",
        )

    for section in ("cards", "boss_fights", "secret_rooms", "level_dossiers", "interviews"):
        if not isinstance(data.get(section), dict):
            raise RewardsError(
                f"state/rewards.json: '{section}' debe ser un objeto JSON.",
                code="invalid_rewards_schema",
            )

    for cid, card in data["cards"].items():
        if not isinstance(card, dict):
            raise RewardsError(
                f"state/rewards.json: cards['{cid}'] debe ser un objeto.",
                code="invalid_rewards_schema",
            )
        if card.get("status") not in CARD_STATUSES:
            raise RewardsError(
                f"state/rewards.json: cards['{cid}'].status inválido: {card.get('status')!r}.",
                code="invalid_rewards_schema",
            )
        # Optional v1.1 Bloque 4 fields (strictly backward-compatible with v1.0)
        if "sources_count" in card and card["sources_count"] is not None:
            sc = card["sources_count"]
            if isinstance(sc, bool) or not isinstance(sc, int) or sc < 0:
                raise RewardsError(
                    f"state/rewards.json: cards['{cid}'].sources_count inválido: {sc!r}.",
                    code="invalid_rewards_schema",
                )
        if "syllabus_hash" in card and card["syllabus_hash"] is not None:
            if not isinstance(card["syllabus_hash"], str):
                raise RewardsError(
                    f"state/rewards.json: cards['{cid}'].syllabus_hash debe ser string o null.",
                    code="invalid_rewards_schema",
                )
        if "outdated" in card and not isinstance(card["outdated"], bool):
            raise RewardsError(
                f"state/rewards.json: cards['{cid}'].outdated debe ser booleano.",
                code="invalid_rewards_schema",
            )
        if "outdated_reason_es" in card and card["outdated_reason_es"] is not None:
            if not isinstance(card["outdated_reason_es"], str):
                raise RewardsError(
                    f"state/rewards.json: cards['{cid}'].outdated_reason_es debe ser string.",
                    code="invalid_rewards_schema",
                )

    for mid, boss in data["boss_fights"].items():
        if not isinstance(boss, dict):
            raise RewardsError(
                f"state/rewards.json: boss_fights['{mid}'] debe ser un objeto.",
                code="invalid_rewards_schema",
            )
        if boss.get("status") not in BOSS_STATUSES:
            raise RewardsError(
                f"state/rewards.json: boss_fights['{mid}'].status inválido: {boss.get('status')!r}.",
                code="invalid_rewards_schema",
            )

    for qid, room in data["secret_rooms"].items():
        if not isinstance(room, dict):
            raise RewardsError(
                f"state/rewards.json: secret_rooms['{qid}'] debe ser un objeto.",
                code="invalid_rewards_schema",
            )
        if room.get("status") not in SECRET_STATUSES:
            raise RewardsError(
                f"state/rewards.json: secret_rooms['{qid}'].status inválido: {room.get('status')!r}.",
                code="invalid_rewards_schema",
            )

    for lvl, dossier in data["level_dossiers"].items():
        if lvl not in LEVEL_ORDER or not isinstance(dossier, dict):
            raise RewardsError(
                f"state/rewards.json: level_dossiers['{lvl}'] inválido.",
                code="invalid_rewards_schema",
            )
        if dossier.get("status") not in DOSSIER_STATUSES:
            raise RewardsError(
                f"state/rewards.json: level_dossiers['{lvl}'].status inválido: {dossier.get('status')!r}.",
                code="invalid_rewards_schema",
            )

    for lvl, interview in data["interviews"].items():
        if lvl not in LEVEL_ORDER or not isinstance(interview, dict):
            raise RewardsError(
                f"state/rewards.json: interviews['{lvl}'] inválido.",
                code="invalid_rewards_schema",
            )
        if interview.get("status") not in INTERVIEW_STATUSES:
            raise RewardsError(
                f"state/rewards.json: interviews['{lvl}'].status inválido: {interview.get('status')!r}.",
                code="invalid_rewards_schema",
            )

    return data


def load_rewards(path: Path, *, allow_missing: bool = False) -> dict[str, Any]:
    if not path.is_file():
        if allow_missing:
            return build_initial_rewards()
        raise RewardsError(
            "No se encontró state/rewards.json. Ejecuta 'python3 scripts/rewards.py init'.",
            code="missing_rewards",
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RewardsError(
            f"No se pudo leer state/rewards.json: {exc}",
            code="unreadable_rewards",
        ) from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RewardsError(
            f"state/rewards.json no es JSON estricto válido: {exc}",
            code="corrupted_rewards",
        ) from exc
    return validate_rewards_schema(parsed)


def save_rewards(repo_root: Path, data: dict[str, Any]) -> None:
    validate_rewards_schema(data)
    _atomic_write_json(repo_root / "state" / "rewards.json", data)


def _sorted_syllabus_modules(syllabus: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not syllabus or not isinstance(syllabus.get("modules"), list):
        return []
    raw_mods = [m for m in syllabus["modules"] if isinstance(m, dict)]
    return sorted(
        raw_mods,
        key=lambda m: (
            LEVEL_ORDER.get(str(m.get("level", "basic")), 99),
            int(m.get("order", 9999)) if isinstance(m.get("order"), int) else 9999,
            str(m.get("id", "")),
        ),
    )


def _module_concept_ids(mod: dict[str, Any], concepts_map: dict[str, Any]) -> list[str]:
    mod_id = str(mod.get("id", ""))
    raw_cids = mod.get("concept_ids", [])
    cids = [str(c).strip() for c in raw_cids if str(c).strip()] if isinstance(raw_cids, list) else []
    extras = sorted(
        (
            str(cid)
            for cid, cdata in concepts_map.items()
            if isinstance(cdata, dict)
            and str(cdata.get("module_id", "")) == mod_id
            and str(cid) not in cids
        ),
        key=lambda cid: (
            int(concepts_map[cid].get("order", 9999))
            if isinstance(concepts_map[cid].get("order"), int)
            else 9999,
            cid,
        ),
    )
    return [c for c in [*cids, *extras] if c in concepts_map]


def discover_secret_room_rules(
    syllabus: dict[str, Any] | None,
    technology_slug: str,
) -> list[dict[str, Any]]:
    """Derive deterministic Secret Room rules: curated catalog first, cross-module synthesis fallback."""
    if not syllabus:
        return []
    concepts_map = syllabus.get("concepts", {})
    if not isinstance(concepts_map, dict) or not concepts_map:
        return []

    slug = technology_slug.strip().lower() or str(syllabus.get("technology_slug", "")).strip().lower()
    matched_catalog: list[dict[str, Any]] = []

    for rule in SECRET_ROOM_CATALOG.get(slug, []):
        req = [str(c) for c in rule.get("required_concepts", [])]
        if req and all(cid in concepts_map for cid in req):
            matched_catalog.append(
                {
                    "quest_id": str(rule["quest_id"]),
                    "title_es": str(rule["title_es"]),
                    "technology_slug": slug or "generic",
                    "required_concepts": req,
                    "mascot_pose": str(rule.get("mascot_pose", "pointer")),
                    "teaser_es": str(rule.get("teaser_es", "")),
                    "source": "catalog",
                }
            )

    if matched_catalog:
        return matched_catalog

    # Deterministic language-agnostic & custom-book synthesis from syllabus modules
    modules = _sorted_syllabus_modules(syllabus)
    synthesized: list[dict[str, Any]] = []
    non_empty_mods: list[tuple[dict[str, Any], list[str]]] = []
    for mod in modules:
        cids = _module_concept_ids(mod, concepts_map)
        if cids:
            non_empty_mods.append((mod, cids))

    if len(non_empty_mods) >= 2:
        for idx in range(len(non_empty_mods) - 1):
            mod_a, cids_a = non_empty_mods[idx]
            mod_b, cids_b = non_empty_mods[idx + 1]
            key_a = cids_a[-1]
            key_b = cids_b[-1]
            req = [key_a] if key_a == key_b else [key_a, key_b]
            mod_a_id = str(mod_a.get("id", f"mod-{idx + 1}"))
            mod_b_id = str(mod_b.get("id", f"mod-{idx + 2}"))
            title_a = str(mod_a.get("title") or mod_a_id)
            title_b = str(mod_b.get("title") or mod_b_id)
            qid = _slugify_kebab(f"sinergia-{mod_a_id}-y-{mod_b_id}")
            synthesized.append(
                {
                    "quest_id": qid,
                    "title_es": f"Bajo el Capó: Sinergia entre {title_a} y {title_b}",
                    "technology_slug": slug or "generic",
                    "required_concepts": req,
                    "mascot_pose": "pointer",
                    "teaser_es": (
                        f"Conecta las piezas clave de {title_a} y {title_b} para explorar "
                        "cómo colaboran internamente."
                    ),
                    "source": "cross_module_synthesis",
                }
            )
    elif len(non_empty_mods) == 1 and len(non_empty_mods[0][1]) >= 2:
        mod_0, cids_0 = non_empty_mods[0]
        mod_0_id = str(mod_0.get("id", "mod-01"))
        title_0 = str(mod_0.get("title") or mod_0_id)
        qid = _slugify_kebab(f"bajo-el-capo-{mod_0_id}")
        synthesized.append(
            {
                "quest_id": qid,
                "title_es": f"Bajo el Capó: Conexiones internas de {title_0}",
                "technology_slug": slug or "generic",
                "required_concepts": [cids_0[0], cids_0[-1]],
                "mascot_pose": "pointer",
                "teaser_es": f"Profundiza en los mecanismos internos que unen los pilares de {title_0}.",
                "source": "single_module_synthesis",
            }
        )

    return synthesized


def _unlocked_levels_from_progress(
    progress: dict[str, Any],
    level_info: dict[str, Any],
) -> list[str]:
    current_level = str(progress.get("current_level", "basic"))
    unlocked: list[str] = []
    if current_level in ("intermediate", "advanced"):
        unlocked.append("basic")
    if current_level == "advanced":
        unlocked.append("intermediate")
        adv = level_info["levels"]["advanced"]
        if (
            adv["total"] > 0
            and adv["mastered"] * 100 >= 85 * adv["total"]
            and adv["feynman_passed"] * 100 >= 85 * adv["total"]
        ):
            unlocked.append("advanced")
    return unlocked


def _build_level_dossier_snapshot(
    level: str,
    progress: dict[str, Any],
    level_info: dict[str, Any],
    err_summary: dict[str, Any],
    cards: dict[str, Any],
) -> dict[str, int]:
    lvl_stat = level_info["levels"].get(level, {"mastered": 0, "total": 0})
    completed_projects = sum(
        1
        for p in progress.get("projects", [])
        if isinstance(p, dict) and p.get("status") == "completed"
    )
    compiled_cards = sum(
        1
        for c in cards.values()
        if isinstance(c, dict) and c.get("level") == level and c.get("status") == "compiled"
    )
    return {
        "mastered_concepts": int(lvl_stat.get("mastered", 0)),
        "total_concepts": int(lvl_stat.get("total", 0)),
        "streak_best_days": int(progress.get("streak", {}).get("best_days", 0) or 0),
        "projects_completed": completed_projects,
        "resolved_error_patterns": int(err_summary["counts"].get("resolved", 0)),
        "cards_compiled": compiled_cards,
    }


def compute_concept_syllabus_fingerprint(
    concept_meta: dict[str, Any] | None,
) -> tuple[int, str]:
    """Deterministically compute (sources_count, syllabus_hash) for a syllabus concept.

    Hashes normalized canonical content fields (`sources`, `context7_errata` notes/versions,
    and `pending_subtopics`) while ignoring volatile ordering/metadata fields (`order`,
    `module_id`, `pedagogical_band`, `kb_file`, `prerequisites`, `checked_at`, etc.).
    """
    if not isinstance(concept_meta, dict) or not concept_meta:
        return 0, ""

    raw_sources = concept_meta.get("sources")
    norm_sources: list[dict[str, str]] = []
    if isinstance(raw_sources, list):
        for s in raw_sources:
            if not isinstance(s, dict):
                continue
            norm_sources.append(
                {
                    "book": str(s.get("book", "")).strip(),
                    "chapter": str(s.get("chapter", "")).strip(),
                    "depth": str(s.get("depth", "")).strip(),
                    "section_hint": " ".join(str(s.get("section_hint", "")).split()),
                }
            )
    norm_sources.sort(
        key=lambda x: (x["book"], x["chapter"], x["depth"], x["section_hint"])
    )

    raw_errata = concept_meta.get("context7_errata")
    norm_errata: list[dict[str, str]] = []
    if isinstance(raw_errata, list):
        for e in raw_errata:
            if not isinstance(e, dict):
                continue
            note = " ".join(str(e.get("note", "")).split())
            if not note:
                continue
            norm_errata.append(
                {
                    "target_version": str(e.get("target_version", "")).strip(),
                    "note": note,
                }
            )
    norm_errata.sort(key=lambda x: (x["target_version"], x["note"]))

    raw_pending = concept_meta.get("pending_subtopics")
    norm_pending: list[str] = []
    if isinstance(raw_pending, list):
        norm_pending = sorted(
            {
                " ".join(str(p).split()).lower()
                for p in raw_pending
                if isinstance(p, str) and p.strip()
            }
        )

    canonical = {
        "sources": norm_sources,
        "context7_errata": norm_errata,
        "pending_subtopics": norm_pending,
    }
    encoded = json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()[:16]
    return len(norm_sources), digest


def summarize_rewards(
    rewards: dict[str, Any],
    syllabus: dict[str, Any] | None = None,
    technology_slug: str = "",
) -> dict[str, Any]:
    """Produce deterministic Labyrinth summary counters for DNI, Dashboard, and CLI."""
    cards = rewards.get("cards", {})
    boss_fights = rewards.get("boss_fights", {})
    secret_rooms = rewards.get("secret_rooms", {})
    dossiers = rewards.get("level_dossiers", {})
    interviews = rewards.get("interviews", {})

    total_concepts = len(ordered_syllabus_concepts(syllabus)) if syllabus else len(cards)
    total_modules = len(_sorted_syllabus_modules(syllabus)) if syllabus else len(boss_fights)
    total_secret_rules = (
        len(discover_secret_room_rules(syllabus, technology_slug))
        if syllabus
        else len(secret_rooms)
    )

    cards_compiled = sum(1 for c in cards.values() if c.get("status") == "compiled")
    cards_unlocked_pending = sum(1 for c in cards.values() if c.get("status") == "unlocked")
    cards_draft_locked = sum(1 for c in cards.values() if c.get("status") == "draft_locked")
    outdated_card_ids = sorted(
        str(cid)
        for cid, c in cards.items()
        if isinstance(c, dict) and c.get("status") == "compiled" and bool(c.get("outdated", False))
    )
    cards_outdated = len(outdated_card_ids)

    boss_available = sum(1 for b in boss_fights.values() if b.get("status") == "available")
    boss_defeated = sum(
        1 for b in boss_fights.values() if b.get("status") in ("defeated", "cheat_sheet_compiled")
    )
    cheatsheets_compiled = sum(
        1 for b in boss_fights.values() if b.get("status") == "cheat_sheet_compiled"
    )

    secrets_unlocked = len(secret_rooms)
    deep_dives_compiled = sum(
        1
        for r in secret_rooms.values()
        if r.get("status") in ("deep_dive_compiled", "completed") or bool(r.get("deep_dive_path"))
    )
    side_quests_completed = sum(
        1 for r in secret_rooms.values() if r.get("side_quest_status") == "completed"
    )

    dossiers_unlocked = len(dossiers)
    dossiers_compiled = sum(1 for d in dossiers.values() if d.get("status") == "compiled")
    interviews_available = len(interviews)
    interviews_passed = sum(1 for iv in interviews.values() if bool(iv.get("passed", False)))

    return {
        "cards_total_syllabus": total_concepts,
        "cards_unlocked_total": cards_compiled + cards_unlocked_pending,
        "cards_compiled": cards_compiled,
        "cards_pending_compile": cards_unlocked_pending,
        "cards_draft_locked": cards_draft_locked,
        "cards_outdated": cards_outdated,
        "outdated_card_ids": outdated_card_ids,
        "boss_total_modules": total_modules,
        "boss_available": boss_available,
        "boss_defeated": boss_defeated,
        "cheatsheets_compiled": cheatsheets_compiled,
        "secret_rooms_total": max(total_secret_rules, secrets_unlocked),
        "secret_rooms_unlocked": secrets_unlocked,
        "deep_dives_compiled": deep_dives_compiled,
        "side_quests_completed": side_quests_completed,
        "dossiers_unlocked": dossiers_unlocked,
        "dossiers_compiled": dossiers_compiled,
        "interviews_available": interviews_available,
        "interviews_passed": interviews_passed,
    }


def evaluate_rewards(
    repo_root: Path,
    *,
    today: date,
    persist: bool = True,
) -> dict[str, Any]:
    """Deterministically evaluate all 4 Labyrinth tiers against live repository state."""
    rewards_path = repo_root / "state" / "rewards.json"
    rewards = load_rewards(rewards_path, allow_missing=True)

    progress_path = repo_root / "state" / "progreso.json"
    if not progress_path.is_file():
        raise RewardsError(
            "No se encontró state/progreso.json. Ejecuta 'python3 scripts/update_mastery.py init'.",
            code="missing_progress",
        )
    try:
        progress = load_progress(progress_path)
    except Exception as exc:  # noqa: BLE001
        raise RewardsError(f"Error cargando state/progreso.json: {exc}", code="invalid_progress") from exc

    try:
        syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    except Exception as exc:  # noqa: BLE001
        raise RewardsError(f"Error cargando .ai_kb/syllabus.json: {exc}", code="invalid_syllabus") from exc

    tech_slug = _read_track_slug(repo_root / "track.yaml")
    if not tech_slug and syllabus:
        tech_slug = str(syllabus.get("technology_slug", "")).strip().lower()

    try:
        err_raw = load_error_patterns(repo_root / "state" / "error_patterns.json", allow_missing=True)
        err_summary = summarize_error_patterns(err_raw)
    except Exception:  # noqa: BLE001
        err_summary = {"counts": {"active": 0, "improving": 0, "resolved": 0, "total": 0}}

    today_str = today.isoformat()
    ordered_concepts = ordered_syllabus_concepts(syllabus)
    concept_meta: dict[str, dict[str, Any]] = {str(c["id"]): c for c in ordered_concepts}
    concepts_state: dict[str, dict[str, Any]] = progress.get("concepts", {})
    unlocked_set: set[str] = set(progress.get("unlocked_concepts", []))

    deltas: dict[str, list[str]] = {
        "newly_unlocked_cards": [],
        "draft_locked_cards": [],
        "newly_outdated_cards": [],
        "newly_available_boss_fights": [],
        "newly_unlocked_secret_rooms": [],
        "newly_unlocked_levels": [],
    }
    outdated_cards_report: list[dict[str, Any]] = []

    # --- Tier 1: Collectible Concept Cards (mastery_score >= 90) ---
    cards = rewards["cards"]
    for cid, c_state in concepts_state.items():
        if not isinstance(c_state, dict) or c_state.get("status") != "mastered":
            continue
        score = int(c_state.get("mastery_score", 0) or 0)
        c_meta = concept_meta.get(cid, {})
        title_es = str(c_meta.get("title") or cid)
        module_id = str(c_meta.get("module_id") or "")
        level = str(c_meta.get("level") or progress.get("current_level", "basic"))
        cur_sources_count, cur_syllabus_hash = compute_concept_syllabus_fingerprint(c_meta)
        needs_exp = bool(c_state.get("needs_expansion", False))
        raw_pending_sub = c_meta.get("pending_subtopics")
        has_pending_subtopics = isinstance(raw_pending_sub, list) and any(
            isinstance(x, str) and x.strip() for x in raw_pending_sub
        )

        existing = cards.get(cid)
        if existing is None:
            if score >= CARD_UNLOCK_MIN_MASTERY:
                cards[cid] = {
                    "concept_id": cid,
                    "title_es": title_es,
                    "module_id": module_id,
                    "level": level,
                    "status": "unlocked",
                    "mastery_score": score,
                    "unlocked_at": today_str,
                    "compiled_at": None,
                    "html_path": None,
                    "mascot_pose": None,
                    "layout_mode": None,
                }
                deltas["newly_unlocked_cards"].append(cid)
            else:
                cards[cid] = {
                    "concept_id": cid,
                    "title_es": title_es,
                    "module_id": module_id,
                    "level": level,
                    "status": "draft_locked",
                    "mastery_score": score,
                    "unlocked_at": None,
                    "compiled_at": None,
                    "html_path": None,
                    "mascot_pose": None,
                    "layout_mode": None,
                }
                deltas["draft_locked_cards"].append(cid)
        else:
            existing["title_es"] = title_es
            if module_id:
                existing["module_id"] = module_id
            existing["level"] = level
            existing["mastery_score"] = score
            if existing["status"] == "draft_locked":
                if score >= CARD_UNLOCK_MIN_MASTERY:
                    existing["status"] = "unlocked"
                    existing["unlocked_at"] = today_str
                    deltas["newly_unlocked_cards"].append(cid)
                else:
                    deltas["draft_locked_cards"].append(cid)
            elif existing["status"] == "compiled":
                html_rel = existing.get("html_path")
                if not html_rel or not (repo_root / html_rel).is_file():
                    existing["status"] = "unlocked"
                    existing["outdated"] = False
                    existing["outdated_reason_es"] = ""
                else:
                    # Never downgrade status from "compiled"; check syllabus/delta drift
                    was_outdated = bool(existing.get("outdated", False))
                    prev_count = existing.get("sources_count")
                    prev_hash = existing.get("syllabus_hash")
                    if prev_hash is None and prev_count is None:
                        # Strict backward compatibility for v1.0 compiled cards
                        if was_outdated or needs_exp or has_pending_subtopics:
                            existing["outdated"] = True
                            existing["outdated_reason_es"] = (
                                "Expansión delta multi-libro pendiente; recompila la carta al completarla."
                                if (needs_exp or has_pending_subtopics)
                                else "Expansión delta completada; recompila la carta para incorporar el nuevo contenido."
                            )
                            if not was_outdated:
                                deltas["newly_outdated_cards"].append(cid)
                        else:
                            if cur_syllabus_hash:
                                existing["sources_count"] = cur_sources_count
                                existing["syllabus_hash"] = cur_syllabus_hash
                            existing["outdated"] = False
                            existing["outdated_reason_es"] = ""
                    else:
                        hash_changed = bool(cur_syllabus_hash) and bool(prev_hash) and (cur_syllabus_hash != prev_hash)
                        count_changed = (
                            isinstance(prev_count, int)
                            and not isinstance(prev_count, bool)
                            and bool(c_meta)
                            and cur_sources_count != prev_count
                        )
                        if hash_changed or count_changed or needs_exp or has_pending_subtopics:
                            if needs_exp or has_pending_subtopics:
                                reason = "Expansión delta multi-libro pendiente; recompila la carta al completarla."
                            elif isinstance(prev_count, int) and cur_sources_count > prev_count:
                                reason = (
                                    f"Nuevas fuentes en el temario ({prev_count} → {cur_sources_count}); "
                                    "recompila para incorporar la nueva profundidad."
                                )
                            elif isinstance(prev_count, int) and cur_sources_count < prev_count:
                                reason = (
                                    f"Fuentes del temario actualizadas ({prev_count} → {cur_sources_count}); "
                                    "recompila para sincronizar la carta."
                                )
                            else:
                                reason = (
                                    "El temario o erratas de Context7 del concepto cambiaron "
                                    "desde la última compilación."
                                )
                            existing["outdated"] = True
                            existing["outdated_reason_es"] = reason
                            if not was_outdated:
                                deltas["newly_outdated_cards"].append(cid)
                        else:
                            existing["outdated"] = False
                            existing["outdated_reason_es"] = ""

                    if bool(existing.get("outdated", False)):
                        outdated_cards_report.append(
                            {
                                "concept_id": cid,
                                "title_es": title_es,
                                "html_path": str(html_rel),
                                "sources_count_compiled": existing.get("sources_count"),
                                "sources_count_current": cur_sources_count,
                                "reason_es": str(existing.get("outdated_reason_es") or ""),
                            }
                        )

    # --- Tier 2: Module Boss Fights & Cheat Sheets ---
    boss_fights = rewards["boss_fights"]
    concepts_map = syllabus.get("concepts", {}) if syllabus else {}
    for mod in _sorted_syllabus_modules(syllabus):
        mod_id = str(mod.get("id", "")).strip()
        if not mod_id:
            continue
        mod_cids = _module_concept_ids(mod, concepts_map)
        if not mod_cids:
            continue
        all_mastered = all(
            isinstance(concepts_state.get(cid), dict)
            and concepts_state[cid].get("status") == "mastered"
            for cid in mod_cids
        )
        if not all_mastered:
            continue

        mod_title = str(mod.get("title") or mod_id)
        mod_level = str(mod.get("level") or "basic")
        existing_boss = boss_fights.get(mod_id)
        if existing_boss is None:
            boss_fights[mod_id] = {
                "module_id": mod_id,
                "title_es": mod_title,
                "level": mod_level,
                "status": "available",
                "unlocked_at": today_str,
                "challenge_type": None,
                "challenge_path": None,
                "defeated_at": None,
                "cheat_sheet_path": None,
                "cheat_sheet_compiled_at": None,
            }
            deltas["newly_available_boss_fights"].append(mod_id)
        else:
            existing_boss["title_es"] = mod_title
            existing_boss["level"] = mod_level
            if existing_boss["status"] == "cheat_sheet_compiled":
                cs_rel = existing_boss.get("cheat_sheet_path")
                if not cs_rel or not (repo_root / cs_rel).is_file():
                    existing_boss["status"] = "defeated"

    # --- Tier 3: Secret Rooms / Side Quests (Key combinations in unlocked_concepts) ---
    secret_rules = discover_secret_room_rules(syllabus, tech_slug)
    secret_rooms = rewards["secret_rooms"]
    locked_secret_rooms: list[dict[str, Any]] = []

    for rule in secret_rules:
        qid = rule["quest_id"]
        req = rule["required_concepts"]
        missing = [cid for cid in req if cid not in unlocked_set]
        if not missing:
            existing_room = secret_rooms.get(qid)
            if existing_room is None:
                secret_rooms[qid] = {
                    "quest_id": qid,
                    "title_es": rule["title_es"],
                    "technology_slug": rule["technology_slug"],
                    "required_concepts": req,
                    "status": "unlocked",
                    "unlocked_at": today_str,
                    "deep_dive_path": None,
                    "deep_dive_compiled_at": None,
                    "side_quest_status": "available",
                    "side_quest_path": None,
                    "side_quest_completed_at": None,
                }
                deltas["newly_unlocked_secret_rooms"].append(qid)
            else:
                existing_room["title_es"] = rule["title_es"]
                existing_room["required_concepts"] = req
                if existing_room["status"] == "deep_dive_compiled":
                    dd_rel = existing_room.get("deep_dive_path")
                    if not dd_rel or not (repo_root / dd_rel).is_file():
                        existing_room["status"] = "unlocked"
        else:
            locked_secret_rooms.append(
                {
                    "quest_id": qid,
                    "title_es": rule["title_es"],
                    "required_count": len(req),
                    "unlocked_keys_count": len(req) - len(missing),
                    "missing_keys_count": len(missing),
                    "teaser_es": rule["teaser_es"],
                }
            )

    # --- Tier 4: Level Ascent Dossier & Technical Interview Mode ---
    level_info = compute_level_progress(progress, syllabus)
    unlocked_levels = _unlocked_levels_from_progress(progress, level_info)
    dossiers = rewards["level_dossiers"]
    interviews = rewards["interviews"]

    for lvl in unlocked_levels:
        snap = _build_level_dossier_snapshot(lvl, progress, level_info, err_summary, cards)
        lvl_label = LEVEL_LABELS_ES.get(lvl, lvl)
        if lvl not in dossiers:
            dossiers[lvl] = {
                "level": lvl,
                "title_es": f"Dossier Visual — Nivel {lvl_label}",
                "status": "unlocked",
                "unlocked_at": today_str,
                "compiled_at": None,
                "html_path": None,
                "snapshot": snap,
            }
            deltas["newly_unlocked_levels"].append(lvl)
        else:
            dossiers[lvl]["snapshot"] = snap
            if dossiers[lvl]["status"] == "compiled":
                d_rel = dossiers[lvl].get("html_path")
                if not d_rel or not (repo_root / d_rel).is_file():
                    dossiers[lvl]["status"] = "unlocked"

        if lvl not in interviews:
            interviews[lvl] = {
                "level": lvl,
                "status": "available",
                "unlocked_at": today_str,
                "attempts": 0,
                "best_score": 0,
                "max_score": INTERVIEW_MAX_SCORE,
                "passed": False,
                "last_attempt_at": None,
                "topics_evaluated": [],
                "summary_es": "",
            }

    if persist:
        rewards["updated_at"] = today_str
        save_rewards(repo_root, rewards)

    summary = summarize_rewards(rewards, syllabus, tech_slug)
    outdated_cards_report.sort(key=lambda item: item["concept_id"])
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "sync" if persist else "status",
        "date": today_str,
        "technology_slug": tech_slug,
        "current_level": str(progress.get("current_level", "basic")),
        "deltas": deltas,
        "summary": summary,
        "outdated_cards": outdated_cards_report,
        "locked_secret_rooms": locked_secret_rooms,
        "rewards": rewards,
    }


def cmd_init(repo_root: Path, *, if_missing: bool, force: bool) -> dict[str, Any]:
    path = repo_root / "state" / "rewards.json"
    if path.exists():
        if if_missing and not force:
            data = load_rewards(path)
            return {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "init",
                "created": False,
                "already_exists": True,
                "path": "state/rewards.json",
                "summary": summarize_rewards(data),
            }
        if not force:
            raise RewardsError(
                "state/rewards.json ya existe. Usa --if-missing o --force.",
                code="rewards_exists",
            )
    payload = build_initial_rewards()
    _atomic_write_json(path, payload)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "init",
        "created": True,
        "already_exists": False,
        "path": "state/rewards.json",
        "summary": summarize_rewards(payload),
    }


def cmd_record_boss(
    repo_root: Path,
    *,
    module_id: str,
    challenge_type: str,
    challenge_path: str,
    passed: bool,
    today: date,
) -> dict[str, Any]:
    mid = module_id.strip()
    if not KEBAB_RE.match(mid):
        raise RewardsError(f"module_id inválido: {module_id!r}.", code="invalid_module_id")
    if challenge_type not in BOSS_CHALLENGE_TYPES:
        raise RewardsError(
            f"challenge_type inválido: {challenge_type!r}. Usa 'debug_kata' o 'mini_service'.",
            code="invalid_challenge_type",
        )
    clean_path = _validate_practica_rel_path(challenge_path, "challenge_path")

    # Ensure rewards are synced with latest progress before checking gate
    synced = evaluate_rewards(repo_root, today=today, persist=True)
    rewards = synced["rewards"]
    boss = rewards["boss_fights"].get(mid)
    if boss is None:
        raise RewardsError(
            f"La sala de jefe del módulo '{mid}' aún no está disponible. "
            "Debes dominar el 100% de sus conceptos primero.",
            code="boss_fight_locked",
        )

    today_str = today.isoformat()
    boss["challenge_type"] = challenge_type
    boss["challenge_path"] = clean_path
    if passed:
        if boss["status"] != "cheat_sheet_compiled":
            boss["status"] = "defeated"
        boss["defeated_at"] = today_str
    rewards["updated_at"] = today_str
    save_rewards(repo_root, rewards)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-boss",
        "module_id": mid,
        "passed": bool(passed),
        "boss_fight": boss,
        "cheat_sheet_unlocked": boss["status"] in ("defeated", "cheat_sheet_compiled"),
    }


def cmd_record_side_quest(
    repo_root: Path,
    *,
    quest_id: str,
    status: str,
    quest_path: str | None,
    today: date,
) -> dict[str, Any]:
    qid = quest_id.strip()
    if not KEBAB_RE.match(qid):
        raise RewardsError(f"quest_id inválido: {quest_id!r}.", code="invalid_quest_id")
    if status not in ("in_progress", "completed"):
        raise RewardsError(
            f"Estado inválido para Side Quest: {status!r}. Usa 'in_progress' o 'completed'.",
            code="invalid_side_quest_status",
        )

    clean_path: str | None = None
    if quest_path:
        clean_path = _validate_practica_rel_path(quest_path, "path")

    synced = evaluate_rewards(repo_root, today=today, persist=True)
    rewards = synced["rewards"]
    room = rewards["secret_rooms"].get(qid)
    if room is None:
        raise RewardsError(
            f"La Sala Secreta '{qid}' aún está bloqueada o no existe en el plan actual.",
            code="secret_room_locked",
        )

    today_str = today.isoformat()
    room["side_quest_status"] = status
    if clean_path is not None:
        room["side_quest_path"] = clean_path
    if status == "completed":
        room["side_quest_completed_at"] = today_str
        room["status"] = "completed"
    rewards["updated_at"] = today_str
    save_rewards(repo_root, rewards)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-side-quest",
        "quest_id": qid,
        "secret_room": room,
    }


def cmd_record_interview(
    repo_root: Path,
    *,
    level: str,
    score: int,
    summary_es: str,
    topics: list[str],
    today: date,
) -> dict[str, Any]:
    lvl = level.strip()
    if lvl not in LEVEL_ORDER:
        raise RewardsError(
            f"Nivel inválido: {level!r}. Usa basic, intermediate o advanced.",
            code="invalid_level",
        )
    if not isinstance(score, int) or score < 0 or score > INTERVIEW_MAX_SCORE:
        raise RewardsError(
            f"Puntaje de entrevista inválido: {score}. Debe estar entre 0 y {INTERVIEW_MAX_SCORE}.",
            code="invalid_interview_score",
        )
    clean_summary = summary_es.strip()
    if not clean_summary:
        raise RewardsError(
            "--summary-es no puede estar vacío al registrar la simulación de entrevista.",
            code="empty_summary",
        )

    synced = evaluate_rewards(repo_root, today=today, persist=True)
    rewards = synced["rewards"]
    iv = rewards["interviews"].get(lvl)
    if iv is None:
        raise RewardsError(
            f"La Simulación de Entrevista Técnica para nivel '{lvl}' aún está bloqueada. "
            "Primero completa el ascenso/cierre del nivel.",
            code="interview_locked",
        )

    today_str = today.isoformat()
    iv["attempts"] = int(iv.get("attempts", 0) or 0) + 1
    iv["best_score"] = max(int(iv.get("best_score", 0) or 0), score)
    iv["max_score"] = INTERVIEW_MAX_SCORE
    iv["passed"] = iv["best_score"] >= INTERVIEW_PASS_SCORE
    if iv["passed"]:
        iv["status"] = "completed"
    iv["last_attempt_at"] = today_str
    if topics:
        iv["topics_evaluated"] = topics
    iv["summary_es"] = clean_summary

    rewards["updated_at"] = today_str
    save_rewards(repo_root, rewards)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record-interview",
        "level": lvl,
        "score": score,
        "passed_this_attempt": score >= INTERVIEW_PASS_SCORE,
        "interview": iv,
    }


def _parse_csv(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return []
    out: list[str] = []
    for raw in raw_values:
        for item in str(raw).split(","):
            val = item.strip()
            if val and val not in out:
                out.append(val)
    return out


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--repo-root",
        type=Path,
        default=argparse.SUPPRESS,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    parser = argparse.ArgumentParser(
        description="Motor determinista de recompensas de El Laberinto (Study Engine Fase 5)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", parents=[common], help="Inicializa plantilla limpia state/rewards.json.")
    p_init.add_argument("--if-missing", action="store_true")
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--json", action="store_true", dest="as_json")

    p_sync = sub.add_parser("sync", parents=[common], help="Evalúa y persiste desbloqueos de los 4 niveles.")
    p_sync.add_argument("--date", default=None)
    p_sync.add_argument("--json", action="store_true", dest="as_json")

    p_status = sub.add_parser("status", parents=[common], help="Consulta solo lectura del mapa de recompensas.")
    p_status.add_argument("--date", default=None)
    p_status.add_argument("--json", action="store_true", dest="as_json")

    p_boss = sub.add_parser("record-boss", parents=[common], help="Registra el resultado de un Boss Fight de módulo.")
    p_boss.add_argument("--module", required=True, dest="module_id")
    p_boss.add_argument("--challenge-type", required=True, choices=BOSS_CHALLENGE_TYPES)
    p_boss.add_argument("--challenge-path", required=True)
    p_boss.add_argument("--passed", required=True, type=_parse_bool)
    p_boss.add_argument("--date", default=None)
    p_boss.add_argument("--json", action="store_true", dest="as_json")

    p_sq = sub.add_parser("record-side-quest", parents=[common], help="Registra progreso/cierre de una Side Quest.")
    p_sq.add_argument("--quest", required=True, dest="quest_id")
    p_sq.add_argument("--status", required=True, choices=("in_progress", "completed"))
    p_sq.add_argument("--path", dest="quest_path", default=None)
    p_sq.add_argument("--date", default=None)
    p_sq.add_argument("--json", action="store_true", dest="as_json")

    p_iv = sub.add_parser("record-interview", parents=[common], help="Registra resultado de entrevista técnica.")
    p_iv.add_argument("--level", required=True, choices=VALID_LEVELS)
    p_iv.add_argument("--score", required=True, type=int)
    p_iv.add_argument("--summary-es", required=True)
    p_iv.add_argument("--topics", action="append", default=None)
    p_iv.add_argument("--date", default=None)
    p_iv.add_argument("--json", action="store_true", dest="as_json")

    return parser


def _render_human(result: dict[str, Any]) -> str:
    action = result.get("action", "")
    if action in ("sync", "status"):
        s = result["summary"]
        outdated_suffix = (
            f" | {s['cards_outdated']} desactualizada(s)"
            if s.get("cards_outdated", 0) > 0
            else ""
        )
        lines = [
            f"=== El Laberinto ({action}) — {result['date']} ===",
            f"Cartas (Nivel 1)   : {s['cards_compiled']} compiladas | {s['cards_pending_compile']} listas | {s['cards_draft_locked']} borrador bloqueado{outdated_suffix}",
            f"Jefes (Nivel 2)    : {s['boss_defeated']}/{s['boss_total_modules']} derrotados | {s['cheatsheets_compiled']} Cheat Sheets | {s['boss_available']} abiertos",
            f"Secretas (Nivel 3) : {s['secret_rooms_unlocked']}/{s['secret_rooms_total']} desbloqueadas | {s['deep_dives_compiled']} Deep Dives | {s['side_quests_completed']} Side Quests",
            f"Ascenso (Nivel 4)  : {s['dossiers_compiled']}/{s['dossiers_unlocked']} Dossiers | {s['interviews_passed']}/{s['interviews_available']} Entrevistas aprobadas",
        ]
        return "\n".join(lines)
    if action == "record-boss":
        b = result["boss_fight"]
        return f"[OK] Boss Fight '{b['module_id']}': status={b['status']} (Cheat Sheet desbloqueado: {result['cheat_sheet_unlocked']})"
    if action == "record-side-quest":
        r = result["secret_room"]
        return f"[OK] Side Quest '{r['quest_id']}': side_quest_status={r['side_quest_status']} (sala={r['status']})"
    if action == "record-interview":
        iv = result["interview"]
        return (
            f"[OK] Entrevista nivel '{iv['level']}': puntaje={result['score']}/{iv['max_score']} "
            f"(mejor={iv['best_score']}/{iv['max_score']}, aprobada={iv['passed']})"
        )
    return f"[OK] rewards.py {action} completado."


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    raw_root = getattr(args, "repo_root", None)
    repo_root = (
        raw_root.resolve()
        if raw_root is not None
        else Path(__file__).resolve().parent.parent
    )

    try:
        if args.command == "init":
            result = cmd_init(repo_root, if_missing=args.if_missing, force=args.force)
        elif args.command == "sync":
            result = evaluate_rewards(repo_root, today=_parse_iso_date(args.date), persist=True)
        elif args.command == "status":
            result = evaluate_rewards(repo_root, today=_parse_iso_date(args.date), persist=False)
        elif args.command == "record-boss":
            result = cmd_record_boss(
                repo_root,
                module_id=args.module_id,
                challenge_type=args.challenge_type,
                challenge_path=args.challenge_path,
                passed=args.passed,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "record-side-quest":
            result = cmd_record_side_quest(
                repo_root,
                quest_id=args.quest_id,
                status=args.status,
                quest_path=args.quest_path,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "record-interview":
            result = cmd_record_interview(
                repo_root,
                level=args.level,
                score=args.score,
                summary_es=args.summary_es,
                topics=_parse_csv(args.topics),
                today=_parse_iso_date(args.date),
            )
        else:  # pragma: no cover
            raise RewardsError(f"Subcomando no soportado: {args.command}", code="unknown_command")
    except RewardsError as exc:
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
