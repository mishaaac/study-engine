"""Unit tests for v1.1 Block 5: Timed Interview Drills (/timed-drill)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_concept_bounds  # noqa: E402
import guard_workspace  # noqa: E402
import render_card  # noqa: E402
import rewards  # noqa: E402
import scaffold_practice  # noqa: E402
import timed_drill  # noqa: E402
import update_mastery  # noqa: E402


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _make_syllabus(*, include_bands: bool = True) -> dict[str, Any]:
    concepts: dict[str, dict[str, Any]] = {
        "go-toolchain-y-modulos": {
            "id": "go-toolchain-y-modulos",
            "title": "Entorno Go y módulos",
            "module_id": "mod-01-fundamentos",
            "level": "basic",
            "order": 1,
            "prerequisites": [],
            "kb_file": ".ai_kb/conceptos/go-toolchain-y-modulos.md",
            "recommended_practice_types": ["isolated"],
            "sources": [{"book": "demo", "chapter": "01-intro.md", "depth": "basic", "section_hint": "Setup"}],
            "context7_errata": [],
        },
        "variables-y-formato": {
            "id": "variables-y-formato",
            "title": "Variables, formato, modificar offset y definicion de constantes",
            "module_id": "mod-01-fundamentos",
            "level": "basic",
            "order": 2,
            "prerequisites": ["go-toolchain-y-modulos"],
            "kb_file": ".ai_kb/conceptos/variables-y-formato.md",
            "recommended_practice_types": ["isolated"],
            "sources": [{"book": "demo", "chapter": "01-intro.md", "depth": "basic", "section_hint": "Formato"}],
            "context7_errata": [],
        },
        "control-de-flujo-go": {
            "id": "control-de-flujo-go",
            "title": "Control de flujo: for, if y switch",
            "module_id": "mod-01-fundamentos",
            "level": "basic",
            "order": 3,
            "prerequisites": ["variables-y-formato"],
            "kb_file": ".ai_kb/conceptos/control-de-flujo-go.md",
            "recommended_practice_types": ["isolated", "combined"],
            "sources": [{"book": "demo", "chapter": "02-flujo.md", "depth": "basic", "section_hint": "Bucles"}],
            "context7_errata": [],
        },
        "funciones-y-errores-go": {
            "id": "funciones-y-errores-go",
            "title": "Funciones, retornos múltiples y errores",
            "module_id": "mod-02-nucleo",
            "level": "basic",
            "order": 4,
            "prerequisites": ["control-de-flujo-go"],
            "kb_file": ".ai_kb/conceptos/funciones-y-errores-go.md",
            "recommended_practice_types": ["isolated", "combined"],
            "sources": [{"book": "demo", "chapter": "03-func.md", "depth": "basic", "section_hint": "Functions"}],
            "context7_errata": [],
        },
        "slices-y-maps-go": {
            "id": "slices-y-maps-go",
            "title": "Slices, maps y colecciones",
            "module_id": "mod-02-nucleo",
            "level": "basic",
            "order": 5,
            "prerequisites": ["funciones-y-errores-go"],
            "kb_file": ".ai_kb/conceptos/slices-y-maps-go.md",
            "recommended_practice_types": ["combined", "algorithm"],
            "sources": [{"book": "demo", "chapter": "04-col.md", "depth": "basic", "section_hint": "Slices"}],
            "context7_errata": [],
        },
        "structs-y-metodos-go": {
            "id": "structs-y-metodos-go",
            "title": "Structs y punteros básicos",
            "module_id": "mod-02-nucleo",
            "level": "basic",
            "order": 6,
            "prerequisites": ["slices-y-maps-go"],
            "kb_file": ".ai_kb/conceptos/structs-y-metodos-go.md",
            "recommended_practice_types": ["combined", "local_project"],
            "sources": [{"book": "demo", "chapter": "05-structs.md", "depth": "basic", "section_hint": "Structs"}],
            "context7_errata": [],
        },
        "interfaces-y-composicion-go": {
            "id": "interfaces-y-composicion-go",
            "title": "Interfaces implícitas y composición",
            "module_id": "mod-03-intermedio",
            "level": "intermediate",
            "order": 7,
            "prerequisites": ["structs-y-metodos-go"],
            "kb_file": ".ai_kb/conceptos/interfaces-y-composicion-go.md",
            "recommended_practice_types": ["isolated", "combined"],
            "sources": [{"book": "demo", "chapter": "06-iface.md", "depth": "intermediate", "section_hint": "Interfaces"}],
            "context7_errata": [],
        },
        "errores-envueltos-go": {
            "id": "errores-envueltos-go",
            "title": "Errores envueltos con %w, errors.Is y errors.As",
            "module_id": "mod-03-intermedio",
            "level": "intermediate",
            "order": 8,
            "prerequisites": ["interfaces-y-composicion-go"],
            "kb_file": ".ai_kb/conceptos/errores-envueltos-go.md",
            "recommended_practice_types": ["combined", "debug"],
            "sources": [{"book": "demo", "chapter": "07-err.md", "depth": "intermediate", "section_hint": "Errors"}],
            "context7_errata": [],
        },
        "testing-table-driven-go": {
            "id": "testing-table-driven-go",
            "title": "Testing idiomático y subtests",
            "module_id": "mod-03-intermedio",
            "level": "intermediate",
            "order": 9,
            "prerequisites": ["errores-envueltos-go"],
            "kb_file": ".ai_kb/conceptos/testing-table-driven-go.md",
            "recommended_practice_types": ["combined", "github_project"],
            "sources": [{"book": "demo", "chapter": "08-test.md", "depth": "intermediate", "section_hint": "Testing"}],
            "context7_errata": [],
        },
        "concurrencia-context-go": {
            "id": "concurrencia-context-go",
            "title": "Goroutines, canales y context con cancelación",
            "module_id": "mod-04-avanzado",
            "level": "advanced",
            "order": 10,
            "prerequisites": ["testing-table-driven-go"],
            "kb_file": ".ai_kb/conceptos/concurrencia-context-go.md",
            "recommended_practice_types": ["algorithm", "github_project"],
            "sources": [{"book": "demo", "chapter": "09-conc.md", "depth": "advanced", "section_hint": "Concurrency"}],
            "context7_errata": [],
        },
    }
    if include_bands:
        band_map = {
            "go-toolchain-y-modulos": 1,
            "variables-y-formato": 2,
            "control-de-flujo-go": 3,
            "funciones-y-errores-go": 6,  # Mixed concept: band 6 due to errors, still satisfies functions!
            "slices-y-maps-go": 4,
            "structs-y-metodos-go": 4,
            "interfaces-y-composicion-go": 5,
            "errores-envueltos-go": 6,
            "testing-table-driven-go": 6,
            "concurrencia-context-go": 6,
        }
        for cid, band in band_map.items():
            concepts[cid]["pedagogical_band"] = band

    return {
        "schema_version": 1,
        "technology_slug": "go",
        "verified_target_version": "1.24",
        "modules": [
            {
                "id": "mod-01-fundamentos",
                "order": 1,
                "title": "Fundamentos",
                "level": "basic",
                "concept_ids": [
                    "go-toolchain-y-modulos",
                    "variables-y-formato",
                    "control-de-flujo-go",
                ],
            },
            {
                "id": "mod-02-nucleo",
                "order": 2,
                "title": "Núcleo",
                "level": "basic",
                "concept_ids": [
                    "funciones-y-errores-go",
                    "slices-y-maps-go",
                    "structs-y-metodos-go",
                ],
            },
            {
                "id": "mod-03-intermedio",
                "order": 3,
                "title": "Intermedio",
                "level": "intermediate",
                "concept_ids": [
                    "interfaces-y-composicion-go",
                    "errores-envueltos-go",
                    "testing-table-driven-go",
                ],
            },
            {
                "id": "mod-04-avanzado",
                "order": 4,
                "title": "Avanzado",
                "level": "advanced",
                "concept_ids": ["concurrencia-context-go"],
            },
        ],
        "concepts": concepts,
    }


def _make_progress(
    *,
    current_level: str = "basic",
    unlocked: list[str] | None = None,
    active_concept: str | None = None,
) -> dict[str, Any]:
    prog = update_mastery.build_initial_progress()
    prog["current_level"] = current_level
    prog["active_concept"] = active_concept
    prog["unlocked_concepts"] = list(unlocked or [])
    for cid in prog["unlocked_concepts"]:
        prog["concepts"][cid] = {
            "status": "mastered",
            "theory_file": f"vault/01-Bloques-Teoricos/{cid}.md",
            "written_quiz_passed": True,
            "exercises_passed": 1,
            "senior_review_passed": True,
            "feynman_passed": False,
            "max_hint_level_used": 0,
            "mastery_score": 100,
            "last_practiced": "2026-12-01",
            "srs": {
                "interval_days": 6,
                "ease_factor": 2.5,
                "repetitions": 2,
                "next_review_date": "2026-12-07",
            },
        }
    if active_concept and active_concept not in prog["concepts"]:
        prog["concepts"][active_concept] = {
            "status": "in_progress",
            "theory_file": f"vault/01-Bloques-Teoricos/{active_concept}.md",
            "written_quiz_passed": True,
            "exercises_passed": 0,
            "senior_review_passed": False,
            "feynman_passed": False,
            "max_hint_level_used": 0,
            "mastery_score": 0,
            "last_practiced": "2026-12-01",
            "srs": {
                "interval_days": 1,
                "ease_factor": 2.5,
                "repetitions": 0,
                "next_review_date": None,
            },
        }
    return prog


def _setup_temp_repo(
    tmp: Path,
    progress: dict[str, Any],
    syllabus: dict[str, Any] | None = None,
    *,
    include_rewards: dict[str, Any] | None = None,
) -> Path:
    (tmp / "practica").mkdir(parents=True, exist_ok=True)
    (tmp / "vault").mkdir(parents=True, exist_ok=True)
    (tmp / "track.yaml").write_text(
        'schema_version: 1\ntechnology: "Go"\ntechnology_slug: "go"\n'
        'focus: "APIs"\ntarget_version: "1.24"\nsource_mode: "official_only"\n'
        'adapter: "adapters/go.yaml"\ninitial_level: "basic"\ncreated_at: "2026-12-01"\n'
        'languages:\n  student_facing: "es"\n  technical: "en"\n',
        encoding="utf-8",
    )
    adapters_dir = tmp / "adapters"
    adapters_dir.mkdir(parents=True, exist_ok=True)
    (adapters_dir / "go.yaml").write_text(
        (REPO_ROOT / "adapters" / "go.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _write_json(tmp / "state" / "progreso.json", progress)
    if syllabus is not None:
        _write_json(tmp / ".ai_kb" / "syllabus.json", syllabus)
    if include_rewards is not None:
        _write_json(tmp / "state" / "rewards.json", include_rewards)
    return tmp


def _valid_validator_report(
    concept_id: str,
    *,
    timed_drill_no_hints: bool | None = True,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "concept_id": concept_id,
        "approved": True,
        "criteria": {
            "spanish_clarity": {"passed": True, "notes_es": "Claro en español."},
            "zero_concept_leakage": {"passed": True, "leaked_concepts": [], "notes_es": "Cero fugas."},
            "difficulty_calibration": {"passed": True, "notes_es": "Calibrado al tier."},
            "theory_alignment": {"passed": True, "notes_es": "Alineado."},
        },
        "integrity_checks": {
            "no_solution_spoiler": True,
            "no_implementation_recipe": True,
            "runnable_offline_tests": True,
            "debug_symptom_only": None,
            "timed_drill_no_hints": timed_drill_no_hints,
        },
        "blocking_issues_es": [],
        "fix_instructions_for_generator": [],
    }


class TestTimedDrillEligibilityAndRegex(unittest.TestCase):
    def test_locked_in_early_basic_and_word_boundary_prevents_false_positives(self) -> None:
        # 'variables-y-formato' has 'formato' (for), 'modificar' (if), 'offset' (set), 'definicion' (def).
        # Strict \b word boundaries MUST NOT treat those substrings as unlocked pillars!
        syllabus = _make_syllabus(include_bands=False)
        progress = _make_progress(
            current_level="basic",
            unlocked=["go-toolchain-y-modulos", "variables-y-formato"],
        )
        elig = timed_drill.evaluate_eligibility(progress, syllabus)
        self.assertFalse(elig["eligible"])
        self.assertIsNone(elig["tier"])
        self.assertFalse(elig["pillars"]["control_flow"])
        self.assertFalse(elig["pillars"]["collections"])
        self.assertFalse(elig["pillars"]["functions"])
        self.assertTrue(any("75%" in msg for msg in elig["missing_requirements_es"]))
        self.assertTrue(any("control de flujo" in msg for msg in elig["missing_requirements_es"]))

    def test_locked_when_all_three_pillars_exist_but_basic_pct_below_75(self) -> None:
        syllabus = _make_syllabus(include_bands=True)
        # 3/6 = 50% < 75%, even though all 3 pillars are unlocked
        progress = _make_progress(
            current_level="basic",
            unlocked=["control-de-flujo-go", "funciones-y-errores-go", "slices-y-maps-go"],
        )
        elig = timed_drill.evaluate_eligibility(progress, syllabus)
        self.assertFalse(elig["eligible"])
        self.assertTrue(all(elig["pillars"].values()))
        self.assertEqual(elig["basic_pct"], 50)
        self.assertTrue(any("75%" in msg for msg in elig["missing_requirements_es"]))

    def test_locked_when_basic_pct_ge_75_but_missing_collection_pillar(self) -> None:
        # 4-concept basic syllabus where 3/4 (75%) mastered lack collections
        syllabus = {
            "schema_version": 1,
            "technology_slug": "go",
            "modules": [
                {
                    "id": "mod-01",
                    "order": 1,
                    "title": "Básico",
                    "level": "basic",
                    "concept_ids": ["c-env", "c-flujo", "c-func", "c-col"],
                }
            ],
            "concepts": {
                "c-env": {"id": "c-env", "title": "Entorno y formato", "level": "basic", "order": 1},
                "c-flujo": {"id": "c-flujo", "title": "Control de flujo", "level": "basic", "order": 2},
                "c-func": {"id": "c-func", "title": "Funciones puras", "level": "basic", "order": 3},
                "c-col": {"id": "c-col", "title": "Slices y maps", "level": "basic", "order": 4},
            },
        }
        progress = _make_progress(current_level="basic", unlocked=["c-env", "c-flujo", "c-func"])
        elig = timed_drill.evaluate_eligibility(progress, syllabus)
        self.assertFalse(elig["eligible"])
        self.assertEqual(elig["basic_pct"], 75)
        self.assertTrue(elig["pillars"]["control_flow"])
        self.assertTrue(elig["pillars"]["functions"])
        self.assertFalse(elig["pillars"]["collections"])
        self.assertTrue(any("colecciones" in msg for msg in elig["missing_requirements_es"]))

    def test_unlocked_in_advanced_basic_with_and_without_pedagogical_band(self) -> None:
        # 5/6 = 83% >= 75% + control_flow + collections + functions
        unlocked = [
            "go-toolchain-y-modulos",
            "variables-y-formato",
            "control-de-flujo-go",
            "funciones-y-errores-go",
            "slices-y-maps-go",
        ]
        progress = _make_progress(current_level="basic", unlocked=unlocked)
        for include_bands in (True, False):
            elig = timed_drill.evaluate_eligibility(progress, _make_syllabus(include_bands=include_bands))
            self.assertTrue(elig["eligible"], f"include_bands={include_bands}")
            self.assertEqual(elig["tier"], "warmup_sprint")
            self.assertEqual(elig["default_time_limit_minutes"], 15)
            self.assertEqual(elig["min_minutes"], 15)
            self.assertEqual(elig["max_minutes"], 15)
            self.assertTrue(all(elig["pillars"].values()))

    def test_intermediate_and_advanced_tiers_and_time_bounds(self) -> None:
        syllabus = _make_syllabus(include_bands=True)
        basic_all = [
            "go-toolchain-y-modulos",
            "variables-y-formato",
            "control-de-flujo-go",
            "funciones-y-errores-go",
            "slices-y-maps-go",
            "structs-y-metodos-go",
        ]
        inter_prog = _make_progress(
            current_level="intermediate",
            unlocked=basic_all + ["interfaces-y-composicion-go"],
        )
        inter_elig = timed_drill.evaluate_eligibility(inter_prog, syllabus)
        self.assertTrue(inter_elig["eligible"])
        self.assertEqual(inter_elig["tier"], "interview_drill")
        self.assertEqual((inter_elig["min_minutes"], inter_elig["max_minutes"]), (20, 30))

        adv_prog = _make_progress(
            current_level="advanced",
            unlocked=basic_all + ["interfaces-y-composicion-go", "concurrencia-context-go"],
        )
        adv_elig = timed_drill.evaluate_eligibility(adv_prog, syllabus)
        self.assertTrue(adv_elig["eligible"])
        self.assertEqual(adv_elig["tier"], "live_coding")
        self.assertEqual((adv_elig["min_minutes"], adv_elig["max_minutes"]), (30, 45))


class TestTimedDrillClockHintsAndRecommendations(unittest.TestCase):
    def test_clock_verdicts_single_active_lock_and_hint_tracking(self) -> None:
        unlocked = [
            "go-toolchain-y-modulos",
            "variables-y-formato",
            "control-de-flujo-go",
            "funciones-y-errores-go",
            "slices-y-maps-go",
            "structs-y-metodos-go",
            "interfaces-y-composicion-go",
        ]
        with tempfile.TemporaryDirectory() as td:
            repo = _setup_temp_repo(
                Path(td),
                _make_progress(
                    current_level="intermediate",
                    unlocked=unlocked,
                    active_concept="errores-envueltos-go",
                ),
                _make_syllabus(),
            )

            # Reject unmastered active_concept
            with self.assertRaises(timed_drill.TimedDrillError) as ctx:
                timed_drill.start_drill(
                    repo,
                    path_str="practica/05-timed-drills/01-fuga",
                    target_concepts=["errores-envueltos-go"],
                    now_raw="2026-12-01T10:00:00Z",
                )
            self.assertEqual(ctx.exception.code, "concept_not_unlocked")

            # Reject out-of-range minutes for intermediate (20..30)
            with self.assertRaises(timed_drill.TimedDrillError) as ctx_min:
                timed_drill.start_drill(
                    repo,
                    path_str="practica/05-timed-drills/01-rango",
                    target_concepts=["slices-y-maps-go"],
                    time_limit_minutes=45,
                    now_raw="2026-12-01T10:00:00Z",
                )
            self.assertEqual(ctx_min.exception.code, "invalid_time_limit")

            # Start valid drill #1 (25 min)
            started = timed_drill.start_drill(
                repo,
                path_str="practica/05-timed-drills/01-agrupador",
                target_concepts=["control-de-flujo-go", "slices-y-maps-go"],
                title_es="Agrupador por ventana",
                time_limit_minutes=25,
                now_raw="2026-12-01T10:00:00Z",
            )
            self.assertTrue(started["ok"])
            self.assertEqual(started["drill"]["status"], "active")
            self.assertEqual(started["drill"]["hints_used"], 0)
            self.assertEqual(started["drill"]["started_at"], "2026-12-01T10:00:00Z")

            # Single active clock lock: refuse starting a second drill while #1 is active
            with self.assertRaises(timed_drill.TimedDrillError) as ctx_lock:
                timed_drill.start_drill(
                    repo,
                    path_str="practica/05-timed-drills/02-segundo",
                    target_concepts=["slices-y-maps-go"],
                    time_limit_minutes=25,
                    now_raw="2026-12-01T10:05:00Z",
                )
            self.assertEqual(ctx_lock.exception.code, "active_drill_exists")

            # Record /hint on active drill without degrading mastered concepts
            hint1 = timed_drill.record_drill_hint(repo, level=1)
            hint2 = timed_drill.record_drill_hint(repo, level=2, path_str="practica/05-timed-drills/01-agrupador")
            self.assertEqual(hint1["hints_used"], 1)
            self.assertEqual(hint2["hints_used"], 2)
            self.assertEqual(hint2["max_hint_level_used"], 2)

            prog_after_hint = update_mastery.load_progress(repo / "state" / "progreso.json")
            self.assertEqual(prog_after_hint["concepts"]["slices-y-maps-go"]["mastery_score"], 100)
            self.assertEqual(prog_after_hint["concepts"]["slices-y-maps-go"]["max_hint_level_used"], 0)

            # Lookup by path with deterministic --now
            found = timed_drill.lookup_drill(
                prog_after_hint,
                "practica/05-timed-drills/01-agrupador/",
                now=timed_drill.parse_iso_utc("2026-12-01T10:18:30Z"),
            )
            self.assertTrue(found["found"])
            self.assertEqual(found["elapsed_minutes_so_far"], 18.5)
            self.assertTrue(found["within_limit_so_far"])

            # Attempt 1 fails tests -> incomplete (still allows re-evaluation from original started_at!)
            fail_res = timed_drill.finish_drill(
                repo,
                path_str="practica/05-timed-drills/01-agrupador",
                tests_passed=False,
                senior_passed=False,
                now_raw="2026-12-01T10:20:00Z",
            )
            self.assertEqual(fail_res["verdict"], "incomplete")
            self.assertEqual(fail_res["status"], "incomplete")
            self.assertEqual(fail_res["elapsed_minutes"], 20.0)

            # Attempt 2 passes exactly at boundary (25.0 min) -> on_time!
            pass_res = timed_drill.finish_drill(
                repo,
                path_str="practica/05-timed-drills/01-agrupador",
                tests_passed=True,
                senior_passed=True,
                now_raw="2026-12-01T10:25:00Z",
                complexity_question_es="¿Cuál es la complejidad temporal y espacial de tu solución?",
            )
            self.assertEqual(pass_res["verdict"], "on_time")
            self.assertEqual(pass_res["status"], "completed")
            self.assertEqual(pass_res["elapsed_minutes"], 25.0)
            self.assertEqual(pass_res["hints_used"], 2)

            # Drill #2 passes after limit -> overtime
            timed_drill.start_drill(
                repo,
                path_str="practica/05-timed-drills/02-cache-ttl",
                target_concepts=["interfaces-y-composicion-go"],
                time_limit_minutes=20,
                now_raw="2026-12-01T11:00:00Z",
            )
            overtime_res = timed_drill.finish_drill(
                repo,
                path_str="practica/05-timed-drills/02-cache-ttl",
                tests_passed=True,
                senior_passed=True,
                now_raw="2026-12-01T11:24:30Z",
            )
            self.assertEqual(overtime_res["verdict"], "overtime")
            self.assertEqual(overtime_res["status"], "completed")
            self.assertEqual(overtime_res["elapsed_minutes"], 24.5)

            # Drill #3 abandoned unlocks clock for a subsequent drill
            timed_drill.start_drill(
                repo,
                path_str="practica/05-timed-drills/03-abandonado",
                target_concepts=["slices-y-maps-go"],
                time_limit_minutes=25,
                now_raw="2026-12-01T12:00:00Z",
            )
            abandoned_res = timed_drill.finish_drill(
                repo,
                path_str="practica/05-timed-drills/03-abandonado",
                tests_passed=False,
                senior_passed=False,
                abandoned=True,
                now_raw="2026-12-01T12:05:00Z",
            )
            self.assertEqual(abandoned_res["verdict"], "incomplete")
            self.assertEqual(abandoned_res["status"], "abandoned")

            # Can start drill #4 once #3 is abandoned
            d4 = timed_drill.start_drill(
                repo,
                path_str="practica/05-timed-drills/04-nuevo",
                target_concepts=["slices-y-maps-go"],
                time_limit_minutes=25,
                now_raw="2026-12-01T12:10:00Z",
            )
            self.assertTrue(d4["ok"])

    def test_proactive_recommendations(self) -> None:
        syllabus = _make_syllabus()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. Early basic -> silent
            p_early = _make_progress(current_level="basic", unlocked=["go-toolchain-y-modulos"])
            _setup_temp_repo(root, p_early, syllabus)
            rec_early = timed_drill.recommend_timed_drill(root, p_early, syllabus)
            self.assertFalse(rec_early["should_suggest"])
            self.assertEqual(rec_early["reason_code"], "locked_early_basic")
            self.assertEqual(rec_early["message_es"], "")

            # 2. First advanced basic unlock -> first_warmup_available
            basic5 = [
                "go-toolchain-y-modulos",
                "variables-y-formato",
                "control-de-flujo-go",
                "funciones-y-errores-go",
                "slices-y-maps-go",
            ]
            p_basic5 = _make_progress(current_level="basic", unlocked=basic5)
            _setup_temp_repo(root, p_basic5, syllabus)
            rec_warmup = timed_drill.recommend_timed_drill(root, p_basic5, syllabus)
            self.assertTrue(rec_warmup["should_suggest"])
            self.assertEqual(rec_warmup["reason_code"], "first_warmup_available")

            # 3. Available Boss Fight -> high-priority before_boss_fight
            rw = rewards.build_initial_rewards()
            rw["boss_fights"]["mod-01-fundamentos"] = {
                "module_id": "mod-01-fundamentos",
                "title_es": "Fundamentos",
                "level": "basic",
                "status": "available",
                "unlocked_at": "2026-12-01",
                "challenge_type": "debug_kata",
                "challenge_path": None,
                "defeated_at": None,
                "cheat_sheet_path": None,
                "cheat_sheet_compiled_at": None,
            }
            _setup_temp_repo(root, p_basic5, syllabus, include_rewards=rw)
            rec_boss = timed_drill.recommend_timed_drill(root, p_basic5, syllabus)
            self.assertTrue(rec_boss["should_suggest"])
            self.assertEqual(rec_boss["priority"], "high")
            self.assertEqual(rec_boss["reason_code"], "before_boss_fight")

            # 4. Intermediate cadence milestone (>= 3 intermediate concepts mastered, no boss fight)
            inter_all = basic5 + [
                "structs-y-metodos-go",
                "interfaces-y-composicion-go",
                "errores-envueltos-go",
                "testing-table-driven-go",
            ]
            p_inter = _make_progress(current_level="intermediate", unlocked=inter_all)
            _setup_temp_repo(root, p_inter, syllabus, include_rewards=rewards.build_initial_rewards())
            rec_cadence = timed_drill.recommend_timed_drill(root, p_inter, syllabus)
            self.assertTrue(rec_cadence["should_suggest"])
            self.assertEqual(rec_cadence["priority"], "high")
            self.assertEqual(rec_cadence["reason_code"], "cadence_milestone")


class TestTimedDrillScaffoldingAndSecurity(unittest.TestCase):
    def test_scaffold_gates_no_stubs_no_hints_create_only_and_guard(self) -> None:
        unlocked_inter = [
            "go-toolchain-y-modulos",
            "variables-y-formato",
            "control-de-flujo-go",
            "funciones-y-errores-go",
            "slices-y-maps-go",
            "structs-y-metodos-go",
            "interfaces-y-composicion-go",
        ]
        with tempfile.TemporaryDirectory() as td:
            repo = _setup_temp_repo(
                Path(td),
                _make_progress(
                    current_level="intermediate",
                    unlocked=unlocked_inter,
                    active_concept="errores-envueltos-go",
                ),
                _make_syllabus(),
            )

            # --next-slot for timed_drill
            slot = scaffold_practice.cmd_next_slot(repo, "timed_drill")
            self.assertEqual(slot["target_subdir"], "05-timed-drills")
            self.assertEqual(slot["next_prefix"], "01")

            manifest_file = repo / ".ai_kb" / "tmp" / "manifest.json"
            report_file = repo / ".ai_kb" / "tmp" / "report.json"

            base_manifest: dict[str, Any] = {
                "schema_version": 1,
                "concept_id": "slices-y-maps-go",
                "target_concepts": ["control-de-flujo-go", "slices-y-maps-go"],
                "modality": "timed_drill",
                "level": "intermediate",
                "tier": "interview_drill",
                "target_subdir": "05-timed-drills",
                "folder_name": "01-agrupador-metricas",
                "files": [
                    {
                        "path": "README.md",
                        "role": "readme",
                        "content": (
                            "# Interview Drill: Agrupador de métricas (25 min)\n\n"
                            "## Objetivo\nAgrupar valores por clave manejando entradas vacías.\n\n"
                            "## Contrato técnico\nImplementa `Agrupar(items []string) map[string]int` en el paquete `drill01`.\n\n"
                            "## Criterios de aceptación\n- [ ] Pasa `go test ./...`\n"
                        ),
                    },
                    {"path": "go.mod", "role": "config", "content": "module drill01\n\ngo 1.24\n"},
                    {
                        "path": "agrupador_test.go",
                        "role": "test",
                        "content": (
                            'package drill01\n\nimport "testing"\n\n'
                            "func TestAgrupar(t *testing.T) {\n\t_ = Agrupar(nil)\n}\n"
                        ),
                    },
                ],
            }

            # 1. Reject starter stub in intermediate timed_drill
            bad_stub = json.loads(json.dumps(base_manifest))
            bad_stub["files"].append(
                {
                    "path": "agrupador.go",
                    "role": "starter",
                    "content": "package drill01\n\n// TODO: implementar\nfunc Agrupar(items []string) map[string]int { return nil }\n",
                }
            )
            _write_json(manifest_file, bad_stub)
            _write_json(report_file, _valid_validator_report("slices-y-maps-go"))
            with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_stub:
                scaffold_practice.cmd_scaffold(
                    repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
                )
            self.assertEqual(ctx_stub.exception.code, "timed_drill_stubs_forbidden")

            # 2. Reject README containing ## Pistas
            bad_hints = json.loads(json.dumps(base_manifest))
            bad_hints["files"][0]["content"] += "\n## Pistas\nUsa un map para acumular.\n"
            _write_json(manifest_file, bad_hints)
            with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_hints:
                scaffold_practice.cmd_scaffold(
                    repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
                )
            self.assertEqual(ctx_hints.exception.code, "timed_drill_hints_forbidden")

            # 3. Reject validator_report with timed_drill_no_hints=False
            _write_json(manifest_file, base_manifest)
            _write_json(report_file, _valid_validator_report("slices-y-maps-go", timed_drill_no_hints=False))
            with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_v:
                scaffold_practice.cmd_scaffold(
                    repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
                )
            self.assertEqual(ctx_v.exception.code, "timed_drill_hints_detected")

            # 4. Reject unmastered active_concept in target_concepts
            bad_leak = json.loads(json.dumps(base_manifest))
            bad_leak["target_concepts"] = ["slices-y-maps-go", "errores-envueltos-go"]
            _write_json(manifest_file, bad_leak)
            _write_json(report_file, _valid_validator_report("slices-y-maps-go"))
            with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_leak:
                scaffold_practice.cmd_scaffold(
                    repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
                )
            self.assertEqual(ctx_leak.exception.code, "timed_drill_concept_not_unlocked")

            # 5. Valid create-only materialization into practica/05-timed-drills/01-agrupador-metricas
            _write_json(manifest_file, base_manifest)
            _write_json(report_file, _valid_validator_report("slices-y-maps-go"))
            created = scaffold_practice.cmd_scaffold(
                repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
            )
            self.assertTrue(created["ok"])
            self.assertEqual(created["relative_dir"], "practica/05-timed-drills/01-agrupador-metricas")
            self.assertEqual(created["starter_count"], 0)
            self.assertTrue((repo / "practica" / "05-timed-drills" / "01-agrupador-metricas" / "README.md").is_file())

            # 6. Create-only refuses overwrite
            with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_dup:
                scaffold_practice.cmd_scaffold(
                    repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
                )
            self.assertEqual(ctx_dup.exception.code, "target_already_exists")

            # 7. Physical anti-cheat guard_workspace.py MUST deny agent writes in practica/05-timed-drills/
            guard_payload = {
                "hookEventName": "PreToolUse",
                "cwd": str(repo),
                "workspacePaths": [str(repo)],
                "toolCall": {
                    "id": "drill-guard-test",
                    "name": "write_file",
                    "args": {"Path": "practica/05-timed-drills/01-agrupador-metricas/agrupador.go"},
                },
            }
            decision = guard_workspace.evaluate_payload(guard_payload, repo)
            self.assertEqual(decision["decision"], "deny")

    def test_scaffold_rejects_timed_drill_when_locked_in_early_basic(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _setup_temp_repo(
                Path(td),
                _make_progress(current_level="basic", unlocked=["go-toolchain-y-modulos"]),
                _make_syllabus(),
            )
            manifest_file = repo / ".ai_kb" / "tmp" / "manifest.json"
            report_file = repo / ".ai_kb" / "tmp" / "report.json"
            _write_json(
                manifest_file,
                {
                    "schema_version": 1,
                    "concept_id": "go-toolchain-y-modulos",
                    "modality": "timed_drill",
                    "level": "basic",
                    "tier": "warmup_sprint",
                    "target_subdir": "05-timed-drills",
                    "folder_name": "01-early",
                    "files": [
                        {"path": "README.md", "role": "readme", "content": "# Reto\n- [ ] Ok\n"},
                        {"path": "main_test.go", "role": "test", "content": "package main\n"},
                    ],
                },
            )
            _write_json(report_file, _valid_validator_report("go-toolchain-y-modulos"))
            with self.assertRaises(scaffold_practice.ScaffoldError) as ctx:
                scaffold_practice.cmd_scaffold(
                    repo, manifest_path=str(manifest_file), validator_report_path=str(report_file), rounds=1
                )
            self.assertEqual(ctx.exception.code, "timed_drill_locked")


class TestV10BackwardCompatibility(unittest.TestCase):
    def test_v10_progress_without_timed_drills_and_v10_syllabus_without_bands(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            v10_progress = _make_progress(
                current_level="basic",
                unlocked=[
                    "go-toolchain-y-modulos",
                    "variables-y-formato",
                    "control-de-flujo-go",
                    "funciones-y-errores-go",
                    "slices-y-maps-go",
                ],
            )
            self.assertNotIn("timed_drills", v10_progress)
            v10_syllabus = _make_syllabus(include_bands=False)
            _setup_temp_repo(root, v10_progress, v10_syllabus, include_rewards=None)

            # All core scripts read v1.0 repo cleanly with zero migration needed
            loaded = update_mastery.load_progress(root / "state" / "progreso.json")
            self.assertNotIn("timed_drills", loaded)

            status = timed_drill.build_status_report(root)
            self.assertTrue(status["ok"])
            self.assertTrue(status["eligibility"]["eligible"])
            self.assertEqual(status["drills"], [])
            self.assertEqual(status["stats"]["total"], 0)

            # DNI snapshot & rewards evaluation remain 100% functional
            snap = render_card.build_snapshot(root, date(2026, 12, 1))
            self.assertEqual(snap["current_level"], "basic")
            sync_res = rewards.evaluate_rewards(root, today=date(2026, 12, 1), persist=True)
            self.assertTrue(sync_res["ok"])

            # Check bounds also flags callout [!tip] in timed_drill README
            issues = check_concept_bounds.check_timed_drill_readme_no_hints(
                "# Reto\n> [!tip] Usa un mapa\n"
            )
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0]["code"], "timed_drill_hints_forbidden")


if __name__ == "__main__":
    unittest.main()
