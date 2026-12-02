#!/usr/bin/env python3
"""Deterministic terminal DNI card renderer and Obsidian vault/00-Dashboard.md synchronizer (Phase 2).

Builds a single deterministic data snapshot from state/progreso.json, track.yaml,
and .ai_kb/syllabus.json, guaranteeing 1:1 exact parity between:
- state/progreso.json
- The terminal DNI progress card
- vault/00-Dashboard.md (Markdown-first Obsidian vault, zero community plugins)

Uses only the Python standard library (Python 3.9+).
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from doctor import parse_simple_yaml  # noqa: E402
from error_patterns import load_error_patterns, summarize_error_patterns  # noqa: E402
from rewards import build_initial_rewards, load_rewards, summarize_rewards  # noqa: E402
from srs import get_due_reviews, get_upcoming_reviews  # noqa: E402
from update_mastery import (  # noqa: E402
    SCHEMA_VERSION,
    StateError,
    _atomic_write_text,
    _parse_iso_date,
    compute_level_progress,
    concept_needs_expansion,
    concept_pending_subtopics,
    list_pending_expansions,
    load_progress,
    load_syllabus,
    ordered_syllabus_concepts,
)

LEVEL_LABELS_ES: dict[str, str] = {
    "basic": "Básico",
    "intermediate": "Intermedio",
    "advanced": "Avanzado",
}

CARD_WIDTH = 68


def _progress_bar(pct: int, slots: int = 10) -> str:
    clamped = max(0, min(100, pct))
    filled = (clamped * slots) // 100
    return "[" + ("█" * filled) + ("░" * (slots - filled)) + "]"


def _format_days_es(days: int) -> str:
    return f"{days} día" if days == 1 else f"{days} días"


def build_snapshot(repo_root: Path, today: date) -> dict[str, Any]:
    """Build a single deterministic progress snapshot shared by DNI card and Dashboard."""
    progress = load_progress(repo_root / "state" / "progreso.json")
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")

    track_path = repo_root / "track.yaml"
    track_raw = parse_simple_yaml(track_path) if track_path.is_file() else {}
    technology = str(track_raw.get("technology", "")).strip()
    technology_slug = str(track_raw.get("technology_slug", "")).strip()
    target_version = str(track_raw.get("target_version", "")).strip()
    focus = str(track_raw.get("focus", "")).strip()

    level_info = compute_level_progress(progress, syllabus)
    ordered = ordered_syllabus_concepts(syllabus)
    concept_meta: dict[str, dict[str, Any]] = {str(c["id"]): c for c in ordered}
    concepts_state: dict[str, dict[str, Any]] = progress["concepts"]

    current_level = str(progress["current_level"])
    current_level_es = LEVEL_LABELS_ES.get(current_level, current_level)

    streak = progress["streak"]
    ds = progress["daily_session"]
    display_date = str(ds.get("date") or streak.get("last_study_date") or today.isoformat())

    # Active concept snapshot
    active_id = progress.get("active_concept")
    active_obj: dict[str, Any] | None = None
    if active_id:
        c_state = concepts_state.get(active_id, {})
        c_meta = concept_meta.get(active_id, {})
        active_obj = {
            "id": active_id,
            "title": str(c_meta.get("title") or active_id),
            "level": str(c_meta.get("level") or current_level),
            "status": str(c_state.get("status", "in_progress")),
            "theory_file": str(c_state.get("theory_file", "")),
            "written_quiz_passed": bool(c_state.get("written_quiz_passed", False)),
            "exercises_passed": int(c_state.get("exercises_passed", 0) or 0),
            "senior_review_passed": bool(c_state.get("senior_review_passed", False)),
            "feynman_passed": bool(c_state.get("feynman_passed", False)),
            "max_hint_level_used": int(c_state.get("max_hint_level_used", 0) or 0),
            "mastery_score": int(c_state.get("mastery_score", 0) or 0),
            "needs_expansion": concept_needs_expansion(c_state),
            "pending_subtopics": concept_pending_subtopics(c_state, c_meta),
            "last_practiced": c_state.get("last_practiced"),
        }

    # Unlocked concepts snapshot (exact list from state/progreso.json)
    unlocked_list: list[dict[str, Any]] = []
    for cid in progress["unlocked_concepts"]:
        c_state = concepts_state.get(cid, {})
        c_meta = concept_meta.get(cid, {})
        unlocked_list.append(
            {
                "id": cid,
                "title": str(c_meta.get("title") or cid),
                "level": str(c_meta.get("level") or "basic"),
                "mastery_score": int(c_state.get("mastery_score", 0) or 0),
                "feynman_passed": bool(c_state.get("feynman_passed", False)),
                "needs_expansion": concept_needs_expansion(c_state),
                "pending_subtopics": concept_pending_subtopics(c_state, c_meta),
                "last_practiced": c_state.get("last_practiced"),
                "theory_file": str(c_state.get("theory_file", "")),
            }
        )

    pending_expansions = list_pending_expansions(repo_root, progress, syllabus)

    # SRS due reviews & anti-pattern radar (Phase 3, graceful fallback if missing)
    due_reviews = get_due_reviews(progress, syllabus, today)
    upcoming_reviews = get_upcoming_reviews(progress, syllabus, today, window_days=7)
    try:
        err_patterns_raw = load_error_patterns(
            repo_root / "state" / "error_patterns.json", allow_missing=True
        )
        err_patterns_summary = summarize_error_patterns(err_patterns_raw)
    except Exception:  # noqa: BLE001 — graceful fallback in card renderer
        err_patterns_summary = {
            "counts": {"active": 0, "improving": 0, "resolved": 0, "total": 0},
            "active": [],
            "improving": [],
            "patterns": [],
        }

    # Labyrinth rewards snapshot (Phase 5, graceful fallback if missing)
    try:
        rewards_raw = load_rewards(repo_root / "state" / "rewards.json", allow_missing=True)
        rewards_summary = summarize_rewards(rewards_raw, syllabus, technology_slug)
    except Exception:  # noqa: BLE001 — graceful fallback in card renderer
        rewards_raw = build_initial_rewards()
        rewards_summary = summarize_rewards(rewards_raw, syllabus, technology_slug)
    album_exists = (repo_root / "infografias" / "index.html").is_file()

    # Next level-up gate summary (includes Option A Feynman gate)
    if current_level == "basic":
        b = level_info["levels"]["basic"]
        b_gate = level_info["gates"]["basic_to_intermediate"]
        feyn_tag = "OK" if b_gate["feynman_met"] else f"{b['feynman_pct']}%/85%"
        gate_text = (
            f"Meta intermediate: {b['pct']}%/85% básico ({b['mastered']}/{b['total']}) "
            f"+ {level_info['local_projects_completed']}/1 local_project "
            f"+ Feynman: {feyn_tag}"
        )
    elif current_level == "intermediate":
        inter = level_info["levels"]["intermediate"]
        i_gate = level_info["gates"]["intermediate_to_advanced"]
        feyn_tag = "OK" if i_gate["feynman_met"] else f"{inter['feynman_pct']}%/85%"
        gate_text = (
            f"Meta advanced: {inter['pct']}%/85% intermedio ({inter['mastered']}/{inter['total']}) "
            f"+ {level_info['github_projects_completed']}/1 github_project "
            f"+ Feynman: {feyn_tag}"
        )
    else:
        gate_text = "Nivel máximo alcanzado (advanced)."

    # Module breakdown for Obsidian dashboard
    modules_snapshot: list[dict[str, Any]] = []
    if syllabus:
        sorted_mods = sorted(
            [m for m in syllabus.get("modules", []) if isinstance(m, dict)],
            key=lambda m: (
                {"basic": 0, "intermediate": 1, "advanced": 2}.get(str(m.get("level", "basic")), 99),
                int(m.get("order", 9999)) if isinstance(m.get("order"), int) else 9999,
                str(m.get("id", "")),
            ),
        )
        for mod in sorted_mods:
            mod_concepts: list[dict[str, Any]] = []
            for cid in mod.get("concept_ids", []):
                c_meta = concept_meta.get(cid, {})
                c_state = concepts_state.get(cid, {})
                mod_concepts.append(
                    {
                        "id": cid,
                        "title": str(c_meta.get("title") or cid),
                        "status": str(c_state.get("status", "pending")),
                        "mastery_score": int(c_state.get("mastery_score", 0) or 0),
                        "feynman_passed": bool(c_state.get("feynman_passed", False)),
                        "needs_expansion": concept_needs_expansion(c_state),
                        "pending_subtopics": concept_pending_subtopics(c_state, c_meta),
                        "theory_file": str(c_state.get("theory_file", "")),
                    }
                )
            modules_snapshot.append(
                {
                    "id": str(mod.get("id", "")),
                    "title": str(mod.get("title") or mod.get("id", "")),
                    "level": str(mod.get("level", "basic")),
                    "concepts": mod_concepts,
                }
            )

    return {
        "schema_version": SCHEMA_VERSION,
        "display_date": display_date,
        "updated_at": today.isoformat(),
        "track": {
            "technology": technology,
            "technology_slug": technology_slug,
            "target_version": target_version,
            "focus": focus,
        },
        "current_level": current_level,
        "current_level_es": current_level_es,
        "streak": {
            "current_days": int(streak.get("current_days", 0) or 0),
            "best_days": int(streak.get("best_days", 0) or 0),
            "last_study_date": streak.get("last_study_date"),
        },
        "levels": level_info["levels"],
        "unlocked_count": len(progress["unlocked_concepts"]),
        "total_concepts": level_info["total_syllabus_concepts"],
        "unlocked_concepts": unlocked_list,
        "active_concept": active_obj,
        "projects": {
            "local_completed": level_info["local_projects_completed"],
            "github_completed": level_info["github_projects_completed"],
            "items": list(progress["projects"]),
        },
        "feynman_pending_modules": level_info["feynman_pending_modules"],
        "feynman_required_for_levelup": level_info["feynman_required_for_levelup"],
        "srs": {
            "due_count": len(due_reviews),
            "due_reviews": due_reviews,
            "upcoming_7d_count": len(upcoming_reviews),
        },
        "expansions": {
            "count": len(pending_expansions),
            "items": pending_expansions,
        },
        "error_patterns": err_patterns_summary,
        "labyrinth": {
            "summary": rewards_summary,
            "album_exists": album_exists,
            "rewards": rewards_raw,
        },
        "next_level_gate_es": gate_text,
        "daily_session": {
            "date": ds.get("date"),
            "concepts_practiced": list(ds.get("concepts_practiced", [])),
            "concepts_mastered_today": list(ds.get("concepts_mastered_today", [])),
            "exercises_completed_today": int(ds.get("exercises_completed_today", 0) or 0),
            "summary_es": str(ds.get("summary_es", "")),
            "next_step_es": str(ds.get("next_step_es", "")),
        },
        "modules": modules_snapshot,
    }


def _box_line(text: str, inner_width: int) -> str:
    if len(text) > inner_width:
        text = text[: inner_width - 1] + "…"
    return f"│ {text.ljust(inner_width)} │"


def _box_wrapped(
    label: str,
    value: str,
    inner_width: int,
    *,
    indent: int | None = None,
) -> list[str]:
    clean_val = " ".join(value.split()) if value.strip() else "—"
    subsequent = " " * (len(label) if indent is None else indent)
    wrapped = textwrap.wrap(
        clean_val,
        width=max(10, inner_width - len(label)),
        break_long_words=True,
        break_on_hyphens=False,
    )
    if not wrapped:
        return [_box_line(f"{label}—", inner_width)]
    out = [_box_line(f"{label}{wrapped[0]}", inner_width)]
    for cont in wrapped[1:]:
        out.append(_box_line(f"{subsequent}{cont}", inner_width))
    return out


def render_dni_card(snapshot: dict[str, Any], width: int = CARD_WIDTH) -> str:
    """Render an exact fixed-width UTF-8 terminal DNI progress card."""
    inner = width - 4  # "│ " + content + " │"
    top = "┌" + ("─" * (width - 2)) + "┐"
    sep = "├" + ("─" * (width - 2)) + "┤"
    bot = "└" + ("─" * (width - 2)) + "┘"

    track = snapshot["track"]
    if track["technology"]:
        tech_str = track["technology"]
        if track["target_version"]:
            tech_str += f" {track['target_version']}"
        if track["focus"]:
            tech_str += f" — {track['focus']}"
    else:
        tech_str = "Sin configurar (ejecuta /init-engine)"

    header_left = "STUDY ENGINE — DNI DE PROGRESO"
    header_right = f"Fecha: {snapshot['display_date']}"
    gap = max(1, inner - len(header_left) - len(header_right))
    header_text = f"{header_left}{' ' * gap}{header_right}"

    streak = snapshot["streak"]
    last_date_str = streak["last_study_date"] or "sin registro"
    streak_line = (
        f"{_format_days_es(streak['current_days'])} "
        f"(Mejor: {_format_days_es(streak['best_days'])} | Último: {last_date_str})"
    )

    lvls = snapshot["levels"]
    b = lvls["basic"]
    i = lvls["intermediate"]
    a = lvls["advanced"]
    proj = snapshot["projects"]

    lines: list[str] = [
        top,
        _box_line(header_text, inner),
        sep,
        *_box_wrapped("Tecnología : ", tech_str, inner),
        _box_line(
            f"Nivel      : {snapshot['current_level_es']} ({snapshot['current_level']})",
            inner,
        ),
        *_box_wrapped("Racha      : ", streak_line, inner),
        sep,
        _box_line("PROGRESO DEL PLAN", inner),
        _box_line(
            f"Básico     {_progress_bar(b['pct'])} {b['pct']:3d}% ({b['mastered']}/{b['total']}) "
            f"| Desbloqueados: {snapshot['unlocked_count']}/{snapshot['total_concepts']}",
            inner,
        ),
        _box_line(
            f"Intermedio {_progress_bar(i['pct'])} {i['pct']:3d}% ({i['mastered']}/{i['total']}) "
            f"| Proy. locales: {proj['local_completed']}/1",
            inner,
        ),
        _box_line(
            f"Avanzado   {_progress_bar(a['pct'])} {a['pct']:3d}% ({a['mastered']}/{a['total']}) "
            f"| Proy. GitHub : {proj['github_completed']}/1",
            inner,
        ),
        *_box_wrapped("Ascenso    : ", snapshot["next_level_gate_es"], inner),
        sep,
        _box_line("TEMA ACTIVO", inner),
    ]

    active = snapshot["active_concept"]
    if active is None:
        lines.append(_box_line("• Ninguno todavía (ejecuta /next-lesson para empezar).", inner))
    else:
        quiz_mark = "✓" if active["written_quiz_passed"] else "✗"
        rev_mark = "✓" if active["senior_review_passed"] else "✗"
        feyn_mark = "✓" if active.get("feynman_passed") else "✗"
        exp_tag = (
            f" · Δ +{len(active.get('pending_subtopics', []))}"
            if active.get("needs_expansion")
            else ""
        )
        lines.extend(
            _box_wrapped(
                "• ",
                f"{active['id']} — {active['title']} [{active['status']} {active['mastery_score']}%{exp_tag}]",
                inner,
                indent=2,
            )
        )
        lines.append(
            _box_line(
                f"  Quiz: [{quiz_mark}]  Ejercicios: {active['exercises_passed']}  "
                f"Senior: [{rev_mark}]  Feynman: [{feyn_mark}]",
                inner,
            )
        )

    srs_info = snapshot.get("srs", {"due_count": 0, "due_reviews": [], "upcoming_7d_count": 0})
    exp_info = snapshot.get("expansions", {"count": 0, "items": []})
    ep_info = snapshot.get(
        "error_patterns",
        {"counts": {"active": 0, "improving": 0, "resolved": 0, "total": 0}, "active": []},
    )
    ep_counts = ep_info["counts"]

    if srs_info["due_count"] > 0:
        due_ids = ", ".join(item["concept_id"] for item in srs_info["due_reviews"][:3])
        extra_due = (
            f" (+{srs_info['due_count'] - 3} más)" if srs_info["due_count"] > 3 else ""
        )
        srs_line = f"{srs_info['due_count']} vencido(s): {due_ids}{extra_due}"
    else:
        srs_line = f"Al día (próximos 7 días: {srs_info['upcoming_7d_count']})"

    radar_line = (
        f"{ep_counts['active']} activos | {ep_counts['improving']} mejorando | "
        f"{ep_counts['resolved']} resueltos"
    )
    lines.extend(
        [
            sep,
            _box_line("RETENCIÓN Y RADAR", inner),
            *_box_wrapped("SRS hoy    : ", srs_line, inner),
            *_box_wrapped("Anti-patr. : ", radar_line, inner),
        ]
    )
    if exp_info["count"] > 0:
        exp_ids = ", ".join(item["concept_id"] for item in exp_info["items"][:3])
        extra_exp = (
            f" (+{exp_info['count'] - 3} más)" if exp_info["count"] > 3 else ""
        )
        lines.extend(
            _box_wrapped(
                "Expansión  : ",
                f"{exp_info['count']} pendiente(s): {exp_ids}{extra_exp}",
                inner,
            )
        )
    if ep_info["active"]:
        top_ep = ep_info["active"][0]
        lines.extend(
            _box_wrapped(
                "Foco radar : ",
                f"{top_ep['id']} ({top_ep['occurrences']}x) — {top_ep['description_es']}",
                inner,
            )
        )

    lab_info = snapshot.get("labyrinth", {})
    lab_s = lab_info.get("summary") or summarize_rewards(build_initial_rewards())
    outdated_count = int(lab_s.get("cards_outdated", 0) or 0)
    outdated_ids_list = list(lab_s.get("outdated_card_ids", []))
    outdated_suffix = f" | {outdated_count} desact." if outdated_count > 0 else ""
    cards_line = (
        f"{lab_s['cards_compiled']}/{lab_s['cards_total_syllabus']} compiladas "
        f"({lab_s['cards_pending_compile']} listas | {lab_s['cards_draft_locked']} borrador{outdated_suffix})"
    )
    rooms_line = (
        f"Jefes {lab_s['boss_defeated']} ({lab_s['cheatsheets_compiled']} CS) | "
        f"Secretas {lab_s['secret_rooms_unlocked']}/{lab_s['secret_rooms_total']} | "
        f"Dossiers {lab_s['dossiers_compiled']}"
    )
    lines.extend(
        [
            sep,
            _box_line("EL LABERINTO (RECOMPENSAS)", inner),
            *_box_wrapped("Cartas     : ", cards_line, inner),
            *(
                _box_wrapped(
                    "Recompilar : ",
                    ", ".join(outdated_ids_list[:3])
                    + (
                        f" (+{outdated_count - 3} más)"
                        if outdated_count > 3
                        else ""
                    ),
                    inner,
                )
                if outdated_count > 0
                else []
            ),
            *_box_wrapped("Salas      : ", rooms_line, inner),
        ]
    )

    ds = snapshot["daily_session"]
    lines.extend(
        [
            sep,
            _box_line("SESIÓN DEL DÍA", inner),
            _box_line(
                f"Practicados: {len(ds['concepts_practiced'])}  |  "
                f"Dominados hoy: {len(ds['concepts_mastered_today'])}  |  "
                f"Ejercicios hoy: {ds['exercises_completed_today']}",
                inner,
            ),
            *_box_wrapped("Resumen   : ", ds["summary_es"] or "Pendiente de cierre con /end-day.", inner),
            *_box_wrapped("Siguiente : ", ds["next_step_es"] or "Ejecuta /next-lesson.", inner),
            bot,
        ]
    )

    return "\n".join(lines)


def _obsidian_note_link(theory_file: str, fallback_title: str) -> str:
    if not theory_file:
        return fallback_title
    clean = theory_file.removeprefix("vault/")
    stem = clean.removesuffix(".md")
    return f"[[{stem}|{fallback_title}]]"


def render_dashboard_markdown(snapshot: dict[str, Any]) -> str:
    """Render Obsidian Markdown-first vault/00-Dashboard.md synchronized with state/progreso.json."""
    track = snapshot["track"]
    tech_display = track["technology"] or "Sin configurar"
    ver_display = track["target_version"] or "N/A"
    focus_display = track["focus"] or "Sin definir"
    streak = snapshot["streak"]
    lvls = snapshot["levels"]
    proj = snapshot["projects"]
    ds = snapshot["daily_session"]
    active = snapshot["active_concept"]
    srs_info = snapshot.get("srs", {"due_count": 0, "due_reviews": [], "upcoming_7d_count": 0})
    exp_info = snapshot.get("expansions", {"count": 0, "items": []})
    ep_info = snapshot.get(
        "error_patterns",
        {"counts": {"active": 0, "improving": 0, "resolved": 0, "total": 0}, "patterns": []},
    )
    ep_counts = ep_info["counts"]
    lab_info = snapshot.get("labyrinth", {})
    lab_s = lab_info.get("summary") or summarize_rewards(build_initial_rewards())
    lab_rewards = lab_info.get("rewards") or build_initial_rewards()
    album_status_note = "compilado" if lab_info.get("album_exists") else "genera con `/labyrinth`"

    last_study_yaml = f'"{streak["last_study_date"]}"' if streak["last_study_date"] else "null"
    exp_ids_md = ", ".join(f"`{it['concept_id']}`" for it in exp_info["items"])

    out: list[str] = [
        "---",
        f'technology: "{tech_display}"',
        f'target_version: "{ver_display}"',
        f'current_level: "{snapshot["current_level"]}"',
        f"streak_days: {streak['current_days']}",
        f"best_streak_days: {streak['best_days']}",
        f"unlocked_count: {snapshot['unlocked_count']}",
        f"total_concepts: {snapshot['total_concepts']}",
        f"srs_due_count: {srs_info['due_count']}",
        f"pending_expansions_count: {exp_info['count']}",
        f"active_error_patterns: {ep_counts['active']}",
        f"cards_unlocked: {lab_s['cards_unlocked_total']}",
        f"cards_compiled: {lab_s['cards_compiled']}",
        f"cards_outdated: {int(lab_s.get('cards_outdated', 0) or 0)}",
        f"boss_fights_defeated: {lab_s['boss_defeated']}",
        f"secret_rooms_unlocked: {lab_s['secret_rooms_unlocked']}",
        f"last_study_date: {last_study_yaml}",
        f'updated_at: "{snapshot["updated_at"]}"',
        "tags:",
        '  - "dashboard"',
        '  - "study-engine"',
        "---",
        "",
        f"# Dashboard de Estudio — {tech_display}",
        "",
        "> [!info] DNI de progreso",
        f"> - **Tecnología:** {tech_display} (`{ver_display}`) — {focus_display}",
        f"> - **Nivel actual:** {snapshot['current_level_es']} (`{snapshot['current_level']}`)",
        f"> - **Racha actual:** {_format_days_es(streak['current_days'])} (Mejor: {_format_days_es(streak['best_days'])} | Último estudio: `{streak['last_study_date'] or 'sin registro'}`)",
        f"> - **Conceptos desbloqueados:** {snapshot['unlocked_count']} / {snapshot['total_concepts']}",
        f"> - **Repasos SRS vencidos hoy:** {srs_info['due_count']} (próximos 7 días: {srs_info['upcoming_7d_count']})",
        *(
            [f"> - **Expansiones delta pendientes:** {exp_info['count']} ({exp_ids_md})"]
            if exp_info["count"] > 0
            else []
        ),
        f"> - **Radar de anti-patrones:** {ep_counts['active']} activos | {ep_counts['improving']} mejorando | {ep_counts['resolved']} resueltos",
        f"> - **El Laberinto:** {lab_s['cards_compiled']}/{lab_s['cards_total_syllabus']} cartas ({lab_s['cards_draft_locked']} borrador"
        + (
            f" | {lab_s['cards_outdated']} desactualizada(s)"
            if int(lab_s.get("cards_outdated", 0) or 0) > 0
            else ""
        )
        + f") | Jefes: {lab_s['boss_defeated']} ({lab_s['cheatsheets_compiled']} CS) | Secretas: {lab_s['secret_rooms_unlocked']}/{lab_s['secret_rooms_total']} | Dossiers: {lab_s['dossiers_compiled']}",
        f"> - **Siguiente ascenso:** {snapshot['next_level_gate_es']}",
        "> - **Mapa visual:** [[00-Mapa-Ruta.canvas|Abrir Mapa de Ruta en Obsidian]]",
        f"> - **Álbum del Laberinto:** [Abrir infografias/index.html](../infografias/index.html) ({album_status_note})",
        "",
        "## Progreso por nivel",
        "",
        "| Nivel | Dominados | Total | Avance | Feynman | Proyectos completados |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
        (
            f"| Básico (`basic`) | {lvls['basic']['mastered']} | {lvls['basic']['total']} | "
            f"`{_progress_bar(lvls['basic']['pct'])}` {lvls['basic']['pct']}% | "
            f"{lvls['basic']['feynman_passed']}/{lvls['basic']['total']} ({lvls['basic']['feynman_pct']}%) | "
            f"Locales: {proj['local_completed']}/1 |"
        ),
        (
            f"| Intermedio (`intermediate`) | {lvls['intermediate']['mastered']} | {lvls['intermediate']['total']} | "
            f"`{_progress_bar(lvls['intermediate']['pct'])}` {lvls['intermediate']['pct']}% | "
            f"{lvls['intermediate']['feynman_passed']}/{lvls['intermediate']['total']} ({lvls['intermediate']['feynman_pct']}%) | "
            f"GitHub: {proj['github_completed']}/1 |"
        ),
        (
            f"| Avanzado (`advanced`) | {lvls['advanced']['mastered']} | {lvls['advanced']['total']} | "
            f"`{_progress_bar(lvls['advanced']['pct'])}` {lvls['advanced']['pct']}% | "
            f"{lvls['advanced']['feynman_passed']}/{lvls['advanced']['total']} ({lvls['advanced']['feynman_pct']}%) | — |"
        ),
        "",
        "## Tema activo",
        "",
    ]

    if active is None:
        out.extend(
            [
                "> [!abstract] Sin tema activo todavía",
                "> Ejecuta `/next-lesson` en Antigravity CLI para iniciar tu primer bloque teórico.",
                "",
            ]
        )
    else:
        note_link = _obsidian_note_link(active["theory_file"], active["title"])
        quiz_str = "Aprobado" if active["written_quiz_passed"] else "Pendiente"
        rev_str = "Aprobada" if active["senior_review_passed"] else "Pendiente"
        feyn_str = "Aprobada" if active.get("feynman_passed") else "Pendiente"
        out.extend(
            [
                f"> [!abstract] {active['id']} — {active['title']}",
                f"> - **Nota teórica:** {note_link}",
                f"> - **Estado:** `{active['status']}` (Mastery Score: **{active['mastery_score']}%**)",
                f"> - **Test escrito:** {quiz_str}",
                f"> - **Ejercicios aprobados:** {active['exercises_passed']}",
                f"> - **Revisión Senior:** {rev_str}",
                f"> - **Prueba Feynman:** {feyn_str}",
                f"> - **Nivel máximo de pista usado:** {active['max_hint_level_used']}",
                "",
            ]
        )

    out.extend(["## Repasos SRS pendientes", ""])
    if not srs_info["due_reviews"]:
        out.append(
            f"_Sin repasos vencidos hoy (próximos 7 días: {srs_info['upcoming_7d_count']})._"
        )
        out.append("")
    else:
        out.append("| Concepto | Atraso | Intervalo | Mastery | Próxima fecha |")
        out.append("| :--- | :---: | :---: | :---: | :---: |")
        for item in srs_info["due_reviews"]:
            link = _obsidian_note_link(
                item.get("theory_file", ""), f"`{item['concept_id']}` — {item['title']}"
            )
            atraso = "Hoy" if item["overdue_days"] == 0 else f"+{item['overdue_days']}d"
            out.append(
                f"| {link} | {atraso} | {item['interval_days']}d | "
                f"{item['mastery_score']}% | `{item['next_review_date']}` |"
            )
        out.append("")

    if exp_info["count"] > 0:
        out.extend(["## Expansiones delta pendientes (multi-libro)", ""])
        out.append("| Concepto | Mastery | Subtemas pendientes |")
        out.append("| :--- | :---: | :--- |")
        for item in exp_info["items"]:
            link = _obsidian_note_link(
                item.get("theory_file", ""), f"`{item['concept_id']}` — {item['title']}"
            )
            sub_txt = "; ".join(item.get("pending_subtopics", [])) or "—"
            out.append(f"| {link} | {item['mastery_score']}% | {sub_txt} |")
        out.append("")

    out.extend(["## Radar de anti-patrones", ""])
    if not ep_info["patterns"]:
        out.append("_Sin anti-patrones registrados todavía en `state/error_patterns.json`._")
        out.append("")
    else:
        out.append("| ID | Estado | Categoría | Ocurrencias | Descripción | Conceptos |")
        out.append("| :--- | :---: | :---: | :---: | :--- | :--- |")
        for pat in ep_info["patterns"]:
            rel = ", ".join(f"`{c}`" for c in pat.get("related_concepts", [])) or "—"
            out.append(
                f"| `{pat['id']}` | `{pat['status']}` | `{pat['category']}` | "
                f"{pat['occurrences']} | {pat['description_es']} | {rel} |"
            )
        out.append("")

    out.extend(
        [
            "## Última sesión (`/end-day`)",
            "",
            f"> [!tip] Jornada del {snapshot['display_date']}",
            f"> - **Conceptos practicados hoy:** {len(ds['concepts_practiced'])} ({', '.join(ds['concepts_practiced']) if ds['concepts_practiced'] else 'ninguno'})",
            f"> - **Conceptos dominados hoy:** {len(ds['concepts_mastered_today'])} ({', '.join(ds['concepts_mastered_today']) if ds['concepts_mastered_today'] else 'ninguno'})",
            f"> - **Ejercicios completados hoy:** {ds['exercises_completed_today']}",
            f"> - **Resumen:** {ds['summary_es'] or 'Pendiente de cierre con /end-day.'}",
            f"> - **Siguiente paso:** {ds['next_step_es'] or 'Ejecuta /next-lesson.'}",
            "",
            "## Conceptos desbloqueados (`unlocked_concepts`)",
            "",
        ]
    )

    if not snapshot["unlocked_concepts"]:
        out.append("_Aún no hay conceptos desbloqueados. Completa tu primer tema (test escrito + ejercicio en verde + revisión senior)._")
        out.append("")
    else:
        out.append("| Concepto | Nivel | Mastery | Feynman | Última práctica |")
        out.append("| :--- | :---: | :---: | :---: | :---: |")
        for item in snapshot["unlocked_concepts"]:
            link = _obsidian_note_link(item["theory_file"], f"`{item['id']}` — {item['title']}")
            feyn_icon = "✓" if item.get("feynman_passed") else "—"
            delta_tag = (
                f" · Δ +{len(item.get('pending_subtopics', []))}"
                if item.get("needs_expansion")
                else ""
            )
            out.append(
                f"| {link} | `{item['level']}` | {item['mastery_score']}%{delta_tag} | "
                f"{feyn_icon} | `{item['last_practiced'] or '—'}` |"
            )
        out.append("")

    out.extend(
        [
            "## El Laberinto (Recompensas e Infografías)",
            "",
            f"- **Álbum coleccionable:** [Abrir Álbum del Laberinto (`infografias/index.html`)](../infografias/index.html) ({album_status_note})",
            f"- **Nivel 1 · Cartas:** {lab_s['cards_compiled']} compiladas · {lab_s['cards_pending_compile']} listas para compilar · {lab_s['cards_draft_locked']} borrador bloqueado (`< 90%`)"
            + (
                f" · {lab_s['cards_outdated']} desactualizada(s) (recompilar en `/labyrinth`)"
                if int(lab_s.get("cards_outdated", 0) or 0) > 0
                else ""
            ),
            f"- **Nivel 2 · Jefes de módulo:** {lab_s['boss_defeated']}/{lab_s['boss_total_modules']} derrotados · {lab_s['cheatsheets_compiled']} Cheat Sheets imprimibles",
            f"- **Nivel 3 · Salas Secretas:** {lab_s['secret_rooms_unlocked']}/{lab_s['secret_rooms_total']} abiertas · {lab_s['deep_dives_compiled']} Deep Dives · {lab_s['side_quests_completed']} Side Quests",
            f"- **Nivel 4 · Dossiers y Entrevistas:** {lab_s['dossiers_compiled']}/{lab_s['dossiers_unlocked']} Dossiers · {lab_s['interviews_passed']}/{lab_s['interviews_available']} Entrevistas aprobadas",
            "",
        ]
    )
    compiled_links: list[str] = []
    for cid, c in sorted(lab_rewards.get("cards", {}).items()):
        if c.get("status") == "compiled" and c.get("html_path"):
            outdated_mark = " — ⚠️ desactualizada (recompilar en `/labyrinth`)" if c.get("outdated") else ""
            compiled_links.append(
                f"- Carta `{cid}`: [{c.get('title_es') or cid}](../{c['html_path']}){outdated_mark}"
            )
    for mid, b in sorted(lab_rewards.get("boss_fights", {}).items()):
        if b.get("status") == "cheat_sheet_compiled" and b.get("cheat_sheet_path"):
            compiled_links.append(f"- Cheat Sheet `{mid}`: [{b.get('title_es') or mid}](../{b['cheat_sheet_path']})")
    for qid, r in sorted(lab_rewards.get("secret_rooms", {}).items()):
        if r.get("deep_dive_path"):
            compiled_links.append(f"- Deep Dive `{qid}`: [{r.get('title_es') or qid}](../{r['deep_dive_path']})")
    for lvl, d in sorted(lab_rewards.get("level_dossiers", {}).items()):
        if d.get("status") == "compiled" and d.get("html_path"):
            compiled_links.append(f"- Dossier `{lvl}`: [{d.get('title_es') or lvl}](../{d['html_path']})")
    if compiled_links:
        out.extend(compiled_links)
        out.append("")

    out.extend(["## Proyectos completados", ""])
    if not proj["items"]:
        out.append("_Sin proyectos registrados todavía._")
        out.append("")
    else:
        out.append("| ID | Tipo | Nivel | Ruta | Estado | Fecha |")
        out.append("| :--- | :---: | :---: | :--- | :---: | :---: |")
        for p in proj["items"]:
            out.append(
                f"| `{p.get('id', '')}` | `{p.get('type', '')}` | `{p.get('level', '')}` | "
                f"`{p.get('path', '')}` | `{p.get('status', '')}` | `{p.get('completed_at') or '—'}` |"
            )
        out.append("")

    if snapshot["modules"]:
        out.extend(["## Mapa del plan de estudios", ""])
        for mod in snapshot["modules"]:
            out.append(f"### {mod['title']} (`{mod['level']}`)")
            out.append("")
            for c in mod["concepts"]:
                if c["status"] == "mastered":
                    feyn_suffix = " · Feynman ✓" if c.get("feynman_passed") else ""
                    delta_suffix = (
                        f" · Δ +{len(c.get('pending_subtopics', []))}"
                        if c.get("needs_expansion")
                        else ""
                    )
                    badge = f"[x] **Dominado ({c['mastery_score']}%{feyn_suffix}{delta_suffix})**"
                elif c["status"] == "in_progress":
                    badge = "[ ] _En progreso_"
                else:
                    badge = "[ ] Pendiente"
                link = _obsidian_note_link(c["theory_file"], c["title"])
                out.append(f"- {badge} — `{c['id']}`: {link}")
            out.append("")

    return "\n".join(out)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Renderiza el DNI de progreso en terminal y sincroniza vault/00-Dashboard.md."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--sync-dashboard",
        action="store_true",
        help="Sincroniza atómicamente vault/00-Dashboard.md con state/progreso.json.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite el snapshot consolidado en JSON UTF-8 estricto.",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Fecha YYYY-MM-DD opcional para ejecución determinista.",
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
        today = _parse_iso_date(args.date)
        snapshot = build_snapshot(repo_root, today)
        if args.sync_dashboard:
            dashboard_md = render_dashboard_markdown(snapshot)
            _atomic_write_text(repo_root / "vault" / "00-Dashboard.md", dashboard_md)
    except StateError as exc:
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
        out_payload = {
            **snapshot,
            "ok": True,
            "dashboard_synced": bool(args.sync_dashboard),
        }
        sys.stdout.write(json.dumps(out_payload, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_dni_card(snapshot) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
