#!/usr/bin/env python3
"""Deterministic Catppuccin Mocha Peach HTML infographic compiler for Study Engine (Phase 5).

Zero LLM-invented HTML, zero npm, 100% offline Python 3 standard library compiler.
Renders 5 deterministic visual artifacts under `infografias/`:
1. `concept`    -> `infografias/conceptos/<concept_id>.html` (auto compact mode + mascot vignette for short topics)
2. `cheatsheet` -> `infografias/cheatsheets/<module_id>.html` (1-page printable A4 module reference)
3. `deep-dive`  -> `infografias/deep-dives/<quest_id>.html` ("Bajo el Capó" secret room infographic)
4. `dossier`    -> `infografias/dossiers/nivel-<level>.html` (level-up visual dossier with streak, projects & resolved anti-patterns)
5. `index`      -> `infografias/index.html` (collectible Labyrinth album)

Security guarantees:
- Strict `html.escape(..., quote=True)` on every text, code, and metadata field.
- Strict XML-whitelist SVG sanitizer on optional `diagram_svg` (rejects `<script>`, `<foreignObject>`,
  `<image>`, `on*` event attributes, `style`, `href`, and `javascript:`).
- Zero `<script>` tags emitted in any generated HTML file.
- Deterministic reward-gate enforcement against `state/progreso.json` and `state/rewards.json`.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from doctor import (  # noqa: E402
    DEFAULT_MAX_MASCOT_BYTES,
    MASCOT_ALLOWED_EXTENSIONS,
    MASCOT_IGNORED_METADATA_FILES,
    find_pose_asset,
    inspect_png_bytes,
    inspect_webp_bytes,
    parse_simple_yaml,
)
from error_patterns import load_error_patterns, summarize_error_patterns  # noqa: E402
from rewards import (  # noqa: E402
    CARD_UNLOCK_MIN_MASTERY,
    LEVEL_LABELS_ES,
    RewardsError,
    compute_concept_syllabus_fingerprint,
    evaluate_rewards,
    save_rewards,
)
from update_mastery import (  # noqa: E402
    SCHEMA_VERSION,
    VALID_LEVELS,
    compute_level_progress,
    load_progress,
    load_syllabus,
    ordered_syllabus_concepts,
)

DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

REQUIRED_BASE_MASCOT_POSES: tuple[str, ...] = (
    "professor",
    "pointer",
    "warning",
    "celebrate",
)

WIDE_SCENE_POSES: frozenset[str] = frozenset(
    {"concurrency", "channels", "async", "dataflow"}
)

ALLOWED_SVG_TAGS: frozenset[str] = frozenset(
    {
        "svg",
        "g",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "path",
        "text",
        "tspan",
        "defs",
        "marker",
        "title",
        "desc",
    }
)

ALLOWED_SVG_ATTRS: frozenset[str] = frozenset(
    {
        "viewbox",
        "width",
        "height",
        "x",
        "y",
        "dx",
        "dy",
        "rx",
        "ry",
        "cx",
        "cy",
        "r",
        "x1",
        "y1",
        "x2",
        "y2",
        "d",
        "points",
        "fill",
        "fill-opacity",
        "stroke",
        "stroke-width",
        "stroke-dasharray",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-opacity",
        "opacity",
        "font-size",
        "font-family",
        "font-weight",
        "text-anchor",
        "dominant-baseline",
        "transform",
        "id",
        "class",
        "marker-end",
        "marker-start",
        "marker-mid",
        "refx",
        "refy",
        "markerwidth",
        "markerheight",
        "orient",
        "role",
        "aria-label",
        "preserveaspectratio",
    }
)

ET.register_namespace("", "http://www.w3.org/2000/svg")


class InfographicError(ValueError):
    """Structured error carrying a Spanish diagnostic message."""

    def __init__(self, message_es: str, code: str = "infographic_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _parse_iso_date(raw: str | None) -> date:
    if raw is None:
        return date.today()
    cleaned = raw.strip()
    if not DATE_ISO_RE.match(cleaned):
        raise InfographicError(
            f"Fecha inválida: {raw!r}. Usa formato estricto YYYY-MM-DD.",
            code="invalid_date",
        )
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise InfographicError(
            f"Fecha de calendario inválida: {raw!r} ({exc}).",
            code="invalid_date",
        ) from exc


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


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(str(tmp_path), str(target_path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _load_json_spec(input_arg: str) -> dict[str, Any]:
    if input_arg == "-":
        raw = sys.stdin.read()
    else:
        path = Path(input_arg)
        if not path.is_file():
            raise InfographicError(
                f"No se encontró el archivo JSON de especificación: {input_arg}",
                code="missing_input",
            )
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise InfographicError(
                f"No se pudo leer el archivo JSON '{input_arg}': {exc}",
                code="unreadable_input",
            ) from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InfographicError(
            f"La especificación JSON no es válida: {exc}",
            code="invalid_input_json",
        ) from exc
    if not isinstance(parsed, dict):
        raise InfographicError(
            "La especificación de infografía debe ser un objeto JSON en la raíz.",
            code="invalid_input_schema",
        )
    return parsed


def _local_xml_name(tag_or_attr: str) -> str:
    if "}" in tag_or_attr:
        return tag_or_attr.rsplit("}", 1)[1]
    return tag_or_attr


def sanitize_svg_diagram(raw_svg: str | None) -> str:
    """Strictly validate and sanitize an optional inline SVG diagram using an XML whitelist."""
    if raw_svg is None:
        return ""
    cleaned = str(raw_svg).strip()
    if not cleaned:
        return ""
    if "<!DOCTYPE" in cleaned.upper() or "<!ENTITY" in cleaned.upper():
        raise InfographicError(
            "diagram_svg no puede contener declaraciones DOCTYPE ni ENTITY.",
            code="unsafe_svg_diagram",
        )
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise InfographicError(
            f"diagram_svg no es XML/SVG válido: {exc}",
            code="invalid_svg_diagram",
        ) from exc

    if _local_xml_name(root.tag).lower() != "svg":
        raise InfographicError(
            "diagram_svg debe tener <svg> como elemento raíz.",
            code="unsafe_svg_diagram",
        )

    for elem in root.iter():
        tag_name = _local_xml_name(elem.tag).lower()
        if tag_name not in ALLOWED_SVG_TAGS:
            raise InfographicError(
                f"diagram_svg contiene una etiqueta no permitida: <{tag_name}>.",
                code="unsafe_svg_diagram",
            )
        for attr_key, attr_val in list(elem.attrib.items()):
            local_attr = _local_xml_name(attr_key).lower()
            if local_attr.startswith("on") or local_attr not in ALLOWED_SVG_ATTRS:
                raise InfographicError(
                    f"diagram_svg contiene un atributo no permitido: '{attr_key}'.",
                    code="unsafe_svg_diagram",
                )
            val_lower = str(attr_val).strip().lower()
            if "javascript:" in val_lower or "data:" in val_lower:
                raise InfographicError(
                    f"diagram_svg contiene un valor de atributo inseguro en '{attr_key}'.",
                    code="unsafe_svg_diagram",
                )
            if "url(" in val_lower and not re.fullmatch(r"url\(#[-a-zA-Z0-9_]+\)", val_lower):
                raise InfographicError(
                    f"diagram_svg solo permite referencias internas url(#id) en '{attr_key}'.",
                    code="unsafe_svg_diagram",
                )

    if "role" not in root.attrib:
        root.set("role", "img")
    return ET.tostring(root, encoding="unicode")


def resolve_mascot_rel_path(
    repo_root: Path,
    technology_slug: str,
    pose: str | None,
    *,
    prefix: str,
) -> tuple[str, str]:
    """Resolve mascot path with strict format priority (.webp -> .png -> .svg).

    Pack/pose fallback order: <tech>/<pose> -> generic/<pose> -> <tech>/professor -> generic/professor.
    """
    clean_slug = re.sub(r"[^a-z0-9-]+", "", (technology_slug or "").strip().lower())
    clean_pose = (pose or "professor").strip().lower()
    if not KEBAB_RE.match(clean_pose):
        clean_pose = "professor"

    mascots_root = repo_root / "infografias" / "assets" / "mascots"
    candidates: list[tuple[str, str]] = []
    if clean_slug:
        candidates.append((clean_slug, clean_pose))
    candidates.append(("generic", clean_pose))
    if clean_slug and clean_pose != "professor":
        candidates.append((clean_slug, "professor"))
    candidates.append(("generic", "professor"))

    for pack, pose_name in candidates:
        matched = find_pose_asset(mascots_root / pack, pose_name)
        if matched is not None:
            return f"{prefix}assets/mascots/{pack}/{matched.name}", pose_name

    return f"{prefix}assets/mascots/generic/professor.svg", "professor"


def _is_wide_mascot(repo_root: Path, mascot_href: str, pose: str) -> bool:
    if pose in WIDE_SCENE_POSES:
        return True
    rel = mascot_href.removeprefix("../")
    asset_path = repo_root / "infografias" / rel
    if not asset_path.is_file():
        return False
    ext = asset_path.suffix.lower()
    try:
        if ext == ".svg":
            root = ET.fromstring(asset_path.read_text(encoding="utf-8"))
            vb = str(root.attrib.get("viewBox", "")).replace(",", " ").split()
            if len(vb) == 4:
                w = float(vb[2])
                h = float(vb[3])
                return h > 0 and (w / h) >= 1.25
        elif ext == ".png":
            dims = inspect_png_bytes(asset_path.read_bytes())
            if dims is not None:
                return dims[1] > 0 and (dims[0] / dims[1]) >= 1.25
        elif ext == ".webp":
            dims = inspect_webp_bytes(asset_path.read_bytes())
            if dims is not None:
                return dims[1] > 0 and (dims[0] / dims[1]) >= 1.25
    except (OSError, UnicodeDecodeError, ET.ParseError, ValueError):
        return False
    return False


def cmd_install_mascot(
    repo_root: Path,
    *,
    slug: str,
    spec: dict[str, Any],
    force: bool,
) -> dict[str, Any]:
    """Deterministically validate, sanitize, and atomically install a custom SVG mascot pack."""
    clean_slug = slug.strip().lower()
    if not KEBAB_RE.match(clean_slug):
        raise InfographicError(
            f"Slug de mascota inválido: {slug!r}. Usa kebab-case ASCII (ej. 'rust', 'typescript').",
            code="invalid_mascot_slug",
        )
    if clean_slug == "generic":
        raise InfographicError(
            "Está prohibido sobrescribir el pack base 'generic'. Usa el slug de tu tecnología.",
            code="reserved_mascot_slug",
        )

    target_dir = repo_root / "infografias" / "assets" / "mascots" / clean_slug
    existing_svgs = sorted(target_dir.glob("*.svg")) if target_dir.is_dir() else []
    overwritten = bool(existing_svgs)
    if existing_svgs and not force:
        raise InfographicError(
            f"El pack de mascota 'infografias/assets/mascots/{clean_slug}/' ya existe "
            f"({len(existing_svgs)} SVGs). Usa --force para regenerarlo.",
            code="mascot_pack_exists",
        )

    # Extract pose -> raw SVG mapping from spec ('poses' + optional 'scenes', or top-level pose keys)
    raw_map: dict[str, Any] = {}
    if isinstance(spec.get("poses"), dict):
        raw_map.update(spec["poses"])
        if isinstance(spec.get("scenes"), dict):
            raw_map.update(spec["scenes"])
    elif any(k in spec for k in REQUIRED_BASE_MASCOT_POSES):
        for k, v in spec.items():
            if isinstance(v, str) and k not in ("slug", "technology", "description_es"):
                raw_map[k] = v
    else:
        raise InfographicError(
            "La especificación debe incluir un objeto 'poses' con las 4 poses base "
            "(professor, pointer, warning, celebrate).",
            code="invalid_mascot_spec",
        )

    normalized_raw: dict[str, str] = {}
    for raw_pose, raw_svg in raw_map.items():
        pose_key = str(raw_pose).strip().lower()
        if not KEBAB_RE.match(pose_key):
            raise InfographicError(
                f"Nombre de pose/escena inválido: {raw_pose!r}. Usa kebab-case ASCII.",
                code="invalid_pose_name",
            )
        if not isinstance(raw_svg, str) or not raw_svg.strip():
            raise InfographicError(
                f"El SVG de la pose '{pose_key}' debe ser un string no vacío.",
                code="invalid_mascot_svg",
            )
        normalized_raw[pose_key] = raw_svg

    missing_base = [p for p in REQUIRED_BASE_MASCOT_POSES if p not in normalized_raw]
    if missing_base:
        raise InfographicError(
            f"Faltan poses base obligatorias para '{clean_slug}': {', '.join(missing_base)}.",
            code="missing_base_poses",
        )

    # All-or-nothing strict XML whitelist sanitization BEFORE writing any file
    sanitized_map: dict[str, str] = {}
    for pose_key, raw_svg in sorted(normalized_raw.items()):
        sanitized = sanitize_svg_diagram(raw_svg)
        root = ET.fromstring(sanitized)
        if not root.attrib.get("viewBox"):
            raise InfographicError(
                f"El SVG de la pose '{pose_key}' debe declarar un atributo viewBox válido.",
                code="invalid_mascot_svg",
            )
        sanitized_map[pose_key] = sanitized + "\n"

    files_written: list[str] = []
    for pose_key, svg_content in sanitized_map.items():
        rel_path = f"infografias/assets/mascots/{clean_slug}/{pose_key}.svg"
        _atomic_write_text(repo_root / rel_path, svg_content)
        files_written.append(rel_path)

    installed_poses = list(sanitized_map.keys())
    extra_scenes = [p for p in installed_poses if p not in REQUIRED_BASE_MASCOT_POSES]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "install-mascot",
        "slug": clean_slug,
        "target_dir": f"infografias/assets/mascots/{clean_slug}",
        "overwritten": overwritten,
        "installed_poses": installed_poses,
        "base_poses": list(REQUIRED_BASE_MASCOT_POSES),
        "extra_scenes": extra_scenes,
        "files_written": files_written,
    }


def _upsert_mascot_credits(
    repo_root: Path,
    *,
    slug: str,
    formats: list[str],
    author: str = "",
    license_name: str = "",
    source: str = "",
    notes: str = "",
    raw_credits_md: str = "",
) -> str:
    """Atomically upsert an attribution block for `slug` in infografias/assets/mascots/CREDITS.md."""
    credits_path = repo_root / "infografias" / "assets" / "mascots" / "CREDITS.md"
    start_marker = f"<!-- mascot-credits:{slug}:start -->"
    end_marker = f"<!-- mascot-credits:{slug}:end -->"

    fmt_label = ", ".join(sorted({f.lstrip(".") for f in formats}))
    block_lines: list[str] = [
        start_marker,
        f"### Pack `{slug}` (`infografias/assets/mascots/{slug}/`)",
        "",
    ]
    if any(x.strip() for x in (author, license_name, source, notes)):
        if author.strip():
            block_lines.append(f"- **Autor / Creador:** {author.strip()}")
        if license_name.strip():
            block_lines.append(f"- **Licencia:** {license_name.strip()}")
        if source.strip():
            block_lines.append(f"- **Fuente:** {source.strip()}")
        if fmt_label:
            block_lines.append(f"- **Formatos instalados:** `{fmt_label}`")
        if notes.strip():
            block_lines.append(f"- **Notas:** {notes.strip()}")
    elif raw_credits_md.strip():
        cleaned = raw_credits_md.strip()
        if fmt_label:
            block_lines.append(f"- **Formatos instalados:** `{fmt_label}`")
            block_lines.append("")
        block_lines.append(cleaned)
    block_lines.append(end_marker)
    block_text = "\n".join(block_lines) + "\n"

    if credits_path.is_file():
        existing = credits_path.read_text(encoding="utf-8")
        pattern = re.compile(
            re.escape(start_marker) + r".*?" + re.escape(end_marker) + r"\n?",
            re.DOTALL,
        )
        if pattern.search(existing):
            updated = pattern.sub(block_text, existing)
        else:
            sep = "\n" if existing.endswith("\n\n") else ("\n\n" if existing.endswith("\n") else "\n\n")
            updated = existing + sep + block_text
    else:
        header = (
            "# Créditos y Licencias de Mascotas — Study Engine\n\n"
            "Registro de atribución para packs instalados en `infografias/assets/mascots/`.\n\n"
            "## Packs personalizados instalados\n\n"
        )
        updated = header + block_text

    _atomic_write_text(credits_path, updated)
    return "infografias/assets/mascots/CREDITS.md"


def cmd_install_mascot_from_dir(
    repo_root: Path,
    *,
    slug: str,
    source_dir: Path,
    force: bool,
    max_bytes: int = DEFAULT_MAX_MASCOT_BYTES,
    credits_author: str = "",
    credits_license: str = "",
    credits_source: str = "",
    credits_notes: str = "",
) -> dict[str, Any]:
    """Validate (pure stdlib magic bytes + SVG whitelist) and atomically install local mascot assets."""
    clean_slug = slug.strip().lower()
    if not KEBAB_RE.match(clean_slug):
        raise InfographicError(
            f"Slug de mascota inválido: {slug!r}. Usa kebab-case ASCII (ej. 'go', 'rust').",
            code="invalid_mascot_slug",
        )
    if clean_slug == "generic":
        raise InfographicError(
            "Está prohibido sobrescribir el pack base 'generic'. Usa el slug de tu tecnología.",
            code="reserved_mascot_slug",
        )
    if max_bytes <= 0:
        raise InfographicError(
            f"--max-bytes debe ser un entero positivo (recibido: {max_bytes}).",
            code="invalid_max_bytes",
        )
    if not source_dir.exists() or not source_dir.is_dir():
        raise InfographicError(
            f"No se encontró la carpeta de origen: {source_dir}",
            code="missing_source_dir",
        )

    target_dir = repo_root / "infografias" / "assets" / "mascots" / clean_slug
    existing_assets = (
        sorted(
            p
            for p in target_dir.iterdir()
            if p.is_file() and p.suffix.lower() in MASCOT_ALLOWED_EXTENSIONS
        )
        if target_dir.is_dir()
        else []
    )
    overwritten = bool(existing_assets)
    if existing_assets and not force:
        raise InfographicError(
            f"El pack de mascota 'infografias/assets/mascots/{clean_slug}/' ya existe "
            f"({len(existing_assets)} archivos). Usa --force para añadir/actualizar sus recursos "
            "(se preservarán los SVGs de respaldo existentes).",
            code="mascot_pack_exists",
        )

    # All-or-nothing strict validation before writing any file
    staged_files: dict[str, bytes] = {}
    seen_targets: dict[str, str] = {}
    poses_found: set[str] = set()
    formats_used: set[str] = set()

    for entry in sorted(source_dir.iterdir(), key=lambda p: p.name):
        if entry.name in MASCOT_IGNORED_METADATA_FILES:
            continue
        if entry.is_symlink():
            raise InfographicError(
                f"No se permiten enlaces simbólicos en el pack de mascota: '{entry.name}'.",
                code="unsafe_symlink",
            )
        if entry.is_dir():
            raise InfographicError(
                f"No se permiten subcarpetas dentro de --source-dir: '{entry.name}'. "
                "Coloca las poses directamente en la carpeta raíz.",
                code="invalid_source_layout",
            )

        ext = entry.suffix.lower()
        if ext not in MASCOT_ALLOWED_EXTENSIONS:
            raise InfographicError(
                f"Formato no permitido en '{entry.name}': solo se aceptan .webp, .png y .svg.",
                code="unsupported_mascot_format",
            )

        pose_key = entry.stem.strip().lower()
        if not KEBAB_RE.match(pose_key):
            raise InfographicError(
                f"Nombre de pose inválido en '{entry.name}'. Usa kebab-case ASCII "
                "(ej. professor.webp, pointer.png, warning.svg, celebrate.svg).",
                code="invalid_pose_name",
            )

        target_name = f"{pose_key}{ext}"
        if target_name in seen_targets:
            raise InfographicError(
                f"Colisión de nombre case-insensitive detectada: '{seen_targets[target_name]}' "
                f"y '{entry.name}' resuelven ambos a '{target_name}'.",
                code="duplicate_mascot_file",
            )
        seen_targets[target_name] = entry.name

        try:
            raw_bytes = entry.read_bytes()
        except OSError as exc:
            raise InfographicError(
                f"No se pudo leer '{entry.name}': {exc}",
                code="unreadable_mascot_file",
            ) from exc

        if not raw_bytes:
            raise InfographicError(
                f"El archivo '{entry.name}' está vacío (0 bytes).",
                code="invalid_mascot_file",
            )
        if len(raw_bytes) > max_bytes:
            raise InfographicError(
                f"El archivo '{entry.name}' excede el límite máximo ({len(raw_bytes)} bytes > {max_bytes} bytes).",
                code="mascot_file_too_large",
            )

        if ext == ".png":
            if inspect_png_bytes(raw_bytes) is None:
                raise InfographicError(
                    f"Magic bytes PNG inválidos en '{entry.name}': "
                    "se esperaba firma \\x89PNG\\r\\n\\x1a\\n y cabecera IHDR válida.",
                    code="invalid_magic_bytes",
                )
            staged_files[target_name] = raw_bytes
        elif ext == ".webp":
            if inspect_webp_bytes(raw_bytes) is None:
                raise InfographicError(
                    f"Magic bytes WebP inválidos en '{entry.name}': "
                    "se esperaba cabecera RIFF....WEBP con chunk VP8/VP8L/VP8X válido.",
                    code="invalid_magic_bytes",
                )
            staged_files[target_name] = raw_bytes
        elif ext == ".svg":
            try:
                svg_text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise InfographicError(
                    f"El SVG '{entry.name}' no es UTF-8 válido: {exc}",
                    code="invalid_mascot_svg",
                ) from exc
            sanitized = sanitize_svg_diagram(svg_text)
            root = ET.fromstring(sanitized)
            if not root.attrib.get("viewBox"):
                raise InfographicError(
                    f"El SVG '{entry.name}' debe declarar un atributo viewBox válido.",
                    code="invalid_mascot_svg",
                )
            staged_files[target_name] = (sanitized + "\n").encode("utf-8")

        poses_found.add(pose_key)
        formats_used.add(ext)

    if not staged_files:
        raise InfographicError(
            f"No se encontraron archivos de mascota (.webp, .png, .svg) en '{source_dir}'.",
            code="empty_source_dir",
        )

    missing_base = [p for p in REQUIRED_BASE_MASCOT_POSES if p not in poses_found]
    if missing_base:
        raise InfographicError(
            f"Faltan poses base obligatorias para '{clean_slug}': {', '.join(missing_base)} "
            "(en formato .webp, .png o .svg).",
            code="missing_base_poses",
        )

    # Atomic writes (preserving existing .svg fallbacks in target_dir when --force is used)
    files_written: list[str] = []
    for target_name, content_bytes in sorted(staged_files.items()):
        rel_path = f"infografias/assets/mascots/{clean_slug}/{target_name}"
        _atomic_write_bytes(repo_root / rel_path, content_bytes)
        files_written.append(rel_path)

    # Optional CREDITS.md upsert
    credits_updated = False
    credits_path_rel: str | None = None
    has_explicit_credits = any(
        x.strip() for x in (credits_author, credits_license, credits_source, credits_notes)
    )
    src_credits_file = source_dir / "CREDITS.md"
    raw_src_credits = ""
    if not has_explicit_credits and src_credits_file.is_file() and not src_credits_file.is_symlink():
        try:
            raw_src_credits = src_credits_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            raw_src_credits = ""

    if has_explicit_credits or raw_src_credits:
        credits_path_rel = _upsert_mascot_credits(
            repo_root,
            slug=clean_slug,
            formats=sorted(formats_used),
            author=credits_author,
            license_name=credits_license,
            source=credits_source,
            notes=credits_notes,
            raw_credits_md=raw_src_credits,
        )
        credits_updated = True

    installed_poses = sorted(poses_found)
    extra_scenes = [p for p in installed_poses if p not in REQUIRED_BASE_MASCOT_POSES]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "install-mascot",
        "mode": "source_dir",
        "slug": clean_slug,
        "target_dir": f"infografias/assets/mascots/{clean_slug}",
        "overwritten": overwritten,
        "installed_poses": installed_poses,
        "base_poses": list(REQUIRED_BASE_MASCOT_POSES),
        "extra_scenes": extra_scenes,
        "formats": sorted(formats_used),
        "files_written": files_written,
        "credits_updated": credits_updated,
        "credits_path": credits_path_rel,
    }


def _track_meta(repo_root: Path, syllabus: dict[str, Any] | None) -> dict[str, str]:
    track_path = repo_root / "track.yaml"
    raw = parse_simple_yaml(track_path) if track_path.is_file() else {}
    tech = str(raw.get("technology", "")).strip() or "Study Engine"
    slug = str(raw.get("technology_slug", "")).strip().lower()
    if not slug and syllabus:
        slug = str(syllabus.get("technology_slug", "")).strip().lower()
    ver = str(raw.get("target_version", "")).strip()
    if not ver and syllabus:
        ver = str(syllabus.get("verified_target_version", "")).strip()
    return {
        "technology": tech,
        "technology_slug": slug,
        "target_version": ver,
        "focus": str(raw.get("focus", "")).strip(),
    }


def _html_shell(
    *,
    title: str,
    body_class: str,
    css_href: str,
    nav_html: str,
    main_html: str,
    footer_left: str,
    footer_right: str,
) -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="es">\n'
        "<head>\n"
        '  <meta charset="UTF-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f"  <title>{_esc(title)}</title>\n"
        f'  <link rel="stylesheet" href="{_esc(css_href)}">\n'
        "</head>\n"
        f'<body class="{_esc(body_class)}">\n'
        '  <div class="page-shell">\n'
        f"    {nav_html}\n"
        f"    <main>\n{main_html}\n    </main>\n"
        '    <footer class="page-footer">\n'
        f"      <span>{_esc(footer_left)}</span>\n"
        f"      <span>{_esc(footer_right)}</span>\n"
        "    </footer>\n"
        "  </div>\n"
        "</body>\n"
        "</html>\n"
    )


def _subpage_nav(section_label: str) -> str:
    return (
        '<nav class="top-nav no-print" aria-label="Navegación principal">'
        '<div class="top-nav__links">'
        '<a class="top-nav__brand" href="../index.html">El Laberinto · Study Engine</a>'
        '<a class="top-nav__pill" href="../index.html">Volver al Álbum</a>'
        "</div>"
        f'<span class="badge badge--peach">{_esc(section_label)}</span>'
        "</nav>"
    )


def _render_code_box(language: str, title_es: str, snippet: str) -> str:
    if not snippet.strip():
        return ""
    return (
        '<div class="code-box">'
        '<div class="code-box__header">'
        f"<span>{_esc(title_es or 'Ejemplo práctico')}</span>"
        f'<span class="code-box__lang">{_esc(language or "code")}</span>'
        "</div>"
        f"<pre><code>{_esc(snippet.rstrip())}</code></pre>"
        "</div>"
    )


def detect_compact_mode(spec: dict[str, Any], sanitized_svg: str) -> str:
    """Deterministically choose 'compact' vs 'bento' layout for concept cards."""
    pref = str(spec.get("layout", "auto")).strip().lower()
    if pref in ("compact", "bento"):
        return pref
    key_points = spec.get("key_points") if isinstance(spec.get("key_points"), list) else []
    pitfalls = spec.get("pitfalls") if isinstance(spec.get("pitfalls"), list) else []
    comparisons = spec.get("comparison_rows") if isinstance(spec.get("comparison_rows"), list) else []
    code_obj = spec.get("code_example") if isinstance(spec.get("code_example"), dict) else {}
    snippet = str(code_obj.get("snippet", ""))
    code_lines = len(snippet.splitlines()) if snippet.strip() else 0

    if (
        len(key_points) <= 3
        and len(pitfalls) <= 2
        and not sanitized_svg
        and len(comparisons) == 0
        and code_lines <= 12
    ):
        return "compact"
    return "bento"


def cmd_render_concept(
    repo_root: Path,
    *,
    spec: dict[str, Any],
    today: date,
    rebuild_index: bool,
) -> dict[str, Any]:
    cid = str(spec.get("concept_id", "")).strip()
    if not KEBAB_RE.match(cid):
        raise InfographicError(
            f"concept_id inválido en especificación: {cid!r}.",
            code="invalid_concept_id",
        )

    try:
        synced = evaluate_rewards(repo_root, today=today, persist=True)
    except RewardsError as exc:
        raise InfographicError(exc.message_es, code=exc.code) from exc

    rewards = synced["rewards"]
    progress = load_progress(repo_root / "state" / "progreso.json")
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    track = _track_meta(repo_root, syllabus)

    c_state = progress["concepts"].get(cid)
    if not isinstance(c_state, dict) or c_state.get("status") != "mastered":
        raise InfographicError(
            f"El concepto '{cid}' aún no está en estado 'mastered'. "
            "Domínalo primero antes de compilar su carta coleccionable.",
            code="concept_not_mastered",
        )

    score = int(c_state.get("mastery_score", 0) or 0)
    card_entry = rewards["cards"].get(cid)
    if card_entry is None or (
        card_entry.get("status") == "draft_locked" and score < CARD_UNLOCK_MIN_MASTERY
    ):
        raise InfographicError(
            f"La carta de '{cid}' está en estado 'draft_locked' (mastery_score={score}% < 90%). "
            "Aprueba un repaso SRS independiente (scripts/srs.py review --quality 4 o 5) "
            "para recuperar ≥90% y desbloquear la infografía.",
            code="card_locked_draft",
        )

    c_meta = (syllabus or {}).get("concepts", {}).get(cid, {})
    title_es = str(spec.get("title_es") or c_meta.get("title") or card_entry.get("title_es") or cid)
    tagline_es = str(spec.get("tagline_es", "")).strip()
    mental_model_es = str(spec.get("mental_model_es", "")).strip()
    if not mental_model_es:
        raise InfographicError(
            "La especificación de carta requiere 'mental_model_es' en español.",
            code="missing_mental_model",
        )

    key_points = [p for p in (spec.get("key_points") or []) if isinstance(p, dict)]
    if not key_points:
        raise InfographicError(
            "La especificación de carta requiere al menos 1 elemento en 'key_points'.",
            code="missing_key_points",
        )
    pitfalls = [p for p in (spec.get("pitfalls") or []) if isinstance(p, dict)]
    comparison_rows = [r for r in (spec.get("comparison_rows") or []) if isinstance(r, dict)]
    code_obj = spec.get("code_example") if isinstance(spec.get("code_example"), dict) else {}
    code_lang = str(code_obj.get("language") or track["technology_slug"] or "code")
    code_title = str(code_obj.get("title_es") or "Ejemplo clave")
    code_snippet = str(code_obj.get("snippet") or "")
    quick_check_es = str(spec.get("quick_check_es") or "").strip()

    sanitized_svg = sanitize_svg_diagram(spec.get("diagram_svg"))
    layout_mode = detect_compact_mode(spec, sanitized_svg)

    mascot_href, resolved_pose = resolve_mascot_rel_path(
        repo_root,
        track["technology_slug"],
        spec.get("mascot_pose"),
        prefix="../",
    )
    mascot_caption = str(
        spec.get("mascot_caption_es")
        or f"Carta coleccionable · {title_es}"
    ).strip()

    level = str(c_meta.get("level") or card_entry.get("level") or "basic")
    level_es = LEVEL_LABELS_ES.get(level, level)
    module_id = str(c_meta.get("module_id") or card_entry.get("module_id") or "general")
    tech_label = f"{track['technology']} {track['target_version']}".strip()

    points_html = "".join(
        '<li class="point-item">'
        f'<span class="point-item__title">{_esc(p.get("title_es", "Punto clave"))}</span>'
        f'<span class="point-item__detail">{_esc(p.get("detail_es", ""))}</span>'
        "</li>"
        for p in key_points
    )

    pitfalls_html = "".join(
        '<li class="point-item point-item--pitfall">'
        f'<span class="point-item__title">{_esc(p.get("title_es", "Trampa común"))}</span>'
        f'<span class="point-item__detail">{_esc(p.get("detail_es", ""))}</span>'
        "</li>"
        for p in pitfalls
    )

    code_html = _render_code_box(code_lang, code_title, code_snippet)

    if layout_mode == "compact":
        # Compact illustrated postcard layout for short topics (zero sparse space)
        parts: list[str] = [
            '<section class="bento-grid">',
            '  <article class="bento-card bento-card--peach span-7">',
            '    <div class="badge-row">',
            f'      <span class="badge badge--peach">{_esc(tech_label)}</span>',
            f'      <span class="badge badge--green">Mastery {score}%</span>',
            f'      <span class="badge badge--mauve">{_esc(level_es)}</span>',
            '      <span class="badge badge--muted">Modo compacto</span>',
            "    </div>",
            f'    <h1 class="hero__title">{_esc(title_es)}</h1>',
            (f'    <p class="hero__subtitle">{_esc(tagline_es)}</p>' if tagline_es else ""),
            '    <div class="callout callout--peach">',
            '      <span class="callout__label">Modelo mental</span>',
            f"      {_esc(mental_model_es)}",
            "    </div>",
            "  </article>",
            '  <aside class="mascot-vignette span-5">',
            f'    <img src="{_esc(mascot_href)}" alt="{_esc(mascot_caption)}">',
            f'    <div class="speech-bubble">{_esc(mascot_caption)}</div>',
            f'    <span class="album-card__id">{_esc(cid)} · {_esc(module_id)}</span>',
            "  </aside>",
            '  <article class="bento-card span-6">',
            '    <p class="card-kicker">Ideas esenciales</p>',
            f'    <ul class="point-list">{points_html}</ul>',
            "  </article>",
            '  <article class="bento-card span-6">',
            '    <p class="card-kicker">Código destilado</p>',
            (code_html or '<p class="card-text">Refuerza este concepto aplicándolo en tu próximo reto.</p>'),
            (
                '<div class="callout callout--red">'
                '<span class="callout__label">Cuidado con esto</span>'
                f'<ul class="point-list">{pitfalls_html}</ul>'
                "</div>"
                if pitfalls_html
                else ""
            ),
            "  </article>",
        ]
        if quick_check_es:
            parts.append(
                '  <article class="bento-card bento-card--green span-12">'
                '    <p class="card-kicker card-kicker--green">Auto-chequeo rápido</p>'
                f'    <p class="card-text">{_esc(quick_check_es)}</p>'
                "  </article>"
            )
        parts.append("</section>")
        main_html = "\n".join(p for p in parts if p)
        body_class = "page-concept layout-compact"
    else:
        # Full bento-grid card layout
        wide_art_cls = " hero--wide-art" if _is_wide_mascot(repo_root, mascot_href, resolved_pose) else ""
        parts = [
            f'<header class="hero{wide_art_cls}">',
            "  <div>",
            '    <div class="badge-row">',
            f'      <span class="badge badge--peach">{_esc(tech_label)}</span>',
            f'      <span class="badge badge--green">Mastery {score}%</span>',
            f'      <span class="badge badge--mauve">Nivel {_esc(level_es)}</span>',
            "    </div>",
            f'    <h1 class="hero__title">{_esc(title_es)}</h1>',
            (f'    <p class="hero__subtitle">{_esc(tagline_es)}</p>' if tagline_es else ""),
            '    <div class="hero__meta">',
            f"      <span>ID: <code>{_esc(cid)}</code></span>",
            f"      <span>Módulo: <code>{_esc(module_id)}</code></span>",
            f"      <span>Compilada: {_esc(today.isoformat())}</span>",
            "    </div>",
            "  </div>",
            '  <div class="hero__art">',
            f'    <img src="{_esc(mascot_href)}" alt="{_esc(mascot_caption)}">',
            f'    <p class="hero__caption">{_esc(mascot_caption)}</p>',
            "  </div>",
            "</header>",
            '<section class="bento-grid">',
            '  <article class="bento-card bento-card--peach span-12">',
            '    <p class="card-kicker">Modelo mental</p>',
            f'    <p class="card-text">{_esc(mental_model_es)}</p>',
            "  </article>",
            f'  <article class="bento-card {"span-6" if code_html else "span-12"}">',
            '    <p class="card-kicker">Puntos clave</p>',
            f'    <ul class="point-list">{points_html}</ul>',
            "  </article>",
        ]
        if code_html:
            parts.extend(
                [
                    '  <article class="bento-card span-6">',
                    '    <p class="card-kicker">Ejemplo idiomático</p>',
                    f"    {code_html}",
                    "  </article>",
                ]
            )
        if sanitized_svg:
            parts.extend(
                [
                    '  <article class="bento-card bento-card--mauve span-12">',
                    '    <p class="card-kicker card-kicker--mauve">Diagrama visual</p>',
                    f'    <div class="diagram-frame">{sanitized_svg}</div>',
                    "  </article>",
                ]
            )
        if comparison_rows:
            rows_html = "".join(
                "<tr>"
                f"<td><strong>{_esc(r.get('aspect_es', ''))}</strong></td>"
                f"<td>{_esc(r.get('option_a_es', ''))}</td>"
                f"<td>{_esc(r.get('option_b_es', ''))}</td>"
                "</tr>"
                for r in comparison_rows
            )
            parts.extend(
                [
                    f'  <article class="bento-card {"span-7" if pitfalls_html else "span-12"}">',
                    '    <p class="card-kicker">Comparativa y criterio</p>',
                    '    <table class="data-table">',
                    "      <thead><tr><th>Aspecto</th><th>Opción A</th><th>Opción B</th></tr></thead>",
                    f"      <tbody>{rows_html}</tbody>",
                    "    </table>",
                    "  </article>",
                ]
            )
        if pitfalls_html:
            pit_span = "span-5" if comparison_rows else "span-12"
            parts.extend(
                [
                    f'  <article class="bento-card bento-card--red {pit_span}">',
                    '    <p class="card-kicker card-kicker--red">Trampas frecuentes</p>',
                    f'    <ul class="point-list">{pitfalls_html}</ul>',
                    "  </article>",
                ]
            )
        if quick_check_es:
            parts.extend(
                [
                    '  <article class="bento-card bento-card--green span-12">',
                    '    <p class="card-kicker card-kicker--green">Pregunta de retención</p>',
                    f'    <p class="card-text">{_esc(quick_check_es)}</p>',
                    "  </article>",
                ]
            )
        parts.append("</section>")
        main_html = "\n".join(p for p in parts if p)
        body_class = "page-concept layout-bento"

    html_out = _html_shell(
        title=f"{title_es} · Carta Coleccionable — Study Engine",
        body_class=body_class,
        css_href="../assets/theme.css",
        nav_html=_subpage_nav("Nivel 1 · Carta Coleccionable"),
        main_html=main_html,
        footer_left=f"Study Engine · {tech_label} · Carta {cid}",
        footer_right=f"Generado determinísticamente el {today.isoformat()}",
    )

    rel_out = f"infografias/conceptos/{cid}.html"
    _atomic_write_text(repo_root / rel_out, html_out)

    was_outdated = bool(card_entry.get("outdated", False))
    src_count, syl_hash = compute_concept_syllabus_fingerprint(c_meta)

    card_entry["status"] = "compiled"
    card_entry["compiled_at"] = today.isoformat()
    card_entry["html_path"] = rel_out
    card_entry["mascot_pose"] = resolved_pose
    card_entry["layout_mode"] = layout_mode
    card_entry["sources_count"] = src_count
    card_entry["syllabus_hash"] = syl_hash or None
    card_entry["outdated"] = False
    card_entry["outdated_reason_es"] = ""
    if not card_entry.get("unlocked_at"):
        card_entry["unlocked_at"] = today.isoformat()
    rewards["updated_at"] = today.isoformat()
    save_rewards(repo_root, rewards)

    index_path: str | None = None
    if rebuild_index:
        idx_res = cmd_render_index(repo_root, today=today)
        index_path = idx_res["output_path"]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "concept",
        "concept_id": cid,
        "layout_mode": layout_mode,
        "mascot_pose": resolved_pose,
        "mascot_href": mascot_href,
        "was_outdated": was_outdated,
        "sources_count": src_count,
        "syllabus_hash": syl_hash or None,
        "output_path": rel_out,
        "index_path": index_path,
    }


def cmd_render_cheatsheet(
    repo_root: Path,
    *,
    spec: dict[str, Any],
    today: date,
    rebuild_index: bool,
) -> dict[str, Any]:
    mid = str(spec.get("module_id", "")).strip()
    if not KEBAB_RE.match(mid):
        raise InfographicError(f"module_id inválido: {mid!r}.", code="invalid_module_id")

    try:
        synced = evaluate_rewards(repo_root, today=today, persist=True)
    except RewardsError as exc:
        raise InfographicError(exc.message_es, code=exc.code) from exc

    rewards = synced["rewards"]
    boss = rewards["boss_fights"].get(mid)
    if boss is None or boss.get("status") not in ("defeated", "cheat_sheet_compiled"):
        raise InfographicError(
            f"El Cheat Sheet del módulo '{mid}' está bloqueado hasta derrotar su Boss Fight "
            "(scripts/rewards.py record-boss --passed true).",
            code="boss_fight_required",
        )

    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    track = _track_meta(repo_root, syllabus)
    title_es = str(spec.get("title_es") or boss.get("title_es") or mid)
    subtitle_es = str(spec.get("subtitle_es") or "Hoja de Referencia Rápida — 1 página imprimible")
    sections = [s for s in (spec.get("sections") or []) if isinstance(s, dict)]
    if not sections:
        raise InfographicError(
            "La especificación de cheatsheet requiere al menos 1 bloque en 'sections'.",
            code="missing_sections",
        )
    gotchas = [str(g).strip() for g in (spec.get("gotchas_es") or []) if str(g).strip()]
    decision_matrix = [d for d in (spec.get("decision_matrix") or []) if isinstance(d, dict)]

    mascot_href, resolved_pose = resolve_mascot_rel_path(
        repo_root,
        track["technology_slug"],
        spec.get("mascot_pose") or "celebrate",
        prefix="../",
    )
    tech_label = f"{track['technology']} {track['target_version']}".strip()
    level_es = LEVEL_LABELS_ES.get(str(boss.get("level", "basic")), str(boss.get("level", "basic")))

    sec_cards: list[str] = []
    span_cls = "span-6" if len(sections) >= 2 else "span-12"
    for sec in sections:
        items_html: list[str] = []
        for item in sec.get("items") or []:
            if not isinstance(item, dict):
                continue
            code_part = (
                f"<pre><code>{_esc(str(item.get('code', '')).rstrip())}</code></pre>"
                if str(item.get("code", "")).strip()
                else ""
            )
            note_part = (
                f'<div class="cheat-item__note">{_esc(item.get("note_es", ""))}</div>'
                if str(item.get("note_es", "")).strip()
                else ""
            )
            items_html.append(
                '<div class="cheat-item">'
                f'<div class="cheat-item__label">{_esc(item.get("label_es", ""))}</div>'
                f"{code_part}{note_part}"
                "</div>"
            )
        sec_cards.append(
            f'<article class="bento-card {span_cls}">'
            f'<p class="card-kicker">{_esc(sec.get("title_es", "Referencia"))}</p>'
            f'{"".join(items_html)}'
            "</article>"
        )

    matrix_html = ""
    if decision_matrix:
        rows = "".join(
            "<tr>"
            f"<td><strong>{_esc(d.get('when_es', ''))}</strong></td>"
            f"<td>{_esc(d.get('use_es', ''))}</td>"
            f"<td>{_esc(d.get('avoid_es', ''))}</td>"
            "</tr>"
            for d in decision_matrix
        )
        matrix_html = (
            '<article class="bento-card bento-card--peach span-12">'
            '<p class="card-kicker">Matriz de decisión rápida</p>'
            '<table class="data-table">'
            "<thead><tr><th>Cuándo</th><th>Usa</th><th>Evita</th></tr></thead>"
            f"<tbody>{rows}</tbody>"
            "</table>"
            "</article>"
        )

    gotchas_html = ""
    if gotchas:
        items = "".join(
            f'<li class="point-item point-item--pitfall"><span class="point-item__detail">{_esc(g)}</span></li>'
            for g in gotchas
        )
        gotchas_html = (
            '<article class="bento-card bento-card--red span-12">'
            '<p class="card-kicker card-kicker--red">Checklist anti-errores del módulo</p>'
            f'<ul class="point-list">{items}</ul>'
            "</article>"
        )

    main_html = "\n".join(
        [
            '<header class="hero">',
            "  <div>",
            '    <div class="badge-row">',
            f'      <span class="badge badge--peach">{_esc(tech_label)}</span>',
            '      <span class="badge badge--green">Boss Fight Superado</span>',
            f'      <span class="badge badge--mauve">Nivel {_esc(level_es)}</span>',
            "    </div>",
            f'    <h1 class="hero__title">Cheat Sheet: {_esc(title_es)}</h1>',
            f'    <p class="hero__subtitle">{_esc(subtitle_es)}</p>',
            '    <div class="hero__meta">',
            f"      <span>Módulo: <code>{_esc(mid)}</code></span>",
            f"      <span>Jefe derrotado: {_esc(boss.get('defeated_at') or today.isoformat())}</span>",
            "    </div>",
            "  </div>",
            '  <div class="hero__art">',
            f'    <img src="{_esc(mascot_href)}" alt="Cheat Sheet {_esc(title_es)}">',
            '    <p class="hero__caption">1 página imprimible</p>',
            "  </div>",
            "</header>",
            '<section class="bento-grid">',
            *sec_cards,
            matrix_html,
            gotchas_html,
            "</section>",
        ]
    )

    html_out = _html_shell(
        title=f"Cheat Sheet: {title_es} — Study Engine",
        body_class="page-cheatsheet",
        css_href="../assets/theme.css",
        nav_html=_subpage_nav("Nivel 2 · Cheat Sheet de Módulo"),
        main_html=main_html,
        footer_left=f"Study Engine · {tech_label} · Hoja de Referencia Rápida ({mid})",
        footer_right=f"Imprimible A4 · {today.isoformat()}",
    )

    rel_out = f"infografias/cheatsheets/{mid}.html"
    _atomic_write_text(repo_root / rel_out, html_out)

    boss["status"] = "cheat_sheet_compiled"
    boss["cheat_sheet_path"] = rel_out
    boss["cheat_sheet_compiled_at"] = today.isoformat()
    rewards["updated_at"] = today.isoformat()
    save_rewards(repo_root, rewards)

    index_path: str | None = None
    if rebuild_index:
        index_path = cmd_render_index(repo_root, today=today)["output_path"]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "cheatsheet",
        "module_id": mid,
        "mascot_pose": resolved_pose,
        "output_path": rel_out,
        "index_path": index_path,
    }


def cmd_render_deep_dive(
    repo_root: Path,
    *,
    spec: dict[str, Any],
    today: date,
    rebuild_index: bool,
) -> dict[str, Any]:
    qid = str(spec.get("quest_id", "")).strip()
    if not KEBAB_RE.match(qid):
        raise InfographicError(f"quest_id inválido: {qid!r}.", code="invalid_quest_id")

    try:
        synced = evaluate_rewards(repo_root, today=today, persist=True)
    except RewardsError as exc:
        raise InfographicError(exc.message_es, code=exc.code) from exc

    rewards = synced["rewards"]
    room = rewards["secret_rooms"].get(qid)
    if room is None:
        raise InfographicError(
            f"La Sala Secreta '{qid}' aún está bloqueada. Desbloquea sus conceptos llave primero.",
            code="secret_room_locked",
        )

    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    track = _track_meta(repo_root, syllabus)
    title_es = str(spec.get("title_es") or room.get("title_es") or qid)
    subtitle_es = str(spec.get("subtitle_es") or "Deep Dive: Bajo el Capó")
    hook_es = str(spec.get("hook_es") or "").strip()
    sections = [s for s in (spec.get("under_the_hood_sections") or []) if isinstance(s, dict)]
    if not sections:
        raise InfographicError(
            "La especificación de deep-dive requiere 'under_the_hood_sections' no vacío.",
            code="missing_sections",
        )
    tradeoffs = [t for t in (spec.get("tradeoffs") or []) if isinstance(t, dict)]
    side_quest_pitch = str(spec.get("side_quest_pitch_es") or "").strip()
    sanitized_svg = sanitize_svg_diagram(spec.get("diagram_svg"))

    mascot_href, resolved_pose = resolve_mascot_rel_path(
        repo_root,
        track["technology_slug"],
        spec.get("mascot_pose") or "channels",
        prefix="../",
    )
    tech_label = f"{track['technology']} {track['target_version']}".strip()
    keys_badges = "".join(
        f'<span class="badge badge--green">Llave: {_esc(cid)}</span>'
        for cid in room.get("required_concepts", [])
    )

    sec_html: list[str] = []
    for idx, sec in enumerate(sections, start=1):
        code_part = _render_code_box(
            track["technology_slug"] or "code",
            str(sec.get("code_title_es") or f"Inspección #{idx}"),
            str(sec.get("code") or ""),
        )
        note_part = (
            f'<div class="callout callout--mauve">{_esc(sec.get("note_es", ""))}</div>'
            if str(sec.get("note_es", "")).strip()
            else ""
        )
        sec_html.append(
            '<article class="bento-card span-6">'
            f'<p class="card-kicker card-kicker--mauve">Mecanismo #{idx}</p>'
            f'<h2 class="card-title">{_esc(sec.get("title_es", ""))}</h2>'
            f'<p class="card-text">{_esc(sec.get("explanation_es", ""))}</p>'
            f"{code_part}{note_part}"
            "</article>"
        )

    diagram_block = (
        '<article class="bento-card bento-card--mauve span-12">'
        '<p class="card-kicker card-kicker--mauve">Anatomía interna (SVG)</p>'
        f'<div class="diagram-frame">{sanitized_svg}</div>'
        "</article>"
        if sanitized_svg
        else ""
    )

    tradeoff_block = ""
    if tradeoffs:
        rows = "".join(
            "<tr>"
            f"<td><strong>{_esc(t.get('decision_es', ''))}</strong></td>"
            f"<td>{_esc(t.get('pro_es', ''))}</td>"
            f"<td>{_esc(t.get('con_es', ''))}</td>"
            "</tr>"
            for t in tradeoffs
        )
        tradeoff_block = (
            '<article class="bento-card span-12">'
            '<p class="card-kicker">Trade-offs de ingeniería</p>'
            '<table class="data-table">'
            "<thead><tr><th>Decisión</th><th>Ventaja</th><th>Costo / Riesgo</th></tr></thead>"
            f"<tbody>{rows}</tbody>"
            "</table>"
            "</article>"
        )

    quest_block = (
        '<article class="bento-card bento-card--peach span-12">'
        '<p class="card-kicker">Side Quest práctica opcional</p>'
        f'<p class="card-text">{_esc(side_quest_pitch)}</p>'
        "</article>"
        if side_quest_pitch
        else ""
    )

    wide_cls = " hero--wide-art" if _is_wide_mascot(repo_root, mascot_href, resolved_pose) else ""
    main_html = "\n".join(
        [
            f'<header class="hero{wide_cls}">',
            "  <div>",
            '    <div class="badge-row">',
            '      <span class="badge badge--mauve">Sala Secreta · Bajo el Capó</span>',
            f'      <span class="badge badge--peach">{_esc(tech_label)}</span>',
            f"      {keys_badges}",
            "    </div>",
            f'    <h1 class="hero__title">{_esc(title_es)}</h1>',
            f'    <p class="hero__subtitle">{_esc(subtitle_es)}</p>',
            (f'    <div class="callout callout--mauve">{_esc(hook_es)}</div>' if hook_es else ""),
            "  </div>",
            '  <div class="hero__art">',
            f'    <img src="{_esc(mascot_href)}" alt="{_esc(title_es)}">',
            '    <p class="hero__caption">Deep Dive Desbloqueado</p>',
            "  </div>",
            "</header>",
            '<section class="bento-grid">',
            diagram_block,
            *sec_html,
            tradeoff_block,
            quest_block,
            "</section>",
        ]
    )

    html_out = _html_shell(
        title=f"Deep Dive: {title_es} — Study Engine",
        body_class="page-deep-dive",
        css_href="../assets/theme.css",
        nav_html=_subpage_nav("Nivel 3 · Sala Secreta / Deep Dive"),
        main_html=main_html,
        footer_left=f"Study Engine · {tech_label} · Sala Secreta {qid}",
        footer_right=f"Compilado el {today.isoformat()}",
    )

    rel_out = f"infografias/deep-dives/{qid}.html"
    _atomic_write_text(repo_root / rel_out, html_out)

    room["deep_dive_path"] = rel_out
    room["deep_dive_compiled_at"] = today.isoformat()
    if room["status"] != "completed":
        room["status"] = "deep_dive_compiled"
    rewards["updated_at"] = today.isoformat()
    save_rewards(repo_root, rewards)

    index_path: str | None = None
    if rebuild_index:
        index_path = cmd_render_index(repo_root, today=today)["output_path"]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "deep-dive",
        "quest_id": qid,
        "mascot_pose": resolved_pose,
        "output_path": rel_out,
        "index_path": index_path,
    }


def cmd_render_dossier(
    repo_root: Path,
    *,
    level: str,
    highlights: dict[str, Any] | None,
    today: date,
    rebuild_index: bool,
) -> dict[str, Any]:
    lvl = level.strip()
    if lvl not in VALID_LEVELS:
        raise InfographicError(f"Nivel inválido para dossier: {level!r}.", code="invalid_level")

    try:
        synced = evaluate_rewards(repo_root, today=today, persist=True)
    except RewardsError as exc:
        raise InfographicError(exc.message_es, code=exc.code) from exc

    rewards = synced["rewards"]
    dossier = rewards["level_dossiers"].get(lvl)
    if dossier is None:
        raise InfographicError(
            f"El Dossier Visual del nivel '{lvl}' aún está bloqueado. "
            "Completa los requisitos de cierre/ascenso del nivel primero.",
            code="dossier_locked",
        )

    progress = load_progress(repo_root / "state" / "progreso.json")
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    track = _track_meta(repo_root, syllabus)
    level_info = compute_level_progress(progress, syllabus)
    err_raw = load_error_patterns(repo_root / "state" / "error_patterns.json", allow_missing=True)
    err_summary = summarize_error_patterns(err_raw)

    lvl_es = LEVEL_LABELS_ES.get(lvl, lvl)
    tech_label = f"{track['technology']} {track['target_version']}".strip()
    mascot_href, resolved_pose = resolve_mascot_rel_path(
        repo_root,
        track["technology_slug"],
        (highlights or {}).get("mascot_pose") or "celebrate",
        prefix="../",
    )

    lvl_stat = level_info["levels"][lvl]
    streak = progress["streak"]
    projects_completed = [
        p for p in progress.get("projects", [])
        if isinstance(p, dict) and p.get("status") == "completed"
    ]
    resolved_patterns = [p for p in err_summary["patterns"] if p.get("status") == "resolved"]
    improving_patterns = [p for p in err_summary["patterns"] if p.get("status") == "improving"]

    # Concepts mastered in this level
    lvl_concepts: list[str] = []
    for c in ordered_syllabus_concepts(syllabus):
        if str(c.get("level", "")) != lvl:
            continue
        cid = str(c["id"])
        c_state = progress["concepts"].get(cid, {})
        if c_state.get("status") != "mastered":
            continue
        card_info = rewards["cards"].get(cid, {})
        title_c = str(c.get("title") or cid)
        score_c = int(c_state.get("mastery_score", 0) or 0)
        feyn_c = "Feynman ✓" if c_state.get("feynman_passed") else "Feynman pendiente"
        if card_info.get("status") == "compiled" and card_info.get("html_path"):
            link_html = f'<a href="../conceptos/{_esc(cid)}.html">{_esc(title_c)}</a>'
        else:
            link_html = _esc(title_c)
        lvl_concepts.append(
            '<li class="point-item point-item--green">'
            f'<span class="point-item__title">{link_html}</span>'
            f'<span class="point-item__detail"><code>{_esc(cid)}</code> · Mastery {score_c}% · {feyn_c}</span>'
            "</li>"
        )

    # Projects table
    if projects_completed:
        proj_rows = "".join(
            "<tr>"
            f"<td><code>{_esc(p.get('id', ''))}</code></td>"
            f"<td>{_esc(p.get('type', ''))}</td>"
            f"<td>{_esc(p.get('level', ''))}</td>"
            f"<td><code>{_esc(p.get('path', ''))}</code></td>"
            f"<td>{_esc(p.get('completed_at') or '—')}</td>"
            "</tr>"
            for p in projects_completed
        )
        proj_html = (
            '<table class="data-table">'
            "<thead><tr><th>ID</th><th>Tipo</th><th>Nivel</th><th>Ruta</th><th>Fecha</th></tr></thead>"
            f"<tbody>{proj_rows}</tbody>"
            "</table>"
        )
    else:
        proj_html = '<p class="card-text">Sin proyectos cerrados registrados todavía.</p>'

    # Overcome anti-patterns
    overcome = [*resolved_patterns, *improving_patterns]
    if overcome:
        pat_items = "".join(
            f'<li class="point-item {"point-item--green" if p.get("status") == "resolved" else "point-item--mauve"}">'
            f'<span class="point-item__title"><code>{_esc(p.get("id", ""))}</code> · {_esc("Resuelto" if p.get("status") == "resolved" else "Mejorando")}</span>'
            f'<span class="point-item__detail">{_esc(p.get("description_es", ""))} (detectado {int(p.get("occurrences", 0))}x)</span>'
            "</li>"
            for p in overcome
        )
        patterns_html = f'<ul class="point-list">{pat_items}</ul>'
    else:
        patterns_html = (
            '<p class="card-text">Aún no se han registrado anti-patrones superados en '
            "<code>state/error_patterns.json</code>.</p>"
        )

    # Interview card
    iv = rewards["interviews"].get(lvl, {})
    if iv.get("attempts", 0) > 0:
        iv_badge = (
            f'Aprobada ({iv.get("best_score", 0)}/{iv.get("max_score", 5)})'
            if iv.get("passed")
            else f'En progreso ({iv.get("best_score", 0)}/{iv.get("max_score", 5)})'
        )
        iv_html = (
            f'<p class="card-text"><strong>Estado:</strong> {_esc(iv_badge)} · '
            f'Intentos: {int(iv.get("attempts", 0))}</p>'
            f'<p class="card-text">{_esc(iv.get("summary_es", ""))}</p>'
        )
    else:
        iv_html = (
            '<p class="card-text">Simulación de Entrevista Técnica desbloqueada (5 preguntas de criterio real). '
            "Ejecuta <code>/labyrinth interview "
            f"{_esc(lvl)}</code> para completarla.</p>"
        )

    quote_es = str((highlights or {}).get("quote_es") or "").strip()
    quote_block = (
        f'<div class="callout callout--green"><span class="callout__label">Reflexión de hito</span>{_esc(quote_es)}</div>'
        if quote_es
        else ""
    )

    compiled_cards_lvl = sum(
        1 for c in rewards["cards"].values()
        if c.get("level") == lvl and c.get("status") == "compiled"
    )

    main_html = "\n".join(
        [
            '<header class="hero">',
            "  <div>",
            '    <div class="badge-row">',
            '      <span class="badge badge--green">Nivel 4 · Dossier de Ascenso</span>',
            f'      <span class="badge badge--peach">{_esc(tech_label)}</span>',
            f'      <span class="badge badge--mauve">Nivel {_esc(lvl_es)}</span>',
            "    </div>",
            f'    <h1 class="hero__title">Dossier Visual — Nivel {_esc(lvl_es)}</h1>',
            f'    <p class="hero__subtitle">Resumen verificable de dominio, proyectos reales y evolución técnica en {_esc(track["technology"])}.</p>',
            f"    {quote_block}",
            "  </div>",
            '  <div class="hero__art">',
            f'    <img src="{_esc(mascot_href)}" alt="Celebración nivel {_esc(lvl_es)}">',
            f'    <p class="hero__caption">Bloque {_esc(lvl_es)} completado</p>',
            "  </div>",
            "</header>",
            '<section class="bento-grid">',
            '  <article class="bento-card bento-card--peach span-12">',
            '    <p class="card-kicker">Métricas verificadas del hito</p>',
            '    <div class="metric-grid">',
            f'      <div class="metric-tile"><span class="metric-tile__value metric-tile__value--green">{lvl_stat["mastered"]}/{lvl_stat["total"]}</span><span class="metric-tile__label">Conceptos dominados ({lvl_stat["pct"]}%)</span></div>',
            f'      <div class="metric-tile"><span class="metric-tile__value">{int(streak.get("best_days", 0) or 0)}d</span><span class="metric-tile__label">Mejor racha (actual: {int(streak.get("current_days", 0) or 0)}d)</span></div>',
            f'      <div class="metric-tile"><span class="metric-tile__value metric-tile__value--mauve">{len(projects_completed)}</span><span class="metric-tile__label">Proyectos completados</span></div>',
            f'      <div class="metric-tile"><span class="metric-tile__value metric-tile__value--green">{len(resolved_patterns)}</span><span class="metric-tile__label">Anti-patrones resueltos</span></div>',
            f'      <div class="metric-tile"><span class="metric-tile__value">{compiled_cards_lvl}</span><span class="metric-tile__label">Cartas compiladas del nivel</span></div>',
            "    </div>",
            "  </article>",
            '  <article class="bento-card span-6">',
            f'    <p class="card-kicker card-kicker--green">Conceptos dominados ({len(lvl_concepts)})</p>',
            f'    <ul class="point-list">{"".join(lvl_concepts) or "<li class=\'point-item\'><span class=\'point-item__detail\'>Sin conceptos registrados en este nivel.</span></li>"}</ul>',
            "  </article>",
            '  <article class="bento-card span-6">',
            '    <p class="card-kicker card-kicker--mauve">Anti-patrones superados</p>',
            f"    {patterns_html}",
            "  </article>",
            '  <article class="bento-card span-7">',
            '    <p class="card-kicker">Proyectos completados</p>',
            f"    {proj_html}",
            "  </article>",
            '  <article class="bento-card bento-card--green span-5">',
            '    <p class="card-kicker card-kicker--green">Simulación de Entrevista Técnica</p>',
            f"    {iv_html}",
            "  </article>",
            "</section>",
        ]
    )

    html_out = _html_shell(
        title=f"Dossier Visual — Nivel {lvl_es} · Study Engine",
        body_class="page-dossier",
        css_href="../assets/theme.css",
        nav_html=_subpage_nav(f"Nivel 4 · Dossier {lvl_es}"),
        main_html=main_html,
        footer_left=f"Study Engine · {tech_label} · Dossier {lvl}",
        footer_right=f"Emitido el {today.isoformat()}",
    )

    rel_out = f"infografias/dossiers/nivel-{lvl}.html"
    _atomic_write_text(repo_root / rel_out, html_out)

    dossier["status"] = "compiled"
    dossier["compiled_at"] = today.isoformat()
    dossier["html_path"] = rel_out
    rewards["updated_at"] = today.isoformat()
    save_rewards(repo_root, rewards)

    index_path: str | None = None
    if rebuild_index:
        index_path = cmd_render_index(repo_root, today=today)["output_path"]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "dossier",
        "level": lvl,
        "mascot_pose": resolved_pose,
        "output_path": rel_out,
        "index_path": index_path,
    }


def cmd_render_index(repo_root: Path, *, today: date) -> dict[str, Any]:
    try:
        synced = evaluate_rewards(repo_root, today=today, persist=True)
    except RewardsError as exc:
        raise InfographicError(exc.message_es, code=exc.code) from exc

    rewards = synced["rewards"]
    summary = synced["summary"]
    locked_secrets = synced["locked_secret_rooms"]
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    track = _track_meta(repo_root, syllabus)
    tech_label = f"{track['technology']} {track['target_version']}".strip()

    mascot_href, _ = resolve_mascot_rel_path(
        repo_root, track["technology_slug"], "professor", prefix=""
    )
    total_cards = max(1, summary["cards_total_syllabus"])
    unlock_pct = min(100, (summary["cards_unlocked_total"] * 100) // total_cards)

    # --- Section 1: Concept Cards (compiled, unlocked, draft_locked, locked syllabus concepts) ---
    cards_map = rewards["cards"]
    ordered = ordered_syllabus_concepts(syllabus)
    seen_cids: set[str] = set()
    card_tiles: list[str] = []

    def _build_card_tile(cid: str, title_es: str, level: str, module_id: str) -> str:
        c_info = cards_map.get(cid)
        lvl_es = LEVEL_LABELS_ES.get(level, level)
        if c_info and c_info.get("status") == "compiled" and c_info.get("html_path"):
            thumb_href, _ = resolve_mascot_rel_path(
                repo_root, track["technology_slug"], c_info.get("mascot_pose") or "professor", prefix=""
            )
            is_outdated = bool(c_info.get("outdated", False))
            card_cls = (
                "album-card album-card--compiled album-card--outdated"
                if is_outdated
                else "album-card album-card--compiled"
            )
            outdated_badge = (
                ' <span class="badge badge--yellow">Desactualizada · Recompilar</span>'
                if is_outdated
                else ""
            )
            footer_left = (
                "<span>Recompila en <code>/labyrinth</code> (nuevas fuentes)</span>"
                if is_outdated
                else f'<span>Modo: {_esc(c_info.get("layout_mode") or "bento")}</span>'
            )
            return (
                f'<article class="{card_cls}">'
                '<div class="album-card__top">'
                "<div>"
                f'<span class="badge badge--green">Mastery {int(c_info.get("mastery_score", 100))}%</span>'
                f"{outdated_badge}"
                f'<h3 class="album-card__title">{_esc(title_es)}</h3>'
                f'<span class="album-card__id">{_esc(cid)} · {_esc(lvl_es)}</span>'
                "</div>"
                f'<img class="album-card__thumb" src="{_esc(thumb_href)}" alt="{_esc(title_es)}">'
                "</div>"
                '<div class="album-card__footer">'
                f"{footer_left}"
                f'<a class="btn-link" href="conceptos/{_esc(cid)}.html">Abrir carta</a>'
                "</div>"
                "</article>"
            )
        if c_info and c_info.get("status") == "unlocked":
            return (
                '<article class="album-card album-card--unlocked">'
                "<div>"
                f'<span class="badge badge--peach">Desbloqueada ({int(c_info.get("mastery_score", 100))}%)</span>'
                f'<h3 class="album-card__title">{_esc(title_es)}</h3>'
                f'<span class="album-card__id">{_esc(cid)} · {_esc(lvl_es)}</span>'
                "</div>"
                '<div class="album-card__footer">'
                "<span>Lista para compilar con <code>/labyrinth</code></span>"
                "</div>"
                "</article>"
            )
        if c_info and c_info.get("status") == "draft_locked":
            return (
                '<article class="album-card album-card--draft">'
                "<div>"
                f'<span class="badge badge--yellow">Borrador bloqueado ({int(c_info.get("mastery_score", 0))}%)</span>'
                f'<h3 class="album-card__title">{_esc(title_es)}</h3>'
                f'<span class="album-card__id">{_esc(cid)} · {_esc(lvl_es)}</span>'
                "</div>"
                '<div class="album-card__footer">'
                "<span>Recupera ≥90% en un repaso SRS independiente</span>"
                "</div>"
                "</article>"
            )
        return (
            '<article class="album-card album-card--locked">'
            "<div>"
            '<span class="badge badge--muted">Bloqueada</span>'
            f'<h3 class="album-card__title">{_esc(title_es)}</h3>'
            f'<span class="album-card__id">{_esc(cid)} · {_esc(module_id or lvl_es)}</span>'
            "</div>"
            '<div class="album-card__footer">'
            "<span>Domina este concepto con ≥90% para desbloquear</span>"
            "</div>"
            "</article>"
        )

    for c in ordered:
        cid = str(c["id"])
        seen_cids.add(cid)
        card_tiles.append(
            _build_card_tile(
                cid,
                str(c.get("title") or cid),
                str(c.get("level") or "basic"),
                str(c.get("module_id") or ""),
            )
        )
    for cid, c_info in sorted(cards_map.items()):
        if cid in seen_cids:
            continue
        card_tiles.append(
            _build_card_tile(
                cid,
                str(c_info.get("title_es") or cid),
                str(c_info.get("level") or "basic"),
                str(c_info.get("module_id") or ""),
            )
        )

    # --- Section 2: Boss Fights & Cheat Sheets ---
    boss_tiles: list[str] = []
    for mid, b in sorted(rewards["boss_fights"].items()):
        st = b.get("status")
        if st == "cheat_sheet_compiled" and b.get("cheat_sheet_path"):
            badge = '<span class="badge badge--green">Cheat Sheet Compilado</span>'
            action = f'<a class="btn-link" href="cheatsheets/{_esc(mid)}.html">Abrir Cheat Sheet</a>'
            cls = "album-card--compiled"
        elif st == "defeated":
            badge = '<span class="badge badge--peach">Jefe Derrotado</span>'
            action = "<span>Compila el Cheat Sheet en <code>/labyrinth</code></span>"
            cls = "album-card--unlocked"
        else:
            badge = '<span class="badge badge--yellow">Sala de Jefe Abierta</span>'
            action = "<span>Lanza el Boss Fight en <code>/labyrinth</code></span>"
            cls = "album-card--draft"
        boss_tiles.append(
            f'<article class="album-card {cls}">'
            "<div>"
            f"{badge}"
            f'<h3 class="album-card__title">{_esc(b.get("title_es") or mid)}</h3>'
            f'<span class="album-card__id">{_esc(mid)}</span>'
            "</div>"
            f'<div class="album-card__footer">{action}</div>'
            "</article>"
        )

    # --- Section 3: Secret Rooms & Deep Dives ---
    secret_tiles: list[str] = []
    for qid, r in sorted(rewards["secret_rooms"].items()):
        has_dd = bool(r.get("deep_dive_path")) and r.get("status") in ("deep_dive_compiled", "completed")
        sq_st = r.get("side_quest_status", "available")
        badge = (
            '<span class="badge badge--green">Sala Completada</span>'
            if r.get("status") == "completed"
            else '<span class="badge badge--mauve">Sala Secreta Abierta</span>'
        )
        action = (
            f'<a class="btn-link" href="deep-dives/{_esc(qid)}.html">Abrir Deep Dive</a>'
            if has_dd
            else "<span>Compila Deep Dive en <code>/labyrinth</code></span>"
        )
        secret_tiles.append(
            f'<article class="album-card {"album-card--compiled" if has_dd else "album-card--unlocked"}">'
            "<div>"
            f"{badge}"
            f'<h3 class="album-card__title">{_esc(r.get("title_es") or qid)}</h3>'
            f'<span class="album-card__id">{_esc(qid)} · Side Quest: {_esc(sq_st)}</span>'
            "</div>"
            f'<div class="album-card__footer">{action}</div>'
            "</article>"
        )
    for lr in locked_secrets:
        secret_tiles.append(
            '<article class="album-card album-card--locked">'
            "<div>"
            '<span class="badge badge--muted">Sala Secreta Bloqueada</span>'
            f'<h3 class="album-card__title">{_esc(lr["title_es"])}</h3>'
            f'<span class="album-card__id">Llaves: {lr["unlocked_keys_count"]}/{lr["required_count"]}</span>'
            "</div>"
            f'<div class="album-card__footer"><span>{_esc(lr["teaser_es"] or "Combina conceptos clave para abrir esta sala.")}</span></div>'
            "</article>"
        )

    # --- Section 4: Level Dossiers & Interviews ---
    dossier_tiles: list[str] = []
    for lvl in VALID_LEVELS:
        lvl_es = LEVEL_LABELS_ES[lvl]
        d = rewards["level_dossiers"].get(lvl)
        iv = rewards["interviews"].get(lvl)
        if d:
            iv_note = (
                f"Entrevista: {iv['best_score']}/{iv['max_score']} ✓"
                if iv and iv.get("passed")
                else "Entrevista disponible"
            )
            if d.get("status") == "compiled" and d.get("html_path"):
                badge = f'<span class="badge badge--green">Dossier {lvl_es}</span>'
                action = f'<a class="btn-link" href="dossiers/nivel-{_esc(lvl)}.html">Abrir Dossier</a>'
                cls = "album-card--compiled"
            else:
                badge = f'<span class="badge badge--peach">Dossier {lvl_es} Listo</span>'
                action = f"<span>Compila con <code>/labyrinth dossier {lvl}</code></span>"
                cls = "album-card--unlocked"
            dossier_tiles.append(
                f'<article class="album-card {cls}">'
                "<div>"
                f"{badge}"
                f'<h3 class="album-card__title">Nivel {_esc(lvl_es)}</h3>'
                f'<span class="album-card__id">{_esc(iv_note)}</span>'
                "</div>"
                f'<div class="album-card__footer">{action}</div>'
                "</article>"
            )
        else:
            dossier_tiles.append(
                '<article class="album-card album-card--locked">'
                "<div>"
                '<span class="badge badge--muted">Bloqueado</span>'
                f'<h3 class="album-card__title">Dossier &amp; Entrevista — Nivel {_esc(lvl_es)}</h3>'
                f'<span class="album-card__id">Se abre al cerrar el nivel {_esc(lvl_es)}</span>'
                "</div>"
                '<div class="album-card__footer"><span>Completa dominio, proyecto y Feynman</span></div>'
                "</article>"
            )

    nav_html = (
        '<nav class="top-nav no-print" aria-label="Secciones del Álbum">'
        '<div class="top-nav__links">'
        '<span class="top-nav__brand">El Laberinto · Álbum Coleccionable</span>'
        '<a class="top-nav__pill" href="#cartas">Cartas</a>'
        '<a class="top-nav__pill" href="#jefes">Jefes &amp; Cheat Sheets</a>'
        '<a class="top-nav__pill" href="#secretas">Salas Secretas</a>'
        '<a class="top-nav__pill" href="#dossiers">Dossiers &amp; Entrevistas</a>'
        "</div>"
        f'<span class="badge badge--peach">{_esc(tech_label)}</span>'
        "</nav>"
    )

    main_html = "\n".join(
        [
            '<header class="hero">',
            "  <div>",
            '    <div class="badge-row">',
            '      <span class="badge badge--peach">Study Engine · Fase 5</span>',
            f'      <span class="badge badge--mauve">Nivel actual: {_esc(LEVEL_LABELS_ES.get(synced["current_level"], synced["current_level"]))}</span>',
            "    </div>",
            f'    <h1 class="hero__title">Álbum del Laberinto — {_esc(track["technology"])}</h1>',
            '    <p class="hero__subtitle">Colecciona cartas visuales al dominar conceptos con ≥90%, derrota Boss Fights de módulo y desbloquea Deep Dives.</p>',
            f'    <div class="progress-track"><div class="progress-fill" style="width: {unlock_pct}%"></div></div>',
            '    <div class="hero__meta" style="margin-top: 10px;">',
            f"      <span>Cartas desbloqueadas: <strong>{summary['cards_unlocked_total']}/{summary['cards_total_syllabus']}</strong> ({summary['cards_compiled']} compiladas)</span>",
            f"      <span>Borradores bloqueados: <strong>{summary['cards_draft_locked']}</strong></span>",
            f"      <span>Actualizado: {_esc(today.isoformat())}</span>",
            "    </div>",
            "  </div>",
            '  <div class="hero__art">',
            f'    <img src="{_esc(mascot_href)}" alt="Mascota {_esc(track["technology"])}">',
            '    <p class="hero__caption">Usa /labyrinth en agy</p>',
            "  </div>",
            "</header>",
            '<div class="metric-grid">',
            f'  <div class="metric-tile"><span class="metric-tile__value">{summary["cards_compiled"]}/{summary["cards_total_syllabus"]}</span><span class="metric-tile__label">Cartas compiladas</span></div>',
            f'  <div class="metric-tile"><span class="metric-tile__value metric-tile__value--yellow">{summary["cards_draft_locked"]}</span><span class="metric-tile__label">Borradores (&lt;90%)</span></div>',
            f'  <div class="metric-tile"><span class="metric-tile__value metric-tile__value--green">{summary["boss_defeated"]}/{summary["boss_total_modules"]}</span><span class="metric-tile__label">Boss Fights / {summary["cheatsheets_compiled"]} Cheat Sheets</span></div>',
            f'  <div class="metric-tile"><span class="metric-tile__value metric-tile__value--mauve">{summary["secret_rooms_unlocked"]}/{summary["secret_rooms_total"]}</span><span class="metric-tile__label">Salas Secretas abiertas</span></div>',
            f'  <div class="metric-tile"><span class="metric-tile__value metric-tile__value--green">{summary["dossiers_compiled"]}/{summary["dossiers_unlocked"]}</span><span class="metric-tile__label">Dossiers / {summary["interviews_passed"]} Entrevistas ✓</span></div>',
            "</div>",
            '<section id="cartas">',
            '  <div class="section-header"><h2>Nivel 1 · Cartas Coleccionables</h2>'
            f'<span class="section-header__meta">{summary["cards_compiled"]} compiladas · {summary["cards_pending_compile"]} listas · {summary["cards_draft_locked"]} borrador'
            + (
                f' · {summary["cards_outdated"]} desactualizada(s)'
                if summary.get("cards_outdated", 0) > 0
                else ""
            )
            + "</span></div>",
            f'  <div class="album-grid">{"".join(card_tiles) or "<p class=\'card-text\'>Ejecuta /ingest-books y domina tu primer concepto para empezar tu colección.</p>"}</div>',
            "</section>",
            '<section id="jefes">',
            '  <div class="section-header"><h2>Nivel 2 · Salas de Jefe y Cheat Sheets</h2>'
            f'<span class="section-header__meta">{summary["boss_defeated"]} jefes derrotados · {summary["cheatsheets_compiled"]} hojas imprimibles</span></div>',
            f'  <div class="album-grid">{"".join(boss_tiles) or "<p class=\'card-text\'>Domina el 100% de un módulo para abrir su Sala de Jefe.</p>"}</div>',
            "</section>",
            '<section id="secretas">',
            '  <div class="section-header"><h2>Nivel 3 · Salas Secretas y Deep Dives</h2>'
            f'<span class="section-header__meta">{summary["secret_rooms_unlocked"]} abiertas · {summary["deep_dives_compiled"]} Deep Dives compilados</span></div>',
            f'  <div class="album-grid">{"".join(secret_tiles) or "<p class=\'card-text\'>Las salas secretas aparecerán al cargar el temario del track.</p>"}</div>',
            "</section>",
            '<section id="dossiers">',
            '  <div class="section-header"><h2>Nivel 4 · Dossiers Visuales y Entrevistas Técnicas</h2>'
            f'<span class="section-header__meta">{summary["dossiers_compiled"]} dossiers · {summary["interviews_passed"]} entrevistas aprobadas</span></div>',
            f'  <div class="album-grid">{"".join(dossier_tiles)}</div>',
            "</section>",
        ]
    )

    html_out = _html_shell(
        title=f"Álbum del Laberinto — {track['technology']} · Study Engine",
        body_class="page-album",
        css_href="assets/theme.css",
        nav_html=nav_html,
        main_html=main_html,
        footer_left=f"Study Engine · {tech_label} · Álbum 100% offline",
        footer_right=f"Sincronizado el {today.isoformat()}",
    )

    rel_out = "infografias/index.html"
    _atomic_write_text(repo_root / rel_out, html_out)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "index",
        "output_path": rel_out,
        "summary": summary,
    }


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--repo-root",
        type=Path,
        default=argparse.SUPPRESS,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    parser = argparse.ArgumentParser(
        description="Compilador HTML determinista Catppuccin Mocha Peach de Study Engine (Fase 5)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_concept = sub.add_parser("concept", parents=[common], help="Compila una carta coleccionable de concepto.")
    p_concept.add_argument("--input", required=True, help="JSON de especificación o '-' para stdin.")
    p_concept.add_argument("--date", default=None)
    p_concept.add_argument("--no-index", action="store_true")
    p_concept.add_argument("--json", action="store_true", dest="as_json")

    p_cs = sub.add_parser("cheatsheet", parents=[common], help="Compila un Cheat Sheet imprimible de 1 página.")
    p_cs.add_argument("--input", required=True, help="JSON de especificación o '-' para stdin.")
    p_cs.add_argument("--date", default=None)
    p_cs.add_argument("--no-index", action="store_true")
    p_cs.add_argument("--json", action="store_true", dest="as_json")

    p_dd = sub.add_parser("deep-dive", parents=[common], help="Compila un Deep Dive 'Bajo el Capó' de Sala Secreta.")
    p_dd.add_argument("--input", required=True, help="JSON de especificación o '-' para stdin.")
    p_dd.add_argument("--date", default=None)
    p_dd.add_argument("--no-index", action="store_true")
    p_dd.add_argument("--json", action="store_true", dest="as_json")

    p_dos = sub.add_parser("dossier", parents=[common], help="Compila el Dossier Visual de un nivel cerrado.")
    p_dos.add_argument("--level", required=True, choices=VALID_LEVELS)
    p_dos.add_argument("--input", default=None, help="JSON opcional con quote_es y mascot_pose.")
    p_dos.add_argument("--date", default=None)
    p_dos.add_argument("--no-index", action="store_true")
    p_dos.add_argument("--json", action="store_true", dest="as_json")

    p_idx = sub.add_parser("index", parents=[common], help="Compila el álbum coleccionable infografias/index.html.")
    p_idx.add_argument("--date", default=None)
    p_idx.add_argument("--json", action="store_true", dest="as_json")

    p_mascot = sub.add_parser(
        "install-mascot",
        parents=[common],
        help="Valida e instala atómicamente un pack de mascota (JSON SVG con --input o carpeta local .webp/.png/.svg con --source-dir).",
    )
    p_mascot.add_argument("--slug", required=True, help="Slug de tecnología en kebab-case (prohibido 'generic').")
    mascot_src_group = p_mascot.add_mutually_exclusive_group(required=True)
    mascot_src_group.add_argument("--input", default=None, help="JSON con poses SVG (o '-' para stdin).")
    mascot_src_group.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Carpeta local con imágenes .webp/.png/.svg (validación de magic bytes en stdlib).",
    )
    p_mascot.add_argument(
        "--max-bytes",
        type=int,
        default=DEFAULT_MAX_MASCOT_BYTES,
        help=f"Límite máximo por archivo en bytes para --source-dir (por defecto {DEFAULT_MAX_MASCOT_BYTES}).",
    )
    p_mascot.add_argument("--credits-author", default="", help="Autor/creador opcional para registrar en CREDITS.md.")
    p_mascot.add_argument("--credits-license", default="", help="Licencia opcional para registrar en CREDITS.md.")
    p_mascot.add_argument("--credits-source", default="", help="URL u origen opcional para registrar en CREDITS.md.")
    p_mascot.add_argument("--credits-notes", default="", help="Notas opcionales para registrar en CREDITS.md.")
    p_mascot.add_argument("--force", action="store_true", help="Permite actualizar/sobrescribir un pack existente.")
    p_mascot.add_argument("--json", action="store_true", dest="as_json")

    return parser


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
        today = _parse_iso_date(getattr(args, "date", None))
        if args.command == "concept":
            spec = _load_json_spec(args.input)
            result = cmd_render_concept(
                repo_root, spec=spec, today=today, rebuild_index=not args.no_index
            )
        elif args.command == "cheatsheet":
            spec = _load_json_spec(args.input)
            result = cmd_render_cheatsheet(
                repo_root, spec=spec, today=today, rebuild_index=not args.no_index
            )
        elif args.command == "deep-dive":
            spec = _load_json_spec(args.input)
            result = cmd_render_deep_dive(
                repo_root, spec=spec, today=today, rebuild_index=not args.no_index
            )
        elif args.command == "dossier":
            highlights = _load_json_spec(args.input) if args.input else None
            result = cmd_render_dossier(
                repo_root,
                level=args.level,
                highlights=highlights,
                today=today,
                rebuild_index=not args.no_index,
            )
        elif args.command == "index":
            result = cmd_render_index(repo_root, today=today)
        elif args.command == "install-mascot":
            if args.source_dir is not None:
                result = cmd_install_mascot_from_dir(
                    repo_root,
                    slug=args.slug,
                    source_dir=args.source_dir.resolve(),
                    force=bool(args.force),
                    max_bytes=int(args.max_bytes),
                    credits_author=str(args.credits_author or ""),
                    credits_license=str(args.credits_license or ""),
                    credits_source=str(args.credits_source or ""),
                    credits_notes=str(args.credits_notes or ""),
                )
            else:
                spec = _load_json_spec(args.input)
                result = cmd_install_mascot(
                    repo_root,
                    slug=args.slug,
                    spec=spec,
                    force=bool(args.force),
                )
        else:  # pragma: no cover
            raise InfographicError(f"Subcomando no soportado: {args.command}", code="unknown_command")
    except InfographicError as exc:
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
    elif result.get("action") == "install-mascot":
        sys.stdout.write(
            f"[OK] Mascota '{result['slug']}' instalada en {result['target_dir']} "
            f"({len(result['files_written'])} archivo(s), poses: {', '.join(result['installed_poses'])}).\n"
        )
    else:
        sys.stdout.write(
            f"[OK] Infografía ({result['action']}) compilada en {result['output_path']}\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
