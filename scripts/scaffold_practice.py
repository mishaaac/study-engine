#!/usr/bin/env python3
"""Deterministic create-only practice scaffolder for Study Engine (Phases 2-3).

Materializes a brand-new, validator-approved exercise folder inside practica/
WITHOUT weakening the anti-cheat PreToolUse hook (.agents/hooks.json +
scripts/guard_workspace.py):

Security & pedagogical invariants enforced deterministically:
1. Strict modality -> subfolder whitelist (01-ejercicios, 02-algoritmos,
   03-proyectos-locales, 04-proyectos-github). Auto-creates the category
   subfolder if missing before atomic exercise folder creation.
2. Strictly create-only: target exercise folder must NOT exist (atomic os.mkdir
   + O_CREAT | O_EXCL per file). Never overwrites, patches, or deletes any
   existing student file.
3. Written quiz gate: verifies state/progreso.json has written_quiz_passed == true
   for the target concept_id.
4. Validator gate: requires a separate validator_report JSON with approved == true,
   all 4 criteria passed, zero leaked_concepts, no_solution_spoiler == true,
   no_implementation_recipe == true, runnable_offline_tests == true,
   debug_symptom_only == true (for debug modality), and rounds in {1, 2}.
5. Progressive scaffolding & anti-solution guard by modality/level:
   - debug: >=1 complete broken starter file (MUST NOT contain TODO/FIXME/BUG/HACK
     spoiler comments) + >=1 test file.
   - basic (isolated/combined/algorithm): >=1 starter file with explicit TODO
     marker + >=1 test file.
   - intermediate (isolated/combined/algorithm): >=1 black-box test file; starter
     is optional (minimal public boundary stub with TODO if present).
   - advanced / local_project / github_project: 0 starter files and 0 test files
     explicitly allowed (student architects solution and writes their own tests);
     if any starter file is exceptionally included, it must contain TODO.
6. Path traversal & symlink jail: rejects absolute paths, '..', backslashes,
   '.git' segments, duplicate paths, and symlinks escaping practica/.

Uses only the Python standard library (Python 3.9+). Never touches libros_raw/.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_concept_bounds import (  # noqa: E402
    audit_practice_manifest,
    load_adapter_guards,
    load_concept_titles,
    resolve_adapter_path,
)
from timed_drill import (  # noqa: E402
    LEVEL_TO_TIER,
    TIER_SPECS,
    evaluate_eligibility,
)
from update_mastery import StateError, load_progress, load_syllabus  # noqa: E402

SCHEMA_VERSION = 1

MODALITY_SUBDIRS: dict[str, str] = {
    "isolated": "01-ejercicios",
    "combined": "01-ejercicios",
    "debug": "01-ejercicios",
    "algorithm": "02-algoritmos",
    "local_project": "03-proyectos-locales",
    "github_project": "04-proyectos-github",
    "timed_drill": "05-timed-drills",
}

VALID_ROLES: frozenset[str] = frozenset({"readme", "starter", "test", "config"})
VALID_LEVELS: frozenset[str] = frozenset({"basic", "intermediate", "advanced"})
OPEN_ENDED_MODALITIES: frozenset[str] = frozenset({"local_project", "github_project"})
REQUIRED_VALIDATOR_CRITERIA: tuple[str, ...] = (
    "spanish_clarity",
    "zero_concept_leakage",
    "difficulty_calibration",
    "theory_alignment",
)

FOLDER_NAME_RE = re.compile(r"^([0-9]{2})-([a-z0-9]+(?:-[a-z0-9]+)*)$")
CONCEPT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
TODO_MARKER_RE = re.compile(r"\bTODO\b", re.IGNORECASE)
DEBUG_SPOILER_RE = re.compile(r"\b(?:TODO|FIXME|BUG|HACK)\b", re.IGNORECASE)
IGNORED_NAMES: frozenset[str] = frozenset({".gitkeep", ".DS_Store", "Thumbs.db"})


class ScaffoldError(ValueError):
    """Structured error carrying a Spanish explanation for rejected scaffolds."""

    def __init__(self, message_es: str, code: str = "scaffold_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _load_json_input(path_str: str, label: str) -> dict[str, Any]:
    try:
        if path_str == "-":
            raw = sys.stdin.read()
        else:
            p = Path(path_str)
            if not p.is_file():
                raise ScaffoldError(
                    f"No se encontró el archivo {label}: {path_str}",
                    code=f"missing_{label}",
                )
            raw = p.read_text(encoding="utf-8")
    except ScaffoldError:
        raise
    except (OSError, UnicodeDecodeError) as exc:
        raise ScaffoldError(
            f"No se pudo leer {label} ({path_str}): {exc}",
            code=f"unreadable_{label}",
        ) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ScaffoldError(
            f"{label} no es JSON estricto válido: {exc}",
            code=f"invalid_json_{label}",
        ) from exc

    if not isinstance(data, dict):
        raise ScaffoldError(
            f"{label} debe contener un objeto JSON en la raíz.",
            code=f"invalid_schema_{label}",
        )
    return data


def _validate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ScaffoldError(
            f"El manifiesto tiene schema_version={manifest.get('schema_version')!r} (se esperaba 1).",
            code="invalid_manifest_schema",
        )

    concept_id = str(manifest.get("concept_id", "")).strip()
    if not CONCEPT_ID_RE.match(concept_id):
        raise ScaffoldError(
            f"concept_id inválido en el manifiesto: {concept_id!r}.",
            code="invalid_concept_id",
        )

    modality = str(manifest.get("modality", "")).strip()
    if modality not in MODALITY_SUBDIRS:
        raise ScaffoldError(
            f"Modalidad inválida en el manifiesto: {modality!r}. "
            f"Permitidas: {', '.join(sorted(MODALITY_SUBDIRS))}.",
            code="invalid_modality",
        )

    level = str(manifest.get("level", "")).strip()
    if level not in VALID_LEVELS:
        raise ScaffoldError(
            f"Nivel inválido o ausente en el manifiesto: {level!r}. "
            "Permitidos: basic, intermediate, advanced.",
            code="invalid_level",
        )

    expected_subdir = MODALITY_SUBDIRS[modality]
    target_subdir = str(manifest.get("target_subdir", "")).strip()
    if target_subdir != expected_subdir:
        raise ScaffoldError(
            f"Subcarpeta destino '{target_subdir}' no coincide con la modalidad '{modality}' "
            f"(se esperaba '{expected_subdir}').",
            code="mismatched_target_subdir",
        )

    folder_name = str(manifest.get("folder_name", "")).strip()
    if not FOLDER_NAME_RE.match(folder_name):
        raise ScaffoldError(
            f"folder_name inválido: {folder_name!r}. Debe seguir el formato 'NN-slug-kebab' "
            "(ej. '01-variables-conversor').",
            code="invalid_folder_name",
        )

    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ScaffoldError(
            "El manifiesto debe incluir una lista no vacía 'files'.",
            code="empty_files",
        )

    validated_files: list[dict[str, str]] = []
    seen_paths: set[str] = set()
    has_readme = False
    starter_count = 0
    test_count = 0

    for idx, item in enumerate(files):
        if not isinstance(item, dict):
            raise ScaffoldError(
                f"Elemento #{idx + 1} de 'files' debe ser un objeto.",
                code="invalid_file_entry",
            )
        raw_path = item.get("path")
        role = item.get("role")
        content = item.get("content")

        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ScaffoldError(
                f"Elemento #{idx + 1} de 'files' no tiene 'path' válido.",
                code="invalid_file_path",
            )
        rel_path = raw_path.strip()
        if "\\" in rel_path or rel_path.startswith("/") or WINDOWS_DRIVE_RE.match(rel_path):
            raise ScaffoldError(
                f"Ruta de archivo insegura en el manifiesto (usa ruta relativa POSIX): {rel_path!r}.",
                code="unsafe_file_path",
            )

        parts = rel_path.split("/")
        if any(p in ("", ".", "..", ".git") for p in parts):
            raise ScaffoldError(
                f"Ruta de archivo con segmentos prohibidos: {rel_path!r}.",
                code="unsafe_file_path",
            )
        norm_rel = "/".join(parts)
        norm_key = norm_rel.casefold()
        if norm_key in seen_paths:
            raise ScaffoldError(
                f"Ruta duplicada en el manifiesto: {norm_rel!r}.",
                code="duplicate_file_path",
            )
        seen_paths.add(norm_key)

        if not isinstance(role, str) or role not in VALID_ROLES:
            raise ScaffoldError(
                f"Rol inválido para '{norm_rel}': {role!r}. Permitidos: {', '.join(sorted(VALID_ROLES))}.",
                code="invalid_file_role",
            )

        if not isinstance(content, str):
            raise ScaffoldError(
                f"El contenido de '{norm_rel}' debe ser texto UTF-8.",
                code="invalid_file_content",
            )

        if role == "readme":
            if not content.strip():
                raise ScaffoldError(
                    f"El archivo README '{norm_rel}' no puede estar vacío.",
                    code="empty_readme",
                )
            if norm_rel == "README.md":
                has_readme = True

        if role == "starter":
            starter_count += 1
            if modality == "debug":
                if not content.strip():
                    raise ScaffoldError(
                        f"El archivo starter '{norm_rel}' en modalidad 'debug' no puede estar vacío.",
                        code="empty_starter",
                    )
                spoiler_match = DEBUG_SPOILER_RE.search(content)
                if spoiler_match:
                    raise ScaffoldError(
                        f"Protección solo-síntoma (debug-kata): el starter '{norm_rel}' contiene "
                        f"un comentario/marcador delator ('{spoiler_match.group(0)}'). "
                        "El código roto en debug debe ser completo y sin pistas TODO/FIXME/BUG.",
                        code="debug_starter_spoiler_comment",
                    )
            else:
                if not TODO_MARKER_RE.search(content):
                    raise ScaffoldError(
                        f"Protección anti-solución: el archivo starter '{norm_rel}' debe incluir "
                        "un marcador explícito 'TODO' (excepto en modalidad 'debug').",
                        code="starter_missing_todo",
                    )

        if role == "test":
            test_count += 1

        validated_files.append({"path": norm_rel, "role": role, "content": content})

    if not has_readme:
        raise ScaffoldError(
            "El manifiesto debe incluir 'README.md' en la raíz del ejercicio con role='readme'.",
            code="missing_readme",
        )

    # Optional timed_drill metadata validation
    tier: str | None = None
    target_concepts: list[str] = [concept_id]
    if modality == "timed_drill":
        expected_tier = LEVEL_TO_TIER[level]
        raw_tier = manifest.get("tier")
        if raw_tier is not None and str(raw_tier).strip():
            tier = str(raw_tier).strip()
            if tier not in TIER_SPECS or tier != expected_tier:
                raise ScaffoldError(
                    f"Tier inválido para timed_drill en nivel '{level}': {tier!r} "
                    f"(se esperaba '{expected_tier}').",
                    code="invalid_timed_drill_tier",
                )
        else:
            tier = expected_tier

        raw_targets = manifest.get("target_concepts")
        if raw_targets is not None:
            if not isinstance(raw_targets, list) or not raw_targets:
                raise ScaffoldError(
                    "En timed_drill, 'target_concepts' debe ser una lista no vacía de concept_ids.",
                    code="invalid_target_concepts",
                )
            clean_targets: list[str] = []
            for item in raw_targets:
                cid_str = str(item).strip()
                if not CONCEPT_ID_RE.match(cid_str):
                    raise ScaffoldError(
                        f"concept_id inválido en target_concepts: {item!r}.",
                        code="invalid_target_concepts",
                    )
                if cid_str not in clean_targets:
                    clean_targets.append(cid_str)
            if concept_id not in clean_targets:
                clean_targets.insert(0, concept_id)
            target_concepts = clean_targets

    # Progressive scaffolding rules by modality and level
    is_open_ended = level == "advanced" or modality in OPEN_ENDED_MODALITIES
    if modality == "timed_drill":
        if level == "basic":
            if test_count < 1:
                raise ScaffoldError(
                    "En timed_drill nivel 'basic' (Warm-up Sprint), se requiere al menos 1 archivo role='test' offline.",
                    code="missing_tests",
                )
        elif level == "intermediate":
            if starter_count > 0:
                raise ScaffoldError(
                    "En timed_drill nivel 'intermediate' (Interview Drill), están prohibidos los archivos "
                    "role='starter' (sin stubs de ayuda).",
                    code="timed_drill_stubs_forbidden",
                )
            if test_count < 1:
                raise ScaffoldError(
                    "En timed_drill nivel 'intermediate' (Interview Drill), se requiere al menos 1 archivo "
                    "role='test' de caja negra.",
                    code="missing_tests",
                )
        else:
            # level == "advanced" (live_coding): zero starter stubs; 0+ tests allowed
            if starter_count > 0:
                raise ScaffoldError(
                    "En timed_drill nivel 'advanced' (Live Coding), están prohibidos los archivos "
                    "role='starter' (sin stubs de ayuda).",
                    code="timed_drill_stubs_forbidden",
                )
    elif modality == "debug":
        if starter_count < 1:
            raise ScaffoldError(
                "La modalidad 'debug' requiere al menos 1 archivo role='starter' completo pero roto.",
                code="debug_missing_starter",
            )
        if test_count < 1:
            raise ScaffoldError(
                "La modalidad 'debug' requiere al menos 1 archivo role='test' que reproduzca el fallo.",
                code="missing_tests",
            )
    elif is_open_ended:
        # Advanced level, local_project, and github_project allow 0 starter AND 0 test files
        # so the student architects the solution and writes their own automated tests.
        pass
    elif level == "basic":
        if starter_count < 1:
            raise ScaffoldError(
                f"En nivel 'basic' ({modality}), el andamiaje requiere al menos 1 archivo "
                "role='starter' compilable con firmas exactas y marcador TODO.",
                code="basic_missing_starter",
            )
        if test_count < 1:
            raise ScaffoldError(
                f"En nivel 'basic' ({modality}), se requiere al menos 1 archivo role='test' offline.",
                code="missing_tests",
            )
    else:
        # level == "intermediate" with isolated/combined/algorithm: black-box tests required;
        # starter is optional (minimal public boundary stub with TODO if included).
        if test_count < 1:
            raise ScaffoldError(
                f"En nivel 'intermediate' ({modality}), se requiere al menos 1 archivo role='test' de caja negra.",
                code="missing_tests",
            )

    return {
        "concept_id": concept_id,
        "modality": modality,
        "level": level,
        "tier": tier,
        "target_concepts": target_concepts,
        "target_subdir": target_subdir,
        "folder_name": folder_name,
        "files": validated_files,
        "starter_count": starter_count,
        "test_count": test_count,
    }


def _validate_validator_report(
    report: dict[str, Any],
    *,
    rounds: int,
    expected_concept_id: str,
    expected_modality: str,
) -> None:
    if rounds not in (1, 2):
        raise ScaffoldError(
            f"Número de rondas inválido ({rounds}). El tope estricto del bucle es 1 o 2 rondas.",
            code="invalid_rounds",
        )

    if report.get("schema_version") != SCHEMA_VERSION:
        raise ScaffoldError(
            f"validator_report tiene schema_version={report.get('schema_version')!r} (se esperaba 1).",
            code="invalid_validator_schema",
        )

    report_cid = report.get("concept_id")
    if isinstance(report_cid, str) and report_cid.strip() and report_cid.strip() != expected_concept_id:
        raise ScaffoldError(
            f"validator_report corresponde a '{report_cid}', pero el manifiesto es para '{expected_concept_id}'.",
            code="validator_concept_mismatch",
        )

    if report.get("approved") is not True:
        raise ScaffoldError(
            "Rechazado: readme-validator no aprobó el ejercicio (approved != true). "
            "No se materializan ejercicios sin aprobación.",
            code="validator_not_approved",
        )

    criteria = report.get("criteria")
    if not isinstance(criteria, dict):
        raise ScaffoldError(
            "validator_report debe incluir el objeto 'criteria' con los 4 criterios obligatorios.",
            code="invalid_validator_criteria",
        )

    for cname in REQUIRED_VALIDATOR_CRITERIA:
        cobj = criteria.get(cname)
        if not isinstance(cobj, dict) or cobj.get("passed") is not True:
            raise ScaffoldError(
                f"Rechazado: el criterio '{cname}' no figura como aprobado en validator_report.",
                code="validator_criterion_failed",
            )

    leaked = criteria["zero_concept_leakage"].get("leaked_concepts")
    if not isinstance(leaked, list) or len(leaked) > 0:
        raise ScaffoldError(
            f"Rechazado por fuga de conceptos: leaked_concepts={leaked!r}.",
            code="concept_leakage_detected",
        )

    integrity = report.get("integrity_checks")
    if not isinstance(integrity, dict):
        raise ScaffoldError(
            "validator_report debe incluir 'integrity_checks'.",
            code="missing_integrity_checks",
        )
    if integrity.get("no_solution_spoiler") is not True:
        raise ScaffoldError(
            "Rechazado: integrity_checks.no_solution_spoiler debe ser true.",
            code="solution_spoiler_detected",
        )
    if integrity.get("no_implementation_recipe") is not True:
        raise ScaffoldError(
            "Rechazado: integrity_checks.no_implementation_recipe debe ser true "
            "(el README debe especificar el 'qué', jamás recetas algorítmicas del 'cómo').",
            code="implementation_recipe_detected",
        )
    if integrity.get("runnable_offline_tests") is not True:
        raise ScaffoldError(
            "Rechazado: integrity_checks.runnable_offline_tests debe ser true.",
            code="tests_not_offline",
        )
    if expected_modality == "debug" and integrity.get("debug_symptom_only") is not True:
        raise ScaffoldError(
            "Rechazado: en modalidad 'debug', integrity_checks.debug_symptom_only debe ser true "
            "(el README solo puede describir el síntoma, cómo reproducirlo y el comportamiento esperado).",
            code="debug_spoiler_detected",
        )
    if expected_modality == "timed_drill" and integrity.get("timed_drill_no_hints") is not True:
        raise ScaffoldError(
            "Rechazado: en modalidad 'timed_drill', integrity_checks.timed_drill_no_hints debe ser true "
            "(el README no puede contener pistas ni ayudas previas).",
            code="timed_drill_hints_detected",
        )


def _verify_written_quiz_gate(repo_root: Path, concept_id: str) -> dict[str, Any]:
    try:
        progress = load_progress(repo_root / "state" / "progreso.json")
    except StateError as exc:
        raise ScaffoldError(exc.message_es, code=exc.code) from exc

    concept_entry = progress.get("concepts", {}).get(concept_id)
    if not isinstance(concept_entry, dict) or concept_entry.get("written_quiz_passed") is not True:
        raise ScaffoldError(
            f"Compuerta pedagógica: debes aprobar el test escrito del concepto '{concept_id}' "
            "en /next-lesson antes de crear una práctica en practica/.",
            code="written_quiz_required",
        )
    return progress


def _verify_timed_drill_gate(repo_root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Enforce deterministic timed_drill eligibility and strict unlocked_concepts subset."""
    try:
        progress = load_progress(repo_root / "state" / "progreso.json")
        syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    except StateError as exc:
        raise ScaffoldError(exc.message_es, code=exc.code) from exc

    elig = evaluate_eligibility(progress, syllabus)
    if not elig["eligible"]:
        reasons = " ".join(elig["missing_requirements_es"])
        raise ScaffoldError(
            f"Compuerta /timed-drill bloqueada: {reasons}",
            code="timed_drill_locked",
        )

    if manifest["level"] != elig["current_level"]:
        raise ScaffoldError(
            f"Nivel de manifiesto ('{manifest['level']}') no coincide con current_level "
            f"('{elig['current_level']}') para timed_drill.",
            code="timed_drill_level_mismatch",
        )

    unlocked = {str(c).strip() for c in progress.get("unlocked_concepts", []) if str(c).strip()}
    for cid in manifest.get("target_concepts", [manifest["concept_id"]]):
        if cid not in unlocked:
            raise ScaffoldError(
                f"Fuga en timed_drill: el concepto '{cid}' no está en unlocked_concepts. "
                "Los retos cronometrados solo pueden evaluar conceptos ya dominados.",
                code="timed_drill_concept_not_unlocked",
            )
    return progress


