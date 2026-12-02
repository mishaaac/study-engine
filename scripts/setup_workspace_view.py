#!/usr/bin/env python3
"""Deterministic VS Code workspace view configurator (Study Engine v1.2).

Manages `.vscode/settings.json` (`files.exclude`) so student study repositories
display only the student-facing workspace (`libros_raw/`, `practica/`, `vault/`,
`infografias/`, and `track.yaml`) while keeping Study Engine's internal files
hidden in VS Code without breaking script paths or dirtying the clean mother
template.

Modes:
- `student` (default): hides Study Engine's internal "engine room" entries via
  a non-destructive merge into `files.exclude`.
- `dev`: removes ONLY Study Engine's managed entries from `files.exclude`,
  preserving all unrelated VS Code settings and custom exclude rules.

Safety guarantees:
- Python 3.9+ standard library only.
- Strict JSON validation: if an existing `.vscode/settings.json` is malformed
  or contains JSONC comments that cannot be safely parsed as strict JSON, the
  script refuses to overwrite it and exits with a non-zero status code.
- Rejects symlinked `.vscode` or `.vscode/settings.json`.
- Fully idempotent: leaves the file untouched when no changes are needed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
VALID_MODES: tuple[str, ...] = ("student", "dev")

MANAGED_EXCLUDE_KEYS: tuple[str, ...] = (
    ".agents",
    ".ai_kb",
    ".github",
    "adapters",
    "docs",
    "examples",
    "scripts",
    "state",
    "tests",
    "AGENTS.md",
    "official_sources.yaml",
)
MANAGED_EXCLUDE_KEY_SET: frozenset[str] = frozenset(MANAGED_EXCLUDE_KEYS)


def _make_result(
    *,
    ok: bool,
    mode: str,
    settings_path: Path,
    changed: bool,
    errors: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "mode": mode,
        "settings_path": str(settings_path),
        "managed_keys": list(MANAGED_EXCLUDE_KEYS),
        "changed": changed,
        "errors": list(errors or []),
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=".settings.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_file.write(serialized)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
            tmp_path = Path(tmp_file.name)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _load_existing_settings(settings_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        raw_text = settings_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return None, (
            f"No se pudo leer '{settings_path}' como UTF-8 válido ({exc}). "
            "No se sobrescribió el archivo para proteger tu configuración."
        )
    except OSError as exc:
        return None, f"Error de lectura en '{settings_path}': {exc}"

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return None, (
            f"'{settings_path}' no es JSON estricto válido (línea {exc.lineno}, columna {exc.colno}: "
            f"{exc.msg}). Puede tener sintaxis rota o comentarios JSONC; no se sobrescribió el archivo."
        )

    if not isinstance(parsed, dict):
        return None, (
            f"'{settings_path}' debe contener un objeto JSON en la raíz (`{{...}}`), "
            f"pero se encontró {type(parsed).__name__}. No se sobrescribió el archivo."
        )

    if "files.exclude" in parsed and not isinstance(parsed["files.exclude"], dict):
        return None, (
            f"La clave 'files.exclude' en '{settings_path}' debe ser un objeto JSON, "
            f"pero se encontró {type(parsed['files.exclude']).__name__}. No se sobrescribió el archivo."
        )

    return parsed, None


def configure_workspace_view(
    *,
    mode: str = "student",
    root: Path | None = None,
) -> dict[str, Any]:
    """Apply `student` or `dev` VS Code workspace view configuration cleanly."""
    repo_root = (
        root.resolve() if root is not None else Path(__file__).resolve().parent.parent
    )
    vscode_dir = repo_root / ".vscode"
    settings_path = vscode_dir / "settings.json"

    if mode not in VALID_MODES:
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[f"Modo inválido '{mode}'. Usa 'student' o 'dev'."],
        )

    if not repo_root.exists() or not repo_root.is_dir():
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[f"La ruta raíz no existe o no es un directorio: '{repo_root}'."],
        )

    if vscode_dir.is_symlink():
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[f"Se rechazó '.vscode' por ser un enlace simbólico: '{vscode_dir}'."],
        )
    if vscode_dir.exists() and not vscode_dir.is_dir():
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[f"'{vscode_dir}' existe pero no es un directorio. No se modificó."],
        )

    if settings_path.is_symlink():
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[
                f"Se rechazó '{settings_path}' por ser un enlace simbólico. No se modificó."
            ],
        )
    if settings_path.exists() and not settings_path.is_file():
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[f"'{settings_path}' existe pero no es un archivo regular. No se modificó."],
        )

    file_existed = settings_path.exists()
    existing_data: dict[str, Any] = {}
    if file_existed:
        parsed, err = _load_existing_settings(settings_path)
        if err is not None or parsed is None:
            return _make_result(
                ok=False,
                mode=mode,
                settings_path=settings_path,
                changed=False,
                errors=[err or "Error desconocido al cargar settings.json."],
            )
        existing_data = parsed

    if mode == "student":
        existing_exclude = existing_data.get("files.exclude")
        already_configured = (
            file_existed
            and isinstance(existing_exclude, dict)
            and all(existing_exclude.get(key) is True for key in MANAGED_EXCLUDE_KEYS)
        )
        if already_configured:
            return _make_result(
                ok=True,
                mode=mode,
                settings_path=settings_path,
                changed=False,
            )

        new_exclude = dict(existing_exclude) if isinstance(existing_exclude, dict) else {}
        for key in MANAGED_EXCLUDE_KEYS:
            new_exclude[key] = True

        new_data = dict(existing_data)
        new_data["files.exclude"] = new_exclude

        try:
            vscode_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(settings_path, new_data)
        except OSError as exc:
            return _make_result(
                ok=False,
                mode=mode,
                settings_path=settings_path,
                changed=False,
                errors=[f"No se pudo escribir '{settings_path}': {exc}"],
            )

        return _make_result(
            ok=True,
            mode=mode,
            settings_path=settings_path,
            changed=True,
        )

    # mode == "dev"
    if not file_existed:
        return _make_result(
            ok=True,
            mode=mode,
            settings_path=settings_path,
            changed=False,
        )

    existing_exclude = existing_data.get("files.exclude")
    if not isinstance(existing_exclude, dict):
        return _make_result(
            ok=True,
            mode=mode,
            settings_path=settings_path,
            changed=False,
        )

    has_managed_entries = any(key in existing_exclude for key in MANAGED_EXCLUDE_KEYS)
    if not has_managed_entries:
        return _make_result(
            ok=True,
            mode=mode,
            settings_path=settings_path,
            changed=False,
        )

    remaining_exclude = {
        k: v for k, v in existing_exclude.items() if k not in MANAGED_EXCLUDE_KEY_SET
    }
    new_data = dict(existing_data)
    if remaining_exclude:
        new_data["files.exclude"] = remaining_exclude
    else:
        new_data.pop("files.exclude", None)

    try:
        _atomic_write_json(settings_path, new_data)
    except OSError as exc:
        return _make_result(
            ok=False,
            mode=mode,
            settings_path=settings_path,
            changed=False,
            errors=[f"No se pudo actualizar '{settings_path}': {exc}"],
        )

    return _make_result(
        ok=True,
        mode=mode,
        settings_path=settings_path,
        changed=True,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Configura la vista limpia de estudiante (.vscode/settings.json) o "
            "restaura la vista completa de desarrollador sin sobrescribir ajustes ajenos."
        )
    )
    parser.add_argument(
        "--mode",
        choices=list(VALID_MODES),
        default="student",
        help="Modo de vista en VS Code: 'student' (por defecto) o 'dev'.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio objetivo (por defecto, la raíz del repo actual).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite resultado determinista en JSON (schema_version: 1).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    result = configure_workspace_view(mode=args.mode, root=args.root)

    if args.as_json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        if result["ok"]:
            if result["mode"] == "student":
                state_msg = (
                    "Vista limpia de estudiante aplicada"
                    if result["changed"]
                    else "La vista limpia de estudiante ya estaba activa (sin cambios)"
                )
            else:
                state_msg = (
                    "Vista de desarrollador restaurada (entradas de Study Engine removidas)"
                    if result["changed"]
                    else "La vista de desarrollador ya estaba activa (sin cambios)"
                )
            sys.stdout.write(f"[OK] {state_msg}: {result['settings_path']}\n")
        else:
            sys.stderr.write(f"[ERROR] No se pudo configurar la vista ({result['mode']}):\n")
            for err in result["errors"]:
                sys.stderr.write(f"  - {err}\n")

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
