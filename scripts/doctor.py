#!/usr/bin/env python3
"""Environment and repository health check for Study Engine (Phase 0).

Verifies:
1. Repository structure, .gitignore copyright shield, and PreToolUse guard hook.
2. Antigravity CLI (agy) installation and version.
3. Context7 MCP availability (with clear sandbox awareness).
4. Terminal sandbox readiness (agy --sandbox + OS sandbox backend).
5. Python runtime and target language runtime configured in track.yaml.

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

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
)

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
        if adapter_path.is_file():
            adapter_data = parse_simple_yaml(adapter_path)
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
            return CheckResult(
                id="target_runtime",
                name=f"Runtime objetivo ({tech_name or tech_slug})",
                status="OK",
                detail=f"{version_line} (track en nivel inicial 'basic')",
            )

    expected_cmds = " o ".join(" ".join(c) for c in candidate_cmds)
    return CheckResult(
        id="target_runtime",
        name=f"Runtime objetivo ({tech_name or tech_slug})",
        status="FAIL",
        detail=f"No se encontró un runtime operativo para '{tech_name or tech_slug}' ({expected_cmds}).",
        hint=f"Instala {tech_name or tech_slug} y confirma que esté disponible en tu PATH.",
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
        "=== Study Engine Doctor (Fase 0) ===",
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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Diagnostica el entorno y cimientos de Study Engine (Fase 0)."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite el reporte en formato JSON UTF-8 estricto (schema_version: 1).",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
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
