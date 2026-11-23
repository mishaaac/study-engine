#!/usr/bin/env python3
"""Deterministic parser, validator, and batch exporter for official_sources.yaml (Phase 4).

Enables Study Engine's "Sin Libro" mode (`source_mode: "official_only"`) using
strictly the Python 3 standard library (zero PyYAML dependency):
- `validate`     : Parse and validate official_sources.yaml schema + DAG integrity.
- `show`         : Inspect official docs, modules, and concepts for a technology slug.
- `export-batch` : Export a deterministic extraction batch JSON compatible 1:1 with
                   `scripts/merge_syllabus.py` so `/ingest-books` can populate
                   `.ai_kb/syllabus.json` without requiring local books in `libros_raw/`.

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
CANONICAL_PRACTICE_TYPES: tuple[str, ...] = (
    "isolated",
    "combined",
    "algorithm",
    "debug",
    "local_project",
    "github_project",
)
VALID_PRACTICE_TYPES: frozenset[str] = frozenset(CANONICAL_PRACTICE_TYPES)
BUNDLED_TECH_SLUGS: tuple[str, ...] = ("go", "python", "typescript", "rust")
KEBAB_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class OfficialSourcesError(ValueError):
    """Structured error carrying a Spanish diagnostic message."""

    def __init__(self, message_es: str, code: str = "official_sources_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _strip_inline_comment(raw: str) -> str:
    """Strip YAML `#` comments outside single/double quotes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or raw[idx - 1].isspace():
                return raw[:idx].rstrip()
    return raw.rstrip()


def _find_mapping_colon(text: str) -> int:
    """Return index of the first YAML mapping separator ':' outside quotes, or -1."""
    in_single = False
    in_double = False
    escaped = False
    length = len(text)
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if idx + 1 == length or text[idx + 1].isspace():
                return idx
    return -1


def _split_inline_sequence(inner: str) -> list[str]:
    """Split items inside `[...]` honoring single/double quotes."""
    items: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    for ch in inner:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            buf.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
        elif ch == "," and not in_single and not in_double:
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item) for item in _split_inline_sequence(inner)]
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val[1:-1]
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if re.match(r"^-?[0-9]+$", val):
        return int(val)
    if re.match(r"^-?[0-9]+\.[0-9]+$", val):
        return float(val)
    return val


def _preprocess_yaml_lines(text: str) -> list[tuple[int, int, str]]:
    """Return list of (line_no, indent, stripped_content) skipping blank/comment lines."""
    out: list[tuple[int, int, str]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]:
            raise OfficialSourcesError(
                f"YAML inválido en línea {line_no}: no uses tabuladores para indentar.",
                code="invalid_yaml_syntax",
            )
        cleaned = _strip_inline_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        out.append((line_no, indent, cleaned.lstrip(" ")))
    return out


