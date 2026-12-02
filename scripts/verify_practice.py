#!/usr/bin/env python3
"""Deterministic Red -> Green -> Lint practice verifier in /tmp (Study Engine v1.2).

Language-agnostic verification gate that reads `test_cmd` and `lint_cmd` from
`adapters/<tech>.yaml` (explicit `--adapter` or auto-resolved from `track.yaml`)
and validates candidate practice exercises strictly inside `/tmp` (or
`tempfile.gettempdir()`) BEFORE anything is materialized into `practica/`:

1. Security jail: rejects any staging or solution path outside `/tmp` /
   `tempfile.gettempdir()`, refuses root temp directories themselves, and blocks
   symlinks so repository files can never be modified or deleted.
2. Phase Red (`red`): executes `test_cmd` on an isolated copy of stubs + tests.
   Confirms tests do not pass trivially (`returncode != 0`) and distinguishes
   compilation errors from normal assertion failures in compiled languages.
3. Phase Green (`green`): overlays the ephemeral reference solution onto a fresh
   isolated copy inside `/tmp` and verifies `test_cmd` passes (`returncode == 0`).
4. Phase Lint (`lint`): executes the adapter's `lint_cmd` on the Green copy and
   verifies `returncode == 0`.
5. Guaranteed cleanup (`finally`): always removes the isolated working directory
   containing the applied reference solution, and optionally removes the staging
   directory in `/tmp` when `--cleanup` is passed.

Uses only the Python 3.9+ standard library. Never writes inside the repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_concept_bounds import resolve_adapter_path  # noqa: E402
from doctor import parse_adapter_yaml  # noqa: E402
from official_sources import OfficialSourcesError  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_TIMEOUT_SECONDS = 60
MAX_OUTPUT_CHARS = 8000

COMPILED_SLUGS: frozenset[str] = frozenset(
    {
        "go",
        "golang",
        "rust",
        "rs",
        "typescript",
        "ts",
        "c",
        "cpp",
        "java",
        "kotlin",
        "swift",
        "csharp",
        "dotnet",
    }
)

IGNORED_COPY_DIRS: frozenset[str] = frozenset(
    {".git", "__pycache__", ".pytest_cache", "node_modules", "target"}
)

GO_COMPILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\[build failed\]"),
    re.compile(r"\[setup failed\]"),
    re.compile(r"\bsyntax error:"),
    re.compile(r"\bundefined:"),
    re.compile(r"\bcannot use\b"),
    re.compile(r"\bimported and not used\b"),
    re.compile(r"\bdeclared and not used\b"),
    re.compile(r"\bnot enough arguments in call\b"),
    re.compile(r"\btoo many arguments in call\b"),
    re.compile(r"\bno Go files in\b"),
    re.compile(r"\bgo\.mod file not found\b"),
    re.compile(r"\bfound packages\b"),
    re.compile(r"\bis not in std\b"),
    re.compile(r"\bexpected '"),
)

RUST_COMPILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\berror\[E\d+\]:"),
    re.compile(r"\bcould not compile\b"),
    re.compile(r"\berror: aborting due to\b"),
    re.compile(r"\berror: expected\b"),
)

TS_COMPILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\berror TS\d+:"),
    re.compile(r"\bTSError:"),
    re.compile(r"\bSyntaxError:"),
)

GENERIC_COMPILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bcompilation failed\b", re.IGNORECASE),
    re.compile(r"\bbuild failed\b", re.IGNORECASE),
    re.compile(r"\bsyntax error\b", re.IGNORECASE),
    re.compile(r"\bundefined reference\b", re.IGNORECASE),
    re.compile(r"\bcannot find symbol\b", re.IGNORECASE),
)

PYTHON_SYNTAX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bSyntaxError:"),
    re.compile(r"\bIndentationError:"),
    re.compile(r"\bTabError:"),
)

WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class VerifyError(ValueError):
    """Structured error carrying a Spanish message and machine-readable code."""

    def __init__(self, message_es: str, code: str = "verify_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _allowed_temp_roots() -> tuple[Path, ...]:
    """Return deduplicated resolved temporary root directories (/tmp and gettempdir)."""
    candidates: list[Path] = [Path(tempfile.gettempdir()).resolve()]
    if os.name == "posix":
        posix_tmp = Path("/tmp").resolve()
        if posix_tmp not in candidates:
            candidates.append(posix_tmp)
    return tuple(candidates)


def _is_strictly_inside(target: Path, root: Path) -> bool:
    if target == root:
        return False
    try:
        rel = target.relative_to(root)
    except ValueError:
        return False
    return len(rel.parts) >= 1


def _allowed_lexical_temp_roots() -> tuple[Path, ...]:
    """Return deduplicated lexical and resolved temp roots (handles /tmp -> /private/tmp)."""
    candidates: list[Path] = []
    for cand in (
        Path(os.path.normpath(os.path.abspath(tempfile.gettempdir()))),
        Path(tempfile.gettempdir()).resolve(),
    ):
        if cand not in candidates:
            candidates.append(cand)
    if os.name == "posix":
        for cand in (Path("/tmp"), Path("/tmp").resolve()):
            if cand not in candidates:
                candidates.append(cand)
    return tuple(candidates)


def ensure_within_temp(path: Path, *, label: str, must_exist: bool = True) -> Path:
    """Validate that `path` lives strictly inside /tmp (or tempfile.gettempdir())."""
    raw = str(path).strip()
    if not raw:
        raise VerifyError(f"La ruta '{label}' está vacía.", code="empty_path")

    if path.is_symlink():
        raise VerifyError(
            f"Seguridad: la ruta '{label}' ({path}) no puede ser un enlace simbólico.",
            code="symlink_not_allowed",
        )

    lexical = Path(os.path.normpath(os.path.abspath(raw)))
    resolved = path.resolve(strict=False)
    allowed_roots = _allowed_temp_roots()
    lexical_roots = _allowed_lexical_temp_roots()
    if not any(_is_strictly_inside(lexical, root) for root in lexical_roots) or not any(
        _is_strictly_inside(resolved, root) for root in allowed_roots
    ):
        roots_desc = ", ".join(str(r) for r in allowed_roots)
        raise VerifyError(
            f"Seguridad: la ruta '{label}' ({path}) está fuera del directorio temporal "
            f"permitido ({roots_desc}). Nunca se opera fuera de /tmp.",
            code="path_outside_tmp",
        )

    if must_exist and not resolved.exists():
        raise VerifyError(
            f"No se encontró '{label}' en la ruta temporal: {resolved}",
            code=f"missing_{label}",
        )

    return resolved


def _assert_tree_no_symlinks(root_path: Path, label: str) -> None:
    """Reject any symlink inside a staging or solution tree."""
    if root_path.is_symlink():
        raise VerifyError(
            f"Seguridad: '{label}' ({root_path}) no puede contener enlaces simbólicos.",
            code="symlink_not_allowed",
        )
    if not root_path.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        dp = Path(dirpath)
        for name in list(dirnames) + list(filenames):
            entry = dp / name
            if entry.is_symlink():
                raise VerifyError(
                    f"Seguridad: enlace simbólico prohibido dentro de '{label}': {entry}",
                    code="symlink_not_allowed",
                )


def _truncate_output(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    omitted = len(cleaned) - limit
    return f"{cleaned[:limit]}\n... [truncado: {omitted} caracteres omitidos]"


def resolve_adapter_config(
    repo_root: Path,
    *,
    adapter_arg: str | None = None,
    test_cmd_override: str | None = None,
    lint_cmd_override: str | None = None,
) -> dict[str, Any]:
    """Load adapter YAML from --adapter (path or slug) or track.yaml."""
    adapter_path: Path | None = None
    if adapter_arg is not None and adapter_arg.strip():
        raw = adapter_arg.strip()
        cand_direct = Path(raw)
        cand_repo = repo_root / raw
        cand_slug = repo_root / "adapters" / f"{raw.lower()}.yaml"
        if cand_direct.is_file():
            adapter_path = cand_direct.resolve()
        elif cand_repo.is_file():
            adapter_path = cand_repo.resolve()
        elif cand_slug.is_file():
            adapter_path = cand_slug.resolve()
        else:
            raise VerifyError(
                f"No se encontró el adaptador '{raw}' (ni como ruta ni en adapters/{raw.lower()}.yaml).",
                code="adapter_not_found",
            )
    else:
        adapter_path = resolve_adapter_path(repo_root)
        if adapter_path is None or not adapter_path.is_file():
            raise VerifyError(
                "No se pudo resolver un adaptador desde track.yaml. "
                "Configura 'adapter'/'technology_slug' en track.yaml o pasa --adapter <slug|ruta>.",
                code="adapter_not_found",
            )

    try:
        data = parse_adapter_yaml(adapter_path)
    except (OSError, UnicodeDecodeError, ValueError, OfficialSourcesError) as exc:
        raise VerifyError(
            f"Error leyendo el adaptador '{adapter_path}': {exc}",
            code="invalid_adapter",
        ) from exc

    slug = str(data.get("slug") or adapter_path.stem).strip().lower()
    language = str(data.get("language") or slug).strip()
    file_extension = str(data.get("file_extension") or "").strip()
    test_cmd = (
        test_cmd_override.strip()
        if test_cmd_override is not None
        else str(data.get("test_cmd") or "").strip()
    )
    lint_cmd = (
        lint_cmd_override.strip()
        if lint_cmd_override is not None
        else str(data.get("lint_cmd") or "").strip()
    )

    if not test_cmd:
        raise VerifyError(
            f"El adaptador '{adapter_path.name}' no define 'test_cmd' y no se pasó --test-cmd.",
            code="missing_test_cmd",
        )

    explicit_compiled = data.get("compiled")
    if isinstance(explicit_compiled, bool):
        is_compiled = explicit_compiled
    else:
        is_compiled = slug in COMPILED_SLUGS

    return {
        "slug": slug,
        "language": language,
        "file_extension": file_extension,
        "path": str(adapter_path),
        "is_compiled": is_compiled,
        "test_cmd": test_cmd,
        "lint_cmd": lint_cmd,
    }


def _resolve_staging_layout(
    staging_dir: Path,
    solution_arg: Path | None,
) -> tuple[Path, Path, Path]:
    """Validate and resolve (staging_dir, stubs_dir, solution_path) strictly in /tmp."""
    resolved_staging = ensure_within_temp(staging_dir, label="staging_dir", must_exist=True)
    if not resolved_staging.is_dir():
        raise VerifyError(
            f"staging_dir debe ser un directorio existente en /tmp: {resolved_staging}",
            code="staging_not_dir",
        )

    stubs_candidate = resolved_staging / "stubs"
    if stubs_candidate.exists():
        if stubs_candidate.is_symlink() or not stubs_candidate.is_dir():
            raise VerifyError(
                f"'{stubs_candidate}' debe ser un directorio real dentro de staging_dir.",
                code="invalid_stubs_dir",
            )
        stubs_dir = stubs_candidate.resolve()
    else:
        stubs_dir = resolved_staging

    if solution_arg is not None:
        solution_path = ensure_within_temp(solution_arg, label="solution", must_exist=True)
    else:
        detected: Path | None = None
        for cand_name in ("solution", "reference"):
            cand = resolved_staging / cand_name
            if cand.exists():
                detected = ensure_within_temp(cand, label="solution", must_exist=True)
                break
        if detected is None:
            raise VerifyError(
                "No se encontró la solución de referencia efímera. "
                "Pasa --solution <ruta_en_/tmp> o colócala en <staging_dir>/solution/.",
                code="missing_solution",
            )
        solution_path = detected

    if solution_path == stubs_dir:
        raise VerifyError(
            "La ruta de la solución de referencia no puede coincidir con el directorio de stubs.",
            code="solution_equals_stubs",
        )

    _assert_tree_no_symlinks(stubs_dir, "stubs_dir")
    _assert_tree_no_symlinks(solution_path, "solution")
    return resolved_staging, stubs_dir, solution_path


def _is_relative_to(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def _is_test_filename(rel_path: Path, slug: str) -> bool:
    name = rel_path.name.lower()
    parts_lower = [p.lower() for p in rel_path.parts]
    if slug in ("go", "golang"):
        return name.endswith("_test.go")
    if slug in ("python", "py", "python3"):
        return name.startswith("test_") or name.endswith("_test.py") or name == "__init__.py"
    if slug in ("rust", "rs"):
        return "tests" in parts_lower[:-1] or name.endswith("_test.rs")
    if slug in ("typescript", "ts", "javascript", "js"):
        return name.endswith(".test.ts") or name.endswith(".spec.ts") or name.endswith(".test.js")
    return "test" in rel_path.stem.lower()


def _detect_has_starter_files(
    stubs_dir: Path,
    *,
    file_extension: str,
    slug: str,
    exclude_path: Path | None = None,
) -> bool:
    """Return True if stubs_dir contains at least one non-test source file."""
    ext = file_extension.lower()
    for dirpath, dirnames, filenames in os.walk(stubs_dir, followlinks=False):
        dp = Path(dirpath)
        dirnames[:] = [
            d
            for d in dirnames
            if d not in IGNORED_COPY_DIRS
            and (exclude_path is None or (dp / d).resolve() != exclude_path)
        ]
        for fname in filenames:
            fpath = (dp / fname).resolve()
            if exclude_path is not None and (
                fpath == exclude_path or _is_relative_to(fpath, exclude_path)
            ):
                continue
            if ext and fpath.suffix.lower() != ext:
                continue
            rel = fpath.relative_to(stubs_dir)
            if not _is_test_filename(rel, slug):
                return True
    return False


def _copy_stubs_tree(
    stubs_dir: Path,
    dest_dir: Path,
    *,
    exclude_path: Path | None = None,
) -> None:
    """Copy stubs_dir into dest_dir, excluding nested solution paths and build caches."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    for dirpath, dirnames, filenames in os.walk(stubs_dir, followlinks=False):
        dp = Path(dirpath)
        rel_dir = dp.relative_to(stubs_dir)
        kept_dirs: list[str] = []
        for dname in dirnames:
            if dname in IGNORED_COPY_DIRS:
                continue
            child = (dp / dname).resolve()
            if exclude_path is not None and (
                child == exclude_path or _is_relative_to(child, exclude_path)
            ):
                continue
            kept_dirs.append(dname)
            (dest_dir / rel_dir / dname).mkdir(parents=True, exist_ok=True)
        dirnames[:] = kept_dirs

        for fname in filenames:
            src_file = (dp / fname).resolve()
            if exclude_path is not None and (
                src_file == exclude_path or _is_relative_to(src_file, exclude_path)
            ):
                continue
            dst_file = dest_dir / rel_dir / fname
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)