def _verify_deterministic_bounds(
    repo_root: Path,
    manifest: dict[str, Any],
    progress: dict[str, Any],
) -> None:
    """Enforce v1.1 deterministic README quality and optional adapter concept_guards."""
    unlocked = progress.get("unlocked_concepts", [])
    allowed_concepts: list[str] = [str(c) for c in unlocked if isinstance(c, str) and c.strip()]
    if manifest["modality"] != "timed_drill" and manifest["concept_id"] not in allowed_concepts:
        allowed_concepts.append(manifest["concept_id"])

    adapter_path = resolve_adapter_path(repo_root)
    guards = load_adapter_guards(adapter_path)
    titles = load_concept_titles(repo_root)

    audit = audit_practice_manifest(
        manifest,
        allowed_concepts=allowed_concepts,
        guards=guards,
        concept_titles=titles,
    )
    if audit["readme_issues"]:
        first = audit["readme_issues"][0]
        raise ScaffoldError(
            f"Calidad de README rechazada determinísticamente: {first['detail_es']}",
            code=str(first["code"]),
        )
    if audit["concept_violations"]:
        first = audit["concept_violations"][0]
        raise ScaffoldError(
            f"Fuga determinista detectada por adaptador ({first['guard_id']} — {first['description_es']}) "
            f"en {first['source']}:{first['line']}: `{first['matched_snippet']}`. "
            f"Conceptos permitidos: {allowed_concepts}.",
            code="concept_guard_violation",
        )


