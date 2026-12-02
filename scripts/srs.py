#!/usr/bin/env python3
"""Deterministic SM-2 spaced repetition engine and Antigravity SessionStart hook (Phase 3).

Operates strictly on the frozen `srs` fields inside `state/progreso.json`
(docs/02-SCHEMAS.md Section 4):
  - interval_days (int >= 1)
  - ease_factor (float >= 1.3)
  - repetitions (int >= 0)
  - next_review_date (ISO YYYY-MM-DD or null)

Subcommands:
- due          : Read-only list of overdue/due mastered concepts + 7-day upcoming count.
- review       : Apply deterministic SM-2 update to one concept in state/progreso.json.
- force-short  : Enforce hint-level-3 short interval (interval_days = 1, next_review_date = tomorrow).
- session-hook : Antigravity SessionStart lifecycle hook reading JSON from stdin and
                 writing valid `injectSteps` JSON (or `{}`) to stdout (fail-open).

Self-contained Python standard library module (Python 3.9+) with zero imports from
update_mastery.py to avoid circular imports and keep SessionStart hook startup fast.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MIN_EASE_FACTOR = 1.3
DEFAULT_EASE_FACTOR = 2.5
DATE_ISO_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CONCEPT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class SrsError(ValueError):
    """Structured error carrying a Spanish diagnostic message."""

    def __init__(self, message_es: str, code: str = "srs_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _parse_iso_date(raw: str | None) -> date:
    if raw is None:
        return date.today()
    cleaned = raw.strip()
    if not DATE_ISO_RE.match(cleaned):
        raise SrsError(
            f"Fecha inválida: {raw!r}. Usa formato estricto YYYY-MM-DD.",
            code="invalid_date",
        )
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise SrsError(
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


def hint_level_to_quality(hint_level: int) -> int:
    """Map Study Engine hint level (0..3) deterministically to SM-2 quality (0..5)."""
    if hint_level < 0 or hint_level > 3:
        raise SrsError(
            f"hint_level fuera de rango: {hint_level}. Debe estar entre 0 y 3.",
            code="invalid_hint_level",
        )
    mapping = {0: 5, 1: 4, 2: 3, 3: 2}
    return mapping[hint_level]


def compute_sm2(
    *,
    interval_days: int,
    ease_factor: float,
    repetitions: int,
    quality: int,
    force_interval_one: bool = False,
) -> dict[str, Any]:
    """Pure deterministic SM-2 calculation with optional forced interval_days=1 override."""
    if not isinstance(quality, int) or quality < 0 or quality > 5:
        raise SrsError(
            f"Calidad SM-2 inválida: {quality!r}. Debe ser un entero entre 0 y 5.",
            code="invalid_quality",
        )

    prev_interval = max(1, int(interval_days or 1))
    prev_ef = float(ease_factor if ease_factor is not None else DEFAULT_EASE_FACTOR)
    if prev_ef < MIN_EASE_FACTOR:
        prev_ef = MIN_EASE_FACTOR
    prev_reps = max(0, int(repetitions or 0))

    effective_q = min(quality, 2) if force_interval_one else quality

    if force_interval_one or effective_q < 3:
        new_reps = 0
        new_interval = 1
    else:
        if prev_reps == 0:
            new_interval = 1
        elif prev_reps == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(prev_interval * prev_ef))
        new_reps = prev_reps + 1

    delta_ef = 0.1 - (5 - effective_q) * (0.08 + (5 - effective_q) * 0.02)
    new_ef = round(max(MIN_EASE_FACTOR, prev_ef + delta_ef), 2)

    return {
        "interval_days": int(new_interval),
        "ease_factor": new_ef,
        "repetitions": int(new_reps),
    }


def apply_sm2_review(
    srs_entry: dict[str, Any] | None,
    *,
    quality: int,
    today: date,
    force_interval_one: bool = False,
) -> dict[str, Any]:
    """Compute the next frozen-schema `srs` object after a review on `today`."""
    current = srs_entry if isinstance(srs_entry, dict) else {}
    computed = compute_sm2(
        interval_days=int(current.get("interval_days", 1) or 1),
        ease_factor=float(
            current.get("ease_factor", DEFAULT_EASE_FACTOR)
            if current.get("ease_factor") is not None
            else DEFAULT_EASE_FACTOR
        ),
        repetitions=int(current.get("repetitions", 0) or 0),
        quality=quality,
        force_interval_one=force_interval_one,
    )
    next_date = (today + timedelta(days=computed["interval_days"])).isoformat()
    return {
        "interval_days": computed["interval_days"],
        "ease_factor": computed["ease_factor"],
        "repetitions": computed["repetitions"],
        "next_review_date": next_date,
    }


def apply_hint_level3_penalty(
    srs_entry: dict[str, Any] | None,
    today: date,
) -> dict[str, Any]:
    """Enforce docs/02-SCHEMAS.md hint level 3 penalty: interval_days=1 and review tomorrow."""
    return apply_sm2_review(
        srs_entry,
        quality=2,
        today=today,
        force_interval_one=True,
    )


def _concept_titles_from_syllabus(syllabus: dict[str, Any] | None) -> dict[str, str]:
    if not isinstance(syllabus, dict):
        return {}
    concepts = syllabus.get("concepts")
    if not isinstance(concepts, dict):
        return {}
    titles: dict[str, str] = {}
    for cid, cdata in concepts.items():
        if isinstance(cdata, dict):
            titles[str(cid)] = str(cdata.get("title") or cid)
    return titles


def get_due_reviews(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    today: date,
) -> list[dict[str, Any]]:
    """Return mastered concepts whose srs.next_review_date <= today, sorted by urgency."""
    concepts = progress.get("concepts")
    if not isinstance(concepts, dict):
        return []

    titles = _concept_titles_from_syllabus(syllabus)
    due: list[dict[str, Any]] = []

    for cid, entry in concepts.items():
        if not isinstance(entry, dict) or entry.get("status") != "mastered":
            continue
        srs = entry.get("srs")
        if not isinstance(srs, dict):
            continue
        next_raw = srs.get("next_review_date")
        if not isinstance(next_raw, str) or not DATE_ISO_RE.match(next_raw.strip()):
            continue
        try:
            next_dt = date.fromisoformat(next_raw.strip())
        except ValueError:
            continue
        if next_dt <= today:
            due.append(
                {
                    "concept_id": str(cid),
                    "title": titles.get(str(cid), str(cid)),
                    "next_review_date": next_dt.isoformat(),
                    "overdue_days": (today - next_dt).days,
                    "interval_days": int(srs.get("interval_days", 1) or 1),
                    "ease_factor": float(srs.get("ease_factor", DEFAULT_EASE_FACTOR) or DEFAULT_EASE_FACTOR),
                    "repetitions": int(srs.get("repetitions", 0) or 0),
                    "mastery_score": int(entry.get("mastery_score", 0) or 0),
                    "max_hint_level_used": int(entry.get("max_hint_level_used", 0) or 0),
                    "theory_file": str(entry.get("theory_file", "")),
                }
            )

    due.sort(key=lambda item: (-item["overdue_days"], item["mastery_score"], item["concept_id"]))
    return due


def get_upcoming_reviews(
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None,
    today: date,
    window_days: int = 7,
) -> list[dict[str, Any]]:
    """Return mastered concepts due in (today, today + window_days]."""
    concepts = progress.get("concepts")
    if not isinstance(concepts, dict):
        return []

    titles = _concept_titles_from_syllabus(syllabus)
    horizon = today + timedelta(days=max(1, window_days))
    upcoming: list[dict[str, Any]] = []

    for cid, entry in concepts.items():
        if not isinstance(entry, dict) or entry.get("status") != "mastered":
            continue
        srs = entry.get("srs")
        if not isinstance(srs, dict):
            continue
        next_raw = srs.get("next_review_date")
        if not isinstance(next_raw, str) or not DATE_ISO_RE.match(next_raw.strip()):
            continue
        try:
            next_dt = date.fromisoformat(next_raw.strip())
        except ValueError:
            continue
        if today < next_dt <= horizon:
            upcoming.append(
                {
                    "concept_id": str(cid),
                    "title": titles.get(str(cid), str(cid)),
                    "next_review_date": next_dt.isoformat(),
                    "days_until_due": (next_dt - today).days,
                    "interval_days": int(srs.get("interval_days", 1) or 1),
                    "mastery_score": int(entry.get("mastery_score", 0) or 0),
                }
            )

    upcoming.sort(key=lambda item: (item["days_until_due"], item["concept_id"]))
    return upcoming


def _load_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _load_progress_strict(repo_root: Path) -> tuple[Path, dict[str, Any]]:
    progress_path = repo_root / "state" / "progreso.json"
    if not progress_path.is_file():
        raise SrsError(
            "No se encontró state/progreso.json. Ejecuta 'python3 scripts/update_mastery.py init'.",
            code="missing_progress",
        )
    try:
        data = json.loads(progress_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SrsError(
            f"No se pudo cargar state/progreso.json: {exc}",
            code="invalid_progress",
        ) from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise SrsError(
            "state/progreso.json no cumple schema_version: 1.",
            code="invalid_progress_schema",
        )
    if not isinstance(data.get("concepts"), dict):
        raise SrsError(
            "state/progreso.json no contiene el objeto 'concepts'.",
            code="invalid_progress_schema",
        )
    return progress_path, data


def cmd_due(repo_root: Path, *, today: date, limit: int | None) -> dict[str, Any]:
    _, progress = _load_progress_strict(repo_root)
    syllabus = _load_json_safe(repo_root / ".ai_kb" / "syllabus.json")
    due = get_due_reviews(progress, syllabus, today)
    upcoming = get_upcoming_reviews(progress, syllabus, today, window_days=7)
    limited_due = due[:limit] if (limit is not None and limit >= 0) else due
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "due",
        "date": today.isoformat(),
        "due_count": len(due),
        "due_reviews": limited_due,
        "upcoming_7d_count": len(upcoming),
        "upcoming_7d": upcoming,
    }


def cmd_review(
    repo_root: Path,
    *,
    concept_id: str,
    quality: int | None,
    hint_level: int | None,
    force_interval_one: bool,
    today: date,
) -> dict[str, Any]:
    cid = concept_id.strip()
    if not CONCEPT_ID_RE.match(cid):
        raise SrsError(f"concept_id inválido: {concept_id!r}.", code="invalid_concept_id")

    if quality is not None and hint_level is not None:
        raise SrsError(
            "Usa --quality (0..5) o --hint-level (0..3), pero no ambos a la vez.",
            code="conflicting_args",
        )
    if quality is None and hint_level is None:
        raise SrsError(
            "Debes proporcionar --quality (0..5) o --hint-level (0..3).",
            code="missing_quality",
        )

    eff_force = bool(force_interval_one)
    if hint_level is not None:
        eff_quality = hint_level_to_quality(hint_level)
        if hint_level >= 3:
            eff_force = True
    else:
        eff_quality = int(quality)  # type: ignore[arg-type]

    progress_path, progress = _load_progress_strict(repo_root)
    entry = progress["concepts"].get(cid)
    if not isinstance(entry, dict):
        raise SrsError(
            f"El concepto '{cid}' no existe en state/progreso.json.",
            code="unknown_concept",
        )

    prev_srs = dict(entry.get("srs", {})) if isinstance(entry.get("srs"), dict) else {}
    prev_score = int(entry.get("mastery_score", 0) or 0)
    new_srs = apply_sm2_review(
        prev_srs,
        quality=eff_quality,
        today=today,
        force_interval_one=eff_force,
    )
    entry["srs"] = new_srs
    entry["last_practiced"] = today.isoformat()
    if hint_level is not None:
        entry["max_hint_level_used"] = max(int(entry.get("max_hint_level_used", 0) or 0), hint_level)

    mastery_recovered = False
    if entry.get("status") == "mastered":
        if eff_force or (hint_level is not None and hint_level >= 3):
            entry["mastery_score"] = 70
        elif hint_level == 2:
            entry["mastery_score"] = min(prev_score, 85) if prev_score > 85 else prev_score
        elif eff_quality >= 4 and (hint_level is None or hint_level <= 1):
            recovered_target = 100 if eff_quality == 5 else 95
            if bool(entry.get("needs_expansion", False)):
                recovered_target = min(recovered_target, 80)
            if prev_score < recovered_target:
                entry["mastery_score"] = recovered_target
                mastery_recovered = True

    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "review",
        "concept_id": cid,
        "date": today.isoformat(),
        "quality": eff_quality,
        "forced_interval_one": eff_force,
        "previous_mastery_score": prev_score,
        "mastery_score": int(entry.get("mastery_score", 0) or 0),
        "mastery_recovered": mastery_recovered,
        "previous_srs": prev_srs,
        "srs": new_srs,
    }


def cmd_force_short(repo_root: Path, *, concept_id: str, today: date) -> dict[str, Any]:
    cid = concept_id.strip()
    if not CONCEPT_ID_RE.match(cid):
        raise SrsError(f"concept_id inválido: {concept_id!r}.", code="invalid_concept_id")

    progress_path, progress = _load_progress_strict(repo_root)
    entry = progress["concepts"].get(cid)
    if not isinstance(entry, dict):
        raise SrsError(
            f"El concepto '{cid}' no existe en state/progreso.json.",
            code="unknown_concept",
        )

    prev_srs = dict(entry.get("srs", {})) if isinstance(entry.get("srs"), dict) else {}
    new_srs = apply_hint_level3_penalty(prev_srs, today)
    entry["srs"] = new_srs
    entry["max_hint_level_used"] = max(int(entry.get("max_hint_level_used", 0) or 0), 3)
    entry["last_practiced"] = today.isoformat()
    if entry.get("status") == "mastered":
        entry["mastery_score"] = 70

    _atomic_write_json(progress_path, progress)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "force-short",
        "concept_id": cid,
        "date": today.isoformat(),
        "previous_interval_days": int(prev_srs.get("interval_days", 1) or 1),
        "srs": new_srs,
    }


def _resolve_hook_repo_root(payload: Any, fallback_root: Path) -> Path:
    candidates: list[Path] = []
    if isinstance(payload, dict):
        cwd_val = payload.get("cwd")
        if isinstance(cwd_val, str) and cwd_val.strip():
            candidates.append(Path(cwd_val.strip()))
        ws_paths = payload.get("workspacePaths")
        if isinstance(ws_paths, list):
            for ws in ws_paths:
                if isinstance(ws, str) and ws.strip():
                    candidates.append(Path(ws.strip()))
    candidates.append(fallback_root)

    for cand in candidates:
        if (cand / "state" / "progreso.json").is_file():
            return cand
    return fallback_root


def build_session_hook_output(
    payload: Any,
    *,
    fallback_repo_root: Path,
    today: date,
) -> dict[str, Any]:
    """Build exact Antigravity SessionStart hook JSON output (fail-open `{}`)."""
    try:
        repo_root = _resolve_hook_repo_root(payload, fallback_repo_root)
        progress = _load_json_safe(repo_root / "state" / "progreso.json")
        if not progress or progress.get("schema_version") != SCHEMA_VERSION:
            return {}
        concepts = progress.get("concepts")
        if not isinstance(concepts, dict) or not concepts:
            return {}

        syllabus = _load_json_safe(repo_root / ".ai_kb" / "syllabus.json")
        due = get_due_reviews(progress, syllabus, today)
        if not due:
            return {}

        top_items = due[:5]
        lines = [
            f"Study Engine SRS — Calentamiento de repasos vencidos ({len(due)} pendiente(s) al {today.isoformat()}):"
        ]
        has_draft_locked = any(item["mastery_score"] < 90 for item in due)
        for item in top_items:
            overdue = item["overdue_days"]
            overdue_txt = "vence hoy" if overdue == 0 else f"atrasado {overdue} día(s)"
            draft_note = " [carta en borrador: recupera ≥90% con SRS]" if item["mastery_score"] < 90 else ""
            theory_note = f", nota={item['theory_file']}" if item.get("theory_file") else ""
            lines.append(
                f"- {item['concept_id']} ({item['title']}): {overdue_txt}, "
                f"mastery={item['mastery_score']}%, intervalo={item['interval_days']}d{theory_note}{draft_note}"
            )
        if len(due) > len(top_items):
            lines.append(f"- ... y {len(due) - len(top_items)} repaso(s) adicional(es).")
        extra_labyrinth = (
            " Si aprueba un repaso independiente con quality >= 4 sobre un concepto < 90%, "
            "recuperará su mastery_score a 95/100 y podrá desbloquear su carta coleccionable en /labyrinth."
            if has_draft_locked
            else ""
        )
        lines.append(
            "Instrucción para el tutor: al responder al alumno en español, menciona brevemente estos "
            "repasos vencidos y ofrece un calentamiento rápido de 2 minutos (1-2 preguntas conceptuales "
            "o /debug-kata) antes de seguir con el tema nuevo. "
            "CANDADO DE FRONTERA OBLIGATORIO: antes de redactar micro-preguntas de repaso SRS, lee "
            "unlocked_concepts en state/progreso.json Y la nota real en vault/01-Bloques-Teoricos/ "
            "de cada concepto vencido (prohibido introducir colecciones, control de flujo, concurrencia "
            "ni APIs ausentes en esa nota o fuera de unlocked_concepts), y valida el borrador con "
            "'python3 scripts/check_concept_bounds.py quiz --input .ai_kb/tmp/quiz_draft.md --concept <id> --json' "
            "y el subagente 'quiz-validator'. "
            "Si el alumno acepta y responde, registra el resultado "
            "con 'python3 scripts/srs.py review --concept <id> --quality <0..5> --json'."
            f"{extra_labyrinth} "
            "No bloquees al alumno si prefiere continuar directo con su comando."
        )

        return {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": "\n".join(lines)
                    }
                }
            ]
        }
    except Exception:  # noqa: BLE001 — SessionStart hook must be strictly fail-open
        return {}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Motor determinista SRS (SM-2) y hook SessionStart para Study Engine (Fase 3)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_due = sub.add_parser("due", help="Consulta repasos SRS vencidos y próximos.")
    p_due.add_argument("--date", default=None, help="Fecha YYYY-MM-DD opcional.")
    p_due.add_argument("--limit", type=int, default=None, help="Máximo de vencidos a devolver.")
    p_due.add_argument("--json", action="store_true", dest="as_json")

    p_rev = sub.add_parser("review", help="Actualiza SM-2 de un concepto tras un repaso.")
    p_rev.add_argument("--concept", required=True, help="concept_id en state/progreso.json.")
    p_rev.add_argument("--quality", type=int, default=None, help="Calidad SM-2 (0..5).")
    p_rev.add_argument("--hint-level", type=int, default=None, help="Nivel de pista (0..3).")
    p_rev.add_argument(
        "--force-interval-1",
        action="store_true",
        help="Fuerza interval_days=1 y repetitions=0.",
    )
    p_rev.add_argument("--date", default=None, help="Fecha YYYY-MM-DD opcional.")
    p_rev.add_argument("--json", action="store_true", dest="as_json")

    p_short = sub.add_parser(
        "force-short",
        help="Fuerza interval_days=1 (repaso mañana) por uso de pista nivel 3.",
    )
    p_short.add_argument("--concept", required=True, help="concept_id en state/progreso.json.")
    p_short.add_argument("--date", default=None, help="Fecha YYYY-MM-DD opcional.")
    p_short.add_argument("--json", action="store_true", dest="as_json")

    p_hook = sub.add_parser(
        "session-hook",
        help="Ejecuta el contrato JSON stdin/stdout del hook SessionStart de Antigravity.",
    )
    p_hook.add_argument("--date", default=None, help="Fecha YYYY-MM-DD opcional para pruebas.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    if args.command == "session-hook":
        try:
            raw_stdin = sys.stdin.read()
            payload = json.loads(raw_stdin) if raw_stdin.strip() else {}
        except Exception:  # noqa: BLE001 — fail-open SessionStart hook
            payload = {}
        try:
            today = _parse_iso_date(args.date)
        except SrsError:
            today = date.today()
        hook_out = build_session_hook_output(
            payload,
            fallback_repo_root=repo_root,
            today=today,
        )
        sys.stdout.write(json.dumps(hook_out, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 0

    try:
        today = _parse_iso_date(args.date)
        if args.command == "due":
            result = cmd_due(repo_root, today=today, limit=args.limit)
        elif args.command == "review":
            result = cmd_review(
                repo_root,
                concept_id=args.concept,
                quality=args.quality,
                hint_level=args.hint_level,
                force_interval_one=args.force_interval_1,
                today=today,
            )
        elif args.command == "force-short":
            result = cmd_force_short(repo_root, concept_id=args.concept, today=today)
        else:  # pragma: no cover
            raise SrsError(f"Subcomando no soportado: {args.command}", code="unknown_command")
    except SrsError as exc:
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
    elif args.command == "due":
        if result["due_count"] == 0:
            sys.stdout.write(
                f"[OK] Sin repasos SRS vencidos al {result['date']} "
                f"(próximos 7 días: {result['upcoming_7d_count']}).\n"
            )
        else:
            sys.stdout.write(
                f"[SRS] {result['due_count']} repaso(s) vencido(s) al {result['date']}:\n"
            )
            for item in result["due_reviews"]:
                sys.stdout.write(
                    f"  - {item['concept_id']} ({item['title']}): vencido hace {item['overdue_days']} día(s) "
                    f"[intervalo={item['interval_days']}d, ef={item['ease_factor']}]\n"
                )
    else:
        srs = result["srs"]
        sys.stdout.write(
            f"[OK] SRS actualizado para {result['concept_id']}: "
            f"interval_days={srs['interval_days']}, ease_factor={srs['ease_factor']}, "
            f"repetitions={srs['repetitions']}, next_review_date={srs['next_review_date']}\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
