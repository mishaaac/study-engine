"""Unit and integration tests for scripts/verify_practice.py (Study Engine v1.2)."""

from __future__ import annotations

import json
import os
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

import verify_practice  # noqa: E402


def _make_tmp_staging(prefix: str = "study_engine_verify_test_") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix)).resolve()


class TestVerifyPracticeSecurity(unittest.TestCase):
    def test_rejects_repo_path_and_never_deletes_on_cleanup(self) -> None:
        practica_dir = REPO_ROOT / "practica"
        self.assertTrue(practica_dir.is_dir())

        report = verify_practice.verify_practice(
            staging_dir=practica_dir,
            adapter_arg="python",
            repo_root=REPO_ROOT,
            cleanup=True,
        )
        self.assertFalse(report["ok"])
        self.assertTrue(report["red"]["skipped"])
        self.assertTrue(report["green"]["skipped"])
        self.assertTrue(report["lint"]["skipped"])
        self.assertTrue(any("/tmp" in err or "temporal" in err for err in report["errors"]))
        # Crucial: practica/ must remain completely intact!
        self.assertTrue(practica_dir.is_dir())
        self.assertTrue((practica_dir / ".gitkeep").is_file())

    def test_rejects_tmp_root_itself(self) -> None:
        tmp_root = Path(tempfile.gettempdir())
        report = verify_practice.verify_practice(
            staging_dir=tmp_root,
            adapter_arg="python",
            repo_root=REPO_ROOT,
            cleanup=True,
        )
        self.assertFalse(report["ok"])
        self.assertTrue(tmp_root.is_dir())
        self.assertTrue(any("fuera del directorio temporal" in e for e in report["errors"]))

    def test_rejects_solution_outside_tmp(self) -> None:
        staging = _make_tmp_staging()
        try:
            stubs = staging / "stubs"
            stubs.mkdir()
            (stubs / "calc.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
            (stubs / "test_calc.py").write_text(
                "import unittest\nfrom calc import add\n\n"
                "class T(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(2, 3), 5)\n",
                encoding="utf-8",
            )
            outside_solution = REPO_ROOT / "scripts" / "verify_practice.py"
            report = verify_practice.verify_practice(
                staging_dir=staging,
                solution_path=outside_solution,
                adapter_arg="python",
                repo_root=REPO_ROOT,
                cleanup=False,
            )
            self.assertFalse(report["ok"])
            self.assertTrue(any("solution" in e and "fuera" in e for e in report["errors"]))
            self.assertTrue(outside_solution.is_file())
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    @unittest.skipIf(os.name == "nt", "POSIX symlink test")
    def test_rejects_symlink_pointing_into_repo(self) -> None:
        staging = _make_tmp_staging()
        try:
            evil_link = staging / "link_to_repo"
            evil_link.symlink_to(REPO_ROOT / "practica")
            report = verify_practice.verify_practice(
                staging_dir=evil_link,
                adapter_arg="python",
                repo_root=REPO_ROOT,
                cleanup=True,
            )
            self.assertFalse(report["ok"])
            self.assertTrue(any("enlace simbólico" in e for e in report["errors"]))
            self.assertTrue((REPO_ROOT / "practica").is_dir())
        finally:
            shutil.rmtree(staging, ignore_errors=True)


class TestVerifyPracticePhasesPython(unittest.TestCase):
    def _create_python_exercise(
        self,
        *,
        stub_code: str,
        test_code: str,
        solution_code: str,
        use_stubs_subdir: bool = True,
    ) -> tuple[Path, Path | None]:
        staging = _make_tmp_staging()
        if use_stubs_subdir:
            stubs_dir = staging / "stubs"
            stubs_dir.mkdir()
            sol_dir = staging / "solution"
            sol_dir.mkdir()
            (stubs_dir / "README.md").write_text("# Suma\n", encoding="utf-8")
            (stubs_dir / "suma.py").write_text(stub_code, encoding="utf-8")
            (stubs_dir / "test_suma.py").write_text(test_code, encoding="utf-8")
            (sol_dir / "suma.py").write_text(solution_code, encoding="utf-8")
            return staging, None

        (staging / "suma.py").write_text(stub_code, encoding="utf-8")
        (staging / "test_suma.py").write_text(test_code, encoding="utf-8")
        sol_file = Path(tempfile.mkdtemp(prefix="study_engine_verify_sol_")) / "suma.py"
        sol_file.write_text(solution_code, encoding="utf-8")
        return staging, sol_file

    def test_fails_when_stubs_pass_trivially_red_broken(self) -> None:
        staging, _ = self._create_python_exercise(
            stub_code="def sumar(a, b):\n    return a + b\n",
            test_code=(
                "import unittest\nfrom suma import sumar\n\n"
                "class TestSuma(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(sumar(2, 3), 5)\n"
            ),
            solution_code="def sumar(a, b):\n    return a + b\n",
        )
        try:
            report = verify_practice.verify_practice(
                staging_dir=staging,
                adapter_arg="python",
                repo_root=REPO_ROOT,
                cleanup=False,
            )
            self.assertFalse(report["ok"])
            self.assertFalse(report["red"]["passed"])
            self.assertEqual(report["red"]["returncode"], 0)
            self.assertEqual(report["red"]["failure_kind"], "trivial_pass")
            self.assertTrue(report["green"]["passed"])
            self.assertTrue(report["lint"]["passed"])
            self.assertTrue(report["cleanup"]["work_dir_removed"])
            self.assertTrue(any("trivialmente" in e for e in report["errors"]))
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def test_fails_when_reference_solution_fails_tests_green_broken(self) -> None:
        staging, _ = self._create_python_exercise(
            stub_code="def sumar(a, b):\n    # TODO\n    return 0\n",
            test_code=(
                "import unittest\nfrom suma import sumar\n\n"
                "class TestSuma(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(sumar(2, 3), 5)\n"
            ),
            solution_code="def sumar(a, b):\n    return a - b\n",
        )
        try:
            report = verify_practice.verify_practice(
                staging_dir=staging,
                adapter_arg="python",
                repo_root=REPO_ROOT,
                cleanup=False,
            )
            self.assertFalse(report["ok"])
            self.assertTrue(report["red"]["passed"])
            self.assertEqual(report["red"]["failure_kind"], "assertion_failure")
            self.assertFalse(report["green"]["passed"])
            self.assertNotEqual(report["green"]["returncode"], 0)
            self.assertTrue(report["cleanup"]["work_dir_removed"])
            self.assertTrue(any("Fase Verde fallida" in e for e in report["errors"]))
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def test_fails_when_linter_fails(self) -> None:
        staging, _ = self._create_python_exercise(
            stub_code="def sumar(a, b):\n    # TODO\n    return 0\n",
            test_code=(
                "import unittest\nfrom suma import sumar\n\n"
                "class TestSuma(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(sumar(2, 3), 5)\n"
            ),
            solution_code="def sumar(a, b):\n    return a + b\n",
        )
        try:
            report = verify_practice.verify_practice(
                staging_dir=staging,
                adapter_arg="python",
                repo_root=REPO_ROOT,
                lint_cmd_override="python3 -c 'import sys; sys.stderr.write(\"lint error\\n\"); sys.exit(1)'",
                cleanup=False,
            )
            self.assertFalse(report["ok"])
            self.assertTrue(report["red"]["passed"])
            self.assertTrue(report["green"]["passed"])
            self.assertFalse(report["lint"]["passed"])
            self.assertEqual(report["lint"]["returncode"], 1)
            self.assertIn("lint error", report["lint"]["stderr"])
            self.assertTrue(report["cleanup"]["work_dir_removed"])
            self.assertTrue(any("Linter fallido" in e for e in report["errors"]))
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def test_full_success_and_cleanup_verified_via_cli_json(self) -> None:
        staging, sol_file = self._create_python_exercise(
            stub_code="def sumar(a, b):\n    # TODO\n    return 0\n",
            test_code=(
                "import unittest\nfrom suma import sumar\n\n"
                "class TestSuma(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(sumar(2, 3), 5)\n"
            ),
            solution_code="def sumar(a, b):\n    return a + b\n",
            use_stubs_subdir=False,
        )
        assert sol_file is not None
        sol_parent = sol_file.parent
        try:
            # Run without --cleanup first: stubs in staging must NOT be modified
            proc_keep = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verify_practice.py"),
                    "--staging-dir",
                    str(staging),
                    "--solution",
                    str(sol_file),
                    "--adapter",
                    "python",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_keep.returncode, 0, proc_keep.stdout + proc_keep.stderr)
            payload_keep = json.loads(proc_keep.stdout)
            self.assertTrue(payload_keep["ok"])
            self.assertTrue(payload_keep["red"]["passed"])
            self.assertTrue(payload_keep["green"]["passed"])
            self.assertTrue(payload_keep["lint"]["passed"])
            self.assertEqual(payload_keep["errors"], [])
            self.assertTrue(payload_keep["cleanup"]["work_dir_removed"])
            self.assertFalse(payload_keep["cleanup"]["staging_removed"])
            # Ensure original stub still has TODO and was never overwritten!
            self.assertIn("# TODO", (staging / "suma.py").read_text(encoding="utf-8"))

            # Now run with --cleanup: staging and separate solution file must be removed
            proc_clean = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "verify_practice.py"),
                    "--staging-dir",
                    str(staging),
                    "--solution",
                    str(sol_file),
                    "--adapter",
                    "python",
                    "--cleanup",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_clean.returncode, 0, proc_clean.stdout + proc_clean.stderr)
            payload_clean = json.loads(proc_clean.stdout)
            self.assertTrue(payload_clean["ok"])
            self.assertTrue(payload_clean["cleanup"]["work_dir_removed"])
            self.assertTrue(payload_clean["cleanup"]["staging_removed"])
            self.assertFalse(staging.exists())
            self.assertFalse(sol_file.exists())
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            shutil.rmtree(sol_parent, ignore_errors=True)

    def test_auto_reads_adapter_from_track_yaml(self) -> None:
        fake_repo = _make_tmp_staging(prefix="study_engine_fake_repo_")
        staging, _ = self._create_python_exercise(
            stub_code="def sumar(a, b):\n    # TODO\n    return 0\n",
            test_code=(
                "import unittest\nfrom suma import sumar\n\n"
                "class TestSuma(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(sumar(2, 3), 5)\n"
            ),
            solution_code="def sumar(a, b):\n    return a + b\n",
        )
        try:
            (fake_repo / "adapters").mkdir()
            shutil.copy2(REPO_ROOT / "adapters" / "python.yaml", fake_repo / "adapters" / "python.yaml")
            (fake_repo / "track.yaml").write_text(
                'schema_version: 1\ntechnology: "Python"\ntechnology_slug: "python"\n'
                'adapter: "adapters/python.yaml"\ninitial_level: "basic"\n',
                encoding="utf-8",
            )
            report = verify_practice.verify_practice(
                staging_dir=staging,
                repo_root=fake_repo,
                cleanup=True,
            )
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(report["adapter"]["slug"], "python")
            self.assertFalse(staging.exists())
        finally:
            shutil.rmtree(fake_repo, ignore_errors=True)
            shutil.rmtree(staging, ignore_errors=True)


