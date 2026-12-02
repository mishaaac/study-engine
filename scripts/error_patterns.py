#!/usr/bin/env python3
"""Deterministic anti-pattern radar manager for Study Engine (Phase 3).

Manages `state/error_patterns.json` strictly conforming to docs/02-SCHEMAS.md
Section 5 (`schema_version: 1`, strict UTF-8 JSON, atomic writes):
  - id              : kebab-case prefixed with 'err-' (e.g. 'err-ignored-error')
  - category        : kebab-case category (e.g. 'error-handling')
  - description_es  : clear Spanish description of the recurring mistake
  - occurrences     : positive integer counter
  - related_concepts: deduplicated list of concept IDs
  - first_seen      : YYYY-MM-DD
  - last_seen       : YYYY-MM-DD
  - status          : 'active' | 'improving' | 'resolved'

Lifecycle transitions (deterministic, zero extra schema fields):
- Pattern detected in a review -> occurrences += 1, last_seen = today, status = 'active'.
- Existing pattern avoided in a passing senior review (`error_patterns_avoided`):
  - 'active'    -> 'improving'
  - 'improving' -> 'resolved'
  - 'resolved'  -> 'resolved'

Uses only the Python standard library (Python 3.9+).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
VALID_STATUSES: tuple[str, ...] = ("active", "improving", "resolved")
STATUS_RANK: dict[str, int] = {"active": 0, "improving": 1, "resolved": 2}

PATTERN_ID_RE = re.compile(r"^err-[a-z0-9]+(?:-[a-z0-9]+)*$")
KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class PatternError(ValueError):
    """Structured error carrying a Spanish diagnostic message."""

    def __init__(self, message_es: str, code: str = "error_pattern_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _parse_iso_date(raw: str | None) -> date:
    if raw is None:
        return date.today()
    cleaned = raw.strip()
    if not DATE_ISO_RE.match(cleaned):
        raise PatternError(
            f"Fecha inválida: {raw!r}. Usa formato estricto YYYY-MM-DD.",
            code="invalid_date",
        )
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise PatternError(
            f"Fecha de calendario inválida: {raw!r} ({exc}).",
            code="invalid_date",
        ) from exc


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


def build_initial_error_patterns() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "patterns": []}


def _validate_patterns_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise PatternError(
            "state/error_patterns.json debe contener un objeto JSON en la raíz.",
            code="invalid_patterns_schema",
        )
    if data.get("schema_version") != SCHEMA_VERSION:
        raise PatternError(
            f"state/error_patterns.json tiene schema_version={data.get('schema_version')!r} "
            f"(se esperaba {SCHEMA_VERSION}).",
            code="invalid_patterns_schema",
        )
    patterns = data.get("patterns")
    if not isinstance(patterns, list):
        raise PatternError(
            "state/error_patterns.json debe contener una lista 'patterns'.",
            code="invalid_patterns_schema",
        )

    seen_ids: set[str] = set()
    for idx, entry in enumerate(patterns):
        if not isinstance(entry, dict):
            raise PatternError(
                f"Entrada #{idx + 1} en state/error_patterns.json debe ser un objeto.",
                code="invalid_pattern_entry",
            )
        pid = str(entry.get("id", "")).strip()
        if not PATTERN_ID_RE.match(pid):
            raise PatternError(
                f"ID de anti-patrón inválido: {pid!r} (debe comenzar con 'err-' en kebab-case).",
                code="invalid_pattern_id",
            )
        if pid in seen_ids:
            raise PatternError(
                f"ID de anti-patrón duplicado en state/error_patterns.json: '{pid}'.",
                code="duplicate_pattern_id",
            )
        seen_ids.add(pid)
        status = str(entry.get("status", "")).strip()
        if status not in STATUS_RANK:
            raise PatternError(
                f"Estado inválido '{status}' en anti-patrón '{pid}'. "
                f"Permitidos: {', '.join(VALID_STATUSES)}.",
                code="invalid_pattern_status",
            )
    return data


def load_error_patterns(path: Path, *, allow_missing: bool = False) -> dict[str, Any]:
    if not path.is_file():
        if allow_missing:
            return build_initial_error_patterns()
        raise PatternError(
            "No se encontró state/error_patterns.json. Ejecuta 'python3 scripts/error_patterns.py init'.",
            code="missing_error_patterns",
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PatternError(
            f"No se pudo leer state/error_patterns.json: {exc}",
            code="unreadable_error_patterns",
        ) from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PatternError(
            f"state/error_patterns.json no es JSON estricto válido: {exc}",
            code="corrupted_error_patterns",
        ) from exc
    return _validate_patterns_data(parsed)


def _sort_patterns(patterns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        patterns,
        key=lambda p: (
            STATUS_RANK.get(str(p.get("status", "active")), 99),
            -int(p.get("occurrences", 0) or 0),
            str(p.get("id", "")),
        ),
    )


def summarize_error_patterns(data: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic counts and sorted active/improving views for DNI/Dashboard."""
    patterns = data.get("patterns", []) if isinstance(data, dict) else []
    counts = {"active": 0, "improving": 0, "resolved": 0, "total": len(patterns)}
    for p in patterns:
        st = str(p.get("status", ""))
        if st in counts:
            counts[st] += 1
    sorted_all = _sort_patterns([p for p in patterns if isinstance(p, dict)])
    active_items = [p for p in sorted_all if p.get("status") == "active"]
    improving_items = [p for p in sorted_all if p.get("status") == "improving"]
    return {
        "counts": counts,
        "active": active_items,
        "improving": improving_items,
        "patterns": sorted_all,
    }


