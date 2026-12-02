"""Unit and CLI tests for scripts/setup_workspace_view.py (Study Engine v1.2)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import setup_workspace_view  # noqa: E402
import validate_repo  # noqa: E402

EXPECTED_MANAGED_KEYS = [
    ".agents",
    ".ai_kb",
    ".github",
    "adapters",
    "docs",
    "examples",
    "scripts",
    "state",
    "tests",
    "AGENTS.md",
    "official_sources.yaml",
]
EXPECTED_JSON_SCHEMA_KEYS = {
    "schema_version",
    "ok",
    "mode",
    "settings_path",
    "managed_keys",
    "changed",
    "errors",
}


class TestSetupWorkspaceView(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="study_engine_view_test_")
        self.root = Path(self._tmp.name).resolve()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_create_from_scratch_in_tmp_student_mode(self) -> None:
        res = setup_workspace_view.configure_workspace_view(mode="student", root=self.root)

        self.assertEqual(set(res.keys()), EXPECTED_JSON_SCHEMA_KEYS)
        self.assertEqual(res["schema_version"], 1)
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "student")
        self.assertTrue(res["changed"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["managed_keys"], EXPECTED_MANAGED_KEYS)

        settings_path = self.root / ".vscode" / "settings.json"
        self.assertEqual(res["settings_path"], str(settings_path))
        self.assertTrue(settings_path.is_file())

        data = json.loads(settings_path.read_text(encoding="utf-8"))
        self.assertEqual(
            data,
            {"files.exclude": {key: True for key in EXPECTED_MANAGED_KEYS}},
        )

    def test_idempotent_merge_preserves_existing_settings_and_custom_excludes(self) -> None:
        vscode_dir = self.root / ".vscode"
        vscode_dir.mkdir(parents=True, exist_ok=True)
        settings_path = vscode_dir / "settings.json"
        initial = {
            "editor.fontSize": 15,
            "editor.fontFamily": "JetBrains Mono",
            "workbench.colorTheme": "Catppuccin Mocha",
            "python.testing.unittestEnabled": True,
            "files.exclude": {
                "**/*.log": True,
                "custom_keep": False,
                "scripts": False,
            },
        }
        settings_path.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        first = setup_workspace_view.configure_workspace_view(mode="student", root=self.root)
        self.assertTrue(first["ok"])
        self.assertTrue(first["changed"])
        self.assertEqual(first["errors"], [])

        merged = json.loads(settings_path.read_text(encoding="utf-8"))
        self.assertEqual(merged["editor.fontSize"], 15)
        self.assertEqual(merged["editor.fontFamily"], "JetBrains Mono")
        self.assertEqual(merged["workbench.colorTheme"], "Catppuccin Mocha")
        self.assertTrue(merged["python.testing.unittestEnabled"])
        self.assertTrue(merged["files.exclude"]["**/*.log"])
        self.assertFalse(merged["files.exclude"]["custom_keep"])
        for key in EXPECTED_MANAGED_KEYS:
            self.assertIs(merged["files.exclude"][key], True)

        before_second = settings_path.read_text(encoding="utf-8")
        second = setup_workspace_view.configure_workspace_view(mode="student", root=self.root)
        self.assertTrue(second["ok"])
        self.assertFalse(second["changed"])
        self.assertEqual(second["errors"], [])
        self.assertEqual(settings_path.read_text(encoding="utf-8"), before_second)

    def test_dev_mode_clean_reversal_preserves_unrelated_settings_and_excludes(self) -> None:
        vscode_dir = self.root / ".vscode"
        vscode_dir.mkdir(parents=True, exist_ok=True)
        settings_path = vscode_dir / "settings.json"
        initial = {
            "editor.tabSize": 4,
            "files.exclude": {
                "**/*.tmp": True,
                "build/": True,
            },
        }
        settings_path.write_text(json.dumps(initial, indent=2) + "\n", encoding="utf-8")

        applied = setup_workspace_view.configure_workspace_view(mode="student", root=self.root)
        self.assertTrue(applied["ok"])
        self.assertTrue(applied["changed"])

        reverted = setup_workspace_view.configure_workspace_view(mode="dev", root=self.root)
        self.assertTrue(reverted["ok"])
        self.assertEqual(reverted["mode"], "dev")
        self.assertTrue(reverted["changed"])
        self.assertEqual(reverted["errors"], [])

        after = json.loads(settings_path.read_text(encoding="utf-8"))
        self.assertEqual(after, initial)

        # Second dev run is idempotent
        reverted_again = setup_workspace_view.configure_workspace_view(mode="dev", root=self.root)
        self.assertTrue(reverted_again["ok"])
        self.assertFalse(reverted_again["changed"])

    def test_dev_mode_removes_empty_files_exclude_and_handles_missing_file(self) -> None:
        # Missing settings.json -> ok, changed=False, does not create file
        missing_res = setup_workspace_view.configure_workspace_view(mode="dev", root=self.root)
        self.assertTrue(missing_res["ok"])
        self.assertFalse(missing_res["changed"])
        self.assertFalse((self.root / ".vscode" / "settings.json").exists())

        # Round-trip when user had settings without files.exclude
        vscode_dir = self.root / ".vscode"
        vscode_dir.mkdir(parents=True, exist_ok=True)
        settings_path = vscode_dir / "settings.json"
        settings_path.write_text(json.dumps({"editor.fontSize": 13}, indent=2) + "\n", encoding="utf-8")

        setup_workspace_view.configure_workspace_view(mode="student", root=self.root)
        reverted = setup_workspace_view.configure_workspace_view(mode="dev", root=self.root)
        self.assertTrue(reverted["ok"])
        self.assertTrue(reverted["changed"])
        self.assertEqual(json.loads(settings_path.read_text(encoding="utf-8")), {"editor.fontSize": 13})

    def test_rejects_invalid_json_and_jsonc_without_overwriting(self) -> None:
        vscode_dir = self.root / ".vscode"
        vscode_dir.mkdir(parents=True, exist_ok=True)
        settings_path = vscode_dir / "settings.json"

        cases = [
            "{\n  // JSONC comment should not be silently stripped\n  \"editor.fontSize\": 14\n}\n",
            "{\n  \"editor.fontSize\": 14,\n}\n",
            "{ broken json",
            "[\"not\", \"an\", \"object\"]\n",
            "{\"files.exclude\": [\"not-a-dict\"]}\n",
        ]
        for raw in cases:
            settings_path.write_text(raw, encoding="utf-8")
            for mode in ("student", "dev"):
                res = setup_workspace_view.configure_workspace_view(mode=mode, root=self.root)
                self.assertFalse(res["ok"], f"Debió fallar para {raw!r} en modo {mode}")
                self.assertFalse(res["changed"])
                self.assertTrue(res["errors"])
                # Original file content MUST remain completely untouched
                self.assertEqual(settings_path.read_text(encoding="utf-8"), raw)

    def test_rejects_symlink_settings_file(self) -> None:
        external = self.root / "outside.json"
        external.write_text('{"editor.fontSize": 16}\n', encoding="utf-8")
        vscode_dir = self.root / ".vscode"
        vscode_dir.mkdir(parents=True, exist_ok=True)
        symlink_path = vscode_dir / "settings.json"
        symlink_path.symlink_to(external)

        res = setup_workspace_view.configure_workspace_view(mode="student", root=self.root)
        self.assertFalse(res["ok"])
        self.assertFalse(res["changed"])
        self.assertTrue(any("enlace simbólico" in err for err in res["errors"]))
        self.assertEqual(external.read_text(encoding="utf-8"), '{"editor.fontSize": 16}\n')

    def test_cli_json_output_and_exit_codes(self) -> None:
        script = REPO_ROOT / "scripts" / "setup_workspace_view.py"

        # Default mode is student
        proc_student = subprocess.run(
            [sys.executable, str(script), "--root", str(self.root), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_student.returncode, 0, proc_student.stderr)
        payload = json.loads(proc_student.stdout)
        self.assertEqual(set(payload.keys()), EXPECTED_JSON_SCHEMA_KEYS)
        self.assertEqual(payload["schema_version"], 1)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "student")
        self.assertTrue(payload["changed"])
        self.assertEqual(payload["managed_keys"], EXPECTED_MANAGED_KEYS)
        self.assertEqual(payload["errors"], [])

        # Dev mode via CLI
        proc_dev = subprocess.run(
            [sys.executable, str(script), "--mode", "dev", "--root", str(self.root), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_dev.returncode, 0, proc_dev.stderr)
        dev_payload = json.loads(proc_dev.stdout)
        self.assertTrue(dev_payload["ok"])
        self.assertEqual(dev_payload["mode"], "dev")
        self.assertTrue(dev_payload["changed"])

        # Invalid JSON via CLI returns exit code != 0 and valid JSON payload without overwriting
        settings_path = self.root / ".vscode" / "settings.json"
        broken = "{ // jsonc comment\n  \"a\": 1\n}\n"
        settings_path.write_text(broken, encoding="utf-8")

        proc_err = subprocess.run(
            [sys.executable, str(script), "--mode", "student", "--root", str(self.root), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc_err.returncode, 0)
        err_payload = json.loads(proc_err.stdout)
        self.assertEqual(set(err_payload.keys()), EXPECTED_JSON_SCHEMA_KEYS)
        self.assertFalse(err_payload["ok"])
        self.assertFalse(err_payload["changed"])
        self.assertTrue(err_payload["errors"])
        self.assertEqual(settings_path.read_text(encoding="utf-8"), broken)

    def test_clean_template_validator_rejects_vscode_settings_and_missing_gitignore_rule(self) -> None:
        clone = self.root / "template_clone"
        clone.mkdir()
        for fname in ("AGENTS.md", ".gitignore", "track.yaml", "official_sources.yaml"):
            shutil.copy2(REPO_ROOT / fname, clone / fname)
        for dname in (".agents", "adapters", "scripts", "state", "examples", "docs", "infografias"):
            shutil.copytree(REPO_ROOT / dname, clone / dname)
        for empty_dir in ("libros_raw", ".ai_kb", "vault", "practica"):
            (clone / empty_dir).mkdir(parents=True, exist_ok=True)
            (clone / empty_dir / ".gitkeep").write_text("", encoding="utf-8")

        self.assertEqual(validate_repo.validate_clean_template(clone).status, "OK")

        # Applying student view inside mother template MUST fail clean_template check
        setup_workspace_view.configure_workspace_view(mode="student", root=clone)
        fail_vscode = validate_repo.validate_clean_template(clone)
        self.assertEqual(fail_vscode.status, "FAIL")
        self.assertIn(".vscode/settings.json", fail_vscode.detail)

        # Removing .vscode/settings.json restores OK
        shutil.rmtree(clone / ".vscode")
        self.assertEqual(validate_repo.validate_clean_template(clone).status, "OK")

        # Removing .vscode/settings.json rule from .gitignore MUST fail clean_template check
        gi = clone / ".gitignore"
        gi.write_text(
            "\n".join(
                line for line in gi.read_text(encoding="utf-8").splitlines()
                if line.strip() != ".vscode/settings.json"
            )
            + "\n",
            encoding="utf-8",
        )
        fail_gi = validate_repo.validate_clean_template(clone)
        self.assertEqual(fail_gi.status, "FAIL")
        self.assertIn(".gitignore", fail_gi.detail)


if __name__ == "__main__":
    unittest.main()
