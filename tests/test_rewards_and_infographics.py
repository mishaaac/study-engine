"""Unit tests for Phase 5: rewards.py, render_infographic.py, SRS mastery recovery, and Labyrinth integration."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import doctor  # noqa: E402
import error_patterns  # noqa: E402
import render_card  # noqa: E402
import render_infographic  # noqa: E402
import rewards  # noqa: E402
import srs  # noqa: E402
import update_mastery  # noqa: E402
import validate_repo  # noqa: E402


def _make_go_syllabus() -> dict:
    return {
        "schema_version": 1,
        "technology_slug": "go",
        "verified_target_version": "1.24",
        "modules": [
            {
                "id": "mod-01-fundamentos-go",
                "order": 1,
                "title": "Fundamentos y tipos en Go",
                "level": "basic",
                "concept_ids": ["variables-tipos-y-constantes", "control-de-flujo-go"],
            },
            {
                "id": "mod-02-funciones-y-colecciones-go",
                "order": 2,
                "title": "Funciones y colecciones en Go",
                "level": "basic",
                "concept_ids": ["slices-y-maps-go", "structs-y-metodos-go"],
            },
            {
                "id": "mod-03-interfaces-y-testing-go",
                "order": 3,
                "title": "Interfaces y pruebas en Go",
                "level": "intermediate",
                "concept_ids": ["interfaces-y-composicion-go"],
            },
        ],
        "concepts": {
            "variables-tipos-y-constantes": {
                "id": "variables-tipos-y-constantes",
                "title": "Variables, tipos y valores cero",
                "module_id": "mod-01-fundamentos-go",
                "level": "basic",
                "order": 1,
                "prerequisites": [],
                "kb_file": ".ai_kb/conceptos/variables-tipos-y-constantes.md",
                "recommended_practice_types": ["isolated"],
                "sources": [],
                "context7_errata": [],
            },
            "control-de-flujo-go": {
                "id": "control-de-flujo-go",
                "title": "Control de flujo en Go",
                "module_id": "mod-01-fundamentos-go",
                "level": "basic",
                "order": 2,
                "prerequisites": ["variables-tipos-y-constantes"],
                "kb_file": ".ai_kb/conceptos/control-de-flujo-go.md",
                "recommended_practice_types": ["isolated"],
                "sources": [],
                "context7_errata": [],
            },
            "slices-y-maps-go": {
                "id": "slices-y-maps-go",
                "title": "Slices y maps en Go",
                "module_id": "mod-02-funciones-y-colecciones-go",
                "level": "basic",
                "order": 3,
                "prerequisites": ["control-de-flujo-go"],
                "kb_file": ".ai_kb/conceptos/slices-y-maps-go.md",
                "recommended_practice_types": ["combined"],
                "sources": [],
                "context7_errata": [],
            },
            "structs-y-metodos-go": {
                "id": "structs-y-metodos-go",
                "title": "Structs y métodos en Go",
                "module_id": "mod-02-funciones-y-colecciones-go",
                "level": "basic",
                "order": 4,
                "prerequisites": ["slices-y-maps-go"],
                "kb_file": ".ai_kb/conceptos/structs-y-metodos-go.md",
                "recommended_practice_types": ["combined", "local_project"],
                "sources": [],
                "context7_errata": [],
            },
            "interfaces-y-composicion-go": {
                "id": "interfaces-y-composicion-go",
                "title": "Interfaces implícitas en Go",
                "module_id": "mod-03-interfaces-y-testing-go",
                "level": "intermediate",
                "order": 5,
                "prerequisites": ["structs-y-metodos-go"],
                "kb_file": ".ai_kb/conceptos/interfaces-y-composicion-go.md",
                "recommended_practice_types": ["isolated"],
                "sources": [],
                "context7_errata": [],
            },
        },
    }


def _master_concept(root: Path, cid: str, day: date, *, hint_level: int = 0) -> None:
    update_mastery.cmd_start_lesson(
        root,
        concept_id=cid,
        theory_file=f"vault/01-Bloques-Teoricos/01-{cid}.md",
        today=day,
    )
    update_mastery.cmd_record_quiz(root, concept_id=cid, passed=True, today=day)
    if hint_level >= 1:
        update_mastery.cmd_record_hint(root, concept_id=cid, level=hint_level, today=day)
    update_mastery.cmd_record_review(
        root,
        concept_id=cid,
        tests_passed=True,
        senior_passed=True,
        hint_level=hint_level,
        project_id=None,
        project_type=None,
        project_path=None,
        today=day,
    )


class TestLabyrinthRewardsAndInfographics(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in ("state", "vault", "practica", ".ai_kb"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO_ROOT / "infografias", self.root / "infografias")
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Go"\n'
            'technology_slug: "go"\n'
            'focus: "Backend"\n'
            'target_version: "1.24"\n'
            'source_mode: "official_only"\n'
            'adapter: "adapters/go.yaml"\n'
            'initial_level: "basic"\n'
            'created_at: "2026-11-23"\n'
            'languages:\n'
            '  student_facing: "es"\n'
            '  technical: "en"\n',
            encoding="utf-8",
        )
        (self.root / ".ai_kb" / "syllabus.json").write_text(
            json.dumps(_make_go_syllabus(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        update_mastery.cmd_init(self.root, if_missing=False, force=True)
        error_patterns.cmd_init(self.root, if_missing=False, force=True)
        rewards.cmd_init(self.root, if_missing=False, force=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_level1_cards_compact_mode_srs_recovery_and_svg_sanitization(self) -> None:
        day1 = date(2026, 11, 23)
        day2 = date(2026, 11, 24)

        # 1. Master concept 1 cleanly (100%) -> unlocked -> compact card
        _master_concept(self.root, "variables-tipos-y-constantes", day1, hint_level=0)
        sync1 = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        self.assertIn("variables-tipos-y-constantes", sync1["deltas"]["newly_unlocked_cards"])
        self.assertEqual(sync1["rewards"]["cards"]["variables-tipos-y-constantes"]["status"], "unlocked")

        short_spec = {
            "concept_id": "variables-tipos-y-constantes",
            "tagline_es": "Tipos estáticos y valores cero <script>alert(1)</script>",
            "mental_model_es": "Toda variable nace con un valor cero seguro en Go.",
            "mascot_pose": "professor",
            "mascot_caption_es": "¡Sin basura en memoria!",
            "layout": "auto",
            "key_points": [
                {"title_es": "Valor cero", "detail_es": "int=0, string='', bool=false."},
                {"title_es": "Declaración corta", "detail_es": "Usa ':=' dentro de funciones."},
            ],
            "code_example": {"language": "go", "title_es": "Cero seguro", "snippet": "var n int\nvar ok bool"},
            "pitfalls": [{"title_es": "Shadowing", "detail_es": "Cuidado al reusar ':=' en bloques internos."}],
        }
        res_compact = render_infographic.cmd_render_concept(
            self.root, spec=short_spec, today=day1, rebuild_index=True
        )
        self.assertEqual(res_compact["layout_mode"], "compact")
        self.assertEqual(res_compact["mascot_href"], "../assets/mascots/go/professor.svg")
        compact_html = (self.root / res_compact["output_path"]).read_text(encoding="utf-8")
        self.assertIn("layout-compact", compact_html)
        self.assertIn("mascot-vignette", compact_html)
        self.assertNotIn("<script>", compact_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", compact_html)

        # 2. Master concept 2 with hint_level=3 (70%) -> draft_locked & compile refused
        _master_concept(self.root, "control-de-flujo-go", day1, hint_level=3)
        sync2 = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        self.assertIn("control-de-flujo-go", sync2["deltas"]["draft_locked_cards"])
        self.assertEqual(sync2["rewards"]["cards"]["control-de-flujo-go"]["status"], "draft_locked")

        # Verify SessionStart hook hints about recovering draft_locked card tomorrow
        hook_out = srs.build_session_hook_output(
            {"cwd": str(self.root)}, fallback_repo_root=self.root, today=day2
        )
        hook_msg = hook_out["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("carta en borrador", hook_msg)
        self.assertIn("/labyrinth", hook_msg)

        bento_spec = {
            "concept_id": "control-de-flujo-go",
            "tagline_es": "Bucles for, if con inicialización y switch sin break",
            "mental_model_es": "Go unifica todos los bucles en la palabra clave for.",
            "mascot_pose": "pointer",
            "key_points": [
                {"title_es": "for único", "detail_es": "Clásico, estilo while o infinito."},
                {"title_es": "if con init", "detail_es": "Acota el alcance de variables temporales."},
                {"title_es": "switch limpio", "detail_es": "No requiere break explícito."},
                {"title_es": "range seguro", "detail_es": "Itera índices y valores claramente."},
            ],
            "code_example": {
                "language": "go",
                "title_es": "if con inicialización",
                "snippet": "if v, ok := m[k]; ok {\n\treturn v\n}",
            },
            "diagram_svg": '<svg viewBox="0 0 240 80"><rect x="4" y="4" width="232" height="72" rx="10" fill="#313244" stroke="#fab387"/><text x="120" y="44" text-anchor="middle" fill="#cdd6f4">for -&gt; if -&gt; switch</text></svg>',
        }
        with self.assertRaises(render_infographic.InfographicError) as ctx_locked:
            render_infographic.cmd_render_concept(
                self.root, spec=bento_spec, today=day1, rebuild_index=False
            )
        self.assertEqual(ctx_locked.exception.code, "card_locked_draft")

        # 3. Independent SRS review quality=4 recovers mastery_score to 95 and survives recalculate!
        srs_res = srs.cmd_review(
            self.root,
            concept_id="control-de-flujo-go",
            quality=4,
            hint_level=None,
            force_interval_one=False,
            today=day2,
        )
        self.assertTrue(srs_res["mastery_recovered"])
        self.assertEqual(srs_res["previous_mastery_score"], 70)
        self.assertEqual(srs_res["mastery_score"], 95)

        update_mastery.cmd_recalculate(self.root, today=day2)
        prog_after = update_mastery.load_progress(self.root / "state" / "progreso.json")
        self.assertEqual(prog_after["concepts"]["control-de-flujo-go"]["mastery_score"], 95)

        # Reject unsafe SVG diagrams
        bad_svg_spec = dict(bento_spec)
        bad_svg_spec["diagram_svg"] = '<svg viewBox="0 0 100 100" onload="alert(1)"><script>x()</script></svg>'
        with self.assertRaises(render_infographic.InfographicError) as ctx_svg:
            render_infographic.cmd_render_concept(
                self.root, spec=bad_svg_spec, today=day2, rebuild_index=False
            )
        self.assertEqual(ctx_svg.exception.code, "unsafe_svg_diagram")

        # Compile recovered concept card in full bento mode
        res_bento = render_infographic.cmd_render_concept(
            self.root, spec=bento_spec, today=day2, rebuild_index=True
        )
        self.assertEqual(res_bento["layout_mode"], "bento")
        bento_html = (self.root / res_bento["output_path"]).read_text(encoding="utf-8")
        self.assertIn("layout-bento", bento_html)
        self.assertIn("diagram-frame", bento_html)
        self.assertNotIn("<script>", bento_html)

        # Further SRS quality=5 upgrades 95 -> 100
        srs_res2 = srs.cmd_review(
            self.root,
            concept_id="control-de-flujo-go",
            quality=5,
            hint_level=None,
            force_interval_one=False,
            today=date(2026, 11, 26),
        )
        self.assertEqual(srs_res2["mastery_score"], 100)

    def test_levels_2_3_4_album_dni_and_dashboard_integration(self) -> None:
        day1 = date(2026, 11, 23)
        day2 = date(2026, 11, 24)

        # Complete module 1 -> Level 2 Boss Fight opens
        _master_concept(self.root, "variables-tipos-y-constantes", day1)
        _master_concept(self.root, "control-de-flujo-go", day1)
        sync_m1 = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        self.assertIn("mod-01-fundamentos-go", sync_m1["deltas"]["newly_available_boss_fights"])

        cs_spec = {
            "module_id": "mod-01-fundamentos-go",
            "subtitle_es": "Referencia rápida de sintaxis y control de flujo",
            "mascot_pose": "celebrate",
            "sections": [
                {
                    "title_es": "Declaración y tipos",
                    "items": [{"label_es": "Declaración corta", "code": "x := 42", "note_es": "Solo en funciones."}],
                },
                {
                    "title_es": "Flujo",
                    "items": [{"label_es": "for range", "code": "for i, v := range xs {}", "note_es": "Iteración idiomática."}],
                },
            ],
            "decision_matrix": [{"when_es": "Valor por defecto", "use_es": "var x T", "avoid_es": "x := T{}"}],
            "gotchas_es": ["No ignores variables no usadas: Go falla al compilar."],
        }
        with self.assertRaises(render_infographic.InfographicError) as ctx_boss:
            render_infographic.cmd_render_cheatsheet(
                self.root, spec=cs_spec, today=day1, rebuild_index=False
            )
        self.assertEqual(ctx_boss.exception.code, "boss_fight_required")

        boss_res = rewards.cmd_record_boss(
            self.root,
            module_id="mod-01-fundamentos-go",
            challenge_type="debug_kata",
            challenge_path="practica/01-ejercicios/03-boss-mod-01",
            passed=True,
            today=day1,
        )
        self.assertTrue(boss_res["cheat_sheet_unlocked"])
        cs_out = render_infographic.cmd_render_cheatsheet(
            self.root, spec=cs_spec, today=day1, rebuild_index=True
        )
        self.assertTrue((self.root / cs_out["output_path"]).is_file())

        # Complete module 2 -> Level 3 Secret Room (Go catalog) unlocks
        dd_spec = {
            "quest_id": "go-bajo-el-capo-memoria",
            "subtitle_es": "Cabecera de 3 palabras y Escape Analysis",
            "mascot_pose": "channels",
            "hook_es": "Entiende por qué compartir un slice puede mutar otro silenciosamente.",
            "under_the_hood_sections": [
                {
                    "title_es": "Slice header",
                    "explanation_es": "Un slice contiene puntero, len y cap.",
                    "code": "s := make([]int, 0, 4)",
                    "note_es": "Al superar cap, Go realoca un nuevo backing array.",
                }
            ],
            "tradeoffs": [{"decision_es": "Pre-asignar cap", "pro_es": "Menos realocaciones", "con_es": "Memoria reservada"}],
            "side_quest_pitch_es": "Construye un mini benchmark observando cambios de dirección con &s[0].",
        }
        with self.assertRaises(render_infographic.InfographicError) as ctx_sec:
            render_infographic.cmd_render_deep_dive(
                self.root, spec=dd_spec, today=day1, rebuild_index=False
            )
        self.assertEqual(ctx_sec.exception.code, "secret_room_locked")

        _master_concept(self.root, "slices-y-maps-go", day2)
        _master_concept(self.root, "structs-y-metodos-go", day2)
        sync_m2 = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertIn("go-bajo-el-capo-memoria", sync_m2["deltas"]["newly_unlocked_secret_rooms"])

        dd_out = render_infographic.cmd_render_deep_dive(
            self.root, spec=dd_spec, today=day2, rebuild_index=True
        )
        self.assertTrue((self.root / dd_out["output_path"]).is_file())

        sq_res = rewards.cmd_record_side_quest(
            self.root,
            quest_id="go-bajo-el-capo-memoria",
            status="completed",
            quest_path="practica/01-ejercicios/04-sidequest-slices",
            today=day2,
        )
        self.assertEqual(sq_res["secret_room"]["status"], "completed")

        # Level 4 locked before basic -> intermediate ascent
        with self.assertRaises(render_infographic.InfographicError) as ctx_dos:
            render_infographic.cmd_render_dossier(
                self.root, level="basic", highlights=None, today=day2, rebuild_index=False
            )
        self.assertEqual(ctx_dos.exception.code, "dossier_locked")
        with self.assertRaises(rewards.RewardsError) as ctx_iv:
            rewards.cmd_record_interview(
                self.root,
                level="basic",
                score=5,
                summary_es="Excelente criterio.",
                topics=["slices-y-maps-go"],
                today=day2,
            )
        self.assertEqual(ctx_iv.exception.code, "interview_locked")

        # Record a resolved error pattern, pass Feynman basic & complete local_project -> ascent!
        error_patterns.cmd_record(
            self.root,
            pattern_id="err-ignored-error",
            category="error-handling",
            description_es="Ignorar valor error usando '_'",
            concepts=["control-de-flujo-go"],
            today=day1,
        )
        error_patterns.cmd_set_status(self.root, pattern_id="err-ignored-error", status="resolved")
        update_mastery.cmd_record_feynman(
            self.root, concepts=None, module_id=None, level="basic", passed=True, today=day2
        )
        proj_res = update_mastery.cmd_record_project(
            self.root,
            project_id="proj-01-cli-go",
            project_type="local_project",
            project_path="practica/03-proyectos-locales/01-cli-go",
            level="basic",
            status="completed",
            today=day2,
        )
        self.assertTrue(proj_res["leveled_up"])

        sync_lvl = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertIn("basic", sync_lvl["deltas"]["newly_unlocked_levels"])

        iv_res = rewards.cmd_record_interview(
            self.root,
            level="basic",
            score=5,
            summary_es="Criterio técnico sólido en slices, structs y manejo de errores.",
            topics=["slices-y-maps-go", "structs-y-metodos-go"],
            today=day2,
        )
        self.assertTrue(iv_res["interview"]["passed"])

        dos_out = render_infographic.cmd_render_dossier(
            self.root,
            level="basic",
            highlights={"quote_es": "Dominar los fundamentos hizo todo más claro.", "mascot_pose": "celebrate"},
            today=day2,
            rebuild_index=True,
        )
        dos_html = (self.root / dos_out["output_path"]).read_text(encoding="utf-8")
        self.assertIn("err-ignored-error", dos_html)
        self.assertIn("proj-01-cli-go", dos_html)
        self.assertIn("Aprobada (5/5)", dos_html)

        # Verify Album index & relative links resolve cleanly on disk with zero <script>
        idx_path = self.root / "infografias" / "index.html"
        idx_html = idx_path.read_text(encoding="utf-8")
        self.assertNotIn("<script", idx_html.lower())
        for html_file in (self.root / "infografias").rglob("*.html"):
            content = html_file.read_text(encoding="utf-8")
            self.assertNotIn("<script", content.lower())
            for target in re.findall(r'(?:href|src)="([^"]+)"', content):
                if target.startswith("#"):
                    continue
                resolved = (html_file.parent / target).resolve()
                self.assertTrue(resolved.is_file(), f"Enlace roto {target} en {html_file}")

        # Verify DNI card and vault/00-Dashboard.md include Labyrinth summary & link
        snap = render_card.build_snapshot(self.root, day2)
        dni = render_card.render_dni_card(snap)
        dash = render_card.render_dashboard_markdown(snap)
        self.assertIn("EL LABERINTO (RECOMPENSAS)", dni)
        self.assertIn("../infografias/index.html", dash)
        self.assertIn("go-bajo-el-capo-memoria", dash)

    def test_language_agnostic_custom_book_secret_rooms_and_generic_mascot(self) -> None:
        day1 = date(2026, 11, 23)
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Elixir"\n'
            'technology_slug: "elixir"\n'
            'focus: "Sistemas concurrentes"\n'
            'target_version: "1.17"\n'
            'source_mode: "books"\n'
            'adapter: ""\n'
            'initial_level: "basic"\n',
            encoding="utf-8",
        )
        custom_syllabus = {
            "schema_version": 1,
            "technology_slug": "elixir",
            "verified_target_version": "1.17",
            "modules": [
                {"id": "mod-01-sintaxis", "order": 1, "title": "Sintaxis", "level": "basic", "concept_ids": ["pattern-matching"]},
                {"id": "mod-02-procesos", "order": 2, "title": "Procesos", "level": "basic", "concept_ids": ["genserver-basico"]},
            ],
            "concepts": {
                "pattern-matching": {
                    "id": "pattern-matching",
                    "title": "Pattern Matching",
                    "module_id": "mod-01-sintaxis",
                    "level": "basic",
                    "order": 1,
                    "prerequisites": [],
                    "kb_file": ".ai_kb/conceptos/pattern-matching.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [],
                    "context7_errata": [],
                },
                "genserver-basico": {
                    "id": "genserver-basico",
                    "title": "GenServer básico",
                    "module_id": "mod-02-procesos",
                    "level": "basic",
                    "order": 2,
                    "prerequisites": ["pattern-matching"],
                    "kb_file": ".ai_kb/conceptos/genserver-basico.md",
                    "recommended_practice_types": ["combined"],
                    "sources": [],
                    "context7_errata": [],
                },
            },
        }
        (self.root / ".ai_kb" / "syllabus.json").write_text(json.dumps(custom_syllabus), encoding="utf-8")

        _master_concept(self.root, "pattern-matching", day1)
        _master_concept(self.root, "genserver-basico", day1)

        sync = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        expected_qid = "sinergia-mod-01-sintaxis-y-mod-02-procesos"
        self.assertIn(expected_qid, sync["rewards"]["secret_rooms"])

        # Generic mascot fallback even when requesting Go-only scene 'concurrency'
        href, pose = render_infographic.resolve_mascot_rel_path(
            self.root, "elixir", "concurrency", prefix="../"
        )
        self.assertEqual(href, "../assets/mascots/generic/professor.svg")
        self.assertEqual(pose, "professor")

    def test_clean_template_validator_detects_residual_html(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td)
            for fname in ("AGENTS.md", ".gitignore", "track.yaml", "official_sources.yaml"):
                shutil.copy2(REPO_ROOT / fname, clone / fname)
            for dname in (".agents", "adapters", "scripts", "state", "examples", "docs", "infografias"):
                shutil.copytree(REPO_ROOT / dname, clone / dname)
            for empty_dir in ("libros_raw", ".ai_kb", "vault", "practica"):
                (clone / empty_dir).mkdir(parents=True, exist_ok=True)
                (clone / empty_dir / ".gitkeep").write_text("", encoding="utf-8")

            ok_check = validate_repo.validate_clean_template(clone)
            self.assertEqual(ok_check.status, "OK")

            (clone / "infografias" / "index.html").write_text("<html></html>", encoding="utf-8")
            fail_check = validate_repo.validate_clean_template(clone)
            self.assertEqual(fail_check.status, "FAIL")

    def test_python_native_mascot_pack_and_scenes_resolution(self) -> None:
        href_prof, pose_prof = render_infographic.resolve_mascot_rel_path(
            self.root, "python", "professor", prefix="../"
        )
        self.assertEqual(href_prof, "../assets/mascots/python/professor.svg")
        self.assertEqual(pose_prof, "professor")

        href_async, pose_async = render_infographic.resolve_mascot_rel_path(
            self.root, "python", "async", prefix="../"
        )
        self.assertEqual(href_async, "../assets/mascots/python/async.svg")
        self.assertEqual(pose_async, "async")

        href_df, pose_df = render_infographic.resolve_mascot_rel_path(
            self.root, "python", "dataflow", prefix="../"
        )
        self.assertEqual(href_df, "../assets/mascots/python/dataflow.svg")
        self.assertEqual(pose_df, "dataflow")

    def test_install_mascot_validation_security_and_immediate_concept_usage(self) -> None:
        day1 = date(2026, 11, 23)
        safe_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 220" role="img" aria-label="Rust">'
            "<title>Rust Mascot</title>"
            '<rect x="10" y="10" width="200" height="200" rx="24" fill="#181825" stroke="#fab387" stroke-width="3"/>'
            '<circle cx="110" cy="110" r="46" fill="#fab387"/>'
            "</svg>"
        )
        safe_scene = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200" role="img" aria-label="Rust Ownership">'
            "<title>Rust Ownership</title>"
            '<rect x="8" y="8" width="304" height="184" rx="20" fill="#181825" stroke="#a6e3a1" stroke-width="3"/>'
            "</svg>"
        )
        valid_spec = {
            "poses": {
                "professor": safe_svg,
                "pointer": safe_svg,
                "warning": safe_svg,
                "celebrate": safe_svg,
                "ownership": safe_scene,
            }
        }

        # 1. Forbidden to overwrite 'generic' even with --force
        with self.assertRaises(render_infographic.InfographicError) as ctx_gen:
            render_infographic.cmd_install_mascot(
                self.root, slug="generic", spec=valid_spec, force=True
            )
        self.assertEqual(ctx_gen.exception.code, "reserved_mascot_slug")

        # 2. Reject missing base poses
        with self.assertRaises(render_infographic.InfographicError) as ctx_miss:
            render_infographic.cmd_install_mascot(
                self.root, slug="rust", spec={"poses": {"professor": safe_svg}}, force=False
            )
        self.assertEqual(ctx_miss.exception.code, "missing_base_poses")

        # 3. Reject malicious SVG (<script> / onload / foreignObject) with ZERO files written
        bad_spec = {
            "poses": {
                "professor": safe_svg,
                "pointer": safe_svg,
                "warning": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" onload="alert(1)"><script>x()</script></svg>',
                "celebrate": safe_svg,
            }
        }
        with self.assertRaises(render_infographic.InfographicError) as ctx_bad:
            render_infographic.cmd_install_mascot(
                self.root, slug="rust", spec=bad_spec, force=False
            )
        self.assertEqual(ctx_bad.exception.code, "unsafe_svg_diagram")
        self.assertFalse((self.root / "infografias" / "assets" / "mascots" / "rust").exists())

        # 4. Valid installation (via CLI main too!) + overwrite protection + --force
        spec_file = self.root / "rust_mascot.json"
        spec_file.write_text(json.dumps(valid_spec), encoding="utf-8")
        exit_code = render_infographic.main(
            ["--repo-root", str(self.root), "install-mascot", "--slug", "rust", "--input", str(spec_file), "--json"]
        )
        self.assertEqual(exit_code, 0)
        rust_dir = self.root / "infografias" / "assets" / "mascots" / "rust"
        self.assertEqual(
            sorted(p.name for p in rust_dir.glob("*.svg")),
            ["celebrate.svg", "ownership.svg", "pointer.svg", "professor.svg", "warning.svg"],
        )

        # Without --force, second install refuses overwrite
        with self.assertRaises(render_infographic.InfographicError) as ctx_exists:
            render_infographic.cmd_install_mascot(
                self.root, slug="rust", spec=valid_spec, force=False
            )
        self.assertEqual(ctx_exists.exception.code, "mascot_pack_exists")

        # With --force, succeeds cleanly
        reinstall = render_infographic.cmd_install_mascot(
            self.root, slug="rust", spec=valid_spec, force=True
        )
        self.assertTrue(reinstall["overwritten"])
        self.assertEqual(reinstall["extra_scenes"], ["ownership"])

        # 5. Immediate usage inside render_infographic.py concept for a Rust track!
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Rust"\n'
            'technology_slug: "rust"\n'
            'focus: "Sistemas"\n'
            'target_version: "1.82"\n'
            'source_mode: "official_only"\n'
            'adapter: "adapters/rust.yaml"\n'
            'initial_level: "basic"\n',
            encoding="utf-8",
        )
        _master_concept(self.root, "variables-tipos-y-constantes", day1, hint_level=0)
        rewards.evaluate_rewards(self.root, today=day1, persist=True)
        card_out = render_infographic.cmd_render_concept(
            self.root,
            spec={
                "concept_id": "variables-tipos-y-constantes",
                "title_es": "Ownership en Rust",
                "mental_model_es": "Cada valor tiene un único dueño a la vez.",
                "mascot_pose": "ownership",
                "key_points": [{"title_es": "Move", "detail_es": "Transfiere propiedad sin copiar el heap."}],
            },
            today=day1,
            rebuild_index=True,
        )
        self.assertEqual(card_out["mascot_href"], "../assets/mascots/rust/ownership.svg")
        card_html = (self.root / card_out["output_path"]).read_text(encoding="utf-8")
        self.assertIn("../assets/mascots/rust/ownership.svg", card_html)

        # 6. Both doctor.py and validate_repo.py audit extra packs (OK when safe, FAIL if tampered)
        self.assertEqual(doctor.check_visual_rewards_layer(self.root).status, "OK")
        self.assertEqual(validate_repo.validate_infographic_assets(self.root).status, "OK")

        # Tamper extra pack with unsafe SVG -> BOTH doctor and validate_repo MUST FAIL
        (rust_dir / "evil.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><script>bad()</script></svg>',
            encoding="utf-8",
        )
        self.assertEqual(doctor.check_visual_rewards_layer(self.root).status, "FAIL")
        self.assertEqual(validate_repo.validate_infographic_assets(self.root).status, "FAIL")


if __name__ == "__main__":
    unittest.main()