def _parse_concept_list(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return []
    out: list[str] = []
    for raw in raw_values:
        for part in str(raw).split(","):
            cid = part.strip()
            if not cid:
                continue
            if not KEBAB_RE.match(cid):
                raise PatternError(
                    f"ID de concepto inválido en related_concepts: {cid!r}.",
                    code="invalid_concept_id",
                )
            if cid not in out:
                out.append(cid)
    return out


def _upsert_pattern(
    data: dict[str, Any],
    *,
    pattern_id: str,
    category: str,
    description_es: str,
    related_concepts: list[str],
    today_str: str,
) -> tuple[dict[str, Any], bool]:
    pid = pattern_id.strip()
    if not PATTERN_ID_RE.match(pid):
        raise PatternError(
            f"ID de anti-patrón inválido: {pid!r}. Debe usar prefijo 'err-' en kebab-case.",
            code="invalid_pattern_id",
        )
    cat = category.strip()
    if not KEBAB_RE.match(cat):
        raise PatternError(
            f"Categoría inválida para '{pid}': {cat!r}. Usa kebab-case ASCII.",
            code="invalid_category",
        )
    desc = description_es.strip()
    if not desc:
        raise PatternError(
            f"description_es no puede estar vacía para '{pid}'.",
            code="empty_description",
        )

    for existing in data["patterns"]:
        if existing.get("id") == pid:
            existing["category"] = cat
            existing["description_es"] = desc
            existing["occurrences"] = int(existing.get("occurrences", 0) or 0) + 1
            merged_concepts = list(existing.get("related_concepts", []))
            for cid in related_concepts:
                if cid not in merged_concepts:
                    merged_concepts.append(cid)
            existing["related_concepts"] = merged_concepts
            existing["last_seen"] = today_str
            existing["status"] = "active"
            return existing, False

    new_entry = {
        "id": pid,
        "category": cat,
        "description_es": desc,
        "occurrences": 1,
        "related_concepts": list(related_concepts),
        "first_seen": today_str,
        "last_seen": today_str,
        "status": "active",
    }
    data["patterns"].append(new_entry)
    return new_entry, True


def cmd_init(repo_root: Path, *, if_missing: bool, force: bool) -> dict[str, Any]:
    path = repo_root / "state" / "error_patterns.json"
    if path.exists():
        if if_missing and not force:
            data = load_error_patterns(path)
            return {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "created": False,
                "already_exists": True,
                "path": "state/error_patterns.json",
                "patterns_count": len(data["patterns"]),
            }
        if not force:
            raise PatternError(
                "state/error_patterns.json ya existe. Usa --if-missing o --force.",
                code="patterns_exists",
            )
    payload = build_initial_error_patterns()
    _atomic_write_json(path, payload)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "created": True,
        "already_exists": False,
        "path": "state/error_patterns.json",
        "patterns_count": 0,
    }