def _validate_rel_posix_path(rel_str: str) -> Path:
    cleaned = rel_str.strip()
    if not cleaned or "\\" in cleaned or cleaned.startswith("/") or WINDOWS_DRIVE_RE.match(cleaned):
        raise VerifyError(
            f"Ruta relativa destino inválida en --target-file: {rel_str!r}.",
            code="invalid_target_file",
        )
    parts = cleaned.split("/")
    if any(p in ("", ".", "..", ".git") for p in parts):
        raise VerifyError(
            f"Ruta relativa con segmentos prohibidos en --target-file: {rel_str!r}.",
            code="invalid_target_file",
        )
    return Path(*parts)


def _apply_reference_solution(
    solution_path: Path,
    green_dir: Path,
    *,
    target_file: str | None = None,
) -> list[str]:
    """Overlay reference solution file(s) strictly inside green_dir."""
    resolved_green = green_dir.resolve()
    applied: list[str] = []

    if solution_path.is_dir():
        for dirpath, dirnames, filenames in os.walk(solution_path, followlinks=False):
            dp = Path(dirpath)
            dirnames[:] = [d for d in dirnames if d not in IGNORED_COPY_DIRS]
            for fname in filenames:
                src_file = dp / fname
                rel = src_file.relative_to(solution_path)
                dst_file = (green_dir / rel).resolve(strict=False)
                if not _is_strictly_inside(dst_file, resolved_green):
                    raise VerifyError(
                        f"Seguridad: el archivo de solución '{rel}' escapa de la copia temporal.",
                        code="solution_path_escape",
                    )
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
                applied.append(rel.as_posix())
        if not applied:
            raise VerifyError(
                f"La carpeta de solución de referencia está vacía: {solution_path}",
                code="empty_solution",
            )
        return sorted(applied)

    if solution_path.is_file():
        if target_file is not None and target_file.strip():
            rel_target = _validate_rel_posix_path(target_file)
        else:
            matches: list[Path] = []
            for dirpath, dirnames, filenames in os.walk(green_dir, followlinks=False):
                dp = Path(dirpath)
                dirnames[:] = [d for d in dirnames if d not in IGNORED_COPY_DIRS]
                if solution_path.name in filenames:
                    matches.append((dp / solution_path.name).relative_to(green_dir))
            if len(matches) == 1:
                rel_target = matches[0]
            elif len(matches) == 0:
                rel_target = Path(solution_path.name)
            else:
                root_match = Path(solution_path.name)
                if root_match in matches:
                    rel_target = root_match
                else:
                    raise VerifyError(
                        f"Se encontraron múltiples archivos llamados '{solution_path.name}' en stubs/. "
                        "Pasa --solution como carpeta con estructura relativa o especifica --target-file.",
                        code="ambiguous_solution_target",
                    )

        dst_file = (green_dir / rel_target).resolve(strict=False)
        if not _is_strictly_inside(dst_file, resolved_green):
            raise VerifyError(
                f"Seguridad: el archivo destino '{rel_target}' escapa de la copia temporal.",
                code="solution_path_escape",
            )
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(solution_path, dst_file)
        return [rel_target.as_posix()]

    raise VerifyError(
        f"La ruta de solución no es ni archivo ni directorio regular: {solution_path}",
        code="invalid_solution_type",
    )


