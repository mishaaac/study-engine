#!/usr/bin/env python3
"""Deterministic Obsidian JSON Canvas 1.0 roadmap generator for Study Engine (Phase 3).

Generates `vault/00-Mapa-Ruta.canvas` natively supported by Obsidian with ZERO
required community plugins, strictly adhering to the JSON Canvas 1.0 spec:
- Top banner/legend node linking to `[[00-Dashboard|Dashboard de progreso]]`.
- One `group` container node per syllabus module (ordered canonically by level,
  order, id) with native Obsidian palette colors by level:
    - basic        : "5" (cyan)
    - intermediate : "2" (orange)
    - advanced     : "6" (purple)
- One `text` card node per concept positioned in a clean non-overlapping grid
  inside its module group, colored semantically by live state:
    - review_due   (mastered & SRS next_review_date <= today) : "1" (red)
    - mastered     (SRS up to date)                           : "4" (green)
    - in_progress  (active or started)                        : "3" (yellow)
    - pending      (not yet started)                          : neutral (no color)
- Directional prerequisite `edges` (`toEnd: "arrow"`) connecting every valid
  prerequisite pair without dangling references.

Uses only the Python standard library (Python 3.9+). Never touches libros_raw/
or practica/.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from doctor import parse_simple_yaml  # noqa: E402
from srs import get_due_reviews  # noqa: E402
from update_mastery import (  # noqa: E402
    LEVEL_ORDER,
    SCHEMA_VERSION,
    StateError,
    _atomic_write_json,
    _parse_iso_date,
    load_progress,
    load_syllabus,
)

# Deterministic non-overlapping layout constants (pixels in Obsidian Canvas)
LEGEND_X = 0
LEGEND_Y = 0
LEGEND_W = 900
LEGEND_H = 190

START_Y = LEGEND_Y + LEGEND_H + 80
MODULE_GAP_Y = 90
MAX_COLS = 4
CARD_W = 300
CARD_H = 185
CARD_GAP_X = 60
CARD_GAP_Y = 50
GROUP_PAD_X = 40
GROUP_PAD_TOP = 65
GROUP_PAD_BOTTOM = 40

LEVEL_LABELS_ES: dict[str, str] = {
    "basic": "Básico",
    "intermediate": "Intermedio",
    "advanced": "Avanzado",
}

MODULE_LEVEL_COLORS: dict[str, str] = {
    "basic": "5",
    "intermediate": "2",
    "advanced": "6",
}

CONCEPT_STATUS_COLORS: dict[str, str | None] = {
    "review_due": "1",   # Red: overdue/due SRS review
    "mastered": "4",     # Green: mastered and SRS up to date
    "in_progress": "3",  # Yellow: active / in progress
    "pending": None,     # Neutral Obsidian gray: pending
}


def _obsidian_link(theory_file: str, label: str) -> str:
    if not theory_file:
        return ""
    clean = theory_file.removeprefix("vault/").removesuffix(".md")
    return f"[[{clean}|{label}]]"


def _resolve_concept_visual_status(
    concept_id: str,
    concept_state: dict[str, Any] | None,
    due_ids: set[str],
) -> str:
    if not isinstance(concept_state, dict) or not concept_state:
        return "pending"
    status = str(concept_state.get("status", "pending"))
    if status == "mastered":
        return "review_due" if concept_id in due_ids else "mastered"
    if status == "in_progress":
        return "in_progress"
    return "pending"


def _format_concept_card(
    concept: dict[str, Any],
    concept_state: dict[str, Any] | None,
    visual_status: str,
    due_by_id: dict[str, dict[str, Any]],
) -> str:
    cid = str(concept.get("id", ""))
    title = str(concept.get("title") or cid)
    c_state = concept_state if isinstance(concept_state, dict) else {}
    mastery = int(c_state.get("mastery_score", 0) or 0)
    feynman_ok = bool(c_state.get("feynman_passed", False))
    needs_exp = bool(c_state.get("needs_expansion", False))
    pending_subs = c_state.get("pending_subtopics")
    if not isinstance(pending_subs, list) or not pending_subs:
        pending_subs = concept.get("pending_subtopics") if isinstance(concept.get("pending_subtopics"), list) else []
    delta_suffix = f" · Δ +{len(pending_subs)}" if (needs_exp and pending_subs) else (" · Δ" if needs_exp else "")
    theory_file = str(c_state.get("theory_file", ""))
    srs = c_state.get("srs", {}) if isinstance(c_state.get("srs"), dict) else {}

    badge_map = {
        "mastered": f"Dominado ({mastery}%{delta_suffix})",
        "review_due": f"Repaso SRS vencido ({mastery}%{delta_suffix})",
        "in_progress": "En progreso",
        "pending": "Pendiente",
    }
    badge = badge_map.get(visual_status, visual_status)

    lines = [
        f"### {title}",
        f"`{cid}` · **{badge}**",
    ]

    meta_parts: list[str] = []
    if visual_status in ("mastered", "review_due"):
        meta_parts.append(f"Feynman: {'✓' if feynman_ok else 'Pendiente'}")
        if cid in due_by_id:
            overdue = due_by_id[cid]["overdue_days"]
            meta_parts.append("SRS: vence hoy" if overdue == 0 else f"SRS: +{overdue}d atraso")
        elif srs.get("next_review_date"):
            meta_parts.append(f"SRS: {srs['next_review_date']}")
    elif visual_status == "in_progress":
        quiz_str = "✓" if c_state.get("written_quiz_passed") else "Pendiente"
        meta_parts.append(f"Quiz: {quiz_str}")
        meta_parts.append(f"Ejercicios: {int(c_state.get('exercises_passed', 0) or 0)}")

    if meta_parts:
        lines.append(" · ".join(meta_parts))

    sources = concept.get("sources")
    if isinstance(sources, list) and sources:
        books: list[str] = []
        for s in sources:
            if isinstance(s, dict):
                b = str(s.get("book", "")).strip()
                if b and b not in books:
                    books.append(b)
        if books:
            lines.append(f"Libros: {', '.join(books)}")

    if theory_file:
        lines.append(_obsidian_link(theory_file, "Abrir bloque teórico"))

    return "\n".join(lines)


def build_canvas_data(
    repo_root: Path,
    *,
    today: date,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build deterministic JSON Canvas 1.0 payload and summary statistics."""
    syllabus = load_syllabus(repo_root / ".ai_kb" / "syllabus.json")
    if syllabus is None:
        raise StateError(
            "No existe .ai_kb/syllabus.json. Ejecuta /ingest-books primero para generar el mapa visual.",
            code="missing_syllabus",
        )

    progress_path = repo_root / "state" / "progreso.json"
    progress = (
        load_progress(progress_path)
        if progress_path.is_file()
        else {"schema_version": SCHEMA_VERSION, "current_level": "basic", "concepts": {}}
    )
    concepts_state: dict[str, Any] = progress.get("concepts", {})

    track_path = repo_root / "track.yaml"
    track_raw = parse_simple_yaml(track_path) if track_path.is_file() else {}
    technology = str(track_raw.get("technology", "")).strip() or "Study Engine"
    target_version = str(track_raw.get("target_version", "")).strip()
    track_label = f"{technology} {target_version}".strip()

    due_list = get_due_reviews(progress, syllabus, today)
    due_by_id = {item["concept_id"]: item for item in due_list}
    due_ids = set(due_by_id.keys())

    concepts_map: dict[str, Any] = syllabus.get("concepts", {})
    raw_modules = [m for m in syllabus.get("modules", []) if isinstance(m, dict)]
    sorted_modules = sorted(
        raw_modules,
        key=lambda m: (
            LEVEL_ORDER.get(str(m.get("level", "basic")), 99),
            int(m.get("order", 9999)) if isinstance(m.get("order"), int) else 9999,
            str(m.get("id", "")),
        ),
    )

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    counts = {
        "modules": 0,
        "concepts": 0,
        "mastered": 0,
        "review_due": 0,
        "in_progress": 0,
        "pending": 0,
        "edges": 0,
    }

    # Build legend node (added first; finalized with exact counts after traversal)
    legend_node: dict[str, Any] = {
        "id": "legend-study-engine",
        "type": "text",
        "x": LEGEND_X,
        "y": LEGEND_Y,
        "width": LEGEND_W,
        "height": LEGEND_H,
        "text": "",
    }
    nodes.append(legend_node)

    concept_positions: dict[str, dict[str, Any]] = {}
    placed_concepts: set[str] = set()
    cursor_y = START_Y

    def _place_module(mod_id: str, mod_title: str, mod_level: str, cids: list[str]) -> None:
        nonlocal cursor_y
        valid_cids = [cid for cid in cids if cid in concepts_map and cid not in placed_concepts]
        if not valid_cids:
            return

        counts["modules"] += 1
        cols = min(MAX_COLS, len(valid_cids))
        rows = (len(valid_cids) + MAX_COLS - 1) // MAX_COLS
        group_w = (2 * GROUP_PAD_X) + (cols * CARD_W) + ((cols - 1) * CARD_GAP_X)
        group_h = GROUP_PAD_TOP + GROUP_PAD_BOTTOM + (rows * CARD_H) + ((rows - 1) * CARD_GAP_Y)

        level_es = LEVEL_LABELS_ES.get(mod_level, mod_level)
        group_node: dict[str, Any] = {
            "id": f"group-{mod_id}",
            "type": "group",
            "x": 0,
            "y": cursor_y,
            "width": group_w,
            "height": group_h,
            "label": f"{mod_title} ({level_es})",
        }
        mod_color = MODULE_LEVEL_COLORS.get(mod_level)
        if mod_color:
            group_node["color"] = mod_color
        nodes.append(group_node)

        for idx, cid in enumerate(valid_cids):
            placed_concepts.add(cid)
            col = idx % MAX_COLS
            row = idx // MAX_COLS
            cx = GROUP_PAD_X + col * (CARD_W + CARD_GAP_X)
            cy = cursor_y + GROUP_PAD_TOP + row * (CARD_H + CARD_GAP_Y)

            concept = concepts_map[cid]
            c_state = concepts_state.get(cid)
            visual_status = _resolve_concept_visual_status(cid, c_state, due_ids)
            counts["concepts"] += 1
            counts[visual_status] += 1

            node_id = f"concept-{cid}"
            card_node: dict[str, Any] = {
                "id": node_id,
                "type": "text",
                "x": cx,
                "y": cy,
                "width": CARD_W,
                "height": CARD_H,
                "text": _format_concept_card(concept, c_state, visual_status, due_by_id),
            }
            card_color = CONCEPT_STATUS_COLORS.get(visual_status)
            if card_color is not None:
                card_node["color"] = card_color
            nodes.append(card_node)

            concept_positions[cid] = {
                "node_id": node_id,
                "module_id": mod_id,
                "x": cx,
                "y": cy,
                "row": row,
                "col": col,
            }

        cursor_y += group_h + MODULE_GAP_Y

    for mod in sorted_modules:
        mod_id = str(mod.get("id", ""))
        mod_title = str(mod.get("title") or mod_id)
        mod_level = str(mod.get("level", "basic"))
        raw_cids = mod.get("concept_ids", [])
        mod_cids = [str(c) for c in raw_cids] if isinstance(raw_cids, list) else []

        # Include any concept linked via module_id not explicitly listed in concept_ids
        extra_cids = sorted(
            (
                cid
                for cid, cdata in concepts_map.items()
                if isinstance(cdata, dict)
                and str(cdata.get("module_id", "")) == mod_id
                and cid not in mod_cids
            ),
            key=lambda cid: (
                int(concepts_map[cid].get("order", 9999))
                if isinstance(concepts_map[cid].get("order"), int)
                else 9999,
                cid,
            ),
        )
        _place_module(mod_id, mod_title, mod_level, [*mod_cids, *extra_cids])

    # Place any orphaned syllabus concepts safely in a fallback group
    unplaced = sorted(cid for cid in concepts_map if cid not in placed_concepts)
    if unplaced:
        _place_module("mod-otros", "Otros conceptos", "basic", unplaced)

    # Build prerequisite edges with clean side routing
    seen_edges: set[tuple[str, str]] = set()
    for cid in sorted(concept_positions):
        concept = concepts_map.get(cid, {})
        prereqs = concept.get("prerequisites", [])
        if not isinstance(prereqs, list):
            continue
        dst = concept_positions[cid]
        for raw_p in prereqs:
            pid = str(raw_p).strip()
            if not pid or pid == cid or pid not in concept_positions:
                continue
            pair = (pid, cid)
            if pair in seen_edges:
                continue
            seen_edges.add(pair)
            src = concept_positions[pid]

            if src["module_id"] == dst["module_id"] and src["row"] == dst["row"]:
                from_side = "right" if src["x"] <= dst["x"] else "left"
                to_side = "left" if src["x"] <= dst["x"] else "right"
            elif src["y"] <= dst["y"]:
                from_side = "bottom"
                to_side = "top"
            else:
                from_side = "top"
                to_side = "bottom"

            edges.append(
                {
                    "id": f"edge-{pid}-to-{cid}",
                    "fromNode": src["node_id"],
                    "fromSide": from_side,
                    "toNode": dst["node_id"],
                    "toSide": to_side,
                    "toEnd": "arrow",
                }
            )

    counts["edges"] = len(edges)

    legend_node["text"] = "\n".join(
        [
            f"# Mapa Visual de Ruta — {track_label}",
            f"Actualizado: `{today.isoformat()}` · Nivel actual: `{progress.get('current_level', 'basic')}` · [[00-Dashboard|Abrir Dashboard]]",
            "",
            (
                f"**Estados:** 🟢 Verde = Dominado ({counts['mastered']}) · "
                f"🔴 Rojo = Repaso SRS vencido ({counts['review_due']}) · "
                f"🟡 Amarillo = En progreso ({counts['in_progress']}) · "
                f"⚪ Gris = Pendiente ({counts['pending']})"
            ),
            "**Módulos:** 🔵 Cyan = Básico · 🟠 Naranja = Intermedio · 🟣 Morado = Avanzado",
        ]
    )

    canvas_payload = {
        "nodes": nodes,
        "edges": edges,
    }
    return canvas_payload, counts


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Genera vault/00-Mapa-Ruta.canvas (JSON Canvas 1.0 nativo de Obsidian)."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="vault/00-Mapa-Ruta.canvas",
        help="Ruta relativa de salida dentro de vault/ (por defecto vault/00-Mapa-Ruta.canvas).",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Fecha YYYY-MM-DD opcional para cálculo determinista de vencidos SRS.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite el resumen en JSON UTF-8 estricto.",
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
        rel_out = args.output.strip().replace("\\", "/")
        if not rel_out.startswith("vault/") or not rel_out.endswith(".canvas") or ".." in rel_out.split("/"):
            raise StateError(
                f"La salida del canvas debe ser un archivo .canvas dentro de 'vault/': {args.output!r}.",
                code="invalid_output_path",
            )
        canvas_payload, counts = build_canvas_data(repo_root, today=today)
        out_path = repo_root / rel_out
        _atomic_write_json(out_path, canvas_payload)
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

    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "output_path": rel_out,
        "date": today.isoformat(),
        "counts": counts,
        "nodes_count": len(canvas_payload["nodes"]),
        "edges_count": len(canvas_payload["edges"]),
    }
    if args.as_json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(
            f"[OK] Mapa visual generado en {rel_out}: {counts['modules']} módulo(s), "
            f"{counts['concepts']} concepto(s) ({counts['mastered']} dominados, "
            f"{counts['review_due']} SRS vencidos, {counts['in_progress']} en progreso, "
            f"{counts['pending']} pendientes) y {counts['edges']} conexión(es).\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