def _ensure_safe_practica_subdir(repo_root: Path, target_subdir: str) -> Path:
    """Verify practica/ has no symlink escape and create practica/<subdir>/ if missing."""
    resolved_repo = repo_root.resolve()
    practica_dir = repo_root / "practica"
    if practica_dir.is_symlink():
        raise ScaffoldError(
            "Seguridad: 'practica/' no puede ser un enlace simbólico.",
            code="symlink_not_allowed",
        )
    if not practica_dir.is_dir():
        raise ScaffoldError(
            "No se encontró la carpeta base 'practica/' en la raíz del repositorio.",
            code="missing_practica_dir",
        )

    resolved_practica = practica_dir.resolve()
    try:
        resolved_practica.relative_to(resolved_repo)
    except ValueError as exc:
        raise ScaffoldError(
            "Seguridad: 'practica/' apunta fuera de la raíz del repositorio.",
            code="path_escape",
        ) from exc

    subdir_dir = practica_dir / target_subdir
    if subdir_dir.is_symlink():
        raise ScaffoldError(
            f"Seguridad: 'practica/{target_subdir}' no puede ser un enlace simbólico.",
            code="symlink_not_allowed",
        )
    if subdir_dir.exists() and not subdir_dir.is_dir():
        raise ScaffoldError(
            f"'practica/{target_subdir}' existe pero no es un directorio.",
            code="invalid_category_dir",
        )

    # Auto-create category folder if Phase 0 only created root practica/
    subdir_dir.mkdir(exist_ok=True)

    resolved_subdir = subdir_dir.resolve()
    try:
        resolved_subdir.relative_to(resolved_practica)
    except ValueError as exc:
        raise ScaffoldError(
            f"Seguridad: 'practica/{target_subdir}' escapa de 'practica/'.",
            code="path_escape",
        ) from exc

    return subdir_dir