def _prepare_argv(cmd_str: str) -> list[str]:
    argv = shlex.split(cmd_str)
    if not argv:
        raise VerifyError("El comando configurado está vacío.", code="empty_command")
    if argv[0] in ("python3", "python") and shutil.which(argv[0]) is None:
        argv[0] = sys.executable
    return argv


def _run_command(cmd_str: str, cwd: Path, timeout: int) -> dict[str, Any]:
    argv = _prepare_argv(cmd_str)
    started = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        return {
            "command": cmd_str,
            "returncode": proc.returncode,
            "duration_ms": duration_ms,
            "stdout": _truncate_output(proc.stdout),
            "stderr": _truncate_output(proc.stderr),
        }
    except FileNotFoundError:
        duration_ms = int((time.monotonic() - started) * 1000)
        return {
            "command": cmd_str,
            "returncode": 127,
            "duration_ms": duration_ms,
            "stdout": "",
            "stderr": f"Comando no encontrado: {argv[0]}",
        }
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        timeout_msg = f"Tiempo de espera agotado ({timeout}s) ejecutando: {cmd_str}"
        combined_err = f"{err}\n{timeout_msg}".strip() if err else timeout_msg
        return {
            "command": cmd_str,
            "returncode": 124,
            "duration_ms": duration_ms,
            "stdout": _truncate_output(out),
            "stderr": _truncate_output(combined_err),
        }
    except OSError as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        return {
            "command": cmd_str,
            "returncode": 1,
            "duration_ms": duration_ms,
            "stdout": "",
            "stderr": str(exc),
        }


