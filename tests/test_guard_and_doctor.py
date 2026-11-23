"""Unit tests for scripts/guard_workspace.py and scripts/doctor.py."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import doctor  # noqa: E402
import guard_workspace  # noqa: E402


def _clone_minimal_workspace(dest: Path) -> None:
    """Copy workspace scaffold (without .git) to an isolated temporary directory."""
    for fname in ("AGENTS.md", ".gitignore", "track.yaml", "official_sources.yaml"):
        shutil.copy2(REPO_ROOT / fname, dest / fname)
    for dname in (".agents", "adapters", "scripts", "state", "examples", "infografias"):
        shutil.copytree(REPO_ROOT / dname, dest / dname)
    for empty_dir in ("libros_raw", ".ai_kb", "vault", "practica"):
        (dest / empty_dir).mkdir(parents=True, exist_ok=True)
        (dest / empty_dir / ".gitkeep").write_text("", encoding="utf-8")


class TestGuardWorkspace(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _eval(self, tool_name: str, args: dict, *, cwd: Path | None = None) -> dict:
        payload = {
            "hookEventName": "PreToolUse",
            "cwd": str(cwd or self.root),
            "workspacePaths": [str(self.root)],
            "toolCall": {"id": "test-call", "name": tool_name, "args": args},
        }
        return guard_workspace.evaluate_payload(payload, self.root)

    def test_denies_practica_and_libros_raw_and_traversal(self) -> None:
        self.assertEqual(self._eval("write_file", {"Path": "practica/foo.go"})["decision"], "deny")
        self.assertEqual(
            self._eval("write_to_file", {"TargetFile": "libros_raw/demo/01-cap.md"})["decision"],
            "deny",
        )
        self.assertEqual(
            self._eval("edit_file", {"Path": "vault/../practica/escape.go"})["decision"],
            "deny",
        )
        self.assertEqual(
            self._eval("write_file", {"Path": str(self.root / "practica" / "sub" / "a.py")})["decision"],
            "deny",
        )

    def test_allows_vault_and_sibling_files(self) -> None:
        self.assertEqual(
            self._eval("write_file", {"Path": "vault/01-Bloques-Teoricos/01-intro.md"})["decision"],
            "allow",
        )
        self.assertEqual(
            self._eval("write_file", {"Path": "infografias/index.html"})["decision"],
            "allow",
        )
        self.assertEqual(
            self._eval("write_file", {"Path": "practica_notas.md"})["decision"],
            "allow",
        )

    def test_windows_case_insensitive_protection(self) -> None:
        payload = {
            "hookEventName": "PreToolUse",
            "cwd": r"C:\Users\dev\study_engine",
            "workspacePaths": [r"C:\Users\dev\study_engine"],
            "toolCall": {
                "id": "win-1",
                "name": "write_file",
                "args": {"Path": r"C:\Users\dev\study_engine\PRACTICA\01-ejercicios\main.go"},
            },
        }
        res = guard_workspace.evaluate_payload(payload, Path(r"C:\Users\dev\study_engine"))
        self.assertEqual(res["decision"], "deny")

    def test_fail_closed_on_malformed_or_missing_target(self) -> None:
        self.assertEqual(guard_workspace.evaluate_payload(None, self.root)["decision"], "deny")
        self.assertEqual(guard_workspace.evaluate_payload({}, self.root)["decision"], "deny")
        self.assertEqual(self._eval("write_file", {"Content": "no path"})["decision"], "deny")


class TestDoctorPhase4(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _clone_minimal_workspace(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_clean_template_checks_pass(self) -> None:
        self.assertEqual(doctor.check_structure(self.root).status, "OK")
        self.assertEqual(doctor.check_gitignore(self.root).status, "OK")
        self.assertEqual(doctor.check_workspace_guard(self.root).status, "OK")
        self.assertEqual(doctor.check_track_and_runtime(self.root).status, "INFO")
        self.assertEqual(doctor.check_adapter_toolchain(self.root).status, "OK")
        self.assertEqual(doctor.check_source_mode(self.root).status, "INFO")
        self.assertEqual(doctor.check_visual_rewards_layer(self.root).status, "OK")

    def test_adapter_schema_validation_rejects_mutating_commands(self) -> None:
        bad = {
            "schema_version": 1,
            "language": "Go",
            "slug": "go",
            "file_extension": ".go",
            "version_cmd": "go version",
            "test_cmd": "go test ./...",
            "format_cmd": "gofmt -w .",
            "lint_cmd": "go vet ./...",
            "optional_lint_cmd": "",
            "context7_library": "golang/go",
            "official_docs_url": "https://go.dev/doc/",
        }
        errs = doctor.validate_adapter_data(bad, expected_slug="go")
        self.assertTrue(any("solo lectura" in e for e in errs))

    def test_configured_python_official_only_track(self) -> None:
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Python"\n'
            'technology_slug: "python"\n'
            'focus: "Automatización"\n'
            'target_version: "3.12"\n'
            'source_mode: "official_only"\n'
            'adapter: "adapters/python.yaml"\n'
            'initial_level: "basic"\n'
            'created_at: "2026-11-23"\n'
            'languages:\n'
            '  student_facing: "es"\n'
            '  technical: "en"\n',
            encoding="utf-8",
        )
        self.assertEqual(doctor.check_track_and_runtime(self.root).status, "OK")
        adapter_res = doctor.check_adapter_toolchain(self.root)
        self.assertIn(adapter_res.status, ("OK", "WARN"))
        src_res = doctor.check_source_mode(self.root)
        self.assertEqual(src_res.status, "OK")

    def test_warns_when_matching_adapter_not_linked_and_fails_on_missing_adapter(self) -> None:
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Python"\n'
            'technology_slug: "python"\n'
            'focus: "CLI"\n'
            'target_version: "3.12"\n'
            'source_mode: "books"\n'
            'adapter: ""\n'
            'initial_level: "basic"\n'
            'created_at: "2026-11-23"\n',
            encoding="utf-8",
        )
        self.assertEqual(doctor.check_adapter_toolchain(self.root).status, "WARN")

        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Python"\n'
            'technology_slug: "python"\n'
            'focus: "CLI"\n'
            'target_version: "3.12"\n'
            'source_mode: "books"\n'
            'adapter: "adapters/no-existe.yaml"\n'
            'initial_level: "basic"\n'
            'created_at: "2026-11-23"\n',
            encoding="utf-8",
        )
        self.assertEqual(doctor.check_track_and_runtime(self.root).status, "FAIL")
        self.assertEqual(doctor.check_adapter_toolchain(self.root).status, "FAIL")

    def test_official_only_custom_technology_and_invalid_initial_level(self) -> None:
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Elixir"\n'
            'technology_slug: "elixir"\n'
            'focus: "Sistemas distribuidos"\n'
            'target_version: "1.17"\n'
            'source_mode: "official_only"\n'
            'adapter: ""\n'
            'initial_level: "basic"\n'
            'created_at: "2026-11-23"\n',
            encoding="utf-8",
        )
        self.assertEqual(doctor.check_source_mode(self.root).status, "INFO")

        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Python"\n'
            'technology_slug: "python"\n'
            'source_mode: "invalid_mode"\n'
            'initial_level: "advanced"\n',
            encoding="utf-8",
        )
        self.assertEqual(doctor.check_track_and_runtime(self.root).status, "FAIL")
        self.assertEqual(doctor.check_source_mode(self.root).status, "FAIL")


if __name__ == "__main__":
    unittest.main()
