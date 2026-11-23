"""Unit tests for update_mastery (incl. record-project), srs, error_patterns, scaffold_practice, render_card, and build_canvas."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_canvas  # noqa: E402
import error_patterns  # noqa: E402
import render_card  # noqa: E402
import scaffold_practice  # noqa: E402
import srs  # noqa: E402
import update_mastery  # noqa: E402


def _write_test_syllabus(root: Path) -> None:
    syllabus = {
        "schema_version": 1,
        "technology_slug": "go",
        "verified_target_version": "1.24",
        "modules": [
            {
                "id": "mod-01-basic",
                "order": 1,
                "title": "Fundamentos",
                "level": "basic",
                "concept_ids": ["c-basic-1"],
            },
            {
                "id": "mod-02-inter",
                "order": 2,
                "title": "Intermedio",
                "level": "intermediate",
                "concept_ids": ["c-inter-1"],
            },
        ],
        "concepts": {
            "c-basic-1": {
                "id": "c-basic-1",
                "title": "Concepto Básico 1",
                "module_id": "mod-01-basic",
                "level": "basic",
                "order": 1,
                "prerequisites": [],
                "kb_file": ".ai_kb/conceptos/c-basic-1.md",
                "recommended_practice_types": ["isolated"],
                "sources": [{"book": "demo-go", "chapter": "01-fundamentos-y-tipos.md", "depth": "basic", "section_hint": "1.1"}],
                "context7_errata": [],
            },
            "c-inter-1": {
                "id": "c-inter-1",
                "title": "Concepto Intermedio 1",
                "module_id": "mod-02-inter",
                "level": "intermediate",
                "order": 1,
                "prerequisites": ["c-basic-1"],
                "kb_file": ".ai_kb/conceptos/c-inter-1.md",
                "recommended_practice_types": ["combined", "github_project"],
                "sources": [{"book": "demo-go", "chapter": "02-funciones-y-errores.md", "depth": "intermediate", "section_hint": "2.1"}],
                "context7_errata": [],
            },
        },
    }
    (root / ".ai_kb").mkdir(parents=True, exist_ok=True)
    (root / ".ai_kb" / "syllabus.json").write_text(json.dumps(syllabus, indent=2), encoding="utf-8")


class TestProgressionProjectsAndViews(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in ("state", "vault", "practica", ".ai_kb"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Go"\n'
            'technology_slug: "go"\n'
            'focus: "CLI"\n'
            'target_version: "1.24"\n'
            'source_mode: "books"\n'
            'adapter: "adapters/go.yaml"\n'
            'initial_level: "basic"\n',
            encoding="utf-8",
        )
        _write_test_syllabus(self.root)
        update_mastery.cmd_init(self.root, if_missing=False, force=True)
        error_patterns.cmd_init(self.root, if_missing=False, force=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_record_project_validation_and_automatic_level_ups(self) -> None:
        day1 = date(2026, 11, 23)

        # Reject mismatched prefix and missing project subfolder
        with self.assertRaises(update_mastery.StateError) as ctx:
            update_mastery.cmd_record_project(
                self.root,
                project_id="proj-bad",
                project_type="github_project",
                project_path="practica/03-proyectos-locales/01-wrong",
                level=None,
                status="completed",
                today=day1,
            )
        self.assertEqual(ctx.exception.code, "invalid_path")

        with self.assertRaises(update_mastery.StateError) as ctx2:
            update_mastery.cmd_record_project(
                self.root,
                project_id="proj-empty",
                project_type="github_project",
                project_path="practica/04-proyectos-github/",
                level=None,
                status="completed",
                today=day1,
            )
        self.assertEqual(ctx2.exception.code, "invalid_path")

        # Master basic concept + Feynman -> still basic until local_project completed
        update_mastery.cmd_start_lesson(
            self.root,
            concept_id="c-basic-1",
            theory_file="vault/01-Bloques-Teoricos/01-c-basic-1.md",
            today=day1,
        )
        update_mastery.cmd_record_quiz(self.root, concept_id="c-basic-1", passed=True, today=day1)
        update_mastery.cmd_record_review(
            self.root,
            concept_id="c-basic-1",
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day1,
        )
        update_mastery.cmd_record_feynman(
            self.root,
            concepts=None,
            module_id=None,
            level="basic",
            passed=True,
            today=day1,
        )
        # Register local_project in_progress -> stays basic
        r_wip = update_mastery.cmd_record_project(
            self.root,
            project_id="proj-01-cli",
            project_type="local_project",
            project_path="practica/03-proyectos-locales/01-cli",
            level="basic",
            status="in_progress",
            today=day1,
        )
        self.assertTrue(r_wip["created"])
        self.assertFalse(r_wip["leveled_up"])
        self.assertEqual(r_wip["current_level"], "basic")
        self.assertIsNone(r_wip["project"]["completed_at"])

        # Upsert same project as completed -> triggers automatic basic -> intermediate level-up!
        r_done = update_mastery.cmd_record_project(
            self.root,
            project_id="proj-01-cli",
            project_type="local_project",
            project_path="practica/03-proyectos-locales/01-cli",
            level="basic",
            status="completed",
            today=day1,
        )
        self.assertFalse(r_done["created"])
        self.assertEqual(r_done["projects_count"], 1)
        self.assertTrue(r_done["leveled_up"])
        self.assertEqual(r_done["previous_level"], "basic")
        self.assertEqual(r_done["current_level"], "intermediate")
        self.assertEqual(r_done["project"]["completed_at"], "2026-11-23")

        # Now master intermediate concept + Feynman + github_project via record-project -> advanced!
        day2 = date(2026, 11, 24)
        update_mastery.cmd_start_lesson(
            self.root,
            concept_id="c-inter-1",
            theory_file="vault/01-Bloques-Teoricos/02-c-inter-1.md",
            today=day2,
        )
        update_mastery.cmd_record_quiz(self.root, concept_id="c-inter-1", passed=True, today=day2)
        update_mastery.cmd_record_review(
            self.root,
            concept_id="c-inter-1",
            tests_passed=True,
            senior_passed=True,
            hint_level=1,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        update_mastery.cmd_record_feynman(
            self.root,
            concepts=None,
            module_id=None,
            level="intermediate",
            passed=True,
            today=day2,
        )
        r_gh = update_mastery.cmd_record_project(
            self.root,
            project_id="proj-01-api-go",
            project_type="github_project",
            project_path="practica/04-proyectos-github/01-api-go",
            level="intermediate",
            status="completed",
            today=day2,
        )
        self.assertTrue(r_gh["leveled_up"])
        self.assertEqual(r_gh["previous_level"], "intermediate")
        self.assertEqual(r_gh["current_level"], "advanced")
        self.assertEqual(r_gh["streak"]["current_days"], 2)

        # Render DNI card, Dashboard, and Canvas with 100% parity
        update_mastery.cmd_close_day(
            self.root,
            summary_es="Proyecto GitHub publicado y nivel avanzado desbloqueado.",
            next_step_es="Explorar proyectos avanzados.",
            today=day2,
        )
        snap = render_card.build_snapshot(self.root, day2)
        dni = render_card.render_dni_card(snap)
        dash = render_card.render_dashboard_markdown(snap)
        self.assertIn("Avanzado (advanced)", dni)
        self.assertIn("proj-01-api-go", dash)

        canvas, counts = build_canvas.build_canvas_data(self.root, today=day2)
        self.assertEqual(counts["mastered"] + counts["review_due"], 2)
        self.assertEqual(counts["edges"], 1)
        self.assertEqual(len(canvas["edges"]), 1)

    def test_hints_srs_error_patterns_and_scaffolder(self) -> None:
        day1 = date(2026, 11, 23)
        update_mastery.cmd_start_lesson(
            self.root,
            concept_id="c-basic-1",
            theory_file="vault/01-Bloques-Teoricos/01-c-basic-1.md",
            today=day1,
        )
        update_mastery.cmd_record_quiz(self.root, concept_id="c-basic-1", passed=True, today=day1)

        # Hint level 3 forces interval_days=1 and projected mastery 70
        hint_res = update_mastery.cmd_record_hint(
            self.root, concept_id="c-basic-1", level=3, today=day1
        )
        self.assertTrue(hint_res["srs_shortened"])
        self.assertEqual(hint_res["srs"]["interval_days"], 1)
        self.assertEqual(hint_res["projected_mastery_score"], 70)

        # Master concept -> due next day in SRS session hook
        update_mastery.cmd_record_review(
            self.root,
            concept_id="c-basic-1",
            tests_passed=True,
            senior_passed=True,
            hint_level=3,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day1,
        )
        hook_today = srs.build_session_hook_output(
            {"cwd": str(self.root)}, fallback_repo_root=self.root, today=day1
        )
        self.assertEqual(hook_today, {})
        hook_tomorrow = srs.build_session_hook_output(
            {"cwd": str(self.root)}, fallback_repo_root=self.root, today=date(2026, 11, 24)
        )
        self.assertIn("injectSteps", hook_tomorrow)

        # Error pattern lifecycle: active -> improving -> resolved
        verdict1 = {
            "concept_id": "c-basic-1",
            "tests_passed": False,
            "senior_review_passed": False,
            "error_patterns_detected": [
                {
                    "id": "err-ignored-error",
                    "category": "error-handling",
                    "description_es": "Ignorar error con '_'",
                    "related_concepts": ["c-basic-1"],
                }
            ],
            "error_patterns_avoided": [],
        }
        r1 = error_patterns.cmd_sync_review(
            self.root, verdict=verdict1, fallback_concept="c-basic-1", today=day1
        )
        self.assertEqual(r1["counts"]["active"], 1)

        verdict_ok = {
            "concept_id": "c-basic-1",
            "tests_passed": True,
            "senior_review_passed": True,
            "tests_intact": True,
            "error_patterns_detected": [],
            "error_patterns_avoided": ["err-ignored-error"],
        }
        r2 = error_patterns.cmd_sync_review(
            self.root, verdict=verdict_ok, fallback_concept="c-basic-1", today=day1
        )
        self.assertEqual(r2["improved"], ["err-ignored-error"])
        r3 = error_patterns.cmd_sync_review(
            self.root, verdict=verdict_ok, fallback_concept="c-basic-1", today=day1
        )
        self.assertEqual(r3["resolved"], ["err-ignored-error"])

        # Scaffolder allows open-ended github_project with 0 starter and 0 test files, create-only
        manifest_file = self.root / "manifest.json"
        validator_file = self.root / "validator.json"
        manifest_file.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "concept_id": "c-basic-1",
                    "modality": "github_project",
                    "level": "intermediate",
                    "target_subdir": "04-proyectos-github",
                    "folder_name": "01-demo-portafolio",
                    "files": [
                        {"path": "README.md", "role": "readme", "content": "# Proyecto portafolio\n"}
                    ],
                }
            ),
            encoding="utf-8",
        )
        validator_file.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "concept_id": "c-basic-1",
                    "approved": True,
                    "criteria": {
                        "spanish_clarity": {"passed": True, "notes_es": "OK"},
                        "zero_concept_leakage": {"passed": True, "leaked_concepts": [], "notes_es": "OK"},
                        "difficulty_calibration": {"passed": True, "notes_es": "OK"},
                        "theory_alignment": {"passed": True, "notes_es": "OK"},
                    },
                    "integrity_checks": {
                        "no_solution_spoiler": True,
                        "no_implementation_recipe": True,
                        "runnable_offline_tests": True,
                        "debug_symptom_only": None,
                    },
                }
            ),
            encoding="utf-8",
        )
        sc = scaffold_practice.cmd_scaffold(
            self.root,
            manifest_path=str(manifest_file),
            validator_report_path=str(validator_file),
            rounds=1,
        )
        self.assertTrue(sc["ok"])
        self.assertEqual(sc["starter_count"], 0)
        self.assertEqual(sc["test_count"], 0)

        # Second attempt on same folder MUST fail (create-only anti-cheat)
        with self.assertRaises(scaffold_practice.ScaffoldError) as ctx:
            scaffold_practice.cmd_scaffold(
                self.root,
                manifest_path=str(manifest_file),
                validator_report_path=str(validator_file),
                rounds=1,
            )
        self.assertEqual(ctx.exception.code, "target_already_exists")


if __name__ == "__main__":
    unittest.main()