def cmd_list(
    repo_root: Path,
    *,
    status_filter: str | None,
    concept_filter: str | None,
) -> dict[str, Any]:
    data = load_error_patterns(repo_root / "state" / "error_patterns.json", allow_missing=True)
    summary = summarize_error_patterns(data)
    filtered = summary["patterns"]
    if status_filter:
        filtered = [p for p in filtered if p.get("status") == status_filter]
    if concept_filter:
        cf = concept_filter.strip()
        filtered = [p for p in filtered if cf in (p.get("related_concepts") or [])]

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "list",
        "counts": summary["counts"],
        "patterns": filtered,
    }


def cmd_record(
    repo_root: Path,
    *,
    pattern_id: str,
    category: str,
    description_es: str,
    concepts: list[str],
    today: date,
) -> dict[str, Any]:
    path = repo_root / "state" / "error_patterns.json"
    data = load_error_patterns(path, allow_missing=True)
    entry, created = _upsert_pattern(
        data,
        pattern_id=pattern_id,
        category=category,
        description_es=description_es,
        related_concepts=concepts,
        today_str=today.isoformat(),
    )
    data["patterns"] = _sort_patterns(data["patterns"])
    _atomic_write_json(path, data)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "record",
        "created": created,
        "pattern": entry,
        "counts": summarize_error_patterns(data)["counts"],
    }


def cmd_sync_review(
    repo_root: Path,
    *,
    verdict: dict[str, Any],
    fallback_concept: str | None,
    today: date,
) -> dict[str, Any]:
    path = repo_root / "state" / "error_patterns.json"
    data = load_error_patterns(path, allow_missing=True)
    today_str = today.isoformat()

    raw_detected = verdict.get("error_patterns_detected") or []
    raw_avoided = verdict.get("error_patterns_avoided") or []
    if not isinstance(raw_detected, list) or not isinstance(raw_avoided, list):
        raise PatternError(
            "El veredicto debe incluir listas 'error_patterns_detected' y 'error_patterns_avoided'.",
            code="invalid_verdict_schema",
        )

    verdict_concept = str(verdict.get("concept_id") or fallback_concept or "").strip()
    detected_ids: set[str] = set()
    recorded: list[dict[str, Any]] = []

    for idx, item in enumerate(raw_detected):
        if not isinstance(item, dict):
            raise PatternError(
                f"Entrada #{idx + 1} en error_patterns_detected debe ser un objeto.",
                code="invalid_detected_entry",
            )
        rel_raw = item.get("related_concepts")
        rel_list = _parse_concept_list(rel_raw if isinstance(rel_raw, list) else [])
        if verdict_concept and KEBAB_RE.match(verdict_concept) and verdict_concept not in rel_list:
            rel_list.append(verdict_concept)

        entry, created = _upsert_pattern(
            data,
            pattern_id=str(item.get("id", "")),
            category=str(item.get("category", "")),
            description_es=str(item.get("description_es", "")),
            related_concepts=rel_list,
            today_str=today_str,
        )
        detected_ids.add(entry["id"])
        recorded.append({"id": entry["id"], "created": created, "occurrences": entry["occurrences"]})

    can_improve = (
        verdict.get("tests_passed") is True
        and verdict.get("senior_review_passed") is True
        and verdict.get("tests_intact", True) is True
    )

    improved: list[str] = []
    resolved: list[str] = []
    if can_improve:
        by_id = {p["id"]: p for p in data["patterns"]}
        for raw_pid in raw_avoided:
            pid = str(raw_pid).strip()
            if not pid or pid in detected_ids or pid not in by_id:
                continue
            target = by_id[pid]
            if target["status"] == "active":
                target["status"] = "improving"
                improved.append(pid)
            elif target["status"] == "improving":
                target["status"] = "resolved"
                resolved.append(pid)

    data["patterns"] = _sort_patterns(data["patterns"])
    _atomic_write_json(path, data)
    summary = summarize_error_patterns(data)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "sync-review",
        "date": today_str,
        "recorded": recorded,
        "improved": improved,
        "resolved": resolved,
        "counts": summary["counts"],
    }