@unittest.skipIf(shutil.which("go") is None, "Go toolchain not installed")
class TestVerifyPracticeGoIntegration(unittest.TestCase):
    def _stage_go_casi_iguales(self, *, buggy_untyped_constants: bool) -> Path:
        staging = _make_tmp_staging(prefix="study_engine_verify_go_")
        stubs = staging / "stubs"
        sol = staging / "solution"
        stubs.mkdir()
        sol.mkdir()

        (stubs / "go.mod").write_text("module ejercicio01\n\ngo 1.24\n", encoding="utf-8")
        (stubs / "README.md").write_text("# CasiIguales\n", encoding="utf-8")
        (stubs / "flotantes.go").write_text(
            "package ejercicio01\n\n"
            "// TODO: implementa CasiIguales según el contrato del README.\n"
            "func CasiIguales(a, b, tol float64) bool {\n"
            "\treturn false\n"
            "}\n",
            encoding="utf-8",
        )

        if buggy_untyped_constants:
            # Untyped constants 0.1 + 0.2 fold at compile time to exact 0.3 in Go,
            # making CasiIguales(0.1+0.2, 0.3, 0) return true instead of false!
            test_src = (
                "package ejercicio01\n\n"
                'import "testing"\n\n'
                "func TestCasiIguales(t *testing.T) {\n"
                "\tif !CasiIguales(0.1+0.2, 0.3, 1e-9) {\n"
                '\t\tt.Fatalf("esperaba true con tolerancia 1e-9")\n'
                "\t}\n"
                "\tif CasiIguales(0.1+0.2, 0.3, 0) {\n"
                '\t\tt.Fatalf("esperaba false con tolerancia 0 por imprecisión IEEE 754 de 0.1+0.2")\n'
                "\t}\n"
                "}\n"
            )
        else:
            test_src = (
                "package ejercicio01\n\n"
                'import "testing"\n\n'
                "func TestCasiIguales(t *testing.T) {\n"
                "\ta := 0.1\n"
                "\tb := 0.2\n"
                "\tsuma := a + b\n"
                "\tif !CasiIguales(suma, 0.3, 1e-9) {\n"
                '\t\tt.Fatalf("esperaba true con tolerancia 1e-9")\n'
                "\t}\n"
                "\tif CasiIguales(suma, 0.3, 0) {\n"
                '\t\tt.Fatalf("esperaba false con tolerancia 0 para suma float64 en runtime")\n'
                "\t}\n"
                "}\n"
            )
        (stubs / "flotantes_test.go").write_text(test_src, encoding="utf-8")

        (sol / "flotantes.go").write_text(
            "package ejercicio01\n\n"
            'import "math"\n\n'
            "func CasiIguales(a, b, tol float64) bool {\n"
            "\treturn math.Abs(a-b) <= tol\n"
            "}\n",
            encoding="utf-8",
        )
        return staging

    def test_go_untyped_constant_bug_fails_green_and_fixed_passes_full_gate(self) -> None:
        # 1. Buggy untyped 0.1 + 0.2 test: Red fails assertion (OK), Green FAILS!
        staging_buggy = self._stage_go_casi_iguales(buggy_untyped_constants=True)
        try:
            report_buggy = verify_practice.verify_practice(
                staging_dir=staging_buggy,
                adapter_arg="go",
                repo_root=REPO_ROOT,
                cleanup=True,
            )
            self.assertFalse(report_buggy["ok"])
            self.assertTrue(report_buggy["red"]["passed"])
            self.assertFalse(report_buggy["red"]["compile_error"])
            self.assertEqual(report_buggy["red"]["failure_kind"], "assertion_failure")
            self.assertFalse(report_buggy["green"]["passed"])
            self.assertTrue(report_buggy["lint"]["passed"])
            self.assertTrue(report_buggy["cleanup"]["work_dir_removed"])
            self.assertTrue(report_buggy["cleanup"]["staging_removed"])
            self.assertFalse(staging_buggy.exists())
        finally:
            shutil.rmtree(staging_buggy, ignore_errors=True)

        # 2. Fixed runtime float64 variables: Red -> Green -> Lint all pass and /tmp cleaned!
        staging_fixed = self._stage_go_casi_iguales(buggy_untyped_constants=False)
        try:
            report_fixed = verify_practice.verify_practice(
                staging_dir=staging_fixed,
                adapter_arg="go",
                repo_root=REPO_ROOT,
                cleanup=True,
            )
            self.assertTrue(report_fixed["ok"], report_fixed["errors"])
            self.assertTrue(report_fixed["red"]["passed"])
            self.assertFalse(report_fixed["red"]["compile_error"])
            self.assertEqual(report_fixed["red"]["failure_kind"], "assertion_failure")
            self.assertTrue(report_fixed["green"]["passed"])
            self.assertTrue(report_fixed["lint"]["passed"])
            self.assertEqual(report_fixed["lint"]["command"], "go vet ./...")
            self.assertTrue(report_fixed["cleanup"]["work_dir_removed"])
            self.assertTrue(report_fixed["cleanup"]["staging_removed"])
            self.assertFalse(staging_fixed.exists())
        finally:
            shutil.rmtree(staging_fixed, ignore_errors=True)

    def test_go_distinguishes_compile_error_from_assertion_failure_in_red(self) -> None:
        staging = _make_tmp_staging(prefix="study_engine_verify_go_compile_")
        try:
            stubs = staging / "stubs"
            sol = staging / "solution"
            stubs.mkdir()
            sol.mkdir()

            (stubs / "go.mod").write_text("module ejercicio02\n\ngo 1.24\n", encoding="utf-8")
            (stubs / "broken.go").write_text(
                "package ejercicio02\n\n"
                'import "fmt"\n\n'  # Unused import -> Go compile error!
                "func Doble(n int) int {\n"
                "\treturn 0\n"
                "}\n",
                encoding="utf-8",
            )
            (stubs / "broken_test.go").write_text(
                "package ejercicio02\n\n"
                'import "testing"\n\n'
                "func TestDoble(t *testing.T) {\n"
                "\tif got := Doble(4); got != 8 {\n"
                '\t\tt.Fatalf("got %d, want 8", got)\n'
                "\t}\n"
                "}\n",
                encoding="utf-8",
            )
            (sol / "broken.go").write_text(
                "package ejercicio02\n\n"
                "func Doble(n int) int {\n"
                "\treturn n * 2\n"
                "}\n",
                encoding="utf-8",
            )

            report = verify_practice.verify_practice(
                staging_dir=staging,
                adapter_arg="go",
                repo_root=REPO_ROOT,
                cleanup=True,
            )
            self.assertFalse(report["ok"])
            self.assertFalse(report["red"]["passed"])
            self.assertTrue(report["red"]["compile_error"])
            self.assertEqual(report["red"]["failure_kind"], "compile_error")
            self.assertTrue(report["green"]["passed"])
            self.assertTrue(report["lint"]["passed"])
            self.assertFalse(staging.exists())
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def test_go_vet_failure_blocks_gate(self) -> None:
        staging = _make_tmp_staging(prefix="study_engine_verify_go_vet_")
        try:
            stubs = staging / "stubs"
            sol = staging / "solution"
            stubs.mkdir()
            sol.mkdir()

            (stubs / "go.mod").write_text("module ejercicio03\n\ngo 1.24\n", encoding="utf-8")
            (stubs / "saludo.go").write_text(
                "package ejercicio03\n\n"
                "// TODO\n"
                "func Saludo(nombre string) string {\n"
                '\treturn ""\n'
                "}\n",
                encoding="utf-8",
            )
            (stubs / "saludo_test.go").write_text(
                "package ejercicio03\n\n"
                'import "testing"\n\n'
                "func TestSaludo(t *testing.T) {\n"
                '\tif got := Saludo("Go"); got == "" {\n'
                '\t\tt.Fatalf("esperaba saludo no vacío")\n'
                "\t}\n"
                "}\n",
                encoding="utf-8",
            )
            # Passes `go test ./...`, but fails `go vet ./...` (unreachable code / self-assign)
            (sol / "saludo.go").write_text(
                "package ejercicio03\n\n"
                "func Saludo(nombre string) string {\n"
                "\tnombre = nombre\n"
                '\treturn "Hola " + nombre\n'
                "}\n",
                encoding="utf-8",
            )

            report = verify_practice.verify_practice(
                staging_dir=staging,
                adapter_arg="go",
                repo_root=REPO_ROOT,
                cleanup=True,
            )
            self.assertFalse(report["ok"])
            self.assertTrue(report["red"]["passed"])
            self.assertTrue(report["green"]["passed"])
            self.assertFalse(report["lint"]["passed"])
            self.assertNotEqual(report["lint"]["returncode"], 0)
            self.assertFalse(staging.exists())
        finally:
            shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
