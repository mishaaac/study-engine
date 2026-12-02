"""Unit tests for v1.1 Bloque 3: multi-book delta expansion with safe 80% mastery floor,
zero-desync closure across syllabus.json and state/progreso.json, preserved recovery scores,
tolerant frontmatter sync, DNI/Dashboard/Canvas views, and strict v1.0 backward compatibility.
"""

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
import merge_syllabus  # noqa: E402
import render_card  # noqa: E402
import rewards  # noqa: E402
import srs  # noqa: E402
import update_mastery  # noqa: E402


class TestV11DeltaExpansion(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in (".ai_kb", "state", "vault/01-Bloques-Teoricos", "practica", "infografias/conceptos"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Go"\n'
            'technology_slug: "go"\n'
            'focus: "Backend APIs y servicios CLI"\n'
            'target_version: "1.24"\n'
            'source_mode: "books"\n'
            'adapter: "adapters/go.yaml"\n'
            'initial_level: "basic"\n'
            'created_at: "2026-12-01"\n'
            'languages:\n'
            '  student_facing: "es"\n'
            '  technical: "en"\n',
            encoding="utf-8",
        )
        update_mastery.cmd_init(self.root, if_missing=False, force=True)
        error_patterns.cmd_init(self.root, if_missing=False, force=True)
        rewards.cmd_init(self.root, if_missing=False, force=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _read_progress(self) -> dict:
        return json.loads((self.root / "state" / "progreso.json").read_text(encoding="utf-8"))

    def _read_syllabus(self) -> dict:
        return json.loads((self.root / ".ai_kb" / "syllabus.json").read_text(encoding="utf-8"))

    def _write_note(self, rel_path: str, concept_id: str, title: str, mastery: int = 0) -> None:
        note_path = self.root / rel_path
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text(
            "---\n"
            f'concept_id: "{concept_id}"\n'
            f'title: "{title}"\n'
            'level: "basic"\n'
            'status: "in_progress"\n'
            f"mastery: {mastery}\n"
            "book_sources:\n"
            '  - "libro-uno/01-slices.md"\n'
            "last_practiced: null\n"
            "tags:\n"
            '  - "bloque-teorico"\n'
            '  - "nivel/basic"\n'
            "---\n\n"
            f"# {title}\n\nContenido inicial del Libro 1.\n",
            encoding="utf-8",
        )

    def _seed_book1(self) -> None:
        book1 = {
            "schema_version": 1,
            "technology_slug": "go",
            "verified_target_version": "1.24",
            "book_slug": "libro-uno",
            "chapter_file": "01-fundamentos.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "variables-y-tipos",
                    "title_es": "Variables y tipos básicos",
                    "level": "basic",
                    "pedagogical_band": 2,
                    "prerequisites": [],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Declaración, var, := y tipos primitivos",
                    "depth": "basic",
                },
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["isolated", "combined"],
                    "section_hint": "Literales, len y append básico",
                    "depth": "basic",
                },
                {
                    "id": "maps-basico",
                    "title_es": "Maps: claves y valores",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Creación y lectura de maps",
                    "depth": "basic",
                },
            ],
        }
        res = merge_syllabus.merge_syllabus(self.root, input_payload=book1)
        self.assertTrue(res["ok"])

    def _master_concept(
        self,
        cid: str,
        theory_rel: str,
        *,
        hint_level: int = 0,
        create_note: bool = True,
        day: date = date(2026, 12, 1),
    ) -> dict:
        if create_note:
            self._write_note(theory_rel, cid, cid)
        update_mastery.cmd_start_lesson(self.root, concept_id=cid, theory_file=theory_rel, today=day)
        update_mastery.cmd_record_quiz(self.root, concept_id=cid, passed=True, today=day)
        if hint_level >= 1:
            update_mastery.cmd_record_hint(self.root, concept_id=cid, level=hint_level, today=day)
        return update_mastery.cmd_record_review(
            self.root,
            concept_id=cid,
            tests_passed=True,
            senior_passed=True,
            hint_level=hint_level,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day,
        )

    def test_minor_nuance_vs_practical_expansion_and_merge_isolation(self) -> None:
        day1 = date(2026, 12, 1)
        self._seed_book1()
        self._master_concept("variables-y-tipos", "vault/01-Bloques-Teoricos/01-variables-y-tipos.md", day=day1)
        self._master_concept("slices-basico", "vault/01-Bloques-Teoricos/02-slices-basico.md", day=day1)

        # Snapshot progreso.json bytes before merge_syllabus
        prog_path = self.root / "state" / "progreso.json"
        prog_before_minor = prog_path.read_text(encoding="utf-8")

        # 1. Book 2 minor nuance on slices-basico
        minor_draft = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "02-repaso-slices.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Analogía alternativa sobre slices",
                    "depth": "basic",
                    "expansion_type": "minor_nuance",
                    "expansion_subtopics": [],
                }
            ],
        }
        res_minor = merge_syllabus.merge_syllabus(self.root, input_payload=minor_draft)
        self.assertTrue(res_minor["ok"])
        self.assertEqual(res_minor["expanded_concepts"], [])
        self.assertEqual(res_minor["minor_nuance_concepts"], ["slices-basico"])
        self.assertEqual(res_minor["pending_subtopics_by_concept"], {})
        # merge_syllabus MUST NEVER mutate state/progreso.json
        self.assertEqual(prog_path.read_text(encoding="utf-8"), prog_before_minor)

        # sync-expansions after minor nuance leaves 100% untouched
        sync_minor = update_mastery.cmd_sync_expansions(self.root, today=day1)
        self.assertEqual(sync_minor["newly_flagged"], [])
        self.assertEqual(sync_minor["pending_expansions"], [])
        prog_after_minor = self._read_progress()
        self.assertEqual(prog_after_minor["concepts"]["slices-basico"]["mastery_score"], 100)
        self.assertFalse(prog_after_minor["concepts"]["slices-basico"].get("needs_expansion", False))

        # 2. Book 2 practical expansion on slices-basico (plus Book 3 deduplication)
        prog_before_exp = prog_path.read_text(encoding="utf-8")
        exp_draft = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "03-slices-avanzados.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["combined", "debug"],
                    "section_hint": "Slice headers, cap, copy, full slice expressions y memory leaks",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": [
                        "Slice headers (ptr, len, cap)",
                        "copy() y aislamiento del backing array",
                        "Full slice expressions s[i:j:k]",
                        "Memory leaks por subslicing de arrays grandes",
                        "slice headers (ptr, len, cap)",  # duplicate differing only in case
                    ],
                }
            ],
        }
        res_exp = merge_syllabus.merge_syllabus(self.root, input_payload=exp_draft)
        self.assertTrue(res_exp["ok"])
        self.assertEqual(res_exp["expanded_concepts"], ["slices-basico"])
        self.assertEqual(res_exp["minor_nuance_concepts"], [])
        self.assertEqual(len(res_exp["pending_subtopics_by_concept"]["slices-basico"]), 4)
        # Still MUST NOT mutate state/progreso.json
        self.assertEqual(prog_path.read_text(encoding="utf-8"), prog_before_exp)

        syl = self._read_syllabus()
        self.assertEqual(len(syl["concepts"]["slices-basico"]["pending_subtopics"]), 4)

        # Book 3 adds 1 more unique subtopic + 1 accent/case duplicate
        book3_draft = {
            "schema_version": 1,
            "book_slug": "libro-tres",
            "chapter_file": "04-memoria-slices.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["debug"],
                    "section_hint": "nil slice vs empty slice",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": [
                        "Full slice expressions s[i:j:k]",
                        "nil slice vs empty slice en JSON",
                    ],
                }
            ],
        }
        res_b3 = merge_syllabus.merge_syllabus(self.root, input_payload=book3_draft)
        self.assertTrue(res_b3["ok"])
        self.assertEqual(len(res_b3["pending_subtopics_by_concept"]["slices-basico"]), 5)

    def test_safe_floor_80_protects_unlocked_rewards_and_70_score(self) -> None:
        day1 = date(2026, 12, 1)
        self._seed_book1()

        # variables-y-tipos mastered at 100%, slices-basico at 85% (hint 2), maps-basico at 70% (hint 3)
        self._master_concept(
            "variables-y-tipos",
            "vault/01-Bloques-Teoricos/01-variables-y-tipos.md",
            hint_level=0,
            day=day1,
        )
        self._master_concept(
            "slices-basico",
            "vault/01-Bloques-Teoricos/02-slices-basico.md",
            hint_level=2,
            day=day1,
        )
        # maps-basico mastered at 70% WITH NO theory_file on disk to test tolerant frontmatter sync!
        self._master_concept(
            "maps-basico",
            "vault/01-Bloques-Teoricos/03-maps-basico.md",
            hint_level=3,
            create_note=False,
            day=day1,
        )
        update_mastery.cmd_record_feynman(
            self.root,
            concepts=["variables-y-tipos"],
            module_id=None,
            level=None,
            passed=True,
            today=day1,
        )

        # Unlock and mark variables-y-tipos card as compiled in state/rewards.json
        rewards.evaluate_rewards(self.root, today=day1, persist=True)
        card_html = self.root / "infografias" / "conceptos" / "variables-y-tipos.html"
        card_html.write_text("<html>ok</html>\n", encoding="utf-8")
        rew_data = rewards.load_rewards(self.root / "state" / "rewards.json")
        rew_data["cards"]["variables-y-tipos"]["status"] = "compiled"
        rew_data["cards"]["variables-y-tipos"]["html_path"] = "infografias/conceptos/variables-y-tipos.html"
        rew_data["cards"]["variables-y-tipos"]["compiled_at"] = "2026-12-01"
        rewards.save_rewards(self.root, rew_data)

        # Book 2 expands all three mastered concepts
        book2 = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "02-profundizacion.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "variables-y-tipos",
                    "title_es": "Variables y tipos básicos",
                    "level": "basic",
                    "pedagogical_band": 2,
                    "prerequisites": [],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Conversiones explícitas y overflow",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["Overflow de enteros con signo", "Shadowing de variables"],
                },
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["combined"],
                    "section_hint": "Slice headers y copy",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["Slice headers (ptr, len, cap)", "copy()"],
                },
                {
                    "id": "maps-basico",
                    "title_es": "Maps: claves y valores",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["combined"],
                    "section_hint": "Comma-ok idiom y nil maps",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["Comma-ok idiom", "Panic al escribir en nil map"],
                },
            ],
        }
        merge_syllabus.merge_syllabus(self.root, input_payload=book2)

        # Run sync-expansions (must tolerate missing theory_file for maps-basico!)
        sync_res = update_mastery.cmd_sync_expansions(self.root, today=day1)
        self.assertTrue(sync_res["ok"])
        self.assertEqual(len(sync_res["newly_flagged"]), 3)
        self.assertIn("vault/01-Bloques-Teoricos/03-maps-basico.md", sync_res["skipped_missing_notes"])
        self.assertIn("vault/01-Bloques-Teoricos/01-variables-y-tipos.md", sync_res["synced_notes"])

        prog = self._read_progress()
        # 100% -> 80%, 85% -> 80%, 70% stays 70% (NEVER artificially raised to 80!)
        self.assertEqual(prog["concepts"]["variables-y-tipos"]["mastery_score"], 80)
        self.assertEqual(prog["concepts"]["slices-basico"]["mastery_score"], 80)
        self.assertEqual(prog["concepts"]["maps-basico"]["mastery_score"], 70)

        for cid in ("variables-y-tipos", "slices-basico", "maps-basico"):
            self.assertEqual(prog["concepts"][cid]["status"], "mastered")
            self.assertTrue(prog["concepts"][cid]["needs_expansion"])
            self.assertIn(cid, prog["unlocked_concepts"])
        self.assertTrue(prog["concepts"]["variables-y-tipos"]["feynman_passed"])

        # Frontmatter of existing note synced to mastery: 80 while staying mastered
        note_text = (self.root / "vault/01-Bloques-Teoricos/01-variables-y-tipos.md").read_text(encoding="utf-8")
        self.assertIn('status: "mastered"', note_text)
        self.assertIn("mastery: 80", note_text)

        # Re-evaluating rewards MUST preserve already-compiled card (never delete or downgrade to draft_locked)
        rewards.evaluate_rewards(self.root, today=day1, persist=True)
        rew_after = rewards.load_rewards(self.root / "state" / "rewards.json")
        self.assertEqual(rew_after["cards"]["variables-y-tipos"]["status"], "compiled")

        # Repeated recalculate & SRS review must respect the 80% cap while needs_expansion is True
        update_mastery.cmd_recalculate(self.root, today=day1)
        self.assertEqual(self._read_progress()["concepts"]["variables-y-tipos"]["mastery_score"], 80)
        self.assertEqual(self._read_progress()["concepts"]["maps-basico"]["mastery_score"], 70)

        srs_res = srs.cmd_review(
            self.root,
            concept_id="variables-y-tipos",
            quality=5,
            hint_level=None,
            force_interval_one=False,
            today=date(2026, 12, 2),
        )
        self.assertEqual(srs_res["mastery_score"], 80)
        self.assertFalse(srs_res["mastery_recovered"])

    def test_delta_selection_closure_and_recovery_preservation_across_recalculates(self) -> None:
        day1 = date(2026, 12, 1)
        day2 = date(2026, 12, 2)
        self._seed_book1()

        # Master variables-y-tipos (hint 0 -> 100%), slices-basico (hint 2 -> 85%), maps-basico (hint 3 -> 70%)
        self._master_concept("variables-y-tipos", "vault/01-Bloques-Teoricos/01-variables-y-tipos.md", hint_level=0, day=day1)
        self._master_concept("slices-basico", "vault/01-Bloques-Teoricos/02-slices-basico.md", hint_level=2, day=day1)
        self._master_concept("maps-basico", "vault/01-Bloques-Teoricos/03-maps-basico.md", hint_level=3, day=day1)

        # Add a 4th unmastered concept + expand all 3 mastered concepts
        book2 = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "02-delta.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "variables-y-tipos",
                    "title_es": "Variables y tipos básicos",
                    "level": "basic",
                    "pedagogical_band": 2,
                    "prerequisites": [],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Shadowing",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["Shadowing de variables"],
                },
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["combined"],
                    "section_hint": "copy y full slice expressions",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["copy()", "Full slice expressions s[i:j:k]"],
                },
                {
                    "id": "maps-basico",
                    "title_es": "Maps: claves y valores",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["combined"],
                    "section_hint": "Comma-ok y delete",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["Comma-ok idiom", "delete() seguro"],
                },
                {
                    "id": "structs-basico",
                    "title_es": "Structs básicos",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Definición e inicialización de structs",
                    "depth": "basic",
                },
            ],
        }
        merge_syllabus.merge_syllabus(self.root, input_payload=book2)
        update_mastery.cmd_sync_expansions(self.root, today=day1)

        # Clear active_concept to test select-next interleaving with new concept vs pending expansions
        sel_default = update_mastery.cmd_select_next(self.root)
        self.assertTrue(sel_default["has_pending_expansions"])
        self.assertEqual(len(sel_default["pending_expansions"]), 3)
        # Since active_concept was maps-basico (which now has needs_expansion=True), select-next resumes it!
        self.assertEqual(sel_default["selection_mode"], "resume_expansion")
        self.assertEqual(sel_default["concept_id"], "maps-basico")
        self.assertTrue(sel_default["is_expansion"])

        # Explicit selection of another expansion
        sel_slices = update_mastery.cmd_select_next(self.root, expansion_concept="slices-basico")
        self.assertEqual(sel_slices["selection_mode"], "selected_expansion")
        self.assertEqual(sel_slices["concept_id"], "slices-basico")
        self.assertEqual(sel_slices["pending_subtopics"], ["copy()", "Full slice expressions s[i:j:k]"])

        # Failed delta review keeps expansion open at 80%
        fail_rev = update_mastery.cmd_record_review(
            self.root,
            concept_id="variables-y-tipos",
            tests_passed=False,
            senior_passed=False,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        self.assertFalse(fail_rev["expansion_completed"])
        self.assertTrue(fail_rev["needs_expansion"])
        self.assertEqual(fail_rev["mastery_score"], 80)

        # 1) Standard closure: variables-y-tipos (prior hint 0, 80%) closes with hint 0 -> 100%
        ok_var = update_mastery.cmd_record_review(
            self.root,
            concept_id="variables-y-tipos",
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        self.assertTrue(ok_var["expansion_completed"])
        self.assertFalse(ok_var["needs_expansion"])
        self.assertEqual(ok_var["pending_subtopics"], [])
        self.assertEqual(ok_var["completed_subtopics"], ["Shadowing de variables"])
        self.assertTrue(ok_var["syllabus_synced"])
        self.assertTrue(ok_var["card_recompile_recommended"])
        self.assertEqual(ok_var["mastery_score"], 100)
        self.assertEqual(self._read_syllabus()["concepts"]["variables-y-tipos"]["pending_subtopics"], [])

        # 2) Precision #1 case A: slices-basico (prior max_hint_level_used=2 -> 85% -> 80%)
        # closes delta with hint_level=1 -> recovers to 95% AND survives recalculate + sync-expansions!
        ok_slices = update_mastery.cmd_record_review(
            self.root,
            concept_id="slices-basico",
            tests_passed=True,
            senior_passed=True,
            hint_level=1,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        self.assertTrue(ok_slices["expansion_completed"])
        self.assertEqual(ok_slices["mastery_score"], 95)

        # 3) Precision #1 case B: maps-basico (prior max_hint_level_used=3 -> 70%)
        # closes delta with hint_level=0 -> recovers to 100% AND survives recalculate + sync-expansions!
        ok_maps = update_mastery.cmd_record_review(
            self.root,
            concept_id="maps-basico",
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        self.assertTrue(ok_maps["expansion_completed"])
        self.assertEqual(ok_maps["mastery_score"], 100)

        # Subsequent recalculate and sync-expansions MUST preserve 100%, 95%, 100% and never re-flag
        update_mastery.cmd_recalculate(self.root, today=day2)
        sync_after = update_mastery.cmd_sync_expansions(self.root, today=day2)
        self.assertEqual(sync_after["newly_flagged"], [])
        self.assertEqual(sync_after["pending_expansions"], [])

        prog_final = self._read_progress()
        self.assertEqual(prog_final["concepts"]["variables-y-tipos"]["mastery_score"], 100)
        self.assertEqual(prog_final["concepts"]["slices-basico"]["mastery_score"], 95)
        self.assertEqual(prog_final["concepts"]["maps-basico"]["mastery_score"], 100)
        for cid in ("variables-y-tipos", "slices-basico", "maps-basico"):
            self.assertFalse(prog_final["concepts"][cid]["needs_expansion"])
            self.assertEqual(prog_final["concepts"][cid]["pending_subtopics"], [])
            self.assertEqual(self._read_syllabus()["concepts"][cid]["pending_subtopics"], [])

        # Next select-next now picks structs-basico cleanly
        sel_new = update_mastery.cmd_select_next(self.root)
        self.assertEqual(sel_new["selection_mode"], "new_concept")
        self.assertEqual(sel_new["concept_id"], "structs-basico")
        self.assertFalse(sel_new["has_pending_expansions"])

    def test_unmastered_concept_premerged_subtopics_do_not_trigger_expansion(self) -> None:
        day1 = date(2026, 12, 1)
        self._seed_book1()
        # Book 2 adds practical_expansion to slices-basico BEFORE student masters it
        book2 = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "02-slices-extra.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "copy y cap",
                    "depth": "basic",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["copy() y cap()"],
                }
            ],
        }
        merge_syllabus.merge_syllabus(self.root, input_payload=book2)
        sync_before = update_mastery.cmd_sync_expansions(self.root, today=day1)
        self.assertEqual(sync_before["newly_flagged"], [])

        # Student now masters slices-basico for the first time (studied full merged sheet)
        self._master_concept("variables-y-tipos", "vault/01-Bloques-Teoricos/01-variables-y-tipos.md", day=day1)
        rev = self._master_concept("slices-basico", "vault/01-Bloques-Teoricos/02-slices-basico.md", day=day1)
        self.assertEqual(rev["mastery_score"], 100)
        self.assertEqual(self._read_syllabus()["concepts"]["slices-basico"]["pending_subtopics"], [])

        # Later sync-expansions must NOT falsely drop slices-basico to 80%
        sync_after = update_mastery.cmd_sync_expansions(self.root, today=day1)
        self.assertEqual(sync_after["newly_flagged"], [])
        self.assertEqual(self._read_progress()["concepts"]["slices-basico"]["mastery_score"], 100)

    def test_select_next_expansion_only_when_all_mastered_and_dni_dashboard_canvas_views(self) -> None:
        day1 = date(2026, 12, 1)
        self._seed_book1()
        self._master_concept("variables-y-tipos", "vault/01-Bloques-Teoricos/01-variables-y-tipos.md", day=day1)
        self._master_concept("slices-basico", "vault/01-Bloques-Teoricos/02-slices-basico.md", day=day1)
        self._master_concept("maps-basico", "vault/01-Bloques-Teoricos/03-maps-basico.md", day=day1)

        # With 0 expansions: DNI card has exact 68 columns and no Expansión line
        snap_clean = render_card.build_snapshot(self.root, day1)
        dni_clean = render_card.render_dni_card(snap_clean)
        for line in dni_clean.splitlines():
            self.assertEqual(len(line), render_card.CARD_WIDTH)
        self.assertNotIn("Expansión  :", dni_clean)

        # Trigger practical expansion on slices-basico
        exp_draft = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "03-slices-deep.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos y colecciones",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "level": "basic",
                    "pedagogical_band": 4,
                    "prerequisites": ["variables-y-tipos"],
                    "recommended_practice_types": ["combined"],
                    "section_hint": "Slice headers y full slice expressions",
                    "depth": "intermediate",
                    "expansion_type": "practical_expansion",
                    "expansion_subtopics": ["Slice headers", "Full slice expressions s[i:j:k]"],
                }
            ],
        }
        merge_syllabus.merge_syllabus(self.root, input_payload=exp_draft)
        update_mastery.cmd_sync_expansions(self.root, today=day1)

        # select-next sees all_concepts_mastered=True + expansion_only for slices-basico
        sel = update_mastery.cmd_select_next(self.root)
        self.assertTrue(sel["all_concepts_mastered"])
        self.assertTrue(sel["has_pending_expansions"])
        self.assertEqual(sel["selection_mode"], "expansion_only")
        self.assertEqual(sel["concept_id"], "slices-basico")
        self.assertTrue(sel["is_expansion"])

        # DNI card stays exact 68 columns and displays Expansión line
        snap_exp = render_card.build_snapshot(self.root, day1)
        dni_exp = render_card.render_dni_card(snap_exp)
        for line in dni_exp.splitlines():
            self.assertEqual(len(line), render_card.CARD_WIDTH)
        self.assertIn("Expansión  :", dni_exp)
        self.assertIn("slices-basico", dni_exp)

        # Dashboard renders delta table and marker
        dash_md = render_card.render_dashboard_markdown(snap_exp)
        self.assertIn("pending_expansions_count: 1", dash_md)
        self.assertIn("## Expansiones delta pendientes (multi-libro)", dash_md)
        self.assertIn("Full slice expressions s[i:j:k]", dash_md)
        self.assertIn("Δ +2", dash_md)

        # Canvas reflects delta marker cleanly without breaking JSON Canvas 1.0 structure
        canvas_data, counts = build_canvas.build_canvas_data(self.root, today=day1)
        self.assertEqual(counts["mastered"], 3)
        slices_node = next(n for n in canvas_data["nodes"] if n["id"] == "concept-slices-basico")
        self.assertIn("80% · Δ +2", slices_node["text"])

    def test_strict_v10_backward_compatibility_without_new_fields(self) -> None:
        day1 = date(2026, 12, 1)
        # Pure v1.0 syllabus.json (no pedagogical_band, no pending_subtopics)
        v10_syllabus = {
            "schema_version": 1,
            "technology_slug": "go",
            "verified_target_version": "1.24",
            "modules": [
                {
                    "id": "mod-01-fundamentos",
                    "order": 1,
                    "title": "Fundamentos",
                    "level": "basic",
                    "concept_ids": ["go-toolchain", "variables-y-tipos"],
                }
            ],
            "concepts": {
                "go-toolchain": {
                    "id": "go-toolchain",
                    "title": "Entorno Go",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 1,
                    "prerequisites": [],
                    "kb_file": ".ai_kb/conceptos/go-toolchain.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [{"book": "learning-go", "chapter": "01-entorno.md", "depth": "basic", "section_hint": "1.1"}],
                    "context7_errata": [],
                },
                "variables-y-tipos": {
                    "id": "variables-y-tipos",
                    "title": "Variables y tipos",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 2,
                    "prerequisites": ["go-toolchain"],
                    "kb_file": ".ai_kb/conceptos/variables-y-tipos.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [{"book": "learning-go", "chapter": "02-tipos.md", "depth": "basic", "section_hint": "2.1"}],
                    "context7_errata": [],
                },
            },
        }
        (self.root / ".ai_kb" / "syllabus.json").write_text(
            json.dumps(v10_syllabus, indent=2), encoding="utf-8"
        )

        # Pure v1.0 progreso.json (no needs_expansion, no pending_subtopics)
        v10_progress = {
            "schema_version": 1,
            "current_level": "basic",
            "active_concept": "go-toolchain",
            "unlocked_concepts": ["go-toolchain"],
            "streak": {"current_days": 2, "best_days": 2, "last_study_date": "2026-12-01"},
            "concepts": {
                "go-toolchain": {
                    "status": "mastered",
                    "theory_file": "vault/01-Bloques-Teoricos/01-go-toolchain.md",
                    "written_quiz_passed": True,
                    "exercises_passed": 1,
                    "senior_review_passed": True,
                    "feynman_passed": False,
                    "max_hint_level_used": 0,
                    "mastery_score": 100,
                    "last_practiced": "2026-12-01",
                    "srs": {
                        "interval_days": 1,
                        "ease_factor": 2.6,
                        "repetitions": 1,
                        "next_review_date": "2026-12-02",
                    },
                }
            },
            "projects": [],
            "daily_session": {
                "date": "2026-12-01",
                "concepts_practiced": ["go-toolchain"],
                "concepts_mastered_today": ["go-toolchain"],
                "exercises_completed_today": 1,
                "summary_es": "Entorno listo.",
                "next_step_es": "Avanzar a variables.",
            },
        }
        (self.root / "state" / "progreso.json").write_text(
            json.dumps(v10_progress, indent=2), encoding="utf-8"
        )

        # Validate every script works seamlessly on v1.0 files
        self.assertTrue(merge_syllabus.validate_syllabus(v10_syllabus)["valid"])
        sync_res = update_mastery.cmd_sync_expansions(self.root, today=day1)
        self.assertTrue(sync_res["ok"])
        self.assertEqual(sync_res["newly_flagged"], [])
        self.assertEqual(sync_res["pending_expansions"], [])

        sel_res = update_mastery.cmd_select_next(self.root)
        self.assertEqual(sel_res["concept_id"], "variables-y-tipos")
        self.assertFalse(sel_res["has_pending_expansions"])

        recalc_res = update_mastery.cmd_recalculate(self.root, today=day1)
        self.assertTrue(recalc_res["ok"])
        self.assertEqual(self._read_progress()["concepts"]["go-toolchain"]["mastery_score"], 100)

        due_res = srs.cmd_due(self.root, today=day1, limit=None)
        self.assertTrue(due_res["ok"])

        rew_res = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        self.assertIn("go-toolchain", rew_res["deltas"]["newly_unlocked_cards"])

        snap = render_card.build_snapshot(self.root, day1)
        dni = render_card.render_dni_card(snap)
        for line in dni.splitlines():
            self.assertEqual(len(line), render_card.CARD_WIDTH)
        dash = render_card.render_dashboard_markdown(snap)
        self.assertNotIn("## Expansiones delta pendientes", dash)
        canvas_data, counts = build_canvas.build_canvas_data(self.root, today=day1)
        self.assertEqual(counts["concepts"], 2)

        # CLI parser smoke check (catches unescaped '%' in argparse help strings on Python 3.14+)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = update_mastery.main(["--repo-root", str(self.root), "sync-expansions", "--date", "2026-12-01", "--json"])
        self.assertEqual(rc, 0)
        cli_out = json.loads(buf.getvalue())
        self.assertTrue(cli_out["ok"])
        self.assertEqual(cli_out["action"], "sync-expansions")


if __name__ == "__main__":
    unittest.main()
