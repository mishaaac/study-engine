#!/usr/bin/env python3
"""Environment and repository health check for Study Engine (Phases 0-4).

Verifies:
1. Repository structure, .gitignore copyright shield, and PreToolUse guard hook (5/5 probes).
2. Antigravity CLI (agy) installation and version.
3. Context7 MCP availability (with clear sandbox awareness).
4. Terminal sandbox readiness (agy --sandbox + OS sandbox backend).
5. Python runtime and target language runtime configured in track.yaml.
6. Ecosystem adapter schema and toolchain binaries (adapters/<slug>.yaml).
7. Source mode readiness ("books" vs "official_only" + official_sources.yaml).

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from official_sources import OfficialSourcesError, load_official_sources, parse_yaml_text  # noqa: E402
from rewards import RewardsError, load_rewards  # noqa: E402

REQUIRED_ADAPTER_KEYS: tuple[str, ...] = (
    "schema_version",
    "language",
    "slug",
    "file_extension",
    "version_cmd",
    "test_cmd",
    "format_cmd",
    "lint_cmd",
    "optional_lint_cmd",
    "context7_library",
    "official_docs_url",
)

NON_EMPTY_ADAPTER_KEYS: tuple[str, ...] = (
    "language",
    "slug",
    "file_extension",
    "version_cmd",
    "test_cmd",
    "format_cmd",
    "lint_cmd",
    "context7_library",
    "official_docs_url",
)

VALID_SOURCE_MODES: frozenset[str] = frozenset({"books", "official_only"})
ADAPTER_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MUTATING_FORMAT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bgofmt\b.*\s-w\b", "gofmt -w modifica archivos; usa 'gofmt -l .'"),
    (r"\bprettier\b.*\s--write\b", "prettier --write modifica archivos; usa 'prettier --check .'"),
    (r"\beslint\b.*\s--fix\b", "eslint --fix modifica archivos; omite --fix"),
    (r"\bruff\s+check\b.*\s--fix\b", "ruff check --fix modifica archivos; omite --fix"),
)

REQUIRED_FILES: tuple[str, ...] = (
    "AGENTS.md",
    ".gitignore",
    "track.yaml",
    ".agents/hooks.json",
    "scripts/guard_workspace.py",
    ".agents/skills/init-engine/SKILL.md",
    ".agents/skills/doctor/SKILL.md",
)

REQUIRED_DIRS: tuple[str, ...] = (
    "libros_raw",
    ".ai_kb",
    "state",
    "vault",
    "practica",
    "adapters",
    "scripts",
    "infografias",
)

MASCOT_ALLOWED_EXTENSIONS: tuple[str, ...] = (".webp", ".png", ".svg")
MASCOT_RASTER_EXTENSIONS: tuple[str, ...] = (".webp", ".png")
MASCOT_BASE_POSES: tuple[str, ...] = (
    "professor",
    "pointer",
    "warning",
    "celebrate",
)
MASCOT_GO_POSES: tuple[str, ...] = (
    "professor",
    "pointer",
    "warning",
    "celebrate",
    "concurrency",
    "channels",
)
MASCOT_PYTHON_POSES: tuple[str, ...] = (
    "professor",
    "pointer",
    "warning",
    "celebrate",
    "async",
    "dataflow",
)
DEFAULT_MAX_MASCOT_BYTES: int = 1024 * 1024  # 1 MiB safe limit per mascot asset
MASCOT_IGNORED_METADATA_FILES: frozenset[str] = frozenset(
    {".DS_Store", "Thumbs.db", ".gitkeep", "CREDITS.md", "LICENSE", "LICENSE.txt", "README.md"}
)

REQUIRED_BASE_MASCOTS: tuple[str, ...] = (
    "professor.svg",
    "pointer.svg",
    "warning.svg",
    "celebrate.svg",
)

REQUIRED_GO_MASCOTS: tuple[str, ...] = (
    "professor.svg",
    "pointer.svg",
    "warning.svg",
    "celebrate.svg",
    "concurrency.svg",
    "channels.svg",
)

REQUIRED_PYTHON_MASCOTS: tuple[str, ...] = (
    "professor.svg",
    "pointer.svg",
    "warning.svg",
    "celebrate.svg",
    "async.svg",
    "dataflow.svg",
)

REQUIRED_GENERIC_MASCOTS: tuple[str, ...] = REQUIRED_BASE_MASCOTS

REQUIRED_GITIGNORE_PATTERNS: tuple[str, ...] = (
    "libros_raw/*",
    "!libros_raw/.gitkeep",
    ".ai_kb/*",
    "!.ai_kb/.gitkeep",
)

# Map normalized technology_slug -> candidate version commands (checked in order)
RUNTIME_COMMANDS: dict[str, list[list[str]]] = {
    "go": [["go", "version"]],
    "golang": [["go", "version"]],
    "python": [[sys.executable, "--version"]],
    "python3": [[sys.executable, "--version"]],
    "py": [[sys.executable, "--version"]],
    "typescript": [["node", "--version"]],
    "ts": [["node", "--version"]],
    "javascript": [["node", "--version"]],
    "js": [["node", "--version"]],
    "node": [["node", "--version"]],
    "nodejs": [["node", "--version"]],
    "rust": [["rustc", "--version"]],
    "rs": [["rustc", "--version"]],
    "java": [["java", "-version"]],
    "csharp": [["dotnet", "--version"]],
    "dotnet": [["dotnet", "--version"]],
    "cpp": [["g++", "--version"], ["clang++", "--version"]],
    "c": [["gcc", "--version"], ["clang", "--version"]],
    "ruby": [["ruby", "--version"]],
    "php": [["php", "--version"]],
    "kotlin": [["kotlinc", "-version"]],
    "swift": [["swift", "--version"]],
    "elixir": [["elixir", "--version"]],
}


@dataclass
class CheckResult:
    id: str
    name: str
    status: str  # "OK" | "WARN" | "FAIL" | "INFO"
    detail: str
    hint: str = ""


def _strip_yaml_comment(raw_value: str) -> str:
    """Strip inline YAML comments outside single/double quotes."""
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(raw_value):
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
            if idx == 0 or raw_value[idx - 1].isspace():
                return raw_value[:idx].strip()
    return raw_value.strip()


def _parse_yaml_scalar(value: str) -> Any:
    cleaned = _strip_yaml_comment(value)
    if not cleaned:
        return ""
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
        return cleaned[1:-1]
    if cleaned.lower() == "true":
        return True
    if cleaned.lower() == "false":
        return False
    if cleaned.lower() in ("null", "~"):
        return None
    if cleaned.isdigit():
        return int(cleaned)
    return cleaned


def parse_simple_yaml(path: Path) -> dict[str, Any]:
    """Parse flat and one-level nested YAML mappings (sufficient for track.yaml / adapters)."""
    data: dict[str, Any] = {}
    current_section: str | None = None

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if ":" not in stripped:
            continue

        key, raw_val = stripped.split(":", 1)
        key = key.strip()
        parsed_val = _parse_yaml_scalar(raw_val)

        if indent == 0:
            if raw_val.strip() == "" or _strip_yaml_comment(raw_val) == "":
                data[key] = {}
                current_section = key
            else:
                data[key] = parsed_val
                current_section = None
        elif current_section is not None and isinstance(data.get(current_section), dict):
            data[current_section][key] = parsed_val

    return data


def parse_adapter_yaml(path: Path) -> dict[str, Any]:
    """Parse an adapter YAML file supporting optional nested sections like concept_guards."""
    text = path.read_text(encoding="utf-8")
    parsed = parse_yaml_text(text)
    if not isinstance(parsed, dict):
        raise ValueError(f"El adaptador '{path.name}' debe ser un mapeo YAML en la raíz.")
    return parsed


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    stdin_text: str | None = None,
    timeout: int = 5,
) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"Comando no encontrado: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"Tiempo de espera agotado ({timeout}s) ejecutando: {' '.join(cmd)}"
    except OSError as exc:
        return 1, "", str(exc)


def _first_line(text: str) -> str:
    for line in text.splitlines():
        clean = line.strip()
        if clean:
            return clean
    return ""


def check_structure(repo_root: Path) -> CheckResult:
    missing_files = [f for f in REQUIRED_FILES if not (repo_root / f).is_file()]
    missing_dirs = [d for d in REQUIRED_DIRS if not (repo_root / d).is_dir()]

    if not missing_files and not missing_dirs:
        return CheckResult(
            id="workspace_structure",
            name="Estructura base del repositorio",
            status="OK",
            detail=(
                f"{len(REQUIRED_FILES)} archivos base y {len(REQUIRED_DIRS)} carpetas "
                "verificados."
            ),
        )

    parts: list[str] = []
    if missing_files:
        parts.append(f"archivos faltantes: {', '.join(missing_files)}")
    if missing_dirs:
        parts.append(f"carpetas faltantes: {', '.join(missing_dirs)}")
    return CheckResult(
        id="workspace_structure",
        name="Estructura base del repositorio",
        status="FAIL",
        detail="; ".join(parts),
        hint="Verifica que el repositorio tenga completos los archivos y carpetas de Fase 0.",
    )


def check_gitignore(repo_root: Path) -> CheckResult:
    gitignore_path = repo_root / ".gitignore"
    if not gitignore_path.is_file():
        return CheckResult(
            id="gitignore_copyright",
            name="Blindaje de copyright (.gitignore)",
            status="FAIL",
            detail="No se encontró .gitignore en la raíz del repositorio.",
            hint="Crea .gitignore ignorando libros_raw/* y .ai_kb/* manteniendo sus .gitkeep.",
        )

    lines = {
        line.strip()
        for line in gitignore_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    missing = [p for p in REQUIRED_GITIGNORE_PATTERNS if p not in lines]
    if not missing:
        return CheckResult(
            id="gitignore_copyright",
            name="Blindaje de copyright (.gitignore)",
            status="OK",
            detail="libros_raw/* y .ai_kb/* están ignorados preservando .gitkeep.",
        )

    return CheckResult(
        id="gitignore_copyright",
        name="Blindaje de copyright (.gitignore)",
        status="FAIL",
        detail=f"Faltan reglas obligatorias en .gitignore: {', '.join(missing)}",
        hint="Agrega las reglas faltantes para evitar subir libros o .ai_kb a Git.",
    )


def check_workspace_guard(repo_root: Path) -> CheckResult:
    hooks_path = repo_root / ".agents" / "hooks.json"
    guard_path = repo_root / "scripts" / "guard_workspace.py"

    if not hooks_path.is_file() or not guard_path.is_file():
        return CheckResult(
            id="workspace_guard",
            name="Bloqueo físico anti-trampa (PreToolUse hook)",
            status="FAIL",
            detail="Falta .agents/hooks.json o scripts/guard_workspace.py.",
            hint="Configura el hook PreToolUse apuntando a scripts/guard_workspace.py.",
        )

    try:
        hooks_data = json.loads(hooks_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return CheckResult(
            id="workspace_guard",
            name="Bloqueo físico anti-trampa (PreToolUse hook)",
            status="FAIL",
            detail=f".agents/hooks.json no es JSON válido: {exc}",
            hint="Corrige la sintaxis JSON de .agents/hooks.json.",
        )

    # Verify PreToolUse hook references guard_workspace.py
    hook_cmd_found = False
    if isinstance(hooks_data, dict):
        for hook_spec in hooks_data.values():
            if not isinstance(hook_spec, dict) or hook_spec.get("enabled") is False:
                continue
            for matcher_group in hook_spec.get("PreToolUse", []):
                if not isinstance(matcher_group, dict):
                    continue
                for handler in matcher_group.get("hooks", []):
                    if isinstance(handler, dict) and "guard_workspace.py" in str(
                        handler.get("command", "")
                    ):
                        hook_cmd_found = True

    if not hook_cmd_found:
        return CheckResult(
            id="workspace_guard",
            name="Bloqueo físico anti-trampa (PreToolUse hook)",
            status="FAIL",
            detail=".agents/hooks.json no registra ningún hook PreToolUse hacia guard_workspace.py.",
            hint="Configura un matcher PreToolUse ejecutando guard_workspace.py.",
        )

    probes = [
        ("practica/test.txt", "write_file", {"Path": "practica/test.txt"}, "deny"),
        ("libros_raw/demo/01-cap.md", "write_to_file", {"TargetFile": "libros_raw/demo/01-cap.md"}, "deny"),
        ("vault/../practica/escape.txt", "edit_file", {"Path": "vault/../practica/escape.txt"}, "deny"),
        ("vault/nota.md", "write_file", {"Path": "vault/nota.md"}, "allow"),
        ("practica_notas.md", "write_file", {"Path": "practica_notas.md"}, "allow"),
    ]

    for label, tool_name, args, expected in probes:
        payload = {
            "hookEventName": "PreToolUse",
            "cwd": str(repo_root),
            "workspacePaths": [str(repo_root)],
            "toolCall": {"id": "doctor-probe", "name": tool_name, "args": args},
        }
        code, stdout, stderr = _run_cmd(
            [sys.executable, str(guard_path)],
            cwd=repo_root / ".agents",
            stdin_text=json.dumps(payload),
        )
        if code != 0:
            return CheckResult(
                id="workspace_guard",
                name="Bloqueo físico anti-trampa (PreToolUse hook)",
                status="FAIL",
                detail=f"guard_workspace.py falló en prueba '{label}' (exit {code}): {stderr}",
            )
        try:
            decision = json.loads(stdout).get("decision")
        except json.JSONDecodeError:
            return CheckResult(
                id="workspace_guard",
                name="Bloqueo físico anti-trampa (PreToolUse hook)",
                status="FAIL",
                detail=f"guard_workspace.py devolvió salida no-JSON en prueba '{label}': {stdout!r}",
            )
        if decision != expected:
            return CheckResult(
                id="workspace_guard",
                name="Bloqueo físico anti-trampa (PreToolUse hook)",
                status="FAIL",
                detail=(
                    f"Prueba '{label}' devolvió decision={decision!r}, "
                    f"se esperaba {expected!r}."
                ),
            )

    return CheckResult(
        id="workspace_guard",
        name="Bloqueo físico anti-trampa (PreToolUse hook)",
        status="OK",
        detail=(
            ".agents/hooks.json válido y guard_workspace.py superó 5/5 pruebas "
            "(bloqueo en practica/ y libros_raw/, permitido fuera)."
        ),
    )


def check_antigravity_cli() -> CheckResult:
    agy_bin = shutil.which("agy")
    if not agy_bin:
        return CheckResult(
            id="antigravity_cli",
            name="Antigravity CLI (agy)",
            status="FAIL",
            detail="No se encontró el binario 'agy' en PATH.",
            hint="Instala Antigravity CLI y asegúrate de que 'agy' esté disponible en tu PATH.",
        )

    code, stdout, stderr = _run_cmd([agy_bin, "--version"])
    version = _first_line(stdout) or _first_line(stderr)
    if code == 0 and version:
        return CheckResult(
            id="antigravity_cli",
            name="Antigravity CLI (agy)",
            status="OK",
            detail=f"agy {version} ({agy_bin})",
        )

    return CheckResult(
        id="antigravity_cli",
        name="Antigravity CLI (agy)",
        status="WARN",
        detail=f"Binario encontrado en {agy_bin}, pero 'agy --version' devolvió código {code}.",
        hint="Ejecuta 'agy --version' manualmente para verificar la instalación.",
    )


def check_context7_mcp() -> CheckResult:
    agy_bin = shutil.which("agy")
    ctx7_bin = shutil.which("ctx7")
    mcp_found_via: str | None = None
    mcp_config_unreadable = False

    if agy_bin:
        code, stdout, _ = _run_cmd([agy_bin, "mcp", "list"])
        if code == 0 and "context7" in stdout.lower():
            mcp_found_via = "agy mcp list"

    if mcp_found_via is None:
        mcp_config_path = Path.home() / ".gemini" / "config" / "mcp_config.json"
        try:
            if mcp_config_path.is_file():
                raw = mcp_config_path.read_text(encoding="utf-8")
                if "context7" in raw.lower():
                    mcp_found_via = str(mcp_config_path)
        except OSError:
            mcp_config_unreadable = True

    if mcp_found_via:
        return CheckResult(
            id="context7_mcp",
            name="MCP de Context7",
            status="OK",
            detail=f"Servidor Context7 detectado en {mcp_found_via}.",
        )

    extra = []
    if ctx7_bin:
        extra.append(f"CLI 'ctx7' disponible en {ctx7_bin}")
    if mcp_config_unreadable:
        extra.append("~/.gemini/config/mcp_config.json no fue legible desde este entorno")
    extra_str = f" ({'; '.join(extra)})" if extra else ""

    return CheckResult(
        id="context7_mcp",
        name="MCP de Context7",
        status="WARN",
        detail=(
            f"Context7 MCP no detectado por este subproceso{extra_str}. "
            "Si estás corriendo dentro del sandbox de agy, la configuración global MCP "
            "puede no ser visible para scripts."
        ),
        hint=(
            "Verifica en tu terminal con 'agy mcp list' (o comprueba si las herramientas "
            "Context7 están activas en tu sesión de agy). Si falta, configúralo en "
            "~/.gemini/config/mcp_config.json o mediante 'agy mcp add'."
        ),
    )


def check_sandbox() -> CheckResult:
    agy_bin = shutil.which("agy")
    agy_supports_sandbox = False
    if agy_bin:
        code, stdout, stderr = _run_cmd([agy_bin, "--help"])
        if code == 0 and "--sandbox" in (stdout + "\n" + stderr):
            agy_supports_sandbox = True

    system = platform.system()
    if system == "Linux":
        bwrap_bin = shutil.which("bwrap")
        if agy_supports_sandbox and bwrap_bin:
            return CheckResult(
                id="sandbox",
                name="Terminal Sandbox",
                status="OK",
                detail=f"agy --sandbox soportado y backend Linux disponible ({bwrap_bin}).",
            )
        missing = []
        if not agy_supports_sandbox:
            missing.append("flag --sandbox en agy")
        if not bwrap_bin:
            missing.append("bubblewrap (bwrap)")
        return CheckResult(
            id="sandbox",
            name="Terminal Sandbox",
            status="WARN",
            detail=f"Soporte incompleto de sandbox en Linux (falta: {', '.join(missing)}).",
            hint="Instala bubblewrap ('sudo apt install bubblewrap') y actualiza agy.",
        )

    if system == "Darwin":
        sandbox_exec = shutil.which("sandbox-exec")
        if agy_supports_sandbox and sandbox_exec:
            return CheckResult(
                id="sandbox",
                name="Terminal Sandbox",
                status="OK",
                detail=f"agy --sandbox soportado y sandbox-exec disponible ({sandbox_exec}).",
            )
        return CheckResult(
            id="sandbox",
            name="Terminal Sandbox",
            status="WARN",
            detail="No se confirmó soporte completo de sandbox en macOS.",
            hint="Verifica que agy soporte --sandbox y que sandbox-exec esté disponible.",
        )

    # Windows or other OS
    if agy_supports_sandbox:
        return CheckResult(
            id="sandbox",
            name="Terminal Sandbox",
            status="OK",
            detail=f"agy --sandbox soportado en {system}.",
        )
    return CheckResult(
        id="sandbox",
        name="Terminal Sandbox",
        status="WARN",
        detail=f"No se pudo verificar el soporte de --sandbox en {system}.",
        hint="Ejecuta 'agy --help' para confirmar las opciones de sandbox de tu plataforma.",
    )


def check_python_runtime() -> CheckResult:
    ver = platform.python_version()
    if sys.version_info >= (3, 9):
        return CheckResult(
            id="python_runtime",
            name="Runtime Python (scripts del motor)",
            status="OK",
            detail=f"Python {ver} ({sys.executable})",
        )
    return CheckResult(
        id="python_runtime",
        name="Runtime Python (scripts del motor)",
        status="WARN",
        detail=f"Python {ver} detectado; se recomienda Python 3.9 o superior.",
        hint="Actualiza Python 3 para garantizar compatibilidad con todos los scripts.",
    )


def check_track_and_runtime(repo_root: Path) -> CheckResult:
    track_path = repo_root / "track.yaml"
    if not track_path.is_file():
        return CheckResult(
            id="target_runtime",
            name="Configuración de track.yaml y runtime objetivo",
            status="FAIL",
            detail="No se encontró track.yaml en la raíz del repositorio.",
            hint="Restaura track.yaml y ejecuta /init-engine.",
        )

    try:
        track = parse_simple_yaml(track_path)
    except OSError as exc:
        return CheckResult(
            id="target_runtime",
            name="Configuración de track.yaml y runtime objetivo",
            status="FAIL",
            detail=f"No se pudo leer track.yaml: {exc}",
        )

    schema_version = track.get("schema_version")
    initial_level = str(track.get("initial_level", "")).strip()
    if schema_version != 1:
        return CheckResult(
            id="target_runtime",
            name="Configuración de track.yaml y runtime objetivo",
            status="FAIL",
            detail=f"track.yaml tiene schema_version={schema_version!r} (se esperaba 1).",
            hint="Revisa el esquema oficial en docs/02-SCHEMAS.md.",
        )

    if initial_level != "basic":
        return CheckResult(
            id="target_runtime",
            name="Configuración de track.yaml y runtime objetivo",
            status="FAIL",
            detail=(
                f"track.yaml tiene initial_level={initial_level!r}, "
                "pero todo track debe iniciar obligatoriamente en 'basic'."
            ),
            hint="Restaura initial_level: \"basic\" en track.yaml.",
        )

    tech_slug = str(track.get("technology_slug", "")).strip().lower()
    tech_name = str(track.get("technology", "")).strip()
    if not tech_slug and not tech_name:
        return CheckResult(
            id="target_runtime",
            name="Configuración de track.yaml y runtime objetivo",
            status="INFO",
            detail="track.yaml está en modo plantilla vacía (initial_level: basic).",
            hint="Ejecuta /init-engine para elegir la tecnología y activar la verificación de su runtime.",
        )

    # Check adapter version_cmd first if an adapter file exists
    candidate_cmds: list[list[str]] = []
    adapter_rel = str(track.get("adapter", "")).strip()
    if adapter_rel:
        adapter_path = repo_root / adapter_rel
        if not adapter_path.is_file():
            return CheckResult(
                id="target_runtime",
                name=f"Runtime objetivo ({tech_name or tech_slug})",
                status="FAIL",
                detail=f"track.yaml apunta al adaptador inexistente '{adapter_rel}'.",
                hint="Corrige la clave 'adapter' en track.yaml o crea el adaptador en adapters/.",
            )
        try:
            adapter_data = parse_adapter_yaml(adapter_path)
        except (OSError, UnicodeDecodeError, ValueError, OfficialSourcesError) as exc:
            return CheckResult(
                id="target_runtime",
                name=f"Runtime objetivo ({tech_name or tech_slug})",
                status="FAIL",
                detail=f"Error leyendo el adaptador '{adapter_rel}': {exc}",
                hint="Corrige la sintaxis YAML del adaptador en adapters/.",
            )
        version_cmd = str(adapter_data.get("version_cmd", "")).strip()
        if version_cmd:
            candidate_cmds.append(shlex.split(version_cmd))

    if not candidate_cmds:
        lookup_key = tech_slug or tech_name.lower()
        candidate_cmds = RUNTIME_COMMANDS.get(lookup_key, [])

    if not candidate_cmds:
        return CheckResult(
            id="target_runtime",
            name=f"Runtime objetivo ({tech_name or tech_slug})",
            status="WARN",
            detail=(
                f"track.yaml configurado para '{tech_name or tech_slug}', "
                "pero no hay un comando de versión predefinido ni adapter activo."
            ),
            hint="Verifica manualmente que el compilador/intérprete del lenguaje esté instalado.",
        )

    for cmd in candidate_cmds:
        binary = cmd[0]
        resolved_bin = binary if os.path.isabs(binary) else shutil.which(binary)
        if not resolved_bin:
            continue
        code, stdout, stderr = _run_cmd([resolved_bin, *cmd[1:]])
        version_line = _first_line(stdout) or _first_line(stderr)
        if code == 0 and version_line:
            adapter_note = f", adapter: {adapter_rel}" if adapter_rel else ""
            return CheckResult(
                id="target_runtime",
                name=f"Runtime objetivo ({tech_name or tech_slug})",
                status="OK",
                detail=f"{version_line} (track en nivel inicial 'basic'{adapter_note})",
            )

    expected_cmds = " o ".join(" ".join(c) for c in candidate_cmds)
    return CheckResult(
        id="target_runtime",
        name=f"Runtime objetivo ({tech_name or tech_slug})",
        status="FAIL",
        detail=f"No se encontró un runtime operativo para '{tech_name or tech_slug}' ({expected_cmds}).",
        hint=f"Instala {tech_name or tech_slug} y confirma que esté disponible en tu PATH.",
    )


def validate_adapter_data(
    adapter_data: dict[str, Any],
    *,
    expected_slug: str | None = None,
) -> list[str]:
    """Validate an adapter YAML dict against docs/02-SCHEMAS.md Section 6."""
    errors: list[str] = []
    if not isinstance(adapter_data, dict):
        return ["El adaptador debe ser un mapeo YAML válido."]

    missing = [k for k in REQUIRED_ADAPTER_KEYS if k not in adapter_data]
    if missing:
        errors.append(f"Faltan claves obligatorias del esquema congelado: {', '.join(missing)}.")

    if adapter_data.get("schema_version") != 1:
        errors.append(f"schema_version debe ser 1 (recibido: {adapter_data.get('schema_version')!r}).")

    for key in NON_EMPTY_ADAPTER_KEYS:
        val = adapter_data.get(key)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"La clave '{key}' debe ser un texto no vacío.")

    opt_lint = adapter_data.get("optional_lint_cmd")
    if opt_lint is not None and not isinstance(opt_lint, str):
        errors.append("La clave 'optional_lint_cmd' debe ser un string (o cadena vacía).")

    slug = str(adapter_data.get("slug", "")).strip()
    if slug and not ADAPTER_SLUG_RE.match(slug):
        errors.append(f"slug inválido: {slug!r} (usa kebab-case ASCII).")
    if expected_slug and slug and slug != expected_slug:
        errors.append(f"slug={slug!r} no coincide con el nombre del archivo ({expected_slug!r}).")

    ext = str(adapter_data.get("file_extension", "")).strip()
    if ext and not ext.startswith("."):
        errors.append(f"file_extension debe empezar con '.' (recibido: {ext!r}).")

    docs_url = str(adapter_data.get("official_docs_url", "")).strip()
    if docs_url and not docs_url.startswith("https://"):
        errors.append(f"official_docs_url debe comenzar con 'https://' (recibido: {docs_url!r}).")

    # Enforce read-only format/lint commands (never mutate student code in practica/)
    for cmd_key in ("format_cmd", "lint_cmd", "optional_lint_cmd"):
        cmd_str = str(adapter_data.get(cmd_key, "")).strip()
        if not cmd_str:
            continue
        for pat, msg in MUTATING_FORMAT_PATTERNS:
            if re.search(pat, cmd_str):
                errors.append(f"{cmd_key} viola modo solo lectura: {msg}.")
        if re.search(r"\bruff\s+format\b", cmd_str) and "--check" not in cmd_str:
            errors.append(f"{cmd_key} debe incluir '--check' para no modificar archivos del alumno.")
        if re.search(r"\bcargo\s+fmt\b", cmd_str) and "--check" not in cmd_str:
            errors.append(f"{cmd_key} debe incluir '--check' para no modificar archivos del alumno.")

    # Optional v1.1 deterministic concept_guards validation (strictly backward-compatible)
    guards = adapter_data.get("concept_guards")
    if guards is not None:
        if not isinstance(guards, list):
            errors.append("La clave opcional 'concept_guards' debe ser una lista YAML.")
        else:
            seen_guard_ids: set[str] = set()
            for idx, item in enumerate(guards, start=1):
                if not isinstance(item, dict):
                    errors.append(f"concept_guards[{idx}] debe ser un mapeo YAML.")
                    continue
                gid = item.get("id")
                if not isinstance(gid, str) or not gid.strip():
                    errors.append(f"concept_guards[{idx}] requiere 'id' no vacío.")
                elif gid.strip() in seen_guard_ids:
                    errors.append(f"concept_guards contiene id duplicado: {gid.strip()!r}.")
                else:
                    seen_guard_ids.add(gid.strip())

                desc = item.get("description_es")
                if not isinstance(desc, str) or not desc.strip():
                    errors.append(f"concept_guards[{idx}] requiere 'description_es' no vacío.")

                cat = item.get("category")
                if cat is not None and (not isinstance(cat, str) or not cat.strip()):
                    errors.append(f"concept_guards[{idx}].category debe ser un texto no vacío.")

                excl = item.get("exclude_in_test_files")
                if excl is not None and not isinstance(excl, bool):
                    errors.append(f"concept_guards[{idx}].exclude_in_test_files debe ser booleano.")

                keywords = item.get("unlock_any_keywords")
                if (
                    not isinstance(keywords, list)
                    or not keywords
                    or any(not isinstance(k, str) or not k.strip() for k in keywords)
                ):
                    errors.append(
                        f"concept_guards[{idx}] requiere 'unlock_any_keywords' como lista no vacía de textos."
                    )

                patterns = item.get("patterns")
                if (
                    not isinstance(patterns, list)
                    or not patterns
                    or any(not isinstance(p, str) or not p.strip() for p in patterns)
                ):
                    errors.append(
                        f"concept_guards[{idx}] requiere 'patterns' como lista no vacía de expresiones regulares."
                    )
                else:
                    for p_idx, pat in enumerate(patterns, start=1):
                        try:
                            re.compile(pat)
                        except re.error as exc:
                            errors.append(
                                f"concept_guards[{idx}].patterns[{p_idx}] regex inválido ({pat!r}): {exc}."
                            )

    return errors


def _cmd_binary_available(cmd_str: str) -> tuple[bool, str]:
    tokens = shlex.split(cmd_str)
    if not tokens:
        return False, ""
    binary = tokens[0]
    resolved = binary if os.path.isabs(binary) else shutil.which(binary)
    return bool(resolved), binary


def check_adapter_toolchain(repo_root: Path) -> CheckResult:
    """Validate bundled adapters and active adapter tools declared in track.yaml."""
    adapters_dir = repo_root / "adapters"
    adapter_files = sorted(adapters_dir.glob("*.yaml")) if adapters_dir.is_dir() else []

    broken_bundled: list[str] = []
    valid_slugs: list[str] = []
    for af in adapter_files:
        try:
            adata = parse_adapter_yaml(af)
        except (OSError, UnicodeDecodeError, ValueError, OfficialSourcesError) as exc:
            broken_bundled.append(f"{af.name}: {exc}")
            continue
        errs = validate_adapter_data(adata, expected_slug=af.stem)
        if errs:
            broken_bundled.append(f"{af.name}: {' '.join(errs)}")
        else:
            valid_slugs.append(af.stem)

    if broken_bundled:
        return CheckResult(
            id="ecosystem_adapter",
            name="Adaptador de ecosistema y herramientas (adapters/)",
            status="FAIL",
            detail="Adaptadores inválidos detectados: " + " | ".join(broken_bundled),
            hint="Corrige el esquema de los archivos en adapters/*.yaml según docs/02-SCHEMAS.md sección 6.",
        )

    track_path = repo_root / "track.yaml"
    track = parse_simple_yaml(track_path) if track_path.is_file() else {}
    tech_slug = str(track.get("technology_slug", "")).strip().lower()
    tech_name = str(track.get("technology", "")).strip()
    adapter_rel = str(track.get("adapter", "")).strip()

    if not tech_slug and not tech_name:
        if valid_slugs:
            return CheckResult(
                id="ecosystem_adapter",
                name="Adaptadores de ecosistema (adapters/)",
                status="OK",
                detail=f"{len(valid_slugs)} adaptador(es) válidos listos: {', '.join(valid_slugs)}.",
            )
        return CheckResult(
            id="ecosystem_adapter",
            name="Adaptadores de ecosistema (adapters/)",
            status="INFO",
            detail="No hay archivos YAML en adapters/ todavía.",
        )

    if not adapter_rel:
        candidate = adapters_dir / f"{tech_slug}.yaml"
        if candidate.is_file():
            return CheckResult(
                id="ecosystem_adapter",
                name=f"Adaptador de ecosistema ({tech_slug})",
                status="WARN",
                detail=f"Existe 'adapters/{tech_slug}.yaml', pero track.yaml tiene adapter vacío.",
                hint=f'Configura adapter: "adapters/{tech_slug}.yaml" en track.yaml (o vuelve a ejecutar /init-engine).',
            )
        return CheckResult(
            id="ecosystem_adapter",
            name=f"Adaptador de ecosistema ({tech_name or tech_slug})",
            status="INFO",
            detail="Sin adaptador específico configurado en track.yaml (se usarán comandos del README de cada práctica).",
            hint=f"Opcionalmente crea adapters/{tech_slug}.yaml siguiendo docs/02-SCHEMAS.md sección 6.",
        )

    adapter_path = repo_root / adapter_rel
    if not adapter_path.is_file():
        return CheckResult(
            id="ecosystem_adapter",
            name=f"Adaptador de ecosistema ({adapter_rel})",
            status="FAIL",
            detail=f"No se encontró el adaptador configurado en track.yaml: '{adapter_rel}'.",
            hint="Verifica la ruta de 'adapter' en track.yaml.",
        )

    try:
        adapter_data = parse_adapter_yaml(adapter_path)
    except (OSError, UnicodeDecodeError, ValueError, OfficialSourcesError) as exc:
        return CheckResult(
            id="ecosystem_adapter",
            name=f"Adaptador de ecosistema ({adapter_rel})",
            status="FAIL",
            detail=f"No se pudo parsear '{adapter_rel}': {exc}",
            hint="Corrige la sintaxis YAML del adaptador en adapters/.",
        )
    errs = validate_adapter_data(adapter_data, expected_slug=adapter_path.stem)
    if errs:
        return CheckResult(
            id="ecosystem_adapter",
            name=f"Adaptador de ecosistema ({adapter_rel})",
            status="FAIL",
            detail=" ".join(errs),
            hint="Corrige las claves del adaptador según docs/02-SCHEMAS.md sección 6.",
        )

    test_ok, test_bin = _cmd_binary_available(str(adapter_data["test_cmd"]))
    fmt_ok, fmt_bin = _cmd_binary_available(str(adapter_data["format_cmd"]))
    lint_ok, lint_bin = _cmd_binary_available(str(adapter_data["lint_cmd"]))
    opt_cmd = str(adapter_data.get("optional_lint_cmd", "")).strip()
    opt_ok, opt_bin = _cmd_binary_available(opt_cmd) if opt_cmd else (False, "")

    if not test_ok:
        return CheckResult(
            id="ecosystem_adapter",
            name=f"Adaptador activo ({adapter_rel})",
            status="FAIL",
            detail=f"Falta el binario de pruebas '{test_bin}' requerido por test_cmd='{adapter_data['test_cmd']}'.",
            hint=f"Instala '{test_bin}' en tu PATH para que senior-reviewer pueda ejecutar tests en Sandbox.",
        )

    missing_quality: list[str] = []
    if not fmt_ok:
        missing_quality.append(f"format_cmd ({fmt_bin})")
    if not lint_ok:
        missing_quality.append(f"lint_cmd ({lint_bin})")

    opt_note = (
        f", optional_lint ({opt_bin}): {'OK' if opt_ok else 'omitido (opcional)'}"
        if opt_cmd
        else ""
    )

    if missing_quality:
        return CheckResult(
            id="ecosystem_adapter",
            name=f"Adaptador activo ({adapter_rel})",
            status="WARN",
            detail=(
                f"test_cmd ('{test_bin}') operativo, pero faltan herramientas de calidad: "
                f"{', '.join(missing_quality)}{opt_note}."
            ),
            hint="Instala los linters/formateadores recomendados; mientras tanto senior-reviewer los marcará como 'skipped'.",
        )

    return CheckResult(
        id="ecosystem_adapter",
        name=f"Adaptador activo ({adapter_rel})",
        status="OK",
        detail=(
            f"Herramientas listas: test ({test_bin}), format ({fmt_bin}), "
            f"lint ({lint_bin}){opt_note}."
        ),
    )


def check_source_mode(repo_root: Path) -> CheckResult:
    """Validate track.yaml source_mode ('books' vs 'official_only') and official_sources.yaml."""
    track_path = repo_root / "track.yaml"
    track = parse_simple_yaml(track_path) if track_path.is_file() else {}
    source_mode = str(track.get("source_mode") or "books").strip()
    tech_slug = str(track.get("technology_slug", "")).strip().lower()

    if source_mode not in VALID_SOURCE_MODES:
        return CheckResult(
            id="source_mode",
            name="Modo de fuentes (source_mode)",
            status="FAIL",
            detail=f"source_mode inválido en track.yaml: {source_mode!r} (permitidos: 'books' o 'official_only').",
            hint='Configura source_mode: "books" o "official_only" en track.yaml.',
        )

    official_path = repo_root / "official_sources.yaml"
    official_summary: dict[str, Any] | None = None
    if official_path.is_file():
        try:
            _, official_summary = load_official_sources(repo_root)
        except OfficialSourcesError as exc:
            return CheckResult(
                id="source_mode",
                name="Modo de fuentes (source_mode)",
                status="FAIL",
                detail=f"official_sources.yaml contiene errores: {exc.message_es}",
                hint="Ejecuta 'python3 scripts/official_sources.py validate' para revisar el catálogo.",
            )

    if source_mode == "official_only":
        if official_summary is None:
            return CheckResult(
                id="source_mode",
                name="Modo de fuentes (official_only)",
                status="FAIL",
                detail="source_mode='official_only' requiere official_sources.yaml en la raíz del repositorio.",
                hint="Restaura official_sources.yaml o cambia source_mode a 'books'.",
            )
        if not tech_slug:
            return CheckResult(
                id="source_mode",
                name="Modo de fuentes (official_only)",
                status="OK",
                detail=(
                    f"official_sources.yaml válido ({official_summary['technologies_count']} tecnologías catalogadas: "
                    f"{', '.join(sorted(official_summary['technologies'].keys()))})."
                ),
            )
        tech_info = official_summary["technologies"].get(tech_slug)
        if tech_info:
            return CheckResult(
                id="source_mode",
                name=f"Modo Sin Libro (official_only: {tech_slug})",
                status="OK",
                detail=(
                    f"Catálogo oficial listo ({tech_info['modules_count']} módulos, "
                    f"{tech_info['concepts_count']} conceptos, Context7: {tech_info['context7_library']}); "
                    "no requiere archivos en libros_raw/."
                ),
            )
        return CheckResult(
            id="source_mode",
            name=f"Modo Sin Libro (official_only: {tech_slug})",
            status="INFO",
            detail=(
                f"'{tech_slug}' no está pre-catalogado en official_sources.yaml; "
                "/ingest-books usará estrategia extensible con Context7 MCP y docs oficiales."
            ),
            hint="Asegúrate de tener Context7 MCP activo en tu sesión de agy antes de ejecutar /ingest-books.",
        )

    # source_mode == "books"
    libros_dir = repo_root / "libros_raw"
    if not libros_dir.is_dir():
        return CheckResult(
            id="source_mode",
            name="Modo de fuentes (books)",
            status="FAIL",
            detail="No existe la carpeta libros_raw/.",
            hint="Crea libros_raw/ o cambia source_mode a 'official_only'.",
        )

    ignored = {".gitkeep", ".DS_Store", "Thumbs.db"}
    book_dirs = [p for p in libros_dir.iterdir() if p.is_dir() and p.name not in ignored]
    if book_dirs:
        return CheckResult(
            id="source_mode",
            name="Modo de fuentes (books)",
            status="OK",
            detail=f"{len(book_dirs)} carpeta(s) de libro detectadas en libros_raw/ (official_sources.yaml también disponible).",
        )

    return CheckResult(
        id="source_mode",
        name="Modo de fuentes (books)",
        status="INFO",
        detail="libros_raw/ aún no contiene libros (plantilla limpia).",
        hint=(
            "Prueba rápida: copia examples/demo-book a libros_raw/demo-go, convierte un PDF/EPUB/MD "
            "con 'python3 scripts/book_prep.py', o usa source_mode: 'official_only'."
        ),
    )


def inspect_png_bytes(data: bytes) -> tuple[int, int] | None:
    """Validate PNG magic bytes + IHDR chunk in pure Python stdlib and return (width, height)."""
    if len(data) < 24:
        return None
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    ihdr_len = struct.unpack(">I", data[8:12])[0]
    if ihdr_len != 13 or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        return None
    return width, height


def inspect_webp_bytes(data: bytes) -> tuple[int, int] | None:
    """Validate WebP RIFF....WEBP magic bytes + VP8/VP8L/VP8X header in pure Python stdlib."""
    if len(data) < 16:
        return None
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    riff_size = struct.unpack("<I", data[4:8])[0]
    if riff_size < 4 or len(data) < riff_size + 8:
        return None

    chunk_fourcc = data[12:16]
    if chunk_fourcc == b"VP8X":
        if len(data) < 30:
            return None
        chunk_size = struct.unpack("<I", data[16:20])[0]
        if chunk_size < 10:
            return None
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
    elif chunk_fourcc == b"VP8L":
        if len(data) < 25 or data[20] != 0x2F:
            return None
        bits = int.from_bytes(data[21:25], "little")
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
    elif chunk_fourcc == b"VP8 ":
        if len(data) < 30:
            return None
        if (data[20] & 0x01) != 0 or data[23:26] != b"\x9d\x01\x2a":
            return None
        width = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", data[28:30])[0] & 0x3FFF
    else:
        return None

    if width <= 0 or height <= 0:
        return None
    return width, height


def find_pose_asset(pack_dir: Path, pose_name: str) -> Path | None:
    """Resolve a pose asset inside pack_dir with strict priority: .webp -> .png -> .svg."""
    for ext in MASCOT_ALLOWED_EXTENSIONS:
        candidate = pack_dir / f"{pose_name}{ext}"
        if candidate.is_file():
            return candidate
    return None


def audit_mascot_svg_file(svg_path: Path) -> list[str]:
    """Validate that a mascot SVG file is well-formed XML <svg> with zero active script/event vectors."""
    errors: list[str] = []
    try:
        raw = svg_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{svg_path.name}: error de lectura ({exc})"]
    if "<!DOCTYPE" in raw.upper() or "<!ENTITY" in raw.upper():
        return [f"{svg_path.name}: contiene DOCTYPE/ENTITY no permitido"]
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return [f"{svg_path.name}: XML/SVG inválido ({exc})"]

    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        errors.append(f"{svg_path.name}: raíz no es <svg>")
    if not root.attrib.get("viewBox"):
        errors.append(f"{svg_path.name}: falta atributo viewBox")

    for elem in root.iter():
        tag_l = elem.tag.rsplit("}", 1)[-1].lower()
        if tag_l in ("script", "foreignobject", "image", "iframe", "object", "embed", "a", "style"):
            errors.append(f"{svg_path.name}: etiqueta insegura <{tag_l}>")
        for ak, av in elem.attrib.items():
            local_a = ak.rsplit("}", 1)[-1].lower()
            if local_a.startswith("on") or local_a in ("href", "style"):
                errors.append(f"{svg_path.name}: atributo no permitido '{ak}'")
            val_l = str(av).strip().lower()
            if "javascript:" in val_l or "data:" in val_l:
                errors.append(f"{svg_path.name}: valor inseguro en '{ak}'")
    return errors


def audit_mascot_asset_file(
    file_path: Path,
    *,
    max_bytes: int | None = DEFAULT_MAX_MASCOT_BYTES,
) -> list[str]:
    """Validate a mascot asset (.webp, .png, or .svg) using pure Python stdlib checks."""
    ext = file_path.suffix.lower()
    if ext not in MASCOT_ALLOWED_EXTENSIONS:
        return [
            f"{file_path.name}: extensión no permitida '{ext or '(sin extensión)'}' "
            f"(usa .webp, .png o .svg)"
        ]
    try:
        data = file_path.read_bytes()
    except OSError as exc:
        return [f"{file_path.name}: error de lectura ({exc})"]

    if not data:
        return [f"{file_path.name}: archivo vacío (0 bytes)"]
    if max_bytes is not None and len(data) > max_bytes:
        return [
            f"{file_path.name}: excede el límite máximo permitido "
            f"({len(data)} bytes > {max_bytes} bytes)"
        ]

    if ext == ".svg":
        return audit_mascot_svg_file(file_path)
    if ext == ".png":
        if inspect_png_bytes(data) is None:
            return [
                f"{file_path.name}: magic bytes PNG inválidos "
                "(se esperaba cabecera \\x89PNG + IHDR válido)"
            ]
        return []
    if ext == ".webp":
        if inspect_webp_bytes(data) is None:
            return [
                f"{file_path.name}: magic bytes WebP inválidos "
                "(se esperaba cabecera RIFF....WEBP con chunk VP8/VP8L/VP8X válido)"
            ]
        return []
    return []


def check_visual_rewards_layer(repo_root: Path) -> CheckResult:
    """Validate Phase 5 / v1.1 visual assets (Catppuccin theme.css + .webp/.png/.svg mascots) and state/rewards.json."""
    issues: list[str] = []

    rewards_path = repo_root / "state" / "rewards.json"
    try:
        load_rewards(rewards_path, allow_missing=False)
    except RewardsError as exc:
        issues.append(f"state/rewards.json: {exc.message_es}")

    css_path = repo_root / "infografias" / "assets" / "theme.css"
    if not css_path.is_file():
        issues.append("falta infografias/assets/theme.css")
    else:
        css_text = css_path.read_text(encoding="utf-8", errors="ignore")
        if "#fab387" not in css_text or "@media print" not in css_text:
            issues.append("infografias/assets/theme.css incompleto (falta paleta Peach o @media print)")

    mascots_root = repo_root / "infografias" / "assets" / "mascots"
    bundled_packs: dict[str, tuple[str, ...]] = {
        "go": MASCOT_GO_POSES,
        "python": MASCOT_PYTHON_POSES,
        "generic": MASCOT_BASE_POSES,
    }
    for pack_name, expected_poses in bundled_packs.items():
        pdir = mascots_root / pack_name
        missing = [pose for pose in expected_poses if find_pose_asset(pdir, pose) is None]
        if missing:
            issues.append(f"faltan poses requeridas en mascots/{pack_name}/: {', '.join(missing)}")
    # Ensure generic SVG fallback stays intact
    generic_dir = mascots_root / "generic"
    missing_generic_svg = [f for f in REQUIRED_GENERIC_MASCOTS if not (generic_dir / f).is_file()]
    if missing_generic_svg:
        issues.append(f"faltan SVGs de respaldo en mascots/generic/: {', '.join(missing_generic_svg)}")

    # Audit EVERY mascot pack directory (bundled + any custom student-installed pack)
    extra_packs: list[str] = []
    format_counts = {".webp": 0, ".png": 0, ".svg": 0}
    if mascots_root.is_dir():
        for pdir in sorted(p for p in mascots_root.iterdir() if p.is_dir()):
            pack_name = pdir.name
            if pack_name not in bundled_packs:
                extra_packs.append(pack_name)
                missing_base = [pose for pose in MASCOT_BASE_POSES if find_pose_asset(pdir, pose) is None]
                if missing_base:
                    issues.append(
                        f"pack personalizado mascots/{pack_name}/ sin poses base: {', '.join(missing_base)}"
                    )
            for asset_file in sorted(p for p in pdir.iterdir() if p.is_file()):
                if asset_file.name in MASCOT_IGNORED_METADATA_FILES:
                    continue
                ext = asset_file.suffix.lower()
                if ext in format_counts:
                    format_counts[ext] += 1
                asset_errs = audit_mascot_asset_file(asset_file)
                for err in asset_errs:
                    issues.append(f"mascots/{pack_name}/{err}")

    if issues:
        return CheckResult(
            id="visual_rewards_layer",
            name="Capa visual e infografías (El Laberinto)",
            status="FAIL",
            detail="; ".join(issues),
            hint="Restaura infografias/assets/ (theme.css + mascots/) y ejecuta 'python3 scripts/rewards.py init --if-missing'.",
        )

    extra_note = f" + {len(extra_packs)} pack(s) extra ({', '.join(extra_packs)})" if extra_packs else ""
    counts_parts = [f"{format_counts['.svg']} SVGs"]
    if format_counts[".webp"]:
        counts_parts.append(f"{format_counts['.webp']} WebPs")
    if format_counts[".png"]:
        counts_parts.append(f"{format_counts['.png']} PNGs")
    return CheckResult(
        id="visual_rewards_layer",
        name="Capa visual e infografías (El Laberinto)",
        status="OK",
        detail=(
            "state/rewards.json (schema_version: 1), theme.css (Catppuccin Mocha Peach) y "
            f"packs go + python + generic{extra_note} ({', '.join(counts_parts)} auditados)."
        ),
    )


def run_all_checks(repo_root: Path) -> list[CheckResult]:
    return [
        check_structure(repo_root),
        check_gitignore(repo_root),
        check_workspace_guard(repo_root),
        check_antigravity_cli(),
        check_context7_mcp(),
        check_sandbox(),
        check_python_runtime(),
        check_track_and_runtime(repo_root),
        check_adapter_toolchain(repo_root),
        check_source_mode(repo_root),
        check_visual_rewards_layer(repo_root),
    ]


def build_summary(results: list[CheckResult]) -> dict[str, int]:
    counts = {"ok": 0, "warn": 0, "fail": 0, "info": 0}
    for res in results:
        key = res.status.lower()
        if key in counts:
            counts[key] += 1
    return counts


def render_human_report(repo_root: Path, results: list[CheckResult]) -> str:
    summary = build_summary(results)
    lines = [
        "=== Study Engine Doctor ===",
        f"Repositorio: {repo_root}",
        "",
    ]
    for res in results:
        tag = f"[{res.status:4s}]"
        lines.append(f"{tag} {res.name}: {res.detail}")
        if res.hint:
            lines.append(f"       -> Sugerencia: {res.hint}")
    lines.append("")
    lines.append(
        f"Resumen: {summary['ok']} OK | {summary['info']} INFO | "
        f"{summary['warn']} WARN | {summary['fail']} FAIL"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diagnostica el entorno, seguridad, adaptadores y modo de fuentes de Study Engine."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite el reporte en formato JSON UTF-8 estricto (schema_version: 1).",
    )
    args = parser.parse_args(argv)

    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )
    results = run_all_checks(repo_root)
    summary = build_summary(results)

    if args.as_json:
        payload = {
            "schema_version": 1,
            "repo_root": str(repo_root),
            "checks": [asdict(r) for r in results],
            "summary": summary,
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_human_report(repo_root, results) + "\n")

    return 1 if summary["fail"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