def cmd_next_slot(repo_root: Path, modality: str) -> dict[str, Any]:
    if modality not in MODALITY_SUBDIRS:
        raise ScaffoldError(
            f"Modalidad inválida: {modality!r}. Permitidas: {', '.join(sorted(MODALITY_SUBDIRS))}.",
            code="invalid_modality",
        )
    target_subdir = MODALITY_SUBDIRS[modality]
    subdir_dir = repo_root / "practica" / target_subdir

    existing_folders: list[str] = []
    max_num = 0
    if subdir_dir.is_dir():
        for child in sorted(subdir_dir.iterdir(), key=lambda p: p.name):
            if child.name in IGNORED_NAMES:
                continue
            existing_folders.append(child.name)
            match = FOLDER_NAME_RE.match(child.name)
            if match:
                max_num = max(max_num, int(match.group(1)))

    next_num = max_num + 1
    if next_num > 99:
        raise ScaffoldError(
            f"Se alcanzó el límite de 99 carpetas numeradas en 'practica/{target_subdir}/'.",
            code="slot_limit_reached",
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "modality": modality,
        "target_subdir": target_subdir,
        "relative_subdir": f"practica/{target_subdir}",
        "subdir_exists": subdir_dir.is_dir(),
        "existing_folders": existing_folders,
        "next_prefix": f"{next_num:02d}",
    }


