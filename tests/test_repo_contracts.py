"""Repository contract, schema, plugin manifest, and clean-template tests."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_repo  # noqa: E402


class TestRepositoryContracts(unittest.TestCase):
    def test_full_repo_validation_and_clean_template(self) -> None:
        report = validate_repo.run_validations(
            REPO_ROOT,
            check_clean_template=True,
            run_agy_validate=True,
            require_agy=False,
        )
        failed = [c for c in report["checks"] if c["status"] == "FAIL"]
        self.assertTrue(report["ok"], f"Fallos de validación: {failed}")

    def test_plugin_manifest_metadata_and_assets(self) -> None:
        plugin_path = REPO_ROOT / ".agents" / "plugin.json"
        data = json.loads(plugin_path.read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "study-engine")
        self.assertEqual(data["homepage"], "https://github.com/mishaaac/study-engine")
        self.assertEqual(data["repository"], "https://github.com/mishaaac/study-engine")
        self.assertTrue((REPO_ROOT / ".agents" / data["logo"]).is_file())

    def test_demo_book_contains_strictly_two_chapters(self) -> None:
        demo_dir = REPO_ROOT / "examples" / "demo-book"
        files = sorted(p.name for p in demo_dir.iterdir())
        self.assertEqual(files, ["01-fundamentos-y-tipos.md", "02-funciones-y-errores.md"])

    def test_retro_template_and_readme_present(self) -> None:
        retro = (REPO_ROOT / "docs" / "templates" / "RETRO.md").read_text(encoding="utf-8")
        self.assertIn("Decisiones de arquitectura", retro)
        self.assertIn("unlocked_concepts", retro)

        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("<tu-usuario>/study-engine", readme)
        self.assertIn("examples/demo-book", readme)
        self.assertIn("official_only", readme)
        self.assertIn("/publish-project", readme)
        self.assertIn("/labyrinth", readme)

    def test_phase5_assets_and_clean_rewards_template(self) -> None:
        rewards_data = json.loads((REPO_ROOT / "state" / "rewards.json").read_text(encoding="utf-8"))
        self.assertEqual(rewards_data["schema_version"], 1)
        self.assertEqual(rewards_data["cards"], {})
        self.assertEqual(rewards_data["boss_fights"], {})
        self.assertEqual(rewards_data["secret_rooms"], {})
        self.assertEqual(rewards_data["level_dossiers"], {})
        self.assertEqual(rewards_data["interviews"], {})

        go_svgs = sorted(p.name for p in (REPO_ROOT / "infografias" / "assets" / "mascots" / "go").glob("*.svg"))
        py_svgs = sorted(p.name for p in (REPO_ROOT / "infografias" / "assets" / "mascots" / "python").glob("*.svg"))
        gen_svgs = sorted(p.name for p in (REPO_ROOT / "infografias" / "assets" / "mascots" / "generic").glob("*.svg"))
        self.assertEqual(
            go_svgs,
            ["celebrate.svg", "channels.svg", "concurrency.svg", "pointer.svg", "professor.svg", "warning.svg"],
        )
        self.assertEqual(
            py_svgs,
            ["async.svg", "celebrate.svg", "dataflow.svg", "pointer.svg", "professor.svg", "warning.svg"],
        )
        self.assertEqual(
            gen_svgs,
            ["celebrate.svg", "pointer.svg", "professor.svg", "warning.svg"],
        )


if __name__ == "__main__":
    unittest.main()
