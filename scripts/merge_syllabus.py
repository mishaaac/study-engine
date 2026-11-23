#!/usr/bin/env python3
"""Deterministic incremental syllabus merger and DAG validator for Study Engine (Phase 3).

Safely merges chapter-extractor outputs (from one or multiple books) and
verified Context7 errata into .ai_kb/syllabus.json strictly conforming to
docs/02-SCHEMAS.md Section 3 (schema_version: 1, strict UTF-8 JSON).

Key invariants:
- Zero duplicate concepts by canonical `id`.
- Multi-book enrichment: when a second book covers an existing concept, appends
  or updates its entry in `sources` (deduplicated by (book, chapter)), merges
  `recommended_practice_types`, `prerequisites`, and `context7_errata`, while
  preserving the concept's canonical `id`, `module_id`, `level`, `order`, and
  `kb_file`.
- Modified chapters: `--replace-source <book>/<chapter>` removes stale source
  entries for that chapter before merging the refreshed extraction without
  deleting concepts that retain other sources or student progress.
- DAG integrity: validates bidirectional `modules <-> concepts` consistency,
  no self-prerequisites, no unknown prerequisites, and zero dependency cycles.
- Strictly preserves `state/progreso.json` untouched and never writes inside
  `libros_raw/` or `practica/`.

Uses only the Python standard library (Python 3.9+).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
VALID_LEVELS: tuple[str, ...] = ("basic", "intermediate", "advanced")
LEVEL_ORDER: dict[str, int] = {"basic": 0, "intermediate": 1, "advanced": 2}
CANONICAL_PRACTICE_TYPES: tuple[str, ...] = (
    "isolated",
    "combined",
    "algorithm",
    "debug",
    "local_project",
    "github_project",
)
VALID_PRACTICE_TYPES: frozenset[str] = frozenset(CANONICAL_PRACTICE_TYPES)

KEBAB_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
BOOK_CHAPTER_RE = re.compile(
    r"^([a-z0-9]+(?:-[a-z0-9]+)*)/([0-9]{2}-[a-z0-9]+(?:-[a-z0-9]+)*\.md)$"
)
DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class SyllabusError(ValueError):
    """Structured error carrying a Spanish explanation."""

    def __init__(self, message_es: str, code: str = "syllabus_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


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


def _read_track_metadata(repo_root: Path) -> tuple[str, str]:
    """Read technology_slug and target_version from track.yaml without external deps."""
    track_path = repo_root / "track.yaml"
    tech_slug = ""
    target_version = ""
    if not track_path.is_file():
        return tech_slug, target_version

    try:
        lines = track_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return tech_slug, target_version

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        if raw.startswith((" ", "\t")):
            continue
        key, val = stripped.split(":", 1)
        key = key.strip()
        # Strip inline comment outside quotes
        val = val.strip()
        if val.startswith('"') and '"' in val[1:]:
            val = val[1 : val.index('"', 1)]
        elif val.startswith("'") and "'" in val[1:]:
            val = val[1 : val.index("'", 1)]
        else:
            val = val.split("#", 1)[0].strip()
        if key == "technology_slug":
            tech_slug = val
        elif key == "target_version":
            target_version = val
    return tech_slug, target_version


def _load_json_file(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise SyllabusError(
            f"No se encontró {label} en '{path}'.",
            code=f"missing_{label}",
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SyllabusError(
            f"No se pudo leer {label} en UTF-8: {exc}",
            code=f"unreadable_{label}",
        ) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SyllabusError(
            f"{label} no es JSON estricto válido: {exc}",
            code=f"invalid_json_{label}",
        ) from exc
    if not isinstance(data, dict):
        raise SyllabusError(
            f"{label} debe contener un objeto JSON en la raíz.",
            code=f"invalid_schema_{label}",
        )
    return data


def _normalize_practice_types(raw_types: Any, concept_id: str) -> list[str]:
    if not isinstance(raw_types, list) or not raw_types:
        return ["isolated"]
    cleaned: set[str] = set()
    for item in raw_types:
        val = str(item).strip()
        if val not in VALID_PRACTICE_TYPES:
            raise SyllabusError(
                f"Tipo de práctica inválido '{val}' en el concepto '{concept_id}'. "
                f"Permitidos: {', '.join(CANONICAL_PRACTICE_TYPES)}.",
                code="invalid_practice_type",
            )
        cleaned.add(val)
    return [ptype for ptype in CANONICAL_PRACTICE_TYPES if ptype in cleaned]


def _merge_practice_types(existing: list[str], incoming: list[str]) -> list[str]:
    union = set(existing) | set(incoming)
    return [ptype for ptype in CANONICAL_PRACTICE_TYPES if ptype in union]


def _normalize_errata(raw_errata: Any, concept_id: str) -> list[dict[str, str]]:
    if raw_errata is None:
        return []
    if not isinstance(raw_errata, list):
        raise SyllabusError(
            f"context7_errata debe ser una lista en el concepto '{concept_id}'.",
            code="invalid_errata",
        )
    out: list[dict[str, str]] = []
    for idx, item in enumerate(raw_errata):
        if not isinstance(item, dict):
            raise SyllabusError(
                f"Entrada #{idx + 1} de context7_errata inválida en '{concept_id}'.",
                code="invalid_errata",
            )
        checked_at = str(item.get("checked_at", "")).strip()
        target_version = str(item.get("target_version", "")).strip()
        note = str(item.get("note", "")).strip()
        if not note:
            continue
        if checked_at and not DATE_ISO_RE.match(checked_at):
            raise SyllabusError(
                f"checked_at inválido ({checked_at!r}) en context7_errata de '{concept_id}'.",
                code="invalid_errata_date",
            )
        out.append(
            {
                "checked_at": checked_at,
                "target_version": target_version,
                "note": note,
            }
        )
    return out


def _merge_errata(
    existing: list[dict[str, str]],
    incoming: list[dict[str, str]],
) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in [*existing, *incoming]:
        sig = (
            str(entry.get("target_version", "")).strip(),
            " ".join(str(entry.get("note", "")).split()),
        )
        if not sig[1] or sig in seen:
            continue
        seen.add(sig)
        merged.append(
            {
                "checked_at": str(entry.get("checked_at", "")).strip(),
                "target_version": sig[0],
                "note": str(entry.get("note", "")).strip(),
            }
        )
    return merged


def _merge_sources(
    existing: list[dict[str, str]],
    incoming: list[dict[str, str]],
) -> list[dict[str, str]]:
    by_key: dict[tuple[str, str], dict[str, str]] = {}
    order_keys: list[tuple[str, str]] = []

    for src in existing:
        if not isinstance(src, dict):
            continue
        book = str(src.get("book", "")).strip()
        chapter = str(src.get("chapter", "")).strip()
        if not book or not chapter:
            continue
        key = (book, chapter)
        if key not in by_key:
            order_keys.append(key)
        by_key[key] = {
            "book": book,
            "chapter": chapter,
            "depth": str(src.get("depth", "basic")).strip() or "basic",
            "section_hint": str(src.get("section_hint", "")).strip(),
        }

    for src in incoming:
        book = str(src.get("book", "")).strip()
        chapter = str(src.get("chapter", "")).strip()
        depth = str(src.get("depth", "basic")).strip() or "basic"
        if depth not in LEVEL_ORDER:
            raise SyllabusError(
                f"Nivel de profundidad inválido en sources: {depth!r}.",
                code="invalid_source_depth",
            )
        section_hint = str(src.get("section_hint", "")).strip()
        if not book or not chapter:
            raise SyllabusError(
                "Cada fuente en 'sources' debe especificar 'book' y 'chapter'.",
                code="invalid_source",
            )
        key = (book, chapter)
        if key not in by_key:
            order_keys.append(key)
        by_key[key] = {
            "book": book,
            "chapter": chapter,
            "depth": depth,
            "section_hint": section_hint,
        }

    return [by_key[k] for k in order_keys]


def _detect_prerequisite_cycle(concepts: dict[str, dict[str, Any]]) -> list[str] | None:
    """Return a cycle path [a, b, ..., a] if prerequisites contain a cycle, else None."""
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
    stack: list[str] = []

    def dfs(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        prereqs = concepts[node].get("prerequisites", [])
        for prereq in prereqs:
            if prereq not in concepts:
                continue
            st = state.get(prereq, 0)
            if st == 1:
                idx = stack.index(prereq)
                return [*stack[idx:], prereq]
            if st == 0:
                found = dfs(prereq)
                if found is not None:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for cid in sorted(concepts):
        if state.get(cid, 0) == 0:
            cycle = dfs(cid)
            if cycle is not None:
                return cycle
    return None


def validate_syllabus(syllabus: dict[str, Any]) -> dict[str, Any]:
    """Strictly validate .ai_kb/syllabus.json against docs/02-SCHEMAS.md Section 3."""
    if not isinstance(syllabus, dict):
        raise SyllabusError("syllabus.json debe ser un objeto JSON.", code="invalid_syllabus")
    if syllabus.get("schema_version") != SCHEMA_VERSION:
        raise SyllabusError(
            f"syllabus.json tiene schema_version={syllabus.get('schema_version')!r} (se esperaba 1).",
            code="invalid_syllabus_schema",
        )

    modules = syllabus.get("modules")
    concepts = syllabus.get("concepts")
    if not isinstance(modules, list) or not isinstance(concepts, dict):
        raise SyllabusError(
            "syllabus.json debe incluir 'modules' (lista) y 'concepts' (objeto).",
            code="invalid_syllabus_schema",
        )

    module_ids: set[str] = set()
    assigned_concepts: dict[str, str] = {}

    for idx, mod in enumerate(modules):
        if not isinstance(mod, dict):
            raise SyllabusError(f"Módulo #{idx + 1} inválido.", code="invalid_module")
        mid = str(mod.get("id", "")).strip()
        if not KEBAB_ID_RE.match(mid):
            raise SyllabusError(
                f"ID de módulo inválido: {mid!r}. Debe usar kebab-case ASCII.",
                code="invalid_module_id",
            )
        if mid in module_ids:
            raise SyllabusError(
                f"ID de módulo duplicado en syllabus.json: '{mid}'.",
                code="duplicate_module_id",
            )
        module_ids.add(mid)

        m_level = str(mod.get("level", "")).strip()
        if m_level not in LEVEL_ORDER:
            raise SyllabusError(
                f"Nivel inválido '{m_level}' en módulo '{mid}'.",
                code="invalid_module_level",
            )
        cids = mod.get("concept_ids")
        if not isinstance(cids, list):
            raise SyllabusError(
                f"Módulo '{mid}' debe tener 'concept_ids' como lista.",
                code="invalid_module",
            )
        seen_in_mod: set[str] = set()
        for cid in cids:
            cid_s = str(cid).strip()
            if cid_s in seen_in_mod:
                raise SyllabusError(
                    f"Concepto duplicado '{cid_s}' dentro del módulo '{mid}'.",
                    code="duplicate_concept_in_module",
                )
            seen_in_mod.add(cid_s)
            if cid_s not in concepts:
                raise SyllabusError(
                    f"El módulo '{mid}' referencia el concepto inexistente '{cid_s}'.",
                    code="dangling_module_concept",
                )
            if cid_s in assigned_concepts:
                raise SyllabusError(
                    f"El concepto '{cid_s}' está asignado a dos módulos: "
                    f"'{assigned_concepts[cid_s]}' y '{mid}'.",
                    code="duplicate_concept_assignment",
                )
            assigned_concepts[cid_s] = mid

    for key_cid, cdata in concepts.items():
        if not isinstance(cdata, dict):
            raise SyllabusError(f"Concepto '{key_cid}' debe ser un objeto.", code="invalid_concept")
        if not KEBAB_ID_RE.match(key_cid):
            raise SyllabusError(
                f"ID de concepto inválido: {key_cid!r}. Debe usar kebab-case ASCII.",
                code="invalid_concept_id",
            )
        if cdata.get("id") != key_cid:
            raise SyllabusError(
                f"Inconsistencia en concepto '{key_cid}': el campo interno id es {cdata.get('id')!r}.",
                code="mismatched_concept_id",
            )
        c_level = str(cdata.get("level", "")).strip()
        if c_level not in LEVEL_ORDER:
            raise SyllabusError(
                f"Nivel inválido '{c_level}' en concepto '{key_cid}'.",
                code="invalid_concept_level",
            )
        mod_id = str(cdata.get("module_id", "")).strip()
        if mod_id not in module_ids:
            raise SyllabusError(
                f"Concepto '{key_cid}' apunta al módulo inexistente '{mod_id}'.",
                code="unknown_module_ref",
            )
        if assigned_concepts.get(key_cid) != mod_id:
            raise SyllabusError(
                f"Concepto '{key_cid}' tiene module_id='{mod_id}' pero no figura en "
                f"modules['{mod_id}'].concept_ids.",
                code="module_concept_desync",
            )
        _normalize_practice_types(cdata.get("recommended_practice_types"), key_cid)

        prereqs = cdata.get("prerequisites")
        if not isinstance(prereqs, list):
            raise SyllabusError(
                f"Concepto '{key_cid}' debe tener 'prerequisites' como lista.",
                code="invalid_prerequisites",
            )
        for p in prereqs:
            ps = str(p).strip()
            if ps == key_cid:
                raise SyllabusError(
                    f"El concepto '{key_cid}' no puede ser prerequisito de sí mismo.",
                    code="self_prerequisite",
                )
            if ps not in concepts:
                raise SyllabusError(
                    f"El concepto '{key_cid}' referencia el prerequisito inexistente '{ps}'.",
                    code="unknown_prerequisite",
                )

        sources = cdata.get("sources")
        if not isinstance(sources, list):
            raise SyllabusError(
                f"Concepto '{key_cid}' debe tener 'sources' como lista.",
                code="invalid_sources",
            )

    cycle = _detect_prerequisite_cycle(concepts)
    if cycle is not None:
        raise SyllabusError(
            f"Ciclo detectado en prerequisitos del syllabus: {' -> '.join(cycle)}.",
            code="prerequisite_cycle",
        )

    return {
        "modules_count": len(modules),
        "concepts_count": len(concepts),
        "valid": True,
    }


def _normalize_batch_input(raw_input: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]], str, str]:
    """Accept either a single chapter-extractor JSON or a multi-chapter batch JSON."""
    if raw_input.get("schema_version") not in (None, SCHEMA_VERSION):
        raise SyllabusError(
            f"El archivo de entrada tiene schema_version={raw_input.get('schema_version')!r} (se esperaba 1).",
            code="invalid_input_schema",
        )

    tech_slug = str(raw_input.get("technology_slug", "")).strip()
    verified_ver = str(raw_input.get("verified_target_version", "")).strip()
    errata_map_raw = raw_input.get("context7_errata_by_concept") or {}
    if not isinstance(errata_map_raw, dict):
        raise SyllabusError(
            "'context7_errata_by_concept' debe ser un objeto mapeando concept_id -> lista de erratas.",
            code="invalid_input_schema",
        )

    errata_by_concept: dict[str, list[dict[str, str]]] = {}
    for cid, entries in errata_map_raw.items():
        errata_by_concept[str(cid).strip()] = _normalize_errata(entries, str(cid).strip())

    if "extractions" in raw_input:
        extractions = raw_input.get("extractions")
        if not isinstance(extractions, list) or not extractions:
            raise SyllabusError(
                "'extractions' debe ser una lista no vacía de extracciones de capítulos.",
                code="empty_extractions",
            )
    elif "concepts" in raw_input and "book_slug" in raw_input:
        extractions = [raw_input]
    else:
        raise SyllabusError(
            "La entrada debe ser una extracción de chapter-extractor o un lote con 'extractions'.",
            code="invalid_input_schema",
        )

    return extractions, errata_by_concept, tech_slug, verified_ver


def _parse_replace_sources(raw_values: list[str] | None) -> set[tuple[str, str]]:
    parsed: set[tuple[str, str]] = set()
    if not raw_values:
        return parsed
    for item in raw_values:
        cleaned = item.strip()
        if not cleaned:
            continue
        match = BOOK_CHAPTER_RE.match(cleaned)
        if not match:
            raise SyllabusError(
                f"--replace-source inválido: {cleaned!r}. Usa el formato '<book-slug>/<NN-capitulo.md>'.",
                code="invalid_replace_source",
            )
        parsed.add((match.group(1), match.group(2)))
    return parsed


def _load_progressed_concept_ids(repo_root: Path) -> set[str]:
    """Read-only inspection of state/progreso.json to report enriched progressed concepts."""
    progress_path = repo_root / "state" / "progreso.json"
    if not progress_path.is_file():
        return set()
    try:
        data = json.loads(progress_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return set()
    if not isinstance(data, dict) or not isinstance(data.get("concepts"), dict):
        return set()
    return set(data["concepts"].keys())


def merge_syllabus(
    repo_root: Path,
    *,
    input_payload: dict[str, Any],
    replace_sources: set[tuple[str, str]] | None = None,
    technology_slug_override: str | None = None,
    target_version_override: str | None = None,
) -> dict[str, Any]:
    """Deterministically merge chapter extraction(s) into .ai_kb/syllabus.json."""
    syllabus_path = repo_root / ".ai_kb" / "syllabus.json"
    track_slug, track_ver = _read_track_metadata(repo_root)
    extractions, errata_by_concept, in_slug, in_ver = _normalize_batch_input(input_payload)

    if syllabus_path.is_file():
        syllabus = _load_json_file(syllabus_path, "syllabus")
        validate_syllabus(syllabus)
    else:
        syllabus = {
            "schema_version": SCHEMA_VERSION,
            "technology_slug": technology_slug_override or in_slug or track_slug,
            "verified_target_version": target_version_override or in_ver or track_ver,
            "modules": [],
            "concepts": {},
        }

    if technology_slug_override:
        syllabus["technology_slug"] = technology_slug_override.strip()
    elif not syllabus.get("technology_slug"):
        syllabus["technology_slug"] = in_slug or track_slug

    if target_version_override:
        syllabus["verified_target_version"] = target_version_override.strip()
    elif in_ver:
        syllabus["verified_target_version"] = in_ver
    elif not syllabus.get("verified_target_version"):
        syllabus["verified_target_version"] = track_ver

    # Remove stale source contributions for modified chapters
    replace_set = replace_sources or set()
    if replace_set:
        for cdata in syllabus["concepts"].values():
            sources = cdata.get("sources", [])
            if isinstance(sources, list):
                cdata["sources"] = [
                    s
                    for s in sources
                    if (str(s.get("book", "")).strip(), str(s.get("chapter", "")).strip())
                    not in replace_set
                ]

    modules_by_id: dict[str, dict[str, Any]] = {
        str(m["id"]): m for m in syllabus["modules"] if isinstance(m, dict)
    }
    concepts_map: dict[str, dict[str, Any]] = syllabus["concepts"]

    created_concepts: list[str] = []
    merged_concepts: list[str] = []
    created_modules: list[str] = []
    pending_prereq_updates: dict[str, list[str]] = {}

    def _ensure_module(suggested: dict[str, Any] | None, fallback_level: str) -> str:
        if isinstance(suggested, dict) and str(suggested.get("id", "")).strip():
            mid = str(suggested["id"]).strip()
            m_title = str(suggested.get("title") or suggested.get("title_es") or mid).strip()
            m_level = str(suggested.get("level") or fallback_level).strip()
        else:
            mid = f"mod-01-{fallback_level}"
            m_title = f"Módulo {fallback_level}"
            m_level = fallback_level

        if not KEBAB_ID_RE.match(mid):
            raise SyllabusError(
                f"suggested_module.id inválido: {mid!r}. Debe usar kebab-case ASCII.",
                code="invalid_module_id",
            )
        if m_level not in LEVEL_ORDER:
            raise SyllabusError(
                f"Nivel de módulo inválido: {m_level!r} en '{mid}'.",
                code="invalid_module_level",
            )

        if mid not in modules_by_id:
            next_order = (
                max((int(m.get("order", 0) or 0) for m in syllabus["modules"]), default=0) + 1
            )
            mod_obj = {
                "id": mid,
                "order": next_order,
                "title": m_title,
                "level": m_level,
                "concept_ids": [],
            }
            syllabus["modules"].append(mod_obj)
            modules_by_id[mid] = mod_obj
            created_modules.append(mid)
        return mid

    for ext_idx, extraction in enumerate(extractions):
        if not isinstance(extraction, dict):
            raise SyllabusError(
                f"Extracción #{ext_idx + 1} debe ser un objeto JSON.",
                code="invalid_extraction",
            )
        book_slug = str(extraction.get("book_slug", "")).strip()
        chapter_file = str(extraction.get("chapter_file", "")).strip()
        if not KEBAB_ID_RE.match(book_slug):
            raise SyllabusError(
                f"book_slug inválido en extracción #{ext_idx + 1}: {book_slug!r}.",
                code="invalid_book_slug",
            )
        if not chapter_file:
            raise SyllabusError(
                f"Falta 'chapter_file' en extracción #{ext_idx + 1}.",
                code="missing_chapter_file",
            )

        suggested_mod = extraction.get("suggested_module")
        raw_concepts = extraction.get("concepts")
        if not isinstance(raw_concepts, list) or not raw_concepts:
            raise SyllabusError(
                f"Extracción de '{book_slug}/{chapter_file}' no contiene lista 'concepts'.",
                code="empty_concepts",
            )

        for c_idx, raw_c in enumerate(raw_concepts):
            if not isinstance(raw_c, dict):
                raise SyllabusError(
                    f"Concepto #{c_idx + 1} inválido en '{book_slug}/{chapter_file}'.",
                    code="invalid_concept",
                )
            cid = str(raw_c.get("id", "")).strip()
            if not KEBAB_ID_RE.match(cid):
                raise SyllabusError(
                    f"ID de concepto inválido en '{book_slug}/{chapter_file}': {cid!r}.",
                    code="invalid_concept_id",
                )

            c_title = str(raw_c.get("title") or raw_c.get("title_es") or "").strip()
            c_level = str(raw_c.get("level", "basic")).strip()
            if c_level not in LEVEL_ORDER:
                raise SyllabusError(
                    f"Nivel inválido {c_level!r} en concepto '{cid}'.",
                    code="invalid_concept_level",
                )

            c_depth = str(raw_c.get("depth") or c_level).strip()
            if c_depth not in LEVEL_ORDER:
                raise SyllabusError(
                    f"Profundidad inválida {c_depth!r} en concepto '{cid}'.",
                    code="invalid_source_depth",
                )

            section_hint = str(raw_c.get("section_hint", "")).strip()
            practice_types = _normalize_practice_types(
                raw_c.get("recommended_practice_types"), cid
            )
            raw_prereqs = raw_c.get("prerequisites") or []
            if not isinstance(raw_prereqs, list):
                raise SyllabusError(
                    f"'prerequisites' debe ser una lista en concepto '{cid}'.",
                    code="invalid_prerequisites",
                )
            incoming_prereqs = [str(p).strip() for p in raw_prereqs if str(p).strip()]

            incoming_source = {
                "book": book_slug,
                "chapter": chapter_file,
                "depth": c_depth,
                "section_hint": section_hint,
            }
            inline_errata = _normalize_errata(raw_c.get("context7_errata"), cid)
            extra_errata = errata_by_concept.get(cid, [])
            incoming_errata = _merge_errata(inline_errata, extra_errata)

            if cid in concepts_map:
                # Incremental multi-book enrichment without duplicating the node
                existing = concepts_map[cid]
                if not existing.get("title") and c_title:
                    existing["title"] = c_title
                existing["sources"] = _merge_sources(
                    existing.get("sources", []), [incoming_source]
                )
                existing["recommended_practice_types"] = _merge_practice_types(
                    existing.get("recommended_practice_types", []), practice_types
                )
                existing["context7_errata"] = _merge_errata(
                    existing.get("context7_errata", []), incoming_errata
                )
                pending_prereq_updates.setdefault(cid, []).extend(incoming_prereqs)
                if cid not in created_concepts and cid not in merged_concepts:
                    merged_concepts.append(cid)
            else:
                if not c_title:
                    raise SyllabusError(
                        f"El concepto nuevo '{cid}' debe incluir 'title' o 'title_es'.",
                        code="missing_concept_title",
                    )
                mod_spec = (
                    raw_c.get("suggested_module")
                    if isinstance(raw_c.get("suggested_module"), dict)
                    else suggested_mod
                )
                mod_id = _ensure_module(mod_spec, c_level)
                mod_obj = modules_by_id[mod_id]
                next_order = len(mod_obj["concept_ids"]) + 1

                concepts_map[cid] = {
                    "id": cid,
                    "title": c_title,
                    "module_id": mod_id,
                    "level": c_level,
                    "order": next_order,
                    "prerequisites": [],
                    "kb_file": f".ai_kb/conceptos/{cid}.md",
                    "recommended_practice_types": practice_types,
                    "sources": [incoming_source],
                    "context7_errata": incoming_errata,
                }
                mod_obj["concept_ids"].append(cid)
                pending_prereq_updates.setdefault(cid, []).extend(incoming_prereqs)
                created_concepts.append(cid)

    # Apply errata_by_concept for concepts not directly in extractions (if any)
    for cid, errata_list in errata_by_concept.items():
        if cid in concepts_map and errata_list:
            concepts_map[cid]["context7_errata"] = _merge_errata(
                concepts_map[cid].get("context7_errata", []), errata_list
            )

    # Merge prerequisites after all batch concepts exist so cross-chapter refs resolve
    for cid, incoming_list in pending_prereq_updates.items():
        existing_prereqs = list(concepts_map[cid].get("prerequisites", []))
        for prereq in incoming_list:
            if prereq == cid:
                raise SyllabusError(
                    f"El concepto '{cid}' no puede depender de sí mismo como prerequisito.",
                    code="self_prerequisite",
                )
            if prereq not in concepts_map:
                raise SyllabusError(
                    f"El concepto '{cid}' referencia el prerequisito inexistente '{prereq}'.",
                    code="unknown_prerequisite",
                )
            if prereq not in existing_prereqs:
                existing_prereqs.append(prereq)
        concepts_map[cid]["prerequisites"] = existing_prereqs

    # Sort modules deterministically by (level, order, id) and keep concept orders coherent
    syllabus["modules"].sort(
        key=lambda m: (
            LEVEL_ORDER.get(str(m.get("level", "basic")), 99),
            int(m.get("order", 9999)) if isinstance(m.get("order"), int) else 9999,
            str(m.get("id", "")),
        )
    )
    for mod in syllabus["modules"]:
        for idx, cid in enumerate(mod.get("concept_ids", []), start=1):
            if cid in concepts_map:
                concepts_map[cid]["order"] = idx

    validation = validate_syllabus(syllabus)
    _atomic_write_json(syllabus_path, syllabus)

    progressed_ids = _load_progressed_concept_ids(repo_root)
    enriched_progressed = [cid for cid in merged_concepts if cid in progressed_ids]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "syllabus_path": ".ai_kb/syllabus.json",
        "created_modules": created_modules,
        "created_concepts": created_concepts,
        "merged_concepts": merged_concepts,
        "enriched_progressed_concepts": enriched_progressed,
        "progress_preserved": True,
        "totals": {
            "modules": validation["modules_count"],
            "concepts": validation["concepts_count"],
        },
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Fusiona extracciones de libros de forma determinista contra .ai_kb/syllabus.json "
            "sin duplicar conceptos ni alterar state/progreso.json (Fase 3)."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--input",
        type=str,
        default=None,
        help="Ruta al JSON de extracción o lote en .ai_kb/tmp/ (o '-' para leer stdin).",
    )
    parser.add_argument(
        "--replace-source",
        action="append",
        default=None,
        help="Tupla '<book-slug>/<NN-capitulo.md>' a reemplazar antes de fusionar (capítulos modified).",
    )
    parser.add_argument(
        "--technology-slug",
        type=str,
        default=None,
        help="Sobrescribe technology_slug en syllabus.json (por defecto lee track.yaml).",
    )
    parser.add_argument(
        "--target-version",
        type=str,
        default=None,
        help="Sobrescribe verified_target_version en syllabus.json.",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Modo solo lectura: valida integridad referencial y DAG de .ai_kb/syllabus.json.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite resultado en JSON UTF-8 estricto.",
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
        if args.validate:
            syllabus = _load_json_file(repo_root / ".ai_kb" / "syllabus.json", "syllabus")
            summary = validate_syllabus(syllabus)
            result: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "validate",
                "syllabus_path": ".ai_kb/syllabus.json",
                **summary,
            }
        else:
            if not args.input:
                raise SyllabusError(
                    "Debes especificar --input <archivo.json> o --validate.",
                    code="missing_arguments",
                )
            if args.input == "-":
                try:
                    raw_input = json.loads(sys.stdin.read())
                except json.JSONDecodeError as exc:
                    raise SyllabusError(
                        f"stdin no es JSON estricto válido: {exc}",
                        code="invalid_json_input",
                    ) from exc
                if not isinstance(raw_input, dict):
                    raise SyllabusError(
                        "stdin debe contener un objeto JSON en la raíz.",
                        code="invalid_input_schema",
                    )
            else:
                raw_input = _load_json_file(Path(args.input), "input")

            replace_sources = _parse_replace_sources(args.replace_source)
            result = merge_syllabus(
                repo_root,
                input_payload=raw_input,
                replace_sources=replace_sources,
                technology_slug_override=args.technology_slug,
                target_version_override=args.target_version,
            )
    except SyllabusError as exc:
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
    elif args.validate:
        sys.stdout.write(
            f"[OK] .ai_kb/syllabus.json válido: {result['modules_count']} módulo(s), "
            f"{result['concepts_count']} concepto(s), DAG sin ciclos.\n"
        )
    else:
        sys.stdout.write(
            f"[OK] Syllabus fusionado: {len(result['created_concepts'])} nuevos, "
            f"{len(result['merged_concepts'])} enriquecidos sin duplicados "
            f"(total: {result['totals']['concepts']} conceptos en {result['totals']['modules']} módulos).\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
