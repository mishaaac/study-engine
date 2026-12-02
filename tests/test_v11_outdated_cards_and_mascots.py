"""Unit tests for v1.1 Bloque 4:
1. Outdated HTML concept cards detection on multi-book merges / delta expansions,
   deterministic syllabus fingerprinting, v1.0 rewards.json backward compatibility,
   DNI 68-col / Dashboard / Album rendering, and 1-step recompilation cleanup.
2. Multi-format mascot technical support (.webp -> .png -> .svg), pure-stdlib
   magic-byte validation, install-mascot --source-dir (case-insensitive collision
   rejection + multi-format coexistence + SVG fallback preservation + CREDITS.md),
   and doctor.py / validate_repo.py auditing.
"""

from __future__ import annotations

import json
import shutil
import struct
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
import merge_syllabus  # noqa: E402
import render_card  # noqa: E402
import render_infographic  # noqa: E402
import rewards  # noqa: E402
import update_mastery  # noqa: E402
import validate_repo  # noqa: E402


def _make_minimal_png(width: int = 200, height: int = 200) -> bytes:
    """Build minimal valid PNG bytes (signature + IHDR + IEND) in pure stdlib."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    ihdr_chunk = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"
    iend_chunk = struct.pack(">I", 0) + b"IEND" + b"\x00\x00\x00\x00"
    return sig + ihdr_chunk + iend_chunk


def _make_minimal_webp_vp8x(width: int = 200, height: int = 200) -> bytes:
    """Build minimal valid WebP (VP8X) bytes in pure stdlib."""
    flags_and_reserved = b"\x10\x00\x00\x00"  # alpha flag
    w_bytes = (width - 1).to_bytes(3, "little")
    h_bytes = (height - 1).to_bytes(3, "little")
    vp8x_payload = flags_and_reserved + w_bytes + h_bytes
    vp8x_chunk = b"VP8X" + struct.pack("<I", len(vp8x_payload)) + vp8x_payload
    riff_payload = b"WEBP" + vp8x_chunk
    return b"RIFF" + struct.pack("<I", len(riff_payload)) + riff_payload


def _make_minimal_webp_vp8l(width: int = 320, height: int = 200) -> bytes:
    """Build minimal valid WebP (VP8L lossless) bytes in pure stdlib."""
    bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14)
    vp8l_payload = b"\x2f" + bits.to_bytes(4, "little") + b"\x00"
    vp8l_chunk = b"VP8L" + struct.pack("<I", len(vp8l_payload)) + vp8l_payload
    riff_payload = b"WEBP" + vp8l_chunk
    return b"RIFF" + struct.pack("<I", len(riff_payload)) + riff_payload


SAFE_TEST_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 220" role="img" aria-label="Test">'
    "<title>Test Mascot</title>"
    '<rect x="10" y="10" width="200" height="200" rx="24" fill="#181825" stroke="#fab387" stroke-width="3"/>'
    "</svg>\n"
)


class TestV11OutdatedCards(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in (".ai_kb", "state", "vault/01-Bloques-Teoricos", "practica"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO_ROOT / "infografias", self.root / "infografias")
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Go"\n'
            'technology_slug: "go"\n'
            'focus: "Backend APIs"\n'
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

    def _seed_book1(self) -> None:
        book1 = {
            "schema_version": 1,
            "technology_slug": "go",
            "verified_target_version": "1.24",
            "book_slug": "libro-uno",
            "chapter_file": "01-fundamentos.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos",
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
                    "section_hint": "Declaración var y :=",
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
            ],
            "context7_errata_by_concept": {
                "slices-basico": [
                    {
                        "checked_at": "2026-12-01",
                        "target_version": "1.24",
                        "note": "Usar el paquete estándar slices para búsquedas.",
                    }
                ]
            },
        }
        res = merge_syllabus.merge_syllabus(self.root, input_payload=book1)
        self.assertTrue(res["ok"])

    def _master(self, cid: str, day: date) -> None:
        theory_rel = f"vault/01-Bloques-Teoricos/01-{cid}.md"
        (self.root / theory_rel).write_text(
            "---\n"
            f'concept_id: "{cid}"\n'
            f'title: "{cid}"\n'
            'level: "basic"\n'
            'status: "in_progress"\n'
            "mastery: 0\n"
            "---\n\n# Nota\n",
            encoding="utf-8",
        )
        update_mastery.cmd_start_lesson(self.root, concept_id=cid, theory_file=theory_rel, today=day)
        update_mastery.cmd_record_quiz(self.root, concept_id=cid, passed=True, today=day)
        update_mastery.cmd_record_review(
            self.root,
            concept_id=cid,
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day,
        )

    def _compile_card(self, cid: str, day: date) -> dict:
        spec = {
            "concept_id": cid,
            "tagline_es": f"Resumen de {cid}",
            "mental_model_es": f"Modelo mental claro para {cid}.",
            "mascot_pose": "professor",
            "key_points": [
                {"title_es": "Idea clave", "detail_es": "Detalle práctico esencial."}
            ],
            "code_example": {"language": "go", "title_es": "Ejemplo", "snippet": "x := 1"},
        }
        return render_infographic.cmd_render_concept(
            self.root, spec=spec, today=day, rebuild_index=True
        )

    def test_fingerprint_ignores_volatile_fields_and_ordering(self) -> None:
        c1 = {
            "id": "slices-basico",
            "order": 1,
            "module_id": "mod-a",
            "pedagogical_band": 4,
            "prerequisites": ["a"],
            "sources": [
                {"book": "b2", "chapter": "02.md", "depth": "intermediate", "section_hint": "Cap  y   copy"},
                {"book": "b1", "chapter": "01.md", "depth": "basic", "section_hint": "Append"},
            ],
            "context7_errata": [
                {"checked_at": "2026-11-01", "target_version": "1.24", "note": "Usa paquete slices."},
            ],
            "pending_subtopics": [],
        }
        c2 = {
            "id": "slices-basico",
            "order": 99,
            "module_id": "mod-z",
            "pedagogical_band": 5,
            "prerequisites": ["a", "b"],
            "sources": [
                {"book": "b1", "chapter": "01.md", "depth": "basic", "section_hint": "Append"},
                {"book": "b2", "chapter": "02.md", "depth": "intermediate", "section_hint": "Cap y copy"},
            ],
            "context7_errata": [
                {"checked_at": "2026-12-15", "target_version": "1.24", "note": "Usa paquete slices."},
            ],
            "pending_subtopics": [],
        }
        fp1 = rewards.compute_concept_syllabus_fingerprint(c1)
        fp2 = rewards.compute_concept_syllabus_fingerprint(c2)
        self.assertEqual(fp1, fp2)
        self.assertEqual(fp1[0], 2)
        self.assertEqual(len(fp1[1]), 16)

    def test_multi_book_outdated_lifecycle_index_dni_dashboard_and_recompile(self) -> None:
        day1 = date(2026, 12, 1)
        day2 = date(2026, 12, 2)
        self._seed_book1()
        self._master("variables-y-tipos", day1)
        self._master("slices-basico", day1)

        # Compile both cards with Book 1
        c_var = self._compile_card("variables-y-tipos", day1)
        c_sli = self._compile_card("slices-basico", day1)
        self.assertFalse(c_var["was_outdated"])
        self.assertEqual(c_var["sources_count"], 1)
        self.assertEqual(c_sli["sources_count"], 1)
        self.assertTrue(c_sli["syllabus_hash"])

        sync_clean = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        self.assertEqual(sync_clean["summary"]["cards_outdated"], 0)
        self.assertEqual(sync_clean["outdated_cards"], [])

        # Book 2: minor_nuance on variables-y-tipos, practical_expansion on slices-basico
        book2 = {
            "schema_version": 1,
            "book_slug": "libro-dos",
            "chapter_file": "02-profundizacion.md",
            "suggested_module": {
                "id": "mod-01-fundamentos",
                "title_es": "Fundamentos",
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
                    "section_hint": "Matiz de constantes sin tipo",
                    "depth": "basic",
                    "expansion_type": "minor_nuance",
                },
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
                    "expansion_subtopics": ["Full slice expressions a[low:high:max]", "Backing array aliasing"],
                },
            ],
        }
        merge_syllabus.merge_syllabus(self.root, input_payload=book2)
        update_mastery.cmd_sync_expansions(self.root, today=day2)

        # Sync rewards: BOTH cards stay compiled and are flagged outdated!
        sync_out = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertEqual(sync_out["summary"]["cards_compiled"], 2)
        self.assertEqual(sync_out["summary"]["cards_outdated"], 2)
        self.assertEqual(
            sync_out["summary"]["outdated_card_ids"],
            ["slices-basico", "variables-y-tipos"],
        )
        self.assertEqual(
            sorted(sync_out["deltas"]["newly_outdated_cards"]),
            ["slices-basico", "variables-y-tipos"],
        )
        self.assertEqual(len(sync_out["outdated_cards"]), 2)
        self.assertEqual(sync_out["rewards"]["cards"]["slices-basico"]["status"], "compiled")
        self.assertEqual(sync_out["rewards"]["cards"]["slices-basico"]["mastery_score"], 80)
        self.assertTrue(sync_out["rewards"]["cards"]["slices-basico"]["outdated"])
        self.assertTrue(sync_out["rewards"]["cards"]["variables-y-tipos"]["outdated"])

        # Album index reflects outdated badge & keeps link intact
        render_infographic.cmd_render_index(self.root, today=day2)
        idx_html = (self.root / "infografias" / "index.html").read_text(encoding="utf-8")
        self.assertIn("album-card--outdated", idx_html)
        self.assertIn("Desactualizada · Recompilar", idx_html)
        self.assertIn("2 desactualizada(s)", idx_html)
        self.assertIn('href="conceptos/slices-basico.html"', idx_html)

        # DNI card stays STRICTLY 68 columns and shows outdated summary + Recompilar line
        snap = render_card.build_snapshot(self.root, day2)
        dni = render_card.render_dni_card(snap)
        for line in dni.splitlines():
            self.assertEqual(len(line), render_card.CARD_WIDTH, f"Línea fuera de 68 cols: {line!r}")
        self.assertIn("2 desact.", dni)
        self.assertIn("Recompilar :", dni)
        self.assertIn("slices-basico", dni)

        dash = render_card.render_dashboard_markdown(snap)
        self.assertIn("cards_outdated: 2", dash)
        self.assertIn("desactualizada", dash)

        # Close delta expansion on slices-basico -> mastery restores to 100, card STILL outdated until recompiled!
        update_mastery.cmd_record_review(
            self.root,
            concept_id="slices-basico",
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        sync_after_delta = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertTrue(sync_after_delta["rewards"]["cards"]["slices-basico"]["outdated"])
        self.assertEqual(sync_after_delta["rewards"]["cards"]["slices-basico"]["mastery_score"], 100)
        self.assertIn("1 → 2", sync_after_delta["rewards"]["cards"]["slices-basico"]["outdated_reason_es"])

        # Recompile slices-basico -> clears outdated flag and updates sources_count=2
        recomp = self._compile_card("slices-basico", day2)
        self.assertTrue(recomp["was_outdated"])
        self.assertEqual(recomp["sources_count"], 2)

        rew_after = rewards.load_rewards(self.root / "state" / "rewards.json")
        self.assertFalse(rew_after["cards"]["slices-basico"]["outdated"])
        self.assertEqual(rew_after["cards"]["slices-basico"]["sources_count"], 2)
        self.assertEqual(rew_after["cards"]["slices-basico"]["outdated_reason_es"], "")
        self.assertTrue(rew_after["cards"]["variables-y-tipos"]["outdated"])

        # Re-sync remains clean for slices-basico
        sync_final = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertEqual(sync_final["summary"]["cards_outdated"], 1)
        self.assertEqual(sync_final["summary"]["outdated_card_ids"], ["variables-y-tipos"])

    def test_v10_legacy_rewards_backward_compatibility(self) -> None:
        day1 = date(2026, 12, 1)
        day2 = date(2026, 12, 2)
        self._seed_book1()
        self._master("variables-y-tipos", day1)
        self._master("slices-basico", day1)

        # Write a strict v1.0 rewards.json (NO sources_count, NO syllabus_hash, NO outdated keys)
        for cid in ("variables-y-tipos", "slices-basico"):
            p = self.root / "infografias" / "conceptos" / f"{cid}.html"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("<html>v1.0 card</html>\n", encoding="utf-8")

        v10_rewards = {
            "schema_version": 1,
            "updated_at": "2026-12-01",
            "cards": {
                "variables-y-tipos": {
                    "concept_id": "variables-y-tipos",
                    "title_es": "Variables y tipos básicos",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "status": "compiled",
                    "mastery_score": 100,
                    "unlocked_at": "2026-12-01",
                    "compiled_at": "2026-12-01",
                    "html_path": "infografias/conceptos/variables-y-tipos.html",
                    "mascot_pose": "professor",
                    "layout_mode": "compact",
                },
                "slices-basico": {
                    "concept_id": "slices-basico",
                    "title_es": "Slices: uso básico y append",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "status": "compiled",
                    "mastery_score": 100,
                    "unlocked_at": "2026-12-01",
                    "compiled_at": "2026-12-01",
                    "html_path": "infografias/conceptos/slices-basico.html",
                    "mascot_pose": "pointer",
                    "layout_mode": "bento",
                },
            },
            "boss_fights": {},
            "secret_rooms": {},
            "level_dossiers": {},
            "interviews": {},
        }
        (self.root / "state" / "rewards.json").write_text(
            json.dumps(v10_rewards, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        # Simulate pending expansion ONLY on slices-basico before first v1.1 sync
        syl_path = self.root / ".ai_kb" / "syllabus.json"
        syl = json.loads(syl_path.read_text(encoding="utf-8"))
        syl["concepts"]["slices-basico"]["pending_subtopics"] = ["Slice headers"]
        syl_path.write_text(json.dumps(syl, ensure_ascii=False, indent=2), encoding="utf-8")
        update_mastery.cmd_sync_expansions(self.root, today=day1)

        # First v1.1 sync:
        # - variables-y-tipos (clean v1.0 card): anchors baseline -> outdated=False (ZERO false positive!)
        # - slices-basico (v1.0 card with active expansion): stays compiled & marked outdated=True
        sync1 = rewards.evaluate_rewards(self.root, today=day1, persist=True)
        var_card = sync1["rewards"]["cards"]["variables-y-tipos"]
        sli_card = sync1["rewards"]["cards"]["slices-basico"]
        self.assertEqual(var_card["status"], "compiled")
        self.assertFalse(var_card["outdated"])
        self.assertEqual(var_card["sources_count"], 1)
        self.assertTrue(var_card["syllabus_hash"])

        self.assertEqual(sli_card["status"], "compiled")
        self.assertTrue(sli_card["outdated"])

        # Closing delta expansion on legacy slices-basico MUST keep outdated=True until actually recompiled
        update_mastery.cmd_record_review(
            self.root,
            concept_id="slices-basico",
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day2,
        )
        sync2 = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertTrue(sync2["rewards"]["cards"]["slices-basico"]["outdated"])
        self.assertFalse(sync2["rewards"]["cards"]["variables-y-tipos"]["outdated"])

        # Recompiling slices-basico clears outdated and anchors new hash
        self._compile_card("slices-basico", day2)
        sync3 = rewards.evaluate_rewards(self.root, today=day2, persist=True)
        self.assertFalse(sync3["rewards"]["cards"]["slices-basico"]["outdated"])

        # Schema validator rejects bad optional field types
        bad_rew = rewards.load_rewards(self.root / "state" / "rewards.json")
        bad_rew["cards"]["variables-y-tipos"]["sources_count"] = True
        with self.assertRaises(rewards.RewardsError):
            rewards.validate_rewards_schema(bad_rew)


class TestV11MultiFormatMascots(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in (".ai_kb", "state", "vault", "practica", "examples", "docs", "adapters", "scripts", ".agents"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO_ROOT / "infografias", self.root / "infografias")
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Go"\n'
            'technology_slug: "go"\n'
            'focus: "Backend"\n'
            'target_version: "1.24"\n'
            'source_mode: "official_only"\n'
            'adapter: ""\n'
            'initial_level: "basic"\n'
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

    def test_magic_bytes_parsers_and_priority_resolution(self) -> None:
        # Pure stdlib magic-byte inspection
        self.assertEqual(doctor.inspect_png_bytes(_make_minimal_png(256, 128)), (256, 128))
        self.assertIsNone(doctor.inspect_png_bytes(b"not a png at all"))
        self.assertEqual(doctor.inspect_webp_bytes(_make_minimal_webp_vp8x(400, 200)), (400, 200))
        self.assertEqual(doctor.inspect_webp_bytes(_make_minimal_webp_vp8l(320, 200)), (320, 200))
        self.assertIsNone(doctor.inspect_webp_bytes(b"RIFF\x10\x00\x00\x00WAVEfmt "))
        self.assertIsNone(doctor.inspect_webp_bytes(b"RIFF\xff\x00\x00\x00WEBPVP8Xtruncated"))

        # Priority: .webp > .png > .svg
        go_dir = self.root / "infografias" / "assets" / "mascots" / "go"
        # Initially only .svg exists
        href_svg, pose_svg = render_infographic.resolve_mascot_rel_path(
            self.root, "go", "professor", prefix="../"
        )
        self.assertEqual(href_svg, "../assets/mascots/go/professor.svg")
        self.assertEqual(pose_svg, "professor")

        # Add .png -> .png beats .svg
        (go_dir / "professor.png").write_bytes(_make_minimal_png(220, 220))
        href_png, _ = render_infographic.resolve_mascot_rel_path(
            self.root, "go", "professor", prefix="../"
        )
        self.assertEqual(href_png, "../assets/mascots/go/professor.png")
        self.assertFalse(render_infographic._is_wide_mascot(self.root, href_png, "professor"))

        # Add wide .webp -> .webp beats .png and .svg, and detects wide aspect ratio
        (go_dir / "professor.webp").write_bytes(_make_minimal_webp_vp8x(400, 200))
        href_webp, _ = render_infographic.resolve_mascot_rel_path(
            self.root, "go", "professor", prefix="../"
        )
        self.assertEqual(href_webp, "../assets/mascots/go/professor.webp")
        self.assertTrue(render_infographic._is_wide_mascot(self.root, href_webp, "professor"))

        # Poses without raster still fall back to .svg cleanly
        href_warn, _ = render_infographic.resolve_mascot_rel_path(
            self.root, "go", "warning", prefix="../"
        )
        self.assertEqual(href_warn, "../assets/mascots/go/warning.svg")

    def test_install_mascot_source_dir_validation_coexistence_fallback_and_credits(self) -> None:
        src = Path(self.tmp.name) / "src_pack"
        src.mkdir()

        # 1. Mixed valid pack with coexistence of professor.webp + professor.svg!
        (src / "professor.webp").write_bytes(_make_minimal_webp_vp8x(240, 240))
        (src / "professor.svg").write_text(SAFE_TEST_SVG, encoding="utf-8")
        (src / "pointer.png").write_bytes(_make_minimal_png(220, 220))
        (src / "warning.webp").write_bytes(_make_minimal_webp_vp8l(220, 220))
        (src / "celebrate.svg").write_text(SAFE_TEST_SVG, encoding="utf-8")

        # Refuses generic slug
        with self.assertRaises(render_infographic.InfographicError) as ctx_gen:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="generic", source_dir=src, force=True
            )
        self.assertEqual(ctx_gen.exception.code, "reserved_mascot_slug")

        # Installs clean custom pack 'rust' via CLI main + CREDITS.md flags
        code = render_infographic.main(
            [
                "--repo-root",
                str(self.root),
                "install-mascot",
                "--slug",
                "rust",
                "--source-dir",
                str(src),
                "--credits-author",
                "Autor de Prueba",
                "--credits-license",
                "CC BY 4.0",
                "--credits-source",
                "https://example.org/rust-mascot",
                "--json",
            ]
        )
        self.assertEqual(code, 0)

        rust_dir = self.root / "infografias" / "assets" / "mascots" / "rust"
        self.assertEqual(
            sorted(p.name for p in rust_dir.iterdir()),
            ["celebrate.svg", "pointer.png", "professor.svg", "professor.webp", "warning.webp"],
        )
        # Coexisting professor.webp + professor.svg resolves deterministically to .webp!
        href_rust, _ = render_infographic.resolve_mascot_rel_path(
            self.root, "rust", "professor", prefix="../"
        )
        self.assertEqual(href_rust, "../assets/mascots/rust/professor.webp")

        credits_txt = (self.root / "infografias" / "assets" / "mascots" / "CREDITS.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Autor de Prueba", credits_txt)
        self.assertIn("CC BY 4.0", credits_txt)

        # Updating existing 'go' pack with --force preserves all 6 bundled .svg fallbacks!
        with self.assertRaises(render_infographic.InfographicError) as ctx_exists:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="go", source_dir=src, force=False
            )
        self.assertEqual(ctx_exists.exception.code, "mascot_pack_exists")

        go_res = render_infographic.cmd_install_mascot_from_dir(
            self.root,
            slug="go",
            source_dir=src,
            force=True,
            credits_author="Renee French",
            credits_license="CC BY 4.0",
        )
        self.assertTrue(go_res["ok"])
        self.assertTrue(go_res["overwritten"])
        self.assertTrue(go_res["credits_updated"])
        go_dir = self.root / "infografias" / "assets" / "mascots" / "go"
        for fallback_svg in doctor.REQUIRED_GO_MASCOTS:
            self.assertTrue((go_dir / fallback_svg).is_file(), f"Se perdió fallback {fallback_svg}")
        self.assertTrue((go_dir / "professor.webp").is_file())
        self.assertTrue((go_dir / "pointer.png").is_file())

        # Both doctor.py and validate_repo.py PASS on valid multi-format packs!
        doc_ok = doctor.check_visual_rewards_layer(self.root)
        val_ok = validate_repo.validate_infographic_assets(self.root)
        self.assertEqual(doc_ok.status, "OK", doc_ok.detail)
        self.assertEqual(val_ok.status, "OK", val_ok.detail)
        self.assertIn("WebPs", doc_ok.detail)
        self.assertIn("PNGs", val_ok.detail)

        # Idempotent CREDITS.md upsert (re-running --force does not duplicate section)
        render_infographic.cmd_install_mascot_from_dir(
            self.root,
            slug="go",
            source_dir=src,
            force=True,
            credits_author="Renee French Updated",
            credits_license="CC BY 4.0",
        )
        credits_after = (self.root / "infografias" / "assets" / "mascots" / "CREDITS.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(credits_after.count("<!-- mascot-credits:go:start -->"), 1)
        self.assertIn("Renee French Updated", credits_after)

    def test_install_mascot_rejects_bad_magic_bytes_collisions_size_and_tampering(self) -> None:
        # 1. Case-insensitive duplicate filename collision (Professor.png + professor.png)
        dup_dir = Path(self.tmp.name) / "dup_pack"
        dup_dir.mkdir()
        (dup_dir / "Professor.png").write_bytes(_make_minimal_png())
        (dup_dir / "professor.png").write_bytes(_make_minimal_png())
        (dup_dir / "pointer.png").write_bytes(_make_minimal_png())
        (dup_dir / "warning.png").write_bytes(_make_minimal_png())
        (dup_dir / "celebrate.png").write_bytes(_make_minimal_png())
        with self.assertRaises(render_infographic.InfographicError) as ctx_dup:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="kotlin", source_dir=dup_dir, force=False
            )
        self.assertEqual(ctx_dup.exception.code, "duplicate_mascot_file")
        self.assertFalse((self.root / "infografias" / "assets" / "mascots" / "kotlin").exists())

        # 2. Spoofed PNG magic bytes (plain text renamed to .png) -> zero files written
        bad_magic = Path(self.tmp.name) / "bad_magic"
        bad_magic.mkdir()
        (bad_magic / "professor.png").write_bytes(b"NOT A REAL PNG FILE")
        (bad_magic / "pointer.png").write_bytes(_make_minimal_png())
        (bad_magic / "warning.png").write_bytes(_make_minimal_png())
        (bad_magic / "celebrate.png").write_bytes(_make_minimal_png())
        with self.assertRaises(render_infographic.InfographicError) as ctx_magic:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="kotlin", source_dir=bad_magic, force=False
            )
        self.assertEqual(ctx_magic.exception.code, "invalid_magic_bytes")
        self.assertFalse((self.root / "infografias" / "assets" / "mascots" / "kotlin").exists())

        # 3. Spoofed WebP magic bytes
        bad_webp = Path(self.tmp.name) / "bad_webp"
        bad_webp.mkdir()
        (bad_webp / "professor.webp").write_bytes(b"\xff\xd8\xff\xe0JPEG_PRETENDING_TO_BE_WEBP")
        (bad_webp / "pointer.png").write_bytes(_make_minimal_png())
        (bad_webp / "warning.png").write_bytes(_make_minimal_png())
        (bad_webp / "celebrate.png").write_bytes(_make_minimal_png())
        with self.assertRaises(render_infographic.InfographicError) as ctx_webp:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="kotlin", source_dir=bad_webp, force=False
            )
        self.assertEqual(ctx_webp.exception.code, "invalid_magic_bytes")

        # 4. Unsupported extension (.jpg)
        bad_ext = Path(self.tmp.name) / "bad_ext"
        bad_ext.mkdir()
        (bad_ext / "professor.jpg").write_bytes(b"\xff\xd8\xff\xe0")
        (bad_ext / "pointer.png").write_bytes(_make_minimal_png())
        (bad_ext / "warning.png").write_bytes(_make_minimal_png())
        (bad_ext / "celebrate.png").write_bytes(_make_minimal_png())
        with self.assertRaises(render_infographic.InfographicError) as ctx_ext:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="kotlin", source_dir=bad_ext, force=False
            )
        self.assertEqual(ctx_ext.exception.code, "unsupported_mascot_format")

        # 5. Exceeding --max-bytes
        big_dir = Path(self.tmp.name) / "big_pack"
        big_dir.mkdir()
        (big_dir / "professor.png").write_bytes(_make_minimal_png() + (b"\x00" * 500))
        (big_dir / "pointer.png").write_bytes(_make_minimal_png())
        (big_dir / "warning.png").write_bytes(_make_minimal_png())
        (big_dir / "celebrate.png").write_bytes(_make_minimal_png())
        with self.assertRaises(render_infographic.InfographicError) as ctx_big:
            render_infographic.cmd_install_mascot_from_dir(
                self.root, slug="kotlin", source_dir=big_dir, force=False, max_bytes=200
            )
        self.assertEqual(ctx_big.exception.code, "mascot_file_too_large")

        # 6. Tampering an existing pack with corrupted .webp -> BOTH doctor and validate_repo FAIL
        go_dir = self.root / "infografias" / "assets" / "mascots" / "go"
        (go_dir / "professor.webp").write_bytes(b"CORRUPTED_WEBP_HEADER")
        self.assertEqual(doctor.check_visual_rewards_layer(self.root).status, "FAIL")
        self.assertEqual(validate_repo.validate_infographic_assets(self.root).status, "FAIL")

    def test_clean_template_allows_credits_md_and_rejects_rasters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            clone = Path(td)
            for fname in ("AGENTS.md", ".gitignore", "track.yaml", "official_sources.yaml"):
                shutil.copy2(REPO_ROOT / fname, clone / fname)
            for dname in (".agents", "adapters", "scripts", "state", "examples", "docs", "infografias"):
                shutil.copytree(REPO_ROOT / dname, clone / dname)
            for empty_dir in ("libros_raw", ".ai_kb", "vault", "practica"):
                (clone / empty_dir).mkdir(parents=True, exist_ok=True)
                (clone / empty_dir / ".gitkeep").write_text("", encoding="utf-8")

            self.assertTrue((clone / "infografias" / "assets" / "mascots" / "CREDITS.md").is_file())
            self.assertEqual(validate_repo.validate_clean_template(clone).status, "OK")

            # Dropping a .webp raster into clean mother template MUST FAIL clean_template check
            (clone / "infografias" / "assets" / "mascots" / "go" / "professor.webp").write_bytes(
                _make_minimal_webp_vp8x()
            )
            fail_res = validate_repo.validate_clean_template(clone)
            self.assertEqual(fail_res.status, "FAIL")
            self.assertIn("no debe contener rasters", fail_res.detail)


if __name__ == "__main__":
    unittest.main()