def _classify_red_result(
    *,
    slug: str,
    is_compiled: bool,
    run_res: dict[str, Any],
) -> tuple[bool, str]:
    """Distinguish compilation/syntax errors from normal test assertion failures."""
    rc = run_res["returncode"]
    if rc == 0:
        return False, "trivial_pass"
    if rc == 127:
        return False, "command_not_found"
    if rc == 124:
        return False, "timeout"

    combined = f"{run_res.get('stdout', '')}\n{run_res.get('stderr', '')}"

    if is_compiled:
        if slug in ("go", "golang"):
            has_compile_marker = any(pat.search(combined) for pat in GO_COMPILE_PATTERNS)
            has_test_fail = "--- FAIL:" in combined
            if has_compile_marker or (rc == 2 and not has_test_fail):
                return True, "compile_error"
            return False, "assertion_failure"

        if slug in ("rust", "rs"):
            has_compile_marker = any(pat.search(combined) for pat in RUST_COMPILE_PATTERNS)
            has_test_fail = "test result: FAILED." in combined
            if has_compile_marker and not has_test_fail:
                return True, "compile_error"
            return False, "assertion_failure"

        if slug in ("typescript", "ts"):
            if any(pat.search(combined) for pat in TS_COMPILE_PATTERNS):
                return True, "compile_error"
            return False, "assertion_failure"

        if any(pat.search(combined) for pat in GENERIC_COMPILE_PATTERNS):
            return True, "compile_error"
        return False, "assertion_failure"

    if slug in ("python", "py", "python3"):
        if any(pat.search(combined) for pat in PYTHON_SYNTAX_PATTERNS):
            return False, "syntax_error"

    return False, "assertion_failure"