def parse_yaml_text(text: str) -> Any:
    """Parse nested YAML mappings, sequences, and inline arrays using only Python stdlib."""
    lines = _preprocess_yaml_lines(text)
    if not lines:
        return {}

    def _parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        _, indent, content = lines[idx]
        if indent < min_indent:
            return None, idx
        if content == "-" or content.startswith("- "):
            return _parse_sequence(idx, indent)
        return _parse_mapping(idx, indent)

    def _parse_sequence(idx: int, seq_indent: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        total = len(lines)
        while idx < total:
            line_no, indent, content = lines[idx]
            if indent < seq_indent:
                break
            if indent > seq_indent:
                raise OfficialSourcesError(
                    f"Indentación inesperada en lista YAML (línea {line_no}).",
                    code="invalid_yaml_syntax",
                )
            if not (content == "-" or content.startswith("- ")):
                break

            after_dash = content[1:].lstrip(" ") if len(content) > 1 else ""
            if not after_dash:
                idx += 1
                if idx < total and lines[idx][1] > seq_indent:
                    val, idx = _parse_block(idx, seq_indent + 1)
                    items.append(val)
                else:
                    items.append(None)
                continue

            colon_pos = _find_mapping_colon(after_dash)
            if colon_pos != -1:
                # Sequence item starting an inline mapping (`- key: value`)
                key = after_dash[:colon_pos].strip()
                rest = after_dash[colon_pos + 1 :].strip()
                item_indent = seq_indent + 2
                item_map: dict[str, Any] = {}
                idx += 1
                if rest:
                    item_map[key] = _parse_scalar(rest)
                elif idx < total and lines[idx][1] > item_indent:
                    nested, idx = _parse_block(idx, item_indent + 1)
                    item_map[key] = nested
                else:
                    item_map[key] = None

                # Consume continuation keys belonging to this mapping item
                while idx < total and lines[idx][1] > seq_indent:
                    c_line, c_indent, c_content = lines[idx]
                    if c_content == "-" or c_content.startswith("- "):
                        raise OfficialSourcesError(
                            f"Elemento de lista inesperado en línea {c_line}.",
                            code="invalid_yaml_syntax",
                        )
                    c_colon = _find_mapping_colon(c_content)
                    if c_colon == -1:
                        raise OfficialSourcesError(
                            f"Se esperaba 'clave: valor' en línea {c_line}: {c_content!r}.",
                            code="invalid_yaml_syntax",
                        )
                    ckey = c_content[:c_colon].strip()
                    crest = c_content[c_colon + 1 :].strip()
                    idx += 1
                    if crest:
                        item_map[ckey] = _parse_scalar(crest)
                    elif idx < total and lines[idx][1] > c_indent:
                        nested, idx = _parse_block(idx, c_indent + 1)
                        item_map[ckey] = nested
                    else:
                        item_map[ckey] = None
                items.append(item_map)
            else:
                items.append(_parse_scalar(after_dash))
                idx += 1

        return items, idx

    def _parse_mapping(idx: int, map_indent: int) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        total = len(lines)
        while idx < total:
            line_no, indent, content = lines[idx]
            if indent < map_indent:
                break
            if indent > map_indent:
                raise OfficialSourcesError(
                    f"Indentación inesperada en mapa YAML (línea {line_no}).",
                    code="invalid_yaml_syntax",
                )
            if content == "-" or content.startswith("- "):
                break
            colon_pos = _find_mapping_colon(content)
            if colon_pos == -1:
                raise OfficialSourcesError(
                    f"Línea YAML inválida sin ':' en línea {line_no}: {content!r}.",
                    code="invalid_yaml_syntax",
                )
            key = content[:colon_pos].strip()
            rest = content[colon_pos + 1 :].strip()
            idx += 1
            if rest:
                mapping[key] = _parse_scalar(rest)
            elif idx < total and lines[idx][1] > map_indent:
                nested, idx = _parse_block(idx, map_indent + 1)
                mapping[key] = nested
            else:
                mapping[key] = None
        return mapping, idx

    root, next_idx = _parse_block(0, 0)
    if next_idx < len(lines):
        line_no = lines[next_idx][0]
        raise OfficialSourcesError(
            f"Contenido YAML sobrante o mal indentado en línea {line_no}.",
            code="invalid_yaml_syntax",
        )
    return root


def load_yaml_file(path: Path) -> Any:
    if not path.is_file():
        raise OfficialSourcesError(
            f"No se encontró el archivo YAML '{path}'.",
            code="missing_official_sources",
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise OfficialSourcesError(
            f"No se pudo leer '{path}' como UTF-8: {exc}",
            code="unreadable_official_sources",
        ) from exc
    return parse_yaml_text(raw)


def _detect_cycle(concepts: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}
    stack: list[str] = []

    def dfs(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for prereq in concepts.get(node, []):
            if prereq not in concepts:
                continue
            st = state.get(prereq, 0)
            if st == 1:
                return [*stack[stack.index(prereq) :], prereq]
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


def validate_official_sources(
    data: Any,
    *,
    require_bundled: bool = False,
) -> dict[str, Any]:
    """Validate official_sources.yaml schema, references, and per-tech DAGs."""
    if not isinstance(data, dict):
        raise OfficialSourcesError(
            "official_sources.yaml debe contener un mapeo YAML en la raíz.",
            code="invalid_schema",
        )
    if data.get("schema_version") != SCHEMA_VERSION:
        raise OfficialSourcesError(
            f"official_sources.yaml tiene schema_version={data.get('schema_version')!r} (se esperaba 1).",
            code="invalid_schema",
        )

    strategy = data.get("default_strategy")
    if not isinstance(strategy, dict):
        raise OfficialSourcesError(
            "official_sources.yaml debe definir el bloque 'default_strategy'.",
            code="missing_default_strategy",
        )
    if not isinstance(strategy.get("context7_enabled"), bool):
        raise OfficialSourcesError(
            "default_strategy.context7_enabled debe ser booleano.",
            code="invalid_default_strategy",
        )
    if not str(strategy.get("fallback_behavior", "")).strip():
        raise OfficialSourcesError(
            "default_strategy.fallback_behavior no puede estar vacío.",
            code="invalid_default_strategy",
        )
    if not str(strategy.get("notes_es", "")).strip():
        raise OfficialSourcesError(
            "default_strategy.notes_es debe contener explicación en español.",
            code="invalid_default_strategy",
        )

    technologies = data.get("technologies")
    if not isinstance(technologies, dict) or not technologies:
        raise OfficialSourcesError(
            "official_sources.yaml debe definir al menos una tecnología en 'technologies'.",
            code="empty_technologies",
        )

    if require_bundled:
        missing_bundled = [s for s in BUNDLED_TECH_SLUGS if s not in technologies]
        if missing_bundled:
            raise OfficialSourcesError(
                f"official_sources.yaml no incluye las tecnologías base requeridas: {', '.join(missing_bundled)}.",
                code="missing_bundled_technologies",
            )

    summary_by_tech: dict[str, dict[str, Any]] = {}

    for tech_slug, tech_obj in technologies.items():
        if not KEBAB_ID_RE.match(str(tech_slug)):
            raise OfficialSourcesError(
                f"Slug de tecnología inválido en official_sources.yaml: {tech_slug!r}.",
                code="invalid_tech_slug",
            )
        if not isinstance(tech_obj, dict):
            raise OfficialSourcesError(
                f"La entrada de tecnología '{tech_slug}' debe ser un mapeo.",
                code="invalid_tech_entry",
            )
        if str(tech_obj.get("slug", "")).strip() != tech_slug:
            raise OfficialSourcesError(
                f"Inconsistencia en '{tech_slug}': el campo interno slug es {tech_obj.get('slug')!r}.",
                code="mismatched_tech_slug",
            )
        if not str(tech_obj.get("technology", "")).strip():
            raise OfficialSourcesError(
                f"La tecnología '{tech_slug}' debe incluir el campo 'technology'.",
                code="missing_tech_name",
            )
        if not str(tech_obj.get("context7_library", "")).strip():
            raise OfficialSourcesError(
                f"La tecnología '{tech_slug}' debe incluir 'context7_library'.",
                code="missing_context7_library",
            )

        official_docs = tech_obj.get("official_docs")
        if not isinstance(official_docs, list) or not official_docs:
            raise OfficialSourcesError(
                f"La tecnología '{tech_slug}' debe incluir al menos una fuente en 'official_docs'.",
                code="missing_official_docs",
            )
        for doc_idx, doc in enumerate(official_docs, start=1):
            if not isinstance(doc, dict):
                raise OfficialSourcesError(
                    f"official_docs[{doc_idx}] inválido en '{tech_slug}'.",
                    code="invalid_official_doc",
                )
            url = str(doc.get("url", "")).strip()
            lvl = str(doc.get("level", "")).strip()
            if not str(doc.get("title", "")).strip() or not url.startswith("https://"):
                raise OfficialSourcesError(
                    f"official_docs[{doc_idx}] en '{tech_slug}' requiere 'title' y 'url' https://.",
                    code="invalid_official_doc",
                )
            if lvl not in VALID_LEVELS:
                raise OfficialSourcesError(
                    f"official_docs[{doc_idx}] en '{tech_slug}' tiene nivel inválido {lvl!r}.",
                    code="invalid_level",
                )

        modules = tech_obj.get("modules")
        if not isinstance(modules, list) or not modules:
            raise OfficialSourcesError(
                f"La tecnología '{tech_slug}' debe incluir módulos en 'modules'.",
                code="missing_modules",
            )

        seen_mod_ids: set[str] = set()
        seen_concept_prereqs: dict[str, list[str]] = {}
        levels_covered: dict[str, int] = {lvl: 0 for lvl in VALID_LEVELS}

        for mod_idx, mod in enumerate(modules, start=1):
            if not isinstance(mod, dict):
                raise OfficialSourcesError(
                    f"Módulo #{mod_idx} inválido en '{tech_slug}'.",
                    code="invalid_module",
                )
            mid = str(mod.get("id", "")).strip()
            if not KEBAB_ID_RE.match(mid):
                raise OfficialSourcesError(
                    f"ID de módulo inválido en '{tech_slug}': {mid!r}.",
                    code="invalid_module_id",
                )
            if mid in seen_mod_ids:
                raise OfficialSourcesError(
                    f"ID de módulo duplicado en '{tech_slug}': '{mid}'.",
                    code="duplicate_module_id",
                )
            seen_mod_ids.add(mid)

            m_level = str(mod.get("level", "")).strip()
            if m_level not in VALID_LEVELS:
                raise OfficialSourcesError(
                    f"Nivel inválido {m_level!r} en módulo '{mid}' de '{tech_slug}'.",
                    code="invalid_level",
                )
            if not str(mod.get("title", "")).strip():
                raise OfficialSourcesError(
                    f"El módulo '{mid}' en '{tech_slug}' requiere 'title'.",
                    code="missing_module_title",
                )
            if not isinstance(mod.get("order"), int) or mod["order"] < 1:
                raise OfficialSourcesError(
                    f"El módulo '{mid}' en '{tech_slug}' requiere 'order' entero >= 1.",
                    code="invalid_module_order",
                )

            concepts = mod.get("concepts")
            if not isinstance(concepts, list) or not concepts:
                raise OfficialSourcesError(
                    f"El módulo '{mid}' en '{tech_slug}' debe incluir al menos un concepto.",
                    code="empty_module_concepts",
                )

            for c_idx, concept in enumerate(concepts, start=1):
                if not isinstance(concept, dict):
                    raise OfficialSourcesError(
                        f"Concepto #{c_idx} inválido en '{tech_slug}/{mid}'.",
                        code="invalid_concept",
                    )
                cid = str(concept.get("id", "")).strip()
                if not KEBAB_ID_RE.match(cid):
                    raise OfficialSourcesError(
                        f"ID de concepto inválido en '{tech_slug}/{mid}': {cid!r}.",
                        code="invalid_concept_id",
                    )
                if cid in seen_concept_prereqs:
                    raise OfficialSourcesError(
                        f"Concepto duplicado en '{tech_slug}': '{cid}'.",
                        code="duplicate_concept_id",
                    )
                if not str(concept.get("title", "")).strip():
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' requiere 'title'.",
                        code="missing_concept_title",
                    )
                c_level = str(concept.get("level", "")).strip()
                if c_level not in VALID_LEVELS:
                    raise OfficialSourcesError(
                        f"Nivel inválido {c_level!r} en concepto '{cid}' de '{tech_slug}'.",
                        code="invalid_level",
                    )
                levels_covered[c_level] += 1

                ptypes = concept.get("recommended_practice_types")
                if not isinstance(ptypes, list) or not ptypes:
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' debe incluir 'recommended_practice_types'.",
                        code="invalid_practice_types",
                    )
                for ptype in ptypes:
                    if str(ptype).strip() not in VALID_PRACTICE_TYPES:
                        raise OfficialSourcesError(
                            f"Tipo de práctica inválido {ptype!r} en concepto '{cid}' de '{tech_slug}'.",
                            code="invalid_practice_types",
                        )

                prereqs = concept.get("prerequisites")
                if not isinstance(prereqs, list):
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' debe tener 'prerequisites' como lista.",
                        code="invalid_prerequisites",
                    )
                seen_concept_prereqs[cid] = [str(p).strip() for p in prereqs if str(p).strip()]

                if not str(concept.get("section_hint", "")).strip():
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' requiere 'section_hint'.",
                        code="missing_section_hint",
                    )
                if not str(concept.get("context7_query", "")).strip():
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' requiere 'context7_query'.",
                        code="missing_context7_query",
                    )

        # Validate prerequisite references and DAG acyclicity
        for cid, prereq_list in seen_concept_prereqs.items():
            for prereq in prereq_list:
                if prereq == cid:
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' no puede ser prerequisito de sí mismo.",
                        code="self_prerequisite",
                    )
                if prereq not in seen_concept_prereqs:
                    raise OfficialSourcesError(
                        f"El concepto '{cid}' en '{tech_slug}' referencia un prerequisito inexistente: '{prereq}'.",
                        code="unknown_prerequisite",
                    )

        cycle = _detect_cycle(seen_concept_prereqs)
        if cycle is not None:
            raise OfficialSourcesError(
                f"Ciclo de prerequisitos detectado en '{tech_slug}': {' -> '.join(cycle)}.",
                code="prerequisite_cycle",
            )

        if tech_slug in BUNDLED_TECH_SLUGS:
            missing_levels = [lvl for lvl, cnt in levels_covered.items() if cnt == 0]
            if missing_levels:
                raise OfficialSourcesError(
                    f"La tecnología base '{tech_slug}' debe cubrir los 3 niveles (faltan: {', '.join(missing_levels)}).",
                    code="incomplete_levels",
                )

        summary_by_tech[tech_slug] = {
            "technology": str(tech_obj["technology"]),
            "adapter": str(tech_obj.get("adapter", "")),
            "context7_library": str(tech_obj["context7_library"]),
            "official_docs_count": len(official_docs),
            "modules_count": len(modules),
            "concepts_count": len(seen_concept_prereqs),
            "levels": levels_covered,
        }

    return {
        "schema_version": SCHEMA_VERSION,
        "valid": True,
        "technologies_count": len(summary_by_tech),
        "technologies": summary_by_tech,
    }