def _write_file_exclusive(file_path: Path, content: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    encoded = content.replace("\r\n", "\n").encode("utf-8")
    fd = os.open(str(file_path), flags, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
    except Exception:
        try:
            file_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def cmd_scaffold(
    repo_root: Path,
    *,
    manifest_path: str,
    validator_report_path: str,
    rounds: int,
) -> dict[str, Any]:
    raw_manifest = _load_json_input(manifest_path, "manifest")
    manifest = _validate_manifest(raw_manifest)

    raw_report = _load_json_input(validator_report_path, "validator_report")
    _validate_validator_report(
        raw_report,
        rounds=rounds,
        expected_concept_id=manifest["concept_id"],
        expected_modality=manifest["modality"],
    )

    if manifest["modality"] == "timed_drill":
        progress = _verify_timed_drill_gate(repo_root, manifest)
    else:
        progress = _verify_written_quiz_gate(repo_root, manifest["concept_id"])
    _verify_deterministic_bounds(repo_root, manifest, progress)

    subdir_dir = _ensure_safe_practica_subdir(repo_root, manifest["target_subdir"])
    target_dir = subdir_dir / manifest["folder_name"]
    rel_dir = f"practica/{manifest['target_subdir']}/{manifest['folder_name']}"

    if target_dir.exists() or target_dir.is_symlink():
        raise ScaffoldError(
            f"Protección create-only (anti-trampa): '{rel_dir}' ya existe. "
            "Este script jamás sobrescribe ni modifica ejercicios existentes del alumno.",
            code="target_already_exists",
        )

    # Atomic directory creation (fails if created concurrently)
    try:
        os.mkdir(target_dir)
    except FileExistsError as exc:
        raise ScaffoldError(
            f"Protección create-only (anti-trampa): '{rel_dir}' ya existe.",
            code="target_already_exists",
        ) from exc

    resolved_target = target_dir.resolve()
    created_files: list[str] = []
    try:
        for fentry in manifest["files"]:
            rel_file = fentry["path"]
            dest_file = target_dir / rel_file
            dest_parent = dest_file.parent

            # Ensure nested parents are created strictly inside target_dir
            dest_parent.mkdir(parents=True, exist_ok=True)
            resolved_parent = dest_parent.resolve()
            try:
                resolved_parent.relative_to(resolved_target)
            except ValueError as exc:
                raise ScaffoldError(
                    f"Seguridad: la ruta '{rel_file}' intenta escapar de '{rel_dir}'.",
                    code="path_escape",
                ) from exc

            _write_file_exclusive(dest_file, fentry["content"])
            created_files.append(f"{rel_dir}/{rel_file}")
    except Exception:
        # Roll back ONLY the brand-new directory created in this invocation
        shutil.rmtree(target_dir, ignore_errors=True)
        raise

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "concept_id": manifest["concept_id"],
        "modality": manifest["modality"],
        "level": manifest["level"],
        "rounds": rounds,
        "starter_count": manifest["starter_count"],
        "test_count": manifest["test_count"],
        "relative_dir": rel_dir,
        "created_dir": str(resolved_target),
        "files_created": created_files,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Materializador determinista create-only de prácticas en practica/ "
            "(preserva el bloqueo anti-trampa de Study Engine)."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--next-slot",
        action="store_true",
        help="Modo solo lectura: consulta el siguiente prefijo NN libre para --modality.",
    )
    parser.add_argument(
        "--modality",
        default=None,
        help="Modalidad para --next-slot (isolated, combined, debug, algorithm, local_project, github_project, timed_drill).",
    )
    parser.add_argument(
        "--manifest",
        default=None,
        help="Ruta al manifiesto JSON del ejercicio (o '-' para leer de stdin).",
    )
    parser.add_argument(
        "--validator-report",
        default=None,
        help="Ruta al reporte JSON aprobatorio emitido por readme-validator.",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=None,
        help="Número de rondas usadas en el bucle Generador <-> Validador (1 o 2).",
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
        if args.next_slot:
            if not args.modality:
                raise ScaffoldError(
                    "Debes especificar --modality junto con --next-slot.",
                    code="missing_modality",
                )
            result = cmd_next_slot(repo_root, args.modality.strip())
        else:
            if not args.manifest or not args.validator_report or args.rounds is None:
                raise ScaffoldError(
                    "Debes proporcionar --manifest, --validator-report y --rounds (1 o 2), "
                    "o usar --next-slot --modality <mod>.",
                    code="missing_arguments",
                )
            result = cmd_scaffold(
                repo_root,
                manifest_path=args.manifest,
                validator_report_path=args.validator_report,
                rounds=args.rounds,
            )
    except ScaffoldError as exc:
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
    elif args.next_slot:
        sys.stdout.write(
            f"[OK] Siguiente prefijo para '{result['modality']}' en "
            f"{result['relative_subdir']}/: {result['next_prefix']}\n"
        )
    else:
        sys.stdout.write(
            f"[OK] Práctica materializada en {result['relative_dir']}/ "
            f"({len(result['files_created'])} archivos, ronda {result['rounds']}/2)\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