def _remove_tmp_target(path: Path) -> None:
    """Safely delete a file or directory verified strictly inside /tmp."""
    ensure_within_temp(path, label="cleanup_target", must_exist=False)
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=False)
    elif path.exists():
        path.unlink()


def _empty_result(
    *,
    staging_dir: Path,
    cleanup_requested: bool,
    errors: list[str],
    adapter: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": False,
        "adapter": adapter,
        "staging_dir": str(staging_dir),
        "stubs_dir": None,
        "solution_path": None,
        "red": {
            "passed": False,
            "skipped": True,
            "command": "",
            "returncode": None,
            "compile_error": False,
            "failure_kind": "not_run",
            "has_starter_files": False,
            "duration_ms": 0,
            "stdout": "",
            "stderr": "",
        },
        "green": {
            "passed": False,
            "skipped": True,
            "command": "",
            "returncode": None,
            "applied_files": [],
            "duration_ms": 0,
            "stdout": "",
            "stderr": "",
        },
        "lint": {
            "passed": False,
            "skipped": True,
            "command": "",
            "returncode": None,
            "duration_ms": 0,
            "stdout": "",
            "stderr": "",
        },
        "cleanup": {
            "work_dir_removed": False,
            "staging_removed": False,
            "cleanup_requested": cleanup_requested,
        },
        "errors": errors,
    }


