#!/usr/bin/env python3
"""Deterministic repository, schema, security, plugin manifest, and clean-template validator (Phase 4).

Designed for both local pre-release verification and GitHub Actions CI without
any third-party Python dependencies (Python 3.9+ stdlib only):
1. Frozen JSON schemas (`state/progreso.json`, `state/error_patterns.json`).
2. Frozen YAML schemas (`track.yaml`, `adapters/*.yaml`, `official_sources.yaml`).
3. Demo book (`examples/demo-book/`) & templates (`docs/templates/RETRO.md`).
4. `.agents/` plugin manifest (`plugin.json`, `logo`, `hooks.json`, `mcp_config.json`),
   skill frontmatter (`skills/*/SKILL.md`), and subagent tool allowlist (`agents/*.md`).
5. Security guardrails (`.gitignore` copyright shield + 5/5 `guard_workspace.py` probes).
6. Optional `--check-clean-template` invariant for the GitHub Template Repository.
7. Optional `--run-agy-validate` invoking `agy plugin validate --strict --json .agents`.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_books_format import CHAPTER_FILE_RE, _validate_chapter_content  # noqa: E402
from doctor import (  # noqa: E402
    MASCOT_BASE_POSES,
    MASCOT_GO_POSES,
    MASCOT_IGNORED_METADATA_FILES,
    MASCOT_PYTHON_POSES,
    MASCOT_RASTER_EXTENSIONS,
    REQUIRED_GENERIC_MASCOTS,
    REQUIRED_GO_MASCOTS,
    REQUIRED_PYTHON_MASCOTS,
    VALID_SOURCE_MODES,
    audit_mascot_asset_file,
    check_gitignore,
    check_workspace_guard,
    find_pose_asset,
    parse_adapter_yaml,
    parse_simple_yaml,
    validate_adapter_data,
)
from error_patterns import PatternError, load_error_patterns  # noqa: E402
from official_sources import OfficialSourcesError, load_official_sources  # noqa: E402
from rewards import RewardsError, build_initial_rewards, load_rewards  # noqa: E402
from update_mastery import StateError, build_initial_progress, load_progress  # noqa: E402

SCHEMA_VERSION = 1
REQUIRED_BUNDLED_ADAPTERS: tuple[str, ...] = ("go", "python", "typescript", "rust")
EXPECTED_DEMO_CHAPTERS: tuple[str, ...] = (
    "01-fundamentos-y-tipos.md",
    "02-funciones-y-errores.md",
)
ALLOWED_SUBAGENT_TOOLS: frozenset[str] = frozenset(
    {
        "read_file",
        "edit_file",
        "write_file",
        "run_command",
        "manage_task",
        "search_web",
    }
)
CLEAN_TEMPLATE_DIRS: tuple[str, ...] = ("libros_raw", ".ai_kb", "vault", "practica")


@dataclass
class ValidationCheck:
    id: str
    status: str  # "OK" | "FAIL" | "SKIP"
    detail: str


def _parse_frontmatter(md_path: Path) -> dict[str, Any] | None:
    try:
        raw = md_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None

    fm: dict[str, Any] = {}
    current_key: str | None = None
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")) and ":" in stripped:
            key, rest = stripped.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            current_key = key
            if rest.startswith("[") and rest.endswith("]"):
                inner = rest[1:-1].strip()
                fm[key] = [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()]
            elif rest in (">-", ">", "|", "|-"):
                fm[key] = ""
            else:
                fm[key] = rest.strip('"').strip("'")
        elif current_key is not None:
            if stripped.startswith("- "):
                if not isinstance(fm.get(current_key), list):
                    fm[current_key] = []
                fm[current_key].append(stripped[2:].strip().strip('"').strip("'"))
            elif isinstance(fm.get(current_key), str):
                sep = " " if fm[current_key] else ""
                fm[current_key] = f"{fm[current_key]}{sep}{stripped}"
    return fm


def validate_state_schemas(repo_root: Path) -> ValidationCheck:
    try:
        load_progress(repo_root / "state" / "progreso.json")
    except StateError as exc:
        return ValidationCheck("state_schemas", "FAIL", f"state/progreso.json: {exc.message_es}")

    try:
        load_error_patterns(repo_root / "state" / "error_patterns.json", allow_missing=False)
    except PatternError as exc:
        return ValidationCheck(
            "state_schemas", "FAIL", f"state/error_patterns.json: {exc.message_es}"
        )

    try:
        load_rewards(repo_root / "state" / "rewards.json", allow_missing=False)
    except RewardsError as exc:
        return ValidationCheck(
            "state_schemas", "FAIL", f"state/rewards.json: {exc.message_es}"
        )

    return ValidationCheck(
        "state_schemas",
        "OK",
        "state/progreso.json, state/error_patterns.json y state/rewards.json cumplen schema_version: 1.",
    )


def validate_track_yaml(repo_root: Path) -> ValidationCheck:
    track_path = repo_root / "track.yaml"
    if not track_path.is_file():
        return ValidationCheck("track_yaml", "FAIL", "No se encontró track.yaml en la raíz.")
    try:
        track = parse_simple_yaml(track_path)
    except (OSError, UnicodeDecodeError) as exc:
        return ValidationCheck("track_yaml", "FAIL", f"Error leyendo track.yaml: {exc}")

    errors: list[str] = []
    if track.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version={track.get('schema_version')!r} (esperado 1)")
    if track.get("initial_level") != "basic":
        errors.append(f"initial_level={track.get('initial_level')!r} (esperado 'basic')")
    source_mode = str(track.get("source_mode", "")).strip()
    if source_mode not in VALID_SOURCE_MODES:
        errors.append(f"source_mode={source_mode!r} inválido")
    langs = track.get("languages")
    if not isinstance(langs, dict) or langs.get("student_facing") != "es" or langs.get("technical") != "en":
        errors.append("languages debe definir student_facing: 'es' y technical: 'en'")

    if errors:
        return ValidationCheck("track_yaml", "FAIL", "; ".join(errors))
    return ValidationCheck(
        "track_yaml",
        "OK",
        f"track.yaml válido (schema_version: 1, initial_level: basic, source_mode: {source_mode}).",
    )


def validate_adapters(repo_root: Path) -> ValidationCheck:
    adapters_dir = repo_root / "adapters"
    if not adapters_dir.is_dir():
        return ValidationCheck("adapters", "FAIL", "Falta la carpeta adapters/.")

    missing_required = [
        f"adapters/{slug}.yaml"
        for slug in REQUIRED_BUNDLED_ADAPTERS
        if not (adapters_dir / f"{slug}.yaml").is_file()
    ]
    if missing_required:
        return ValidationCheck(
            "adapters",
            "FAIL",
            f"Faltan adaptadores obligatorios de Fase 4: {', '.join(missing_required)}.",
        )

    all_yaml = sorted(adapters_dir.glob("*.yaml"))
    errors: list[str] = []
    for af in all_yaml:
        try:
            adata = parse_adapter_yaml(af)
        except (OSError, UnicodeDecodeError, ValueError, OfficialSourcesError) as exc:
            errors.append(f"{af.name}: {exc}")
            continue
        errs = validate_adapter_data(adata, expected_slug=af.stem)
        if errs:
            errors.append(f"{af.name}: {' '.join(errs)}")

    if errors:
        return ValidationCheck("adapters", "FAIL", " | ".join(errors))

    return ValidationCheck(
        "adapters",
        "OK",
        f"{len(all_yaml)} adaptadores verificados ({', '.join(p.stem for p in all_yaml)}).",
    )


def validate_official_sources_file(repo_root: Path) -> ValidationCheck:
    try:
        _, summary = load_official_sources(repo_root, require_bundled=True)
    except OfficialSourcesError as exc:
        return ValidationCheck("official_sources", "FAIL", exc.message_es)

    techs = ", ".join(
        f"{slug}({info['concepts_count']})"
        for slug, info in sorted(summary["technologies"].items())
    )
    return ValidationCheck(
        "official_sources",
        "OK",
        f"official_sources.yaml válido con DAGs sin ciclos: {techs}.",
    )


def validate_examples_and_templates(repo_root: Path) -> ValidationCheck:
    retro_path = repo_root / "docs" / "templates" / "RETRO.md"
    if not retro_path.is_file():
        return ValidationCheck(
            "examples_and_templates", "FAIL", "Falta la plantilla docs/templates/RETRO.md."
        )
    try:
        retro_text = retro_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ValidationCheck(
            "examples_and_templates", "FAIL", f"No se pudo leer docs/templates/RETRO.md: {exc}"
        )
    if not retro_text.strip():
        return ValidationCheck(
            "examples_and_templates", "FAIL", "docs/templates/RETRO.md está vacío."
        )

    demo_dir = repo_root / "examples" / "demo-book"
    if not demo_dir.is_dir():
        return ValidationCheck(
            "examples_and_templates", "FAIL", "Falta la carpeta examples/demo-book/."
        )

    entries = sorted(p.name for p in demo_dir.iterdir() if p.name not in (".DS_Store", "Thumbs.db"))
    if tuple(entries) != EXPECTED_DEMO_CHAPTERS:
        return ValidationCheck(
            "examples_and_templates",
            "FAIL",
            f"examples/demo-book/ debe contener exactamente {list(EXPECTED_DEMO_CHAPTERS)} "
            f"(encontrado: {entries}).",
        )

    for fname in entries:
        if not CHAPTER_FILE_RE.match(fname):
            return ValidationCheck(
                "examples_and_templates",
                "FAIL",
                f"Nombre inválido en examples/demo-book/{fname}.",
            )
        ok, _, err_msg = _validate_chapter_content(demo_dir / fname)
        if not ok:
            return ValidationCheck(
                "examples_and_templates",
                "FAIL",
                f"Contenido inválido en examples/demo-book/{fname}: {err_msg}",
            )

    return ValidationCheck(
        "examples_and_templates",
        "OK",
        "docs/templates/RETRO.md y examples/demo-book/ (2 capítulos limpios compatibles con check_books_format.py) verificados.",
    )


def validate_agents_and_plugin(repo_root: Path) -> ValidationCheck:
    agents_dir = repo_root / ".agents"
    errors: list[str] = []

    # 1. plugin.json
    plugin_path = agents_dir / "plugin.json"
    if not plugin_path.is_file():
        errors.append("Falta .agents/plugin.json.")
    else:
        try:
            plugin_data = json.loads(plugin_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f".agents/plugin.json inválido: {exc}")
            plugin_data = None
        if isinstance(plugin_data, dict):
            for key in ("name", "version", "description"):
                if not isinstance(plugin_data.get(key), str) or not plugin_data[key].strip():
                    errors.append(f".agents/plugin.json requiere '{key}' no vacío.")
            logo_rel = plugin_data.get("logo")
            if not isinstance(logo_rel, str) or not (agents_dir / logo_rel).is_file():
                errors.append(f".agents/plugin.json referencia logo inexistente: {logo_rel!r}.")
        elif plugin_data is not None:
            errors.append(".agents/plugin.json debe contener un objeto JSON.")

    # 2. hooks.json & referenced scripts
    hooks_path = agents_dir / "hooks.json"
    if not hooks_path.is_file():
        errors.append("Falta .agents/hooks.json.")
    else:
        try:
            hooks_data = json.loads(hooks_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f".agents/hooks.json inválido: {exc}")
            hooks_data = None
        if isinstance(hooks_data, dict):
            if "workspace-guard" not in hooks_data or "srs-warmup" not in hooks_data:
                errors.append(".agents/hooks.json debe incluir 'workspace-guard' y 'srs-warmup'.")
            for hname, hspec in hooks_data.items():
                if not isinstance(hspec, dict):
                    continue
                for event, entries in hspec.items():
                    if not isinstance(entries, list):
                        continue
                    for item in entries:
                        handlers = item.get("hooks", [item]) if isinstance(item, dict) else []
                        for handler in handlers:
                            if not isinstance(handler, dict):
                                continue
                            cmd = str(handler.get("command", "")).strip()
                            for tok in shlex.split(cmd):
                                if tok.endswith(".py"):
                                    script_path = (agents_dir / tok).resolve()
                                    if not script_path.is_file():
                                        errors.append(
                                            f"Hook '{hname}' referencia script inexistente: {tok}"
                                        )

    # 3. mcp_config.json
    mcp_path = agents_dir / "mcp_config.json"
    if not mcp_path.is_file():
        errors.append("Falta .agents/mcp_config.json.")
    else:
        try:
            mcp_data = json.loads(mcp_path.read_text(encoding="utf-8"))
            if not isinstance(mcp_data, dict) or not isinstance(mcp_data.get("mcpServers"), dict):
                errors.append(".agents/mcp_config.json debe incluir 'mcpServers'.")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f".agents/mcp_config.json inválido: {exc}")

    # 4. Skills frontmatter
    skills_dir = agents_dir / "skills"
    skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir()) if skills_dir.is_dir() else []
    if not skill_dirs:
        errors.append("No se encontraron skills en .agents/skills/.")
    for sdir in skill_dirs:
        sfile = sdir / "SKILL.md"
        if not sfile.is_file():
            errors.append(f"Falta SKILL.md en .agents/skills/{sdir.name}/.")
            continue
        fm = _parse_frontmatter(sfile)
        if not fm or fm.get("name") != sdir.name or not str(fm.get("description", "")).strip():
            errors.append(
                f".agents/skills/{sdir.name}/SKILL.md requiere frontmatter con name='{sdir.name}' y description."
            )

    # 5. Subagents frontmatter & strict agy 1.5.14+ tool allowlist
    subagents_dir = agents_dir / "agents"
    subagent_files = sorted(subagents_dir.glob("*.md")) if subagents_dir.is_dir() else []
    if not subagent_files:
        errors.append("No se encontraron subagentes en .agents/agents/.")
    for afile in subagent_files:
        fm = _parse_frontmatter(afile)
        if not fm or fm.get("name") != afile.stem:
            errors.append(f".agents/agents/{afile.name} requiere frontmatter con name='{afile.stem}'.")
            continue
        tools = fm.get("tools", [])
        if not isinstance(tools, list) or not tools:
            errors.append(f".agents/agents/{afile.name} debe declarar lista 'tools'.")
            continue
        invalid_tools = [t for t in tools if t not in ALLOWED_SUBAGENT_TOOLS]
        if invalid_tools:
            errors.append(
                f".agents/agents/{afile.name} declara herramientas no válidas en agy 1.5.14+: {invalid_tools}."
            )

    if errors:
        return ValidationCheck("agents_and_plugin", "FAIL", " | ".join(errors))

    return ValidationCheck(
        "agents_and_plugin",
        "OK",
        f".agents/plugin.json, hooks, MCP, {len(skill_dirs)} skills y {len(subagent_files)} subagentes validados.",
    )


def validate_security_guard(repo_root: Path) -> ValidationCheck:
    git_res = check_gitignore(repo_root)
    guard_res = check_workspace_guard(repo_root)
    if git_res.status != "OK":
        return ValidationCheck("security_guard", "FAIL", git_res.detail)
    if guard_res.status != "OK":
        return ValidationCheck("security_guard", "FAIL", guard_res.detail)
    return ValidationCheck(
        "security_guard",
        "OK",
        f"{git_res.detail} {guard_res.detail}",
    )


def validate_infographic_assets(repo_root: Path) -> ValidationCheck:
    inf_dir = repo_root / "infografias"
    errors: list[str] = []

    if not inf_dir.is_dir():
        return ValidationCheck("infographic_assets", "FAIL", "Falta la carpeta infografias/.")
    if not (inf_dir / ".gitkeep").is_file():
        errors.append("Falta infografias/.gitkeep.")

    css_path = inf_dir / "assets" / "theme.css"
    if not css_path.is_file():
        errors.append("Falta infografias/assets/theme.css.")
    else:
        css_text = css_path.read_text(encoding="utf-8", errors="ignore")
        for required_token in ("#1e1e2e", "#313244", "#fab387", "layout-compact", "@media print"):
            if required_token not in css_text:
                errors.append(f"infografias/assets/theme.css no contiene '{required_token}'.")

    mascots_root = inf_dir / "assets" / "mascots"
    bundled_packs: dict[str, tuple[str, ...]] = {
        "go": MASCOT_GO_POSES,
        "python": MASCOT_PYTHON_POSES,
        "generic": MASCOT_BASE_POSES,
    }
    for pack, expected_poses in bundled_packs.items():
        pdir = mascots_root / pack
        for pose in expected_poses:
            if find_pose_asset(pdir, pose) is None:
                errors.append(
                    f"Falta pose requerida en infografias/assets/mascots/{pack}/{pose}.(webp|png|svg)."
                )
    generic_dir = mascots_root / "generic"
    for fname in REQUIRED_GENERIC_MASCOTS:
        if not (generic_dir / fname).is_file():
            errors.append(f"Falta SVG de respaldo obligatorio: infografias/assets/mascots/generic/{fname}.")

    # Audit EVERY mascot pack directory (bundled + any custom student-installed pack)
    format_counts = {".webp": 0, ".png": 0, ".svg": 0}
    extra_packs: list[str] = []
    if mascots_root.is_dir():
        for pdir in sorted(p for p in mascots_root.iterdir() if p.is_dir()):
            pack = pdir.name
            if pack not in bundled_packs:
                extra_packs.append(pack)
                missing_base = [pose for pose in MASCOT_BASE_POSES if find_pose_asset(pdir, pose) is None]
                if missing_base:
                    errors.append(
                        f"Pack extra infografias/assets/mascots/{pack}/ sin poses base: {', '.join(missing_base)}."
                    )
            for fpath in sorted(p for p in pdir.iterdir() if p.is_file()):
                if fpath.name in MASCOT_IGNORED_METADATA_FILES:
                    continue
                ext = fpath.suffix.lower()
                if ext in format_counts:
                    format_counts[ext] += 1
                asset_errs = audit_mascot_asset_file(fpath)
                for err in asset_errs:
                    errors.append(f"infografias/assets/mascots/{pack}/{err}")

    if errors:
        return ValidationCheck("infographic_assets", "FAIL", " | ".join(errors))

    extra_note = f" + extras ({', '.join(extra_packs)})" if extra_packs else ""
    counts_parts = [f"{format_counts['.svg']} SVGs"]
    if format_counts[".webp"]:
        counts_parts.append(f"{format_counts['.webp']} WebPs")
    if format_counts[".png"]:
        counts_parts.append(f"{format_counts['.png']} PNGs")
    return ValidationCheck(
        "infographic_assets",
        "OK",
        f"infografias/assets/theme.css y {', '.join(counts_parts)} verificados (go + python + generic{extra_note}).",
    )


def validate_clean_template(repo_root: Path) -> ValidationCheck:
    issues: list[str] = []

    track = parse_simple_yaml(repo_root / "track.yaml")
    for field in ("technology", "technology_slug", "focus", "target_version", "adapter", "created_at"):
        if str(track.get(field, "")).strip():
            issues.append(f"track.yaml no está limpio: {field}={track.get(field)!r}")
    if track.get("initial_level") != "basic":
        issues.append(f"track.yaml tiene initial_level={track.get('initial_level')!r}")

    progress = load_progress(repo_root / "state" / "progreso.json")
    if progress != build_initial_progress():
        issues.append("state/progreso.json difiere de la plantilla inicial limpia.")

    patterns = load_error_patterns(repo_root / "state" / "error_patterns.json", allow_missing=False)
    if patterns.get("patterns"):
        issues.append("state/error_patterns.json contiene patrones residuales.")

    rewards = load_rewards(repo_root / "state" / "rewards.json", allow_missing=False)
    if rewards != build_initial_rewards():
        issues.append("state/rewards.json difiere de la plantilla inicial limpia.")

    for dname in CLEAN_TEMPLATE_DIRS:
        dpath = repo_root / dname
        if not dpath.is_dir():
            issues.append(f"Falta carpeta base '{dname}/'.")
            continue
        children = sorted(p.name for p in dpath.iterdir())
        if children != [".gitkeep"]:
            issues.append(f"'{dname}/' debe contener únicamente '.gitkeep' (encontrado: {children}).")

    inf_dir = repo_root / "infografias"
    if not inf_dir.is_dir():
        issues.append("Falta carpeta base 'infografias/'.")
    else:
        inf_children = sorted(p.name for p in inf_dir.iterdir())
        if inf_children != [".gitkeep", "assets"]:
            issues.append(
                f"'infografias/' en plantilla limpia debe contener únicamente ['.gitkeep', 'assets'] "
                f"(encontrado: {inf_children})."
            )
        residual_html = sorted(str(p.relative_to(repo_root)) for p in inf_dir.rglob("*.html"))
        if residual_html:
            issues.append(f"'infografias/' contiene HTMLs residuales: {residual_html}.")
        mascots_root = inf_dir / "assets" / "mascots"
        if mascots_root.is_dir():
            mascot_packs = sorted(p.name for p in mascots_root.iterdir() if p.is_dir())
            if mascot_packs != ["generic", "go", "python"]:
                issues.append(
                    f"'infografias/assets/mascots/' en plantilla limpia debe contener únicamente "
                    f"['generic', 'go', 'python'] (encontrado: {mascot_packs})."
                )
            for pack_name, expected_svgs in (
                ("go", REQUIRED_GO_MASCOTS),
                ("python", REQUIRED_PYTHON_MASCOTS),
                ("generic", REQUIRED_GENERIC_MASCOTS),
            ):
                missing_svgs = [
                    fname for fname in expected_svgs if not (mascots_root / pack_name / fname).is_file()
                ]
                if missing_svgs:
                    issues.append(
                        f"'infografias/assets/mascots/{pack_name}/' perdió SVGs de respaldo: {missing_svgs}."
                    )
            residual_rasters = sorted(
                str(p.relative_to(repo_root))
                for p in mascots_root.rglob("*")
                if p.is_file() and p.suffix.lower() in MASCOT_RASTER_EXTENSIONS
            )
            if residual_rasters:
                issues.append(
                    f"'infografias/assets/mascots/' en plantilla limpia no debe contener rasters "
                    f"(.webp/.png): {residual_rasters}."
                )

    vscode_settings = repo_root / ".vscode" / "settings.json"
    if vscode_settings.exists() or vscode_settings.is_symlink():
        issues.append(
            "La plantilla limpia no debe contener '.vscode/settings.json' "
            "(vista local generada para repositorios de estudio)."
        )

    gitignore_path = repo_root / ".gitignore"
    if gitignore_path.is_file():
        gitignore_lines = {
            line.strip()
            for line in gitignore_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        if ".vscode/settings.json" not in gitignore_lines:
            issues.append(
                ".gitignore debe ignorar '.vscode/settings.json' para proteger la plantilla limpia."
            )

    if issues:
        return ValidationCheck("clean_template", "FAIL", " | ".join(issues))

    return ValidationCheck(
        "clean_template",
        "OK",
        (
            "Plantilla 100% limpia (track.yaml vacío, state/ inicial, "
            "libros_raw/.ai_kb/vault/practica solo con .gitkeep e infografias/ solo con .gitkeep y assets/)."
        ),
    )


def validate_agy_plugin_cli(repo_root: Path, *, require_agy: bool) -> ValidationCheck:
    agy_bin = shutil.which("agy")
    if not agy_bin:
        if require_agy:
            return ValidationCheck(
                "agy_plugin_validate",
                "FAIL",
                "No se encontró el binario 'agy' en PATH (--require-agy activo).",
            )
        return ValidationCheck(
            "agy_plugin_validate",
            "SKIP",
            "CLI 'agy' no disponible en este entorno; manifiesto validado determinísticamente por validate_repo.py.",
        )

    proc = subprocess.run(
        [agy_bin, "plugin", "validate", "--strict", "--json", str(repo_root / ".agents")],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stdout.strip() or proc.stderr.strip())[:400]
        return ValidationCheck(
            "agy_plugin_validate",
            "FAIL",
            f"agy plugin validate --strict .agents falló (exit {proc.returncode}): {detail}",
        )

    try:
        report = json.loads(proc.stdout)
        comp = report.get("components", {})
        findings = report.get("findings", [])
        return ValidationCheck(
            "agy_plugin_validate",
            "OK",
            (
                f"agy plugin validate --strict .agents OK: "
                f"skills={comp.get('skills', 0)}, agents={comp.get('agents', 0)}, "
                f"hooks={comp.get('hooks', 0)}, mcpServers={comp.get('mcpServers', 0)}, "
                f"findings={len(findings)}."
            ),
        )
    except json.JSONDecodeError:
        return ValidationCheck(
            "agy_plugin_validate",
            "OK",
            "agy plugin validate --strict .agents completó con código 0.",
        )


def run_validations(
    repo_root: Path,
    *,
    check_clean_template: bool = False,
    run_agy_validate: bool = False,
    require_agy: bool = False,
) -> dict[str, Any]:
    checks: list[ValidationCheck] = [
        validate_state_schemas(repo_root),
        validate_track_yaml(repo_root),
        validate_adapters(repo_root),
        validate_official_sources_file(repo_root),
        validate_examples_and_templates(repo_root),
        validate_infographic_assets(repo_root),
        validate_agents_and_plugin(repo_root),
        validate_security_guard(repo_root),
    ]
    if check_clean_template:
        checks.append(validate_clean_template(repo_root))
    if run_agy_validate:
        checks.append(validate_agy_plugin_cli(repo_root, require_agy=require_agy))

    counts = {"ok": 0, "fail": 0, "skip": 0}
    for chk in checks:
        k = chk.status.lower()
        if k in counts:
            counts[k] += 1

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": counts["fail"] == 0,
        "repo_root": str(repo_root),
        "summary": counts,
        "checks": [asdict(c) for c in checks],
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validador determinista de esquemas, adaptadores, seguridad, plugin y plantilla limpia."
    )
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument(
        "--check-clean-template",
        action="store_true",
        help="Verifica que el repositorio se encuentre en estado plantilla limpia.",
    )
    parser.add_argument(
        "--run-agy-validate",
        action="store_true",
        help="Ejecuta 'agy plugin validate --strict --json .agents' si agy está instalado.",
    )
    parser.add_argument(
        "--require-agy",
        action="store_true",
        help="Falla si --run-agy-validate está activo y 'agy' no está en PATH.",
    )
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    report = run_validations(
        repo_root,
        check_clean_template=args.check_clean_template,
        run_agy_validate=args.run_agy_validate,
        require_agy=args.require_agy,
    )

    if args.as_json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(f"=== Study Engine Repo Validator ({repo_root}) ===\n")
        for chk in report["checks"]:
            sys.stdout.write(f"[{chk['status']:4s}] {chk['id']}: {chk['detail']}\n")
        s = report["summary"]
        sys.stdout.write(f"Resumen: {s['ok']} OK | {s['skip']} SKIP | {s['fail']} FAIL\n")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
