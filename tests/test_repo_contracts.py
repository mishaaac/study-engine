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


if __name__ == "__main__":
    unittest.main()