def verify_practice(
    *,
    staging_dir: Path,
    solution_path: Path | None = None,
    adapter_arg: str | None = None,
    repo_root: Path | None = None,
    target_file: str | None = None,
    test_cmd_override: str | None = None,
    lint_cmd_override: str | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    cleanup: bool = False,
    allow_red_compile_error: bool = False,
) -> dict[str, Any]:
    """Run the Red -> Green -> Lint verification gate strictly inside /tmp."""
    resolved_repo = (
        repo_root.resolve() if repo_root is not None else Path(__file__).resolve().parent.parent
    )

    try:
        # 1. Validate /tmp security jail BEFORE creating or deleting anything.
        resolved_staging, stubs_dir, resolved_solution = _resolve_staging_layout(
            staging_dir, solution_path
        )
        adapter = resolve_adapter_config(
            resolved_repo,
            adapter_arg=adapter_arg,
            test_cmd_override=test_cmd_override,
            lint_cmd_override=lint_cmd_override,
        )
    except VerifyError as exc:
        return _empty_result(
            staging_dir=staging_dir,
            cleanup_requested=cleanup,
            errors=[exc.message_es],
        )

    exclude_inside_stubs: Path | None = (
        resolved_solution if _is_relative_to(resolved_solution, stubs_dir) else None
    )
    has_starter_files = _detect_has_starter_files(
        stubs_dir,
        file_extension=adapter["file_extension"],
        slug=adapter["slug"],
        exclude_path=exclude_inside_stubs,
    )

    work_dir = Path(tempfile.mkdtemp(prefix="study_engine_verify_run_")).resolve()
    errors: list[str] = []
    red_report: dict[str, Any] = {}
    green_report: dict[str, Any] = {}
    lint_report: dict[str, Any] = {}

    try:
        # --- Phase Red ---
        red_dir = work_dir / "red"
        _copy_stubs_tree(stubs_dir, red_dir, exclude_path=exclude_inside_stubs)
        red_run = _run_command(adapter["test_cmd"], cwd=red_dir, timeout=timeout)
        compile_error, failure_kind = _classify_red_result(
            slug=adapter["slug"],
            is_compiled=adapter["is_compiled"],
            run_res=red_run,
        )

        if failure_kind == "trivial_pass":
            red_passed = False
            errors.append(
                "Fase Roja fallida: los tests pasaron trivialmente sobre los stubs (returncode=0)."
            )
        elif failure_kind == "command_not_found":
            red_passed = False
            errors.append(
                f"Fase Roja fallida: no se encontró el comando de tests ({adapter['test_cmd']})."
            )
        elif failure_kind == "timeout":
            red_passed = False
            errors.append(
                f"Fase Roja fallida: tiempo de espera agotado ({timeout}s) ejecutando los tests."
            )
        elif compile_error:
            if allow_red_compile_error or not has_starter_files:
                red_passed = True
            else:
                red_passed = False
                errors.append(
                    "Fase Roja fallida: error de compilación en los stubs/tests en lugar de un "
                    "fallo normal de aserciones (corrige los stubs o pasa --allow-red-compile-error "
                    "si no hay archivo starter)."
                )
        elif failure_kind == "syntax_error":
            if allow_red_compile_error or not has_starter_files:
                red_passed = True
            else:
                red_passed = False
                errors.append(
                    "Fase Roja fallida: error de sintaxis en los stubs/tests en lugar de un fallo "
                    "normal de aserciones."
                )
        else:
            red_passed = True

        red_report = {
            "passed": red_passed,
            "skipped": False,
            "command": red_run["command"],
            "returncode": red_run["returncode"],
            "compile_error": compile_error,
            "failure_kind": failure_kind,
            "has_starter_files": has_starter_files,
            "duration_ms": red_run["duration_ms"],
            "stdout": red_run["stdout"],
            "stderr": red_run["stderr"],
        }

        # --- Phase Green ---
        green_dir = work_dir / "green"
        _copy_stubs_tree(stubs_dir, green_dir, exclude_path=exclude_inside_stubs)
        applied_files = _apply_reference_solution(
            resolved_solution,
            green_dir,
            target_file=target_file,
        )
        green_run = _run_command(adapter["test_cmd"], cwd=green_dir, timeout=timeout)
        green_passed = green_run["returncode"] == 0
        if not green_passed:
            errors.append(
                f"Fase Verde fallida: la solución de referencia no pasó los tests "
                f"(returncode={green_run['returncode']})."
            )

        green_report = {
            "passed": green_passed,
            "skipped": False,
            "command": green_run["command"],
            "returncode": green_run["returncode"],
            "applied_files": applied_files,
            "duration_ms": green_run["duration_ms"],
            "stdout": green_run["stdout"],
            "stderr": green_run["stderr"],
        }

        # --- Phase Lint ---
        lint_cmd = adapter["lint_cmd"]
        if lint_cmd:
            lint_run = _run_command(lint_cmd, cwd=green_dir, timeout=timeout)
            lint_passed = lint_run["returncode"] == 0
            if not lint_passed:
                errors.append(
                    f"Linter fallido ({lint_cmd}, returncode={lint_run['returncode']})."
                )
            lint_report = {
                "passed": lint_passed,
                "skipped": False,
                "command": lint_run["command"],
                "returncode": lint_run["returncode"],
                "duration_ms": lint_run["duration_ms"],
                "stdout": lint_run["stdout"],
                "stderr": lint_run["stderr"],
            }
        else:
            lint_report = {
                "passed": True,
                "skipped": True,
                "command": "",
                "returncode": 0,
                "duration_ms": 0,
                "stdout": "",
                "stderr": "",
            }
    except VerifyError as exc:
        errors.append(exc.message_es)
    finally:
        # Guaranteed cleanup of isolated working copy containing reference solution.
        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir_removed = not work_dir.exists()

        staging_removed = False
        if cleanup:
            try:
                if resolved_staging.exists():
                    _remove_tmp_target(resolved_staging)
                if resolved_solution.exists() and not _is_relative_to(
                    resolved_solution, resolved_staging
                ):
                    _remove_tmp_target(resolved_solution)
                staging_removed = not resolved_staging.exists()
            except (OSError, VerifyError) as exc:
                errors.append(f"Error al limpiar staging en /tmp: {exc}")

    # Fill default phase blocks if an exception interrupted mid-run
    if not red_report:
        red_report = _empty_result(
            staging_dir=resolved_staging, cleanup_requested=cleanup, errors=[]
        )["red"]
    if not green_report:
        green_report = _empty_result(
            staging_dir=resolved_staging, cleanup_requested=cleanup, errors=[]
        )["green"]
    if not lint_report:
        lint_report = _empty_result(
            staging_dir=resolved_staging, cleanup_requested=cleanup, errors=[]
        )["lint"]

    ok = (
        bool(red_report.get("passed"))
        and bool(green_report.get("passed"))
        and bool(lint_report.get("passed"))
        and len(errors) == 0
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "adapter": adapter,
        "staging_dir": str(resolved_staging),
        "stubs_dir": str(stubs_dir),
        "solution_path": str(resolved_solution),
        "red": red_report,
        "green": green_report,
        "lint": lint_report,
        "cleanup": {
            "work_dir_removed": work_dir_removed,
            "staging_removed": staging_removed,
            "cleanup_requested": cleanup,
        },
        "errors": errors,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Compuerta determinista Red -> Green -> Lint en /tmp para verificar "
            "prácticas antes de materializarlas en practica/."
        )
    )
    parser.add_argument(
        "--staging-dir",
        type=Path,
        required=True,
        help="Directorio temporal en /tmp con stubs/ (o el paquete con stubs + tests).",
    )
    parser.add_argument(
        "--solution",
        type=Path,
        default=None,
        help=(
            "Archivo o carpeta temporal en /tmp con la solución de referencia efímera "
            "(por defecto usa <staging-dir>/solution o <staging-dir>/reference)."
        ),
    )
    parser.add_argument(
        "--adapter",
        default=None,
        help="Slug o ruta del adaptador YAML (ej. 'go' o 'adapters/go.yaml'; por defecto se lee de track.yaml).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--target-file",
        default=None,
        help="Ruta relativa POSIX dentro del paquete destino cuando --solution es un archivo único.",
    )
    parser.add_argument(
        "--test-cmd",
        default=None,
        help="Sobrescribe opcionalmente el comando de tests del adaptador.",
    )
    parser.add_argument(
        "--lint-cmd",
        default=None,
        help="Sobrescribe opcionalmente el comando de linter del adaptador (cadena vacía lo omite).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Timeout en segundos por comando (por defecto: {DEFAULT_TIMEOUT_SECONDS}).",
    )
    parser.add_argument(
        "--allow-red-compile-error",
        action="store_true",
        help="Permite que la Fase Roja falle por error de compilación incluso cuando existen archivos starter.",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="Elimina también --staging-dir (y --solution si es independiente) en /tmp al finalizar.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Imprime el reporte determinista en JSON estricto.",
    )
    return parser