def cmd_set_status(
    repo_root: Path,
    *,
    pattern_id: str,
    status: str,
) -> dict[str, Any]:
    if status not in STATUS_RANK:
        raise PatternError(
            f"Estado inválido: {status!r}. Permitidos: {', '.join(VALID_STATUSES)}.",
            code="invalid_pattern_status",
        )
    path = repo_root / "state" / "error_patterns.json"
    data = load_error_patterns(path)
    pid = pattern_id.strip()
    for p in data["patterns"]:
        if p.get("id") == pid:
            prev = p["status"]
            p["status"] = status
            data["patterns"] = _sort_patterns(data["patterns"])
            _atomic_write_json(path, data)
            return {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "action": "set-status",
                "id": pid,
                "previous_status": prev,
                "status": status,
                "counts": summarize_error_patterns(data)["counts"],
            }
    raise PatternError(
        f"No existe el anti-patrón '{pid}' en state/error_patterns.json.",
        code="unknown_pattern",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Gestor determinista de state/error_patterns.json (Study Engine Fase 3)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Inicializa la plantilla limpia de state/error_patterns.json.")
    p_init.add_argument("--if-missing", action="store_true")
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--json", action="store_true", dest="as_json")

    p_list = sub.add_parser("list", help="Lista anti-patrones registrados.")
    p_list.add_argument("--status", choices=VALID_STATUSES, default=None)
    p_list.add_argument("--concept", default=None)
    p_list.add_argument("--json", action="store_true", dest="as_json")

    p_rec = sub.add_parser("record", help="Registra o incrementa un anti-patrón.")
    p_rec.add_argument("--id", required=True, dest="pattern_id")
    p_rec.add_argument("--category", required=True)
    p_rec.add_argument("--description-es", required=True)
    p_rec.add_argument("--concepts", action="append", default=None)
    p_rec.add_argument("--date", default=None)
    p_rec.add_argument("--json", action="store_true", dest="as_json")

    p_sync = sub.add_parser(
        "sync-review",
        help="Sincroniza error_patterns_detected y error_patterns_avoided desde el veredicto senior.",
    )
    p_sync.add_argument("--input", required=True, help="Ruta JSON del veredicto (o '-' para stdin).")
    p_sync.add_argument("--concept", default=None, help="concept_id de respaldo.")
    p_sync.add_argument("--date", default=None)
    p_sync.add_argument("--json", action="store_true", dest="as_json")

    p_set = sub.add_parser("set-status", help="Cambia explícitamente el estado de un anti-patrón.")
    p_set.add_argument("--id", required=True, dest="pattern_id")
    p_set.add_argument("--status", required=True, choices=VALID_STATUSES)
    p_set.add_argument("--json", action="store_true", dest="as_json")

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
        if args.command == "init":
            result = cmd_init(repo_root, if_missing=args.if_missing, force=args.force)
        elif args.command == "list":
            result = cmd_list(repo_root, status_filter=args.status, concept_filter=args.concept)
        elif args.command == "record":
            result = cmd_record(
                repo_root,
                pattern_id=args.pattern_id,
                category=args.category,
                description_es=args.description_es,
                concepts=_parse_concept_list(args.concepts),
                today=_parse_iso_date(args.date),
            )
        elif args.command == "sync-review":
            if args.input == "-":
                raw_text = sys.stdin.read()
            else:
                p = Path(args.input)
                if not p.is_file():
                    raise PatternError(
                        f"No se encontró el archivo de veredicto: {args.input}",
                        code="missing_verdict",
                    )
                raw_text = p.read_text(encoding="utf-8")
            try:
                verdict = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                raise PatternError(
                    f"El veredicto no es JSON estricto válido: {exc}",
                    code="invalid_verdict_json",
                ) from exc
            if not isinstance(verdict, dict):
                raise PatternError(
                    "El veredicto debe contener un objeto JSON en la raíz.",
                    code="invalid_verdict_schema",
                )
            result = cmd_sync_review(
                repo_root,
                verdict=verdict,
                fallback_concept=args.concept,
                today=_parse_iso_date(args.date),
            )
        elif args.command == "set-status":
            result = cmd_set_status(repo_root, pattern_id=args.pattern_id, status=args.status)
        else:  # pragma: no cover
            raise PatternError(f"Comando no soportado: {args.command}", code="unknown_command")
    except PatternError as exc:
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
    else:
        counts = result.get("counts")
        if counts:
            sys.stdout.write(
                f"[OK] Anti-patrones ({args.command}): "
                f"{counts['active']} activos | {counts['improving']} mejorando | "
                f"{counts['resolved']} resueltos\n"
            )
        else:
            sys.stdout.write(f"[OK] {args.command} completado.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
