"""Unit tests for v1.1 Block 6: Daily Briefing (/start-day) & v1.0 compatibility."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import daily_briefing  # noqa: E402
import rewards  # noqa: E402
import srs  # noqa: E402
import update_mastery  # noqa: E402


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_track(
    root: Path,
    *,
    technology: str = "Go",
    technology_slug: str = "go",
    target_version: str = "1.25",
    source_mode: str = "books",
) -> None:
    (root / "track.yaml").write_text(
        "\n".join(
            [
                "schema_version: 1",
                f'technology: "{technology}"',
                f'technology_slug: "{technology_slug}"',
                'focus: "backend"',
                f'target_version: "{target_version}"',
                f'source_mode: "{source_mode}"',
                'adapter: "adapters/go.yaml"' if technology_slug else 'adapter: ""',
                'initial_level: "basic"',
                'created_at: "2026-11-23"' if technology else 'created_at: ""',
                "languages:",
                '  student_facing: "es"',
                '  technical: "en"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def _make_syllabus(*, include_v11_fields: bool = True) -> dict[str, Any]:
    concepts: dict[str, dict[str, Any]] = {
        "variables-y-tipos": {
            "id": "variables-y-tipos",
            "title": "Variables, tipos y constantes",
            "module_id": "mod-01-fundamentos",
            "level": "basic",
            "order": 1,
            "prerequisites": [],
            "kb_file": ".ai_kb/conceptos/variables-y-tipos.md",
            "recommended_practice_types": ["isolated"],
            "sources": [{"book": "demo", "chapter": "01-intro.md", "depth": "basic", "section_hint": "Tipos"}],
            "context7_errata": [],
        },
        "control-de-flujo": {
            "id": "control-de-flujo",
            "title": "Control de flujo: if, for y switch",
            "module_id": "mod-01-fundamentos",
            "level": "basic",
            "order": 2,
            "prerequisites": ["variables-y-tipos"],
            "kb_file": ".ai_kb/conceptos/control-de-flujo.md",
            "recommended_practice_types": ["isolated", "combined"],
            "sources": [{"book": "demo", "chapter": "01-intro.md", "depth": "basic", "section_hint": "Flujo"}],
            "context7_errata": [],
        },
        "funciones-y-errores": {
            "id": "funciones-y-errores",
            "title": "Funciones y manejo explícito de errores",
            "module_id": "mod-02-nucleo",
            "level": "basic",
            "order": 3,
            "prerequisites": ["control-de-flujo"],
            "kb_file": ".ai_kb/conceptos/funciones-y-errores.md",
            "recommended_practice_types": ["isolated", "combined"],
            "sources": [{"book": "demo", "chapter": "02-func.md", "depth": "basic", "section_hint": "Funciones"}],
            "context7_errata": [],
        },
        "slices-y-maps": {
            "id": "slices-y-maps",
            "title": "Slices, maps y colecciones",
            "module_id": "mod-02-nucleo",
            "level": "basic",
            "order": 4,
            "prerequisites": ["funciones-y-errores"],
            "kb_file": ".ai_kb/conceptos/slices-y-maps.md",
            "recommended_practice_types": ["combined", "algorithm"],
            "sources": [{"book": "demo", "chapter": "02-func.md", "depth": "basic", "section_hint": "Slices"}],
            "context7_errata": [],
        },
    }
    if include_v11_fields:
        for idx, entry in enumerate(concepts.values(), start=1):
            entry["pedagogical_band"] = min(idx, 4)
            entry["pending_subtopics"] = []

    return {
        "schema_version": 1,
        "technology": "Go",
        "technology_slug": "go",
        "generated_at": "2026-11-23",
        "modules": [
            {
                "id": "mod-01-fundamentos",
                "title": "Fundamentos de Go",
                "level": "basic",
                "order": 1,
                "concept_ids": ["variables-y-tipos", "control-de-flujo"],
            },
            {
                "id": "mod-02-nucleo",
                "title": "Funciones y colecciones",
                "level": "basic",
                "order": 2,
                "concept_ids": ["funciones-y-errores", "slices-y-maps"],
            },
        ],
        "concepts": concepts,
    }


def _mastered_entry(
    cid: str,
    *,
    score: int = 100,
    last_practiced: str = "2026-11-28",
    next_review_date: str = "2026-12-10",
    feynman: bool = False,
    exercises_passed: int = 1,
    include_v11_fields: bool = True,
    needs_expansion: bool = False,
    pending_subtopics: list[str] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "status": "mastered",
        "theory_file": f"vault/01-Bloques-Teoricos/01-{cid}.md",
        "written_quiz_passed": True,
        "exercises_passed": exercises_passed,
        "senior_review_passed": True,
        "feynman_passed": feynman,
        "max_hint_level_used": 3 if score == 70 else (2 if score == 85 else 0),
        "mastery_score": score,
        "last_practiced": last_practiced,
        "srs": {
            "interval_days": 1 if score == 70 else 6,
            "ease_factor": 2.5,
            "repetitions": 1,
            "next_review_date": next_review_date,
        },
    }
    if include_v11_fields and (needs_expansion or pending_subtopics):
        entry["needs_expansion"] = needs_expansion
        entry["pending_subtopics"] = list(pending_subtopics or [])
    return entry


class TestDailyBriefingV11Block6(unittest.TestCase):
    def test_clean_template_uninitialized_recommends_init_engine_and_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root, technology="", technology_slug="", target_version="")
            _write_json(root / "state" / "progreso.json", update_mastery.build_initial_progress())
            _write_json(root / "state" / "rewards.json", rewards.build_initial_rewards())
            before_files = sorted(str(p.relative_to(root)) for p in root.rglob("*"))

            briefing = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            text = daily_briefing.render_briefing_text(briefing)

            after_files = sorted(str(p.relative_to(root)) for p in root.rglob("*"))
            self.assertEqual(before_files, after_files)
            self.assertTrue(briefing["ok"])
            self.assertFalse(briefing["track"]["initialized"])
            self.assertIsNone(briefing["last_activity"])
            self.assertEqual(briefing["recommended_next_step"]["priority"], "P1")
            self.assertEqual(briefing["recommended_next_step"]["command"], "/init-engine")
            self.assertFalse(briefing["timed_drill"]["should_suggest"])
            self.assertIn("Bienvenido", text)
            self.assertIn("/init-engine", text)
            self.assertNotIn("/timed-drill", text)

    def test_initialized_track_without_syllabus_or_progress_recommends_ingest(self) -> None:
        for mode in ("books", "official_only"):
            with self.subTest(source_mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                _write_track(root, source_mode=mode)
                # Deliberately omit state/progreso.json, state/rewards.json, and .ai_kb/syllabus.json
                briefing = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
                self.assertTrue(briefing["ok"])
                self.assertFalse(briefing["progress_file_present"])
                self.assertFalse(briefing["syllabus_present"])
                self.assertEqual(briefing["recommended_next_step"]["priority"], "P2")
                self.assertEqual(briefing["recommended_next_step"]["command"], "/ingest-books")
                self.assertFalse((root / "state" / "progreso.json").exists())

    def test_active_concept_quiz_pending_vs_quiz_passed_no_practice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus())
            prog = update_mastery.build_initial_progress()
            prog["active_concept"] = "variables-y-tipos"
            prog["concepts"]["variables-y-tipos"] = {
                "status": "in_progress",
                "theory_file": "vault/01-Bloques-Teoricos/01-variables-y-tipos.md",
                "written_quiz_passed": False,
                "exercises_passed": 0,
                "senior_review_passed": False,
                "feynman_passed": False,
                "max_hint_level_used": 0,
                "mastery_score": 0,
                "last_practiced": "2026-11-30",
                "srs": {"interval_days": 1, "ease_factor": 2.5, "repetitions": 0, "next_review_date": None},
            }
            _write_json(root / "state" / "progreso.json", prog)

            b_quiz_pending = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertEqual(b_quiz_pending["recommended_next_step"]["priority"], "P6")
            self.assertEqual(b_quiz_pending["recommended_next_step"]["command"], "/next-lesson")
            self.assertFalse(b_quiz_pending["pending_practice"]["needs_practice_creation"])

            prog["concepts"]["variables-y-tipos"]["written_quiz_passed"] = True
            _write_json(root / "state" / "progreso.json", prog)

            b_quiz_passed = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertEqual(b_quiz_passed["recommended_next_step"]["priority"], "P5")
            self.assertEqual(b_quiz_passed["recommended_next_step"]["command"], "/create-practice")
            self.assertTrue(b_quiz_passed["pending_practice"]["needs_practice_creation"])

    def test_open_practice_detection_strict_subdirs_ignores_stray_files_and_completed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus())

            prog = update_mastery.build_initial_progress()
            prog["unlocked_concepts"] = ["variables-y-tipos"]
            prog["active_concept"] = "control-de-flujo"
            prog["concepts"]["variables-y-tipos"] = _mastered_entry("variables-y-tipos")
            prog["concepts"]["control-de-flujo"] = {
                "status": "in_progress",
                "theory_file": "vault/01-Bloques-Teoricos/02-control-de-flujo.md",
                "written_quiz_passed": True,
                "exercises_passed": 0,
                "senior_review_passed": False,
                "feynman_passed": False,
                "max_hint_level_used": 0,
                "mastery_score": 0,
                "last_practiced": "2026-11-30",
                "srs": {"interval_days": 1, "ease_factor": 2.5, "repetitions": 0, "next_review_date": None},
            }
            _write_json(root / "state" / "progreso.json", prog)

            # Historical completed exercise + stray/hidden files that MUST be ignored
            (root / "practica" / "01-ejercicios" / "01-variables-y-tipos").mkdir(parents=True)
            (root / "practica" / "01-ejercicios" / ".gitkeep").write_text("", encoding="utf-8")
            (root / "practica" / "01-ejercicios" / ".DS_Store").write_text("junk", encoding="utf-8")
            (root / "practica" / "01-ejercicios" / "notas-sueltas.txt").write_text("hi", encoding="utf-8")
            (root / "practica" / "01-ejercicios" / ".hidden-dir").mkdir(parents=True)
            (root / "practica" / "01-ejercicios" / "__pycache__").mkdir(parents=True)

            # Without a new exercise folder, only completed/ignored entries exist -> no open practice
            b_none = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertFalse(b_none["pending_practice"]["has_open_practice"])
            self.assertEqual(b_none["recommended_next_step"]["command"], "/create-practice")

            # Add an open exercise folder with a domain slug (unmatched name) -> detected via surplus
            (root / "practica" / "01-ejercicios" / "02-calculadora-propinas").mkdir(parents=True)
            b_open_ex = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertTrue(b_open_ex["pending_practice"]["has_open_practice"])
            self.assertEqual(
                b_open_ex["pending_practice"]["open_practices"][0]["path"],
                "practica/01-ejercicios/02-calculadora-propinas",
            )
            self.assertEqual(b_open_ex["recommended_next_step"]["priority"], "P4")
            self.assertEqual(b_open_ex["recommended_next_step"]["command"], "/review-work")

            # Clean exercise and test local_project open -> completed -> github_project open
            (root / "practica" / "01-ejercicios" / "02-calculadora-propinas").rmdir()
            (root / "practica" / "03-proyectos-locales" / "01-cli-notas").mkdir(parents=True)
            b_local = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertEqual(
                b_local["pending_practice"]["open_practices"][0]["path"],
                "practica/03-proyectos-locales/01-cli-notas",
            )

            prog["projects"].append(
                {
                    "id": "proj-01-cli-notas",
                    "type": "local_project",
                    "level": "basic",
                    "path": "practica/03-proyectos-locales/01-cli-notas",
                    "status": "completed",
                    "completed_at": "2026-12-01",
                }
            )
            _write_json(root / "state" / "progreso.json", prog)
            (root / "practica" / "04-proyectos-github" / "01-api-go").mkdir(parents=True)
            b_gh = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertEqual(len(b_gh["pending_practice"]["open_practices"]), 1)
            self.assertEqual(
                b_gh["pending_practice"]["open_practices"][0]["path"],
                "practica/04-proyectos-github/01-api-go",
            )
            self.assertEqual(b_gh["recommended_next_step"]["command"], "/review-work")
            alt_cmds = [a["command"] for a in b_gh["recommended_next_step"]["alternatives"]]
            self.assertIn("/publish-project", alt_cmds)

    def test_active_timed_drill_priority_and_deterministic_elapsed_clock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus())

            prog = update_mastery.build_initial_progress()
            prog["unlocked_concepts"] = [
                "variables-y-tipos",
                "control-de-flujo",
                "funciones-y-errores",
                "slices-y-maps",
            ]
            for cid in prog["unlocked_concepts"]:
                prog["concepts"][cid] = _mastered_entry(cid)
            prog["timed_drills"] = [
                {
                    "id": "drill-01-ventana",
                    "path": "practica/05-timed-drills/01-ventana",
                    "tier": "warmup_sprint",
                    "level": "basic",
                    "title_es": "Ventana de conteo",
                    "started_at": "2026-12-01T10:00:00Z",
                    "finished_at": None,
                    "time_limit_minutes": 15,
                    "elapsed_minutes": None,
                    "target_concepts": ["control-de-flujo", "slices-y-maps"],
                    "hints_used": 0,
                    "max_hint_level_used": 0,
                    "status": "active",
                    "verdict": None,
                    "tests_passed": None,
                    "senior_review_passed": None,
                    "complexity_question_es": "",
                    "notes_es": "",
                    "unlocked_count_snapshot": 4,
                }
            ]
            _write_json(root / "state" / "progreso.json", prog)
            (root / "practica" / "05-timed-drills" / "01-ventana").mkdir(parents=True)
            # Even with another open local project, active timed drill wins P3
            (root / "practica" / "03-proyectos-locales" / "01-cli").mkdir(parents=True)

            now_dt = datetime(2026, 12, 1, 10, 12, 0, tzinfo=timezone.utc)
            briefing = daily_briefing.build_briefing(root, today=date(2026, 12, 1), now=now_dt)
            text = daily_briefing.render_briefing_text(briefing)

            self.assertTrue(briefing["pending_practice"]["has_active_drill"])
            ad = briefing["pending_practice"]["active_drill"]
            self.assertEqual(ad["elapsed_minutes_so_far"], 12.0)
            self.assertTrue(ad["within_limit_so_far"])
            self.assertTrue(ad["folder_exists"])
            self.assertEqual(briefing["recommended_next_step"]["priority"], "P3")
            self.assertEqual(briefing["recommended_next_step"]["command"], "/review-work")
            self.assertIn("TIMED DRILL ACTIVO", text)
            self.assertIn("12.0 min transcurridos", text)

    def test_srs_priority_vs_non_blocking_triage_and_session_hook_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus())

            prog = update_mastery.build_initial_progress()
            prog["unlocked_concepts"] = [
                "variables-y-tipos",
                "control-de-flujo",
                "funciones-y-errores",
            ]
            # c1: mastery < 80% due today -> PRIORITY + card recoverable
            prog["concepts"]["variables-y-tipos"] = _mastered_entry(
                "variables-y-tipos", score=70, next_review_date="2026-12-01"
            )
            # c2: overdue 4 days -> PRIORITY
            prog["concepts"]["control-de-flujo"] = _mastered_entry(
                "control-de-flujo", score=100, next_review_date="2026-11-27"
            )
            # c3: overdue 1 day, mastery 100% -> NON-BLOCKING
            prog["concepts"]["funciones-y-errores"] = _mastered_entry(
                "funciones-y-errores", score=100, next_review_date="2026-11-30"
            )
            _write_json(root / "state" / "progreso.json", prog)

            today = date(2026, 12, 1)
            briefing = daily_briefing.build_briefing(root, today=today)
            text = daily_briefing.render_briefing_text(briefing)

            srs_info = briefing["srs"]
            self.assertEqual(srs_info["due_count"], 3)
            self.assertEqual(srs_info["priority_count"], 2)
            self.assertEqual(srs_info["non_blocking_count"], 1)
            by_id = {it["concept_id"]: it for it in srs_info["due_reviews"]}
            self.assertTrue(by_id["variables-y-tipos"]["is_priority"])
            self.assertTrue(by_id["variables-y-tipos"]["can_recover_card"])
            self.assertTrue(by_id["control-de-flujo"]["is_priority"])
            self.assertFalse(by_id["funciones-y-errores"]["is_priority"])
            self.assertIn("[PRIORITARIO]", text)
            self.assertIn("[Opcional]", text)

            # SessionStart hook remains 100% compatible and returns valid injectSteps
            hook_out = srs.build_session_hook_output(
                {"workspacePaths": [str(root)]}, fallback_repo_root=root, today=today
            )
            self.assertIn("injectSteps", hook_out)

    def test_delta_expansions_outdated_cards_and_boss_fight_priorities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            syl = _make_syllabus()
            syl["concepts"]["variables-y-tipos"]["pending_subtopics"] = [
                "Inferencia idiomática vs declaración explícita",
                "Constantes tipadas vs sin tipo",
            ]
            _write_json(root / ".ai_kb" / "syllabus.json", syl)

            prog = update_mastery.build_initial_progress()
            prog["unlocked_concepts"] = [
                "variables-y-tipos",
                "control-de-flujo",
                "funciones-y-errores",
                "slices-y-maps",
            ]
            prog["concepts"]["variables-y-tipos"] = _mastered_entry(
                "variables-y-tipos",
                score=80,
                needs_expansion=True,
                pending_subtopics=syl["concepts"]["variables-y-tipos"]["pending_subtopics"],
            )
            for cid in ("control-de-flujo", "funciones-y-errores", "slices-y-maps"):
                prog["concepts"][cid] = _mastered_entry(cid, score=100)
            _write_json(root / "state" / "progreso.json", prog)

            rew = rewards.build_initial_rewards()
            rew["cards"]["variables-y-tipos"] = {
                "concept_id": "variables-y-tipos",
                "title_es": "Variables y tipos",
                "module_id": "mod-01-fundamentos",
                "level": "basic",
                "status": "compiled",
                "mastery_score": 80,
                "unlocked_at": "2026-11-28",
                "compiled_at": "2026-11-28",
                "html_path": "infografias/conceptos/variables-y-tipos.html",
                "mascot_pose": "professor",
                "layout_mode": "bento",
                "sources_count": 1,
                "syllabus_hash": "abc",
                "outdated": True,
                "outdated_reason_es": "Expansión delta pendiente.",
            }
            rew["cards"]["control-de-flujo"] = {
                "concept_id": "control-de-flujo",
                "title_es": "Control de flujo",
                "module_id": "mod-01-fundamentos",
                "level": "basic",
                "status": "unlocked",
                "mastery_score": 100,
                "unlocked_at": "2026-11-29",
                "compiled_at": None,
                "html_path": None,
                "mascot_pose": "pointer",
                "layout_mode": "bento",
            }
            rew["boss_fights"]["mod-01-fundamentos"] = {
                "module_id": "mod-01-fundamentos",
                "title_es": "Fundamentos de Go",
                "level": "basic",
                "status": "available",
                "unlocked_at": "2026-11-29",
                "challenge_type": None,
                "challenge_path": None,
                "defeated_at": None,
                "cheat_sheet_path": None,
                "cheat_sheet_compiled_at": None,
            }
            _write_json(root / "state" / "rewards.json", rew)

            # All base concepts mastered + pending delta expansion -> P10 /next-lesson
            b_exp = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            text = daily_briefing.render_briefing_text(b_exp)
            self.assertEqual(b_exp["expansions"]["count"], 1)
            self.assertTrue(b_exp["labyrinth"]["has_actionable_rewards"])
            self.assertEqual(len(b_exp["labyrinth"]["cards_outdated"]), 1)
            self.assertEqual(len(b_exp["labyrinth"]["cards_pending_compile"]), 1)
            self.assertEqual(len(b_exp["labyrinth"]["boss_fights_available"]), 1)
            self.assertEqual(b_exp["recommended_next_step"]["priority"], "P10")
            self.assertEqual(b_exp["recommended_next_step"]["command"], "/next-lesson")
            self.assertIn("EXPANSIONES DISPONIBLES", text)
            self.assertIn("EL LABERINTO", text)
            self.assertIn("Boss Fights disponibles", text)

            # Clear delta expansion -> P11 /labyrinth
            syl["concepts"]["variables-y-tipos"]["pending_subtopics"] = []
            _write_json(root / ".ai_kb" / "syllabus.json", syl)
            prog["concepts"]["variables-y-tipos"]["needs_expansion"] = False
            prog["concepts"]["variables-y-tipos"]["pending_subtopics"] = []
            prog["concepts"]["variables-y-tipos"]["mastery_score"] = 100
            _write_json(root / "state" / "progreso.json", prog)

            b_lab = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertEqual(b_lab["expansions"]["count"], 0)
            self.assertEqual(b_lab["recommended_next_step"]["priority"], "P11")
            self.assertEqual(b_lab["recommended_next_step"]["command"], "/labyrinth")

    def test_proactive_timed_drill_silent_in_early_basic_and_active_when_eligible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus())

            # Early basic: only 1/4 mastered -> strictly silent
            prog = update_mastery.build_initial_progress()
            prog["unlocked_concepts"] = ["variables-y-tipos"]
            prog["concepts"]["variables-y-tipos"] = _mastered_entry("variables-y-tipos")
            _write_json(root / "state" / "progreso.json", prog)

            b_early = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            t_early = daily_briefing.render_briefing_text(b_early)
            self.assertFalse(b_early["timed_drill"]["should_suggest"])
            self.assertNotIn("/timed-drill", t_early)
            self.assertEqual(b_early["recommended_next_step"]["priority"], "P9")
            self.assertEqual(b_early["recommended_next_step"]["command"], "/next-lesson")

            # Advanced basic: 4/4 mastered with all 3 pillars (control_flow, collections, functions)
            # and 0 actionable rewards -> timed drill suggested proactively + P12 /timed-drill
            prog["unlocked_concepts"] = [
                "variables-y-tipos",
                "control-de-flujo",
                "funciones-y-errores",
                "slices-y-maps",
            ]
            for cid in prog["unlocked_concepts"]:
                prog["concepts"][cid] = _mastered_entry(cid)
            _write_json(root / "state" / "progreso.json", prog)

            b_elig = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            t_elig = daily_briefing.render_briefing_text(b_elig)
            self.assertTrue(b_elig["timed_drill"]["should_suggest"])
            self.assertIn("/timed-drill", t_elig)
            self.assertEqual(b_elig["recommended_next_step"]["priority"], "P12")
            self.assertEqual(b_elig["recommended_next_step"]["command"], "/timed-drill")

    def test_strict_v10_backward_compatibility_without_rewards_or_v11_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus(include_v11_fields=False))

            # Pure v1.0 progreso.json: no timed_drills, no needs_expansion, no pending_subtopics
            # And NO state/rewards.json nor state/error_patterns.json
            prog_v10: dict[str, Any] = {
                "schema_version": 1,
                "current_level": "basic",
                "streak": {"current_days": 3, "best_days": 5, "last_study_date": "2026-11-30"},
                "active_concept": "control-de-flujo",
                "unlocked_concepts": ["variables-y-tipos"],
                "concepts": {
                    "variables-y-tipos": _mastered_entry(
                        "variables-y-tipos", include_v11_fields=False, next_review_date="2026-12-05"
                    ),
                    "control-de-flujo": {
                        "status": "in_progress",
                        "theory_file": "vault/01-Bloques-Teoricos/02-control-de-flujo.md",
                        "written_quiz_passed": True,
                        "exercises_passed": 0,
                        "senior_review_passed": False,
                        "feynman_passed": False,
                        "max_hint_level_used": 0,
                        "mastery_score": 0,
                        "last_practiced": "2026-11-30",
                        "srs": {
                            "interval_days": 1,
                            "ease_factor": 2.5,
                            "repetitions": 0,
                            "next_review_date": None,
                        },
                    },
                },
                "projects": [],
                "daily_session": {
                    "date": "2026-11-30",
                    "concepts_practiced": ["control-de-flujo"],
                    "concepts_mastered_today": [],
                    "exercises_completed_today": 0,
                    "summary_es": "Aprobaste el test escrito de control de flujo.",
                    "next_step_es": "Ejecuta /create-practice.",
                },
            }
            _write_json(root / "state" / "progreso.json", prog_v10)

            buf_json = io.StringIO()
            with redirect_stdout(buf_json):
                rc = daily_briefing.main(["--repo-root", str(root), "--date", "2026-12-01", "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf_json.getvalue())
            self.assertTrue(payload["ok"])
            self.assertFalse(payload["labyrinth"]["rewards_file_present"])
            self.assertFalse(payload["labyrinth"]["has_actionable_rewards"])
            self.assertEqual(payload["expansions"]["count"], 0)
            self.assertEqual(payload["recommended_next_step"]["command"], "/create-practice")
            self.assertEqual(payload["progress_summary"]["streak"]["status"], "active_yesterday")
            # Strictly read-only: rewards.json was NOT created
            self.assertFalse((root / "state" / "rewards.json").exists())

            buf_txt = io.StringIO()
            with redirect_stdout(buf_txt):
                rc_txt = daily_briefing.main(["--repo-root", str(root), "--date", "2026-12-01"])
            self.assertEqual(rc_txt, 0)
            self.assertIn("SIGUIENTE PASO RECOMENDADO: /create-practice", buf_txt.getvalue())

    def test_feynman_levelup_gate_and_invalid_date_cli_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_track(root)
            _write_json(root / ".ai_kb" / "syllabus.json", _make_syllabus())

            prog = update_mastery.build_initial_progress()
            prog["unlocked_concepts"] = [
                "variables-y-tipos",
                "control-de-flujo",
                "funciones-y-errores",
                "slices-y-maps",
            ]
            for cid in prog["unlocked_concepts"]:
                prog["concepts"][cid] = _mastered_entry(cid, feynman=False)
            prog["projects"].append(
                {
                    "id": "proj-01-cli",
                    "type": "local_project",
                    "level": "basic",
                    "path": "practica/03-proyectos-locales/01-cli",
                    "status": "completed",
                    "completed_at": "2026-11-30",
                }
            )
            _write_json(root / "state" / "progreso.json", prog)

            briefing = daily_briefing.build_briefing(root, today=date(2026, 12, 1))
            self.assertEqual(briefing["recommended_next_step"]["priority"], "P8")
            self.assertEqual(briefing["recommended_next_step"]["command"], "/feynman")

            err_out = io.StringIO()
            with redirect_stdout(err_out):
                rc_err = daily_briefing.main(["--repo-root", str(root), "--date", "not-a-date", "--json"])
            self.assertEqual(rc_err, 1)
            err_json = json.loads(err_out.getvalue())
            self.assertFalse(err_json["ok"])
            self.assertEqual(err_json["code"], "invalid_date")

            stderr_buf = io.StringIO()
            with redirect_stderr(stderr_buf):
                rc_err2 = daily_briefing.main(["--repo-root", str(root), "--date", "2026-99-99"])
            self.assertEqual(rc_err2, 1)
            self.assertIn("[ERROR]", stderr_buf.getvalue())

    def test_start_day_skill_and_v11_docs_contract(self) -> None:
        skill_path = REPO_ROOT / ".agents" / "skills" / "start-day" / "SKILL.md"
        self.assertTrue(skill_path.is_file(), "Falta .agents/skills/start-day/SKILL.md")
        skill_text = skill_path.read_text(encoding="utf-8")
        self.assertIn("name: start-day", skill_text)
        self.assertIn("scripts/daily_briefing.py", skill_text)
        self.assertIn("check_concept_bounds.py quiz", skill_text)
        self.assertIn("quiz-validator", skill_text)
        self.assertIn("unlocked_concepts", skill_text)
        self.assertIn("SessionStart", skill_text)
        self.assertIn("srs.py review", skill_text)

        agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("/start-day", agents_md)
        self.assertIn("daily_briefing.py", agents_md)

        status_md = (REPO_ROOT / "docs" / "STATUS.md").read_text(encoding="utf-8")
        self.assertIn("v1.1", status_md)
        self.assertIn("/start-day", status_md)
        self.assertIn("Bloque 6", status_md)


if __name__ == "__main__":
    unittest.main()
