#!/usr/bin/env python3
"""Antigravity PreToolUse workspace guard for Study Engine.

Blocks write/edit operations targeting protected directories:
- libros_raw/ (strictly read-only source books)
- practica/   (student-only practice zone, anti-cheat enforcement)

Reads the Antigravity PreToolUse JSON payload from stdin and writes the JSON
decision object to stdout. Uses only the Python standard library and normalizes
paths consistently across Linux, macOS, and Windows.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

PROTECTED_DIRS: dict[str, str] = {
    "practica": (
        "Bloqueo físico anti-trampa (Study Engine): el agente no puede crear ni "
        "modificar archivos dentro de 'practica/' (destino: {target}). "
        "Guía al alumno con explicaciones o pistas en lugar de escribir su código."
    ),
    "libros_raw": (
        "Bloqueo de solo lectura (Study Engine): 'libros_raw/' es inmutable para "
        "preservar los libros originales del alumno (destino: {target})."
    ),
}

PATH_ARG_KEYS: frozenset[str] = frozenset(
    {
        "path",
        "targetfile",
        "target_file",
        "filepath",
        "file_path",
        "absolutepath",
        "absolute_path",
        "codefile",
        "code_file",
        "destination",
        "dest",
        "file",
    }
)

WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _is_case_insensitive_os() -> bool:
    return os.name == "nt" or sys.platform == "darwin"


def _is_abs_any_os(raw_path: str) -> bool:
    unified = raw_path.replace("\\", "/")
    return (
        unified.startswith("/")
        or unified.startswith("//")
        or bool(WINDOWS_DRIVE_RE.match(unified))
    )


def _split_normalized_parts(path_str: str) -> list[str]:
    """Normalize slashes and dot segments into clean path parts across OSes."""
    unified = path_str.replace("\\", "/")
    is_unc = unified.startswith("//")
    is_posix_root = unified.startswith("/") and not is_unc

    raw_parts = [p for p in unified.split("/") if p not in ("", ".")]
    stack: list[str] = []
    for part in raw_parts:
        if part == "..":
            if stack and not (len(stack) == 1 and WINDOWS_DRIVE_RE.match(stack[0])):
                stack.pop()
            elif not is_posix_root and not is_unc and not (
                stack and WINDOWS_DRIVE_RE.match(stack[0])
            ):
                stack.append("..")
        else:
            stack.append(part)

    if is_unc:
        return ["//"] + stack
    if is_posix_root:
        return ["/"] + stack
    return stack


def _match_protected_folder(
    target_parts: list[str],
    root_parts: list[str],
    case_insensitive_root: bool,
) -> str | None:
    """Return protected directory key if target_parts falls inside root/protected."""
    if not root_parts or len(target_parts) <= len(root_parts):
        return None

    target_prefix = target_parts[: len(root_parts)]
    if case_insensitive_root:
        matches_root = [p.casefold() for p in target_prefix] == [
            p.casefold() for p in root_parts
        ]
    else:
        matches_root = target_prefix == root_parts

    if not matches_root:
        return None

    first_child = target_parts[len(root_parts)].casefold()
    if first_child in PROTECTED_DIRS:
        return first_child
    return None


def _extract_target_paths(args: Any) -> list[str]:
    """Extract target file paths from toolCall.args without scanning file contents."""
    found: list[str] = []
    if not isinstance(args, dict):
        return found

    for key, value in args.items():
        if not isinstance(key, str):
            continue
        if key.lower() not in PATH_ARG_KEYS:
            continue
        if isinstance(value, str) and value.strip():
            found.append(value.strip())
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    found.append(item.strip())
    return found


def _collect_root_candidates(repo_root: Path, payload: dict[str, Any]) -> list[list[str]]:
    """Build normalized path-part lists for the repository and workspace roots."""
    raw_roots: list[str] = [str(repo_root), str(repo_root.resolve())]

    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list):
        for entry in workspace_paths:
            if isinstance(entry, str) and entry.strip():
                raw_roots.append(entry.strip())
                try:
                    raw_roots.append(str(Path(entry.strip()).resolve()))
                except OSError:
                    pass

    deduped: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for root_str in raw_roots:
        parts = _split_normalized_parts(root_str)
        if not parts:
            continue
        sig = tuple(p.casefold() if _is_case_insensitive_os() else p for p in parts)
        if sig not in seen:
            seen.add(sig)
            deduped.append(parts)
    return deduped


def _candidate_target_forms(
    raw_target: str,
    base_dir: Path,
) -> list[list[str]]:
    """Produce both syntactic and symlink-resolved normalized target path forms."""
    unified = raw_target.replace("\\", "/")
    candidates: list[str] = []

    if _is_abs_any_os(unified):
        candidates.append(unified)
        try:
            candidates.append(str(Path(raw_target).resolve()))
        except OSError:
            pass
    else:
        joined_str = f"{str(base_dir).replace(os.sep, '/')}/{unified}"
        candidates.append(joined_str)
        try:
            candidates.append(str((base_dir / Path(unified)).resolve()))
        except OSError:
            pass

    forms: list[list[str]] = []
    for cand in candidates:
        parts = _split_normalized_parts(cand)
        if parts:
            forms.append(parts)
    return forms


def evaluate_payload(payload: Any, repo_root: Path) -> dict[str, Any]:
    """Evaluate a PreToolUse JSON payload and return the hook decision dict."""
    if not isinstance(payload, dict):
        return {
            "decision": "deny",
            "reason": (
                "Guardia de seguridad (fail-closed): el payload PreToolUse "
                "no es un objeto JSON válido."
            ),
        }

    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {
            "decision": "deny",
            "reason": (
                "Guardia de seguridad (fail-closed): falta el objeto 'toolCall' "
                "en el payload PreToolUse."
            ),
        }

    args = tool_call.get("args")
    target_paths = _extract_target_paths(args)
    if not target_paths:
        tool_name = str(tool_call.get("name", "unknown"))
        return {
            "decision": "deny",
            "reason": (
                f"Guardia de seguridad (fail-closed): la herramienta '{tool_name}' "
                "no incluyó una ruta destino verificable en sus argumentos."
            ),
        }

    cwd_value = payload.get("cwd")
    if isinstance(cwd_value, str) and cwd_value.strip():
        base_dir = Path(cwd_value.strip())
    else:
        base_dir = repo_root

    root_candidates = _collect_root_candidates(repo_root, payload)
    case_insensitive_root = _is_case_insensitive_os()

    for raw_target in target_paths:
        # Also detect Windows-style case-insensitive roots when testing Windows paths on POSIX
        target_is_win_drive = bool(WINDOWS_DRIVE_RE.match(raw_target.replace("\\", "/")))
        effective_case_insensitive = case_insensitive_root or target_is_win_drive

        for target_parts in _candidate_target_forms(raw_target, base_dir):
            for root_parts in root_candidates:
                protected = _match_protected_folder(
                    target_parts,
                    root_parts,
                    effective_case_insensitive,
                )
                if protected is not None:
                    return {
                        "decision": "deny",
                        "reason": PROTECTED_DIRS[protected].format(target=raw_target),
                    }

    return {"decision": "allow"}


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    try:
        raw_input = sys.stdin.read()
        payload = json.loads(raw_input) if raw_input.strip() else None
        result = evaluate_payload(payload, repo_root)
    except Exception as exc:  # noqa: BLE001 — fail-closed safety guard
        result = {
            "decision": "deny",
            "reason": (
                "Guardia de seguridad (fail-closed): error al procesar el payload "
                f"PreToolUse ({type(exc).__name__})."
            ),
        }

    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