def load_official_sources(
    repo_root: Path,
    *,
    file_override: Path | None = None,
    require_bundled: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    path = file_override if file_override is not None else (repo_root / "official_sources.yaml")
    data = load_yaml_file(path)
    summary = validate_official_sources(data, require_bundled=require_bundled)
    return data, summary


def _module_chapter_filename(module_id: str, order: int) -> str:
    clean = re.sub(r"^mod-[0-9]+-", "", module_id.strip())
    clean = re.sub(r"[^a-z0-9]+", "-", clean.lower()).strip("-") or "modulo"
    return f"{order:02d}-{clean}.md"


def build_official_batch(
    data: dict[str, Any],
    *,
    tech_slug: str,
    target_version: str = "",
) -> dict[str, Any]:
    """Convert a technology entry in official_sources.yaml to a merge_syllabus.py batch."""
    slug = tech_slug.strip().lower()
    technologies = data.get("technologies", {})
    if slug not in technologies:
        available = ", ".join(sorted(technologies.keys()))
        raise OfficialSourcesError(
            f"La tecnología '{slug}' no figura en official_sources.yaml (disponibles: {available}). "
            "Usa la estrategia extensible con Context7 MCP en /ingest-books.",
            code="technology_not_in_catalog",
        )

    tech_obj = technologies[slug]
    book_slug = f"official-{slug}"
    extractions: list[dict[str, Any]] = []

    modules = sorted(
        tech_obj["modules"],
        key=lambda m: (
            {"basic": 0, "intermediate": 1, "advanced": 2}.get(str(m["level"]), 99),
            int(m["order"]),
            str(m["id"]),
        ),
    )

    for idx, mod in enumerate(modules, start=1):
        mod_id = str(mod["id"])
        mod_order = int(mod.get("order") or idx)
        chapter_file = _module_chapter_filename(mod_id, mod_order)
        concepts_out: list[dict[str, Any]] = []
        for concept in mod["concepts"]:
            concepts_out.append(
                {
                    "id": str(concept["id"]),
                    "title_es": str(concept["title"]),
                    "level": str(concept["level"]),
                    "depth": str(concept["level"]),
                    "prerequisites": [str(p) for p in concept.get("prerequisites", [])],
                    "recommended_practice_types": [
                        str(pt) for pt in concept.get("recommended_practice_types", ["isolated"])
                    ],
                    "section_hint": str(concept["section_hint"]),
                    "context7_query": str(concept["context7_query"]),
                    "context7_errata": [],
                }
            )
        extractions.append(
            {
                "schema_version": SCHEMA_VERSION,
                "book_slug": book_slug,
                "chapter_file": chapter_file,
                "suggested_module": {
                    "id": mod_id,
                    "title_es": str(mod["title"]),
                    "level": str(mod["level"]),
                },
                "concepts": concepts_out,
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "technology_slug": slug,
        "verified_target_version": target_version.strip(),
        "context7_library": str(tech_obj.get("context7_library", "")),
        "official_docs": list(tech_obj.get("official_docs", [])),
        "extractions": extractions,
        "context7_errata_by_concept": {},
    }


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


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--repo-root",
        type=Path,
        default=argparse.SUPPRESS,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    common.add_argument(
        "--file",
        type=Path,
        default=argparse.SUPPRESS,
        dest="catalog_file",
        help="Ruta alternativa a official_sources.yaml.",
    )

    parser = argparse.ArgumentParser(
        description="Validador y exportador determinista de official_sources.yaml (Modo Sin Libro)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        dest="catalog_file",
        help="Ruta alternativa a official_sources.yaml.",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser(
        "validate",
        parents=[common],
        help="Valida esquema y DAG de official_sources.yaml.",
    )
    p_val.add_argument(
        "--require-bundled",
        action="store_true",
        help="Exige presencia de las 4 tecnologías base (go, python, typescript, rust).",
    )
    p_val.add_argument("--json", action="store_true", dest="as_json")

    p_show = sub.add_parser(
        "show",
        parents=[common],
        help="Muestra cobertura oficial de una tecnología.",
    )
    p_show.add_argument("--slug", required=True, help="Slug de tecnología (ej. go, python).")
    p_show.add_argument("--json", action="store_true", dest="as_json")

    p_exp = sub.add_parser(
        "export-batch",
        parents=[common],
        help="Exporta un lote JSON compatible 1:1 con scripts/merge_syllabus.py.",
    )
    p_exp.add_argument("--slug", required=True, help="Slug de tecnología del catálogo.")
    p_exp.add_argument("--target-version", default="", help="Versión objetivo del track.")
    p_exp.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Archivo JSON destino (ej. .ai_kb/tmp/official_batch.json).",
    )
    p_exp.add_argument("--json", action="store_true", dest="as_json")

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
        require_bundled = getattr(args, "require_bundled", False)
        data, summary = load_official_sources(
            repo_root,
            file_override=args.catalog_file,
            require_bundled=require_bundled,
        )

        if args.command == "validate":
            result: dict[str, Any] = {"ok": True, "action": "validate", **summary}
        elif args.command == "show":
            slug = args.slug.strip().lower()
            in_catalog = slug in data["technologies"]
            result = {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "show",
                "slug": slug,
                "in_catalog": in_catalog,
                "entry": data["technologies"].get(slug),
                "default_strategy": data["default_strategy"],
                "available_slugs": sorted(data["technologies"].keys()),
            }
        elif args.command == "export-batch":
            batch = build_official_batch(
                data,
                tech_slug=args.slug,
                target_version=args.target_version,
            )
            if args.output is not None:
                out_path = args.output if args.output.is_absolute() else (repo_root / args.output)
                _atomic_write_json(out_path, batch)
                concepts_total = sum(len(ext["concepts"]) for ext in batch["extractions"])
                result = {
                    "schema_version": SCHEMA_VERSION,
                    "ok": True,
                    "action": "export-batch",
                    "technology_slug": batch["technology_slug"],
                    "output_path": str(args.output),
                    "modules_count": len(batch["extractions"]),
                    "concepts_count": concepts_total,
                    "context7_library": batch["context7_library"],
                }
            else:
                result = {"ok": True, "action": "export-batch", "batch": batch}
        else:  # pragma: no cover
            raise OfficialSourcesError(f"Subcomando no soportado: {args.command}")
    except OfficialSourcesError as exc:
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
    elif args.command == "validate":
        techs = ", ".join(sorted(summary["technologies"].keys()))
        sys.stdout.write(
            f"[OK] official_sources.yaml válido ({summary['technologies_count']} tecnologías: {techs}).\n"
        )
    elif args.command == "show":
        if result["in_catalog"]:
            s = summary["technologies"][result["slug"]]
            sys.stdout.write(
                f"[OK] '{result['slug']}' catalogado: {s['modules_count']} módulos, "
                f"{s['concepts_count']} conceptos (Context7: {s['context7_library']}).\n"
            )
        else:
            sys.stdout.write(
                f"[INFO] '{result['slug']}' no está en el catálogo base; "
                f"estrategia extensible: {result['default_strategy']['fallback_behavior']}.\n"
            )
    else:
        if args.output is not None:
            sys.stdout.write(
                f"[OK] Lote oficial exportado en {args.output}: "
                f"{result['modules_count']} módulos, {result['concepts_count']} conceptos.\n"
            )
        else:
            sys.stdout.write(json.dumps(result["batch"], ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