def _print_human_summary(report: dict[str, Any]) -> None:
    status = "OK" if report["ok"] else "FAIL"
    adapter = report.get("adapter") or {}
    lang = adapter.get("language") or "desconocido"
    sys.stdout.write(f"=== Study Engine Verify Practice [{status}] ({lang}) ===\n")

    red = report["red"]
    red_tag = "OK" if red["passed"] else "FAIL"
    sys.stdout.write(
        f"[{red_tag:4s}] RED   rc={red['returncode']} kind={red['failure_kind']} "
        f"compile_error={red['compile_error']}\n"
    )

    green = report["green"]
    green_tag = "OK" if green["passed"] else "FAIL"
    sys.stdout.write(
        f"[{green_tag:4s}] GREEN rc={green['returncode']} applied={green['applied_files']}\n"
    )

    lint = report["lint"]
    lint_tag = "SKIP" if lint.get("skipped") else ("OK" if lint["passed"] else "FAIL")
    sys.stdout.write(
        f"[{lint_tag:4s}] LINT  rc={lint['returncode']} cmd={lint['command'] or '(omitido)'}\n"
    )

    cleanup = report["cleanup"]
    sys.stdout.write(
        f"[INFO] CLEANUP work_dir_removed={cleanup['work_dir_removed']} "
        f"staging_removed={cleanup['staging_removed']}\n"
    )

    for err in report["errors"]:
        sys.stderr.write(f"[ERROR] {err}\n")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    report = verify_practice(
        staging_dir=args.staging_dir,
        solution_path=args.solution,
        adapter_arg=args.adapter,
        repo_root=args.repo_root,
        target_file=args.target_file,
        test_cmd_override=args.test_cmd,
        lint_cmd_override=args.lint_cmd,
        timeout=args.timeout,
        cleanup=args.cleanup,
        allow_red_compile_error=args.allow_red_compile_error,
    )

    if args.as_json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        _print_human_summary(report)

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
