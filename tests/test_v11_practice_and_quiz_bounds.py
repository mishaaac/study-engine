"""Unit tests for Study Engine v1.1 Block 1: practice polish, control-flow lock, and quiz/SRS bounds."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_concept_bounds  # noqa: E402
import doctor  # noqa: E402
import scaffold_practice  # noqa: E402
import srs  # noqa: E402
import update_mastery  # noqa: E402
import validate_repo  # noqa: E402


def _approved_validator_report(concept_id: str) -> dict:
    return {
        "schema_version": 1,
        "concept_id": concept_id,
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


def _clean_go_readme() -> str:
    return (
        "# Ficha técnica básica\n\n"
        "## Objetivo\n"
        "Imprimir un resumen compacto sin usar `if` ni `for` en la solución.\n\n"
        "## Contrato técnico\n"
        "Imprime exactamente estas líneas en formato `clave=valor`:\n\n"
        "```text\n"
        "lenguaje=Go\n"
        "version=1.24\n"
        "activo=true\n"
        "```\n\n"
        "## Ejemplos de entrada y salida esperada\n"
        "Si cambias el puerto a `9090` en otro escenario alternativo:\n\n"
        "```text\n"
        "puerto=9090\n"
        "estado=listo\n"
        "```\n\n"
        "## Criterios de aceptación\n"
        "- [ ] Compila con `go test -v ./...`\n"
        "- [ ] Usa solo variables y constantes\n"
    )


class TestV11PracticeAndQuizBounds(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in ("state", "vault", "practica", ".ai_kb", "adapters"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        for adapter_name in ("go.yaml", "python.yaml", "typescript.yaml", "rust.yaml"):
            shutil.copy2(REPO_ROOT / "adapters" / adapter_name, self.root / "adapters" / adapter_name)

        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Go"\n'
            'technology_slug: "go"\n'
            'focus: "CLI"\n'
            'target_version: "1.24"\n'
            'source_mode: "official_only"\n'
            'adapter: "adapters/go.yaml"\n'
            'initial_level: "basic"\n',
            encoding="utf-8",
        )
        syllabus = {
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
                        "variables-tipos-y-constantes",
                        "control-de-flujo-go",
                        "slices-y-maps-go",
                    ],
                }
            ],
            "concepts": {
                "go-toolchain-y-modulos": {
                    "id": "go-toolchain-y-modulos",
                    "title": "Entorno Go y módulos",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 1,
                    "prerequisites": [],
                    "kb_file": ".ai_kb/conceptos/go-toolchain-y-modulos.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [],
                    "context7_errata": [],
                },
                "variables-tipos-y-constantes": {
                    "id": "variables-tipos-y-constantes",
                    "title": "Variables, tipos básicos y constantes",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 2,
                    "prerequisites": ["go-toolchain-y-modulos"],
                    "kb_file": ".ai_kb/conceptos/variables-tipos-y-constantes.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [],
                    "context7_errata": [],
                },
                "control-de-flujo-go": {
                    "id": "control-de-flujo-go",
                    "title": "Control de flujo: for, if y switch",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 3,
                    "prerequisites": ["variables-tipos-y-constantes"],
                    "kb_file": ".ai_kb/conceptos/control-de-flujo-go.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [],
                    "context7_errata": [],
                },
                "slices-y-maps-go": {
                    "id": "slices-y-maps-go",
                    "title": "Slices y maps",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 4,
                    "prerequisites": ["control-de-flujo-go"],
                    "kb_file": ".ai_kb/conceptos/slices-y-maps-go.md",
                    "recommended_practice_types": ["combined"],
                    "sources": [],
                    "context7_errata": [],
                },
            },
        }
        (self.root / ".ai_kb" / "syllabus.json").write_text(json.dumps(syllabus, indent=2), encoding="utf-8")
        update_mastery.cmd_init(self.root, if_missing=False, force=True)
        day1 = date(2026, 11, 30)
        update_mastery.cmd_start_lesson(
            self.root,
            concept_id="go-toolchain-y-modulos",
            theory_file="vault/01-Bloques-Teoricos/01-go-toolchain-y-modulos.md",
            today=day1,
        )
        update_mastery.cmd_record_quiz(self.root, concept_id="go-toolchain-y-modulos", passed=True, today=day1)
        update_mastery.cmd_record_review(
            self.root,
            concept_id="go-toolchain-y-modulos",
            tests_passed=True,
            senior_passed=True,
            hint_level=0,
            project_id=None,
            project_type=None,
            project_path=None,
            today=day1,
        )
        update_mastery.cmd_start_lesson(
            self.root,
            concept_id="variables-tipos-y-constantes",
            theory_file="vault/01-Bloques-Teoricos/02-variables-tipos-y-constantes.md",
            today=day1,
        )
        update_mastery.cmd_record_quiz(
            self.root, concept_id="variables-tipos-y-constantes", passed=True, today=day1
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_go_slices_and_control_flow_leakage_and_unlocking(self) -> None:
        guards = check_concept_bounds.load_adapter_guards(self.root / "adapters" / "go.yaml")
        self.assertGreaterEqual(len(guards), 5)

        allowed_early = ["go-toolchain-y-modulos", "variables-tipos-y-constantes"]

        # Quiz draft leaking inline slice literal and fenced if block MUST fail
        quiz_leaked = (
            "1. ¿Qué valor tiene `[]int{1, 2, 3}` tras declarar la variable?\n"
            "2. ¿Qué imprime este bloque?\n"
            "```go\n"
            "if total > 0 {\n"
            "    fmt.Println(total)\n"
            "}\n"
            "```\n"
        )
        res_bad = check_concept_bounds.audit_quiz_text(
            quiz_leaked, allowed_concepts=allowed_early, guards=guards
        )
        self.assertFalse(res_bad["ok"])
        guard_ids = {v["guard_id"] for v in res_bad["concept_violations"]}
        self.assertIn("slices", guard_ids)
        self.assertIn("control_flow_if", guard_ids)

        # Clean quiz without leaked constructs MUST pass (even with single-word inline `if` mention)
        quiz_clean = (
            "1. Explica con tus palabras la diferencia entre `var` y `const`.\n"
            "2. ¿Cuál es el valor cero de `int` y `bool`?\n"
            "3. ¿Por qué aún no usamos `if` aquí? Solo declara constantes.\n"
            "```go\n"
            "const puerto = 8080\n"
            "etiqueta := \"for_total\"\n"
            "```\n"
        )
        res_ok = check_concept_bounds.audit_quiz_text(
            quiz_clean, allowed_concepts=allowed_early, guards=guards
        )
        self.assertTrue(res_ok["ok"], f"Falsos positivos en quiz limpio: {res_ok}")

        # Unlocking custom-book slice ID and control-flow ID allows both constructs
        allowed_later = allowed_early + ["control-de-flujo-go", "slices-basico"]
        res_unlocked = check_concept_bounds.audit_quiz_text(
            quiz_leaked, allowed_concepts=allowed_later, guards=guards
        )
        self.assertTrue(res_unlocked["ok"], f"Debió desbloquearse: {res_unlocked}")

    def test_python_control_flow_exceptions_and_string_literal_precision(self) -> None:
        guards = check_concept_bounds.load_adapter_guards(self.root / "adapters" / "python.yaml")
        allowed = ["entorno-python-y-sintaxis", "tipos-basicos-y-colecciones-py"]

        # Strings and comments containing keywords like "if_valid" or "for_total" MUST NOT false-positive
        safe_code = (
            '# Ejemplo sin if ni try: solo constantes\n'
            'estado = "if_valid"\n'
            'etiqueta = "for_total"\n'
            'mensaje = "try: ok"\n'
            'total = 10 + 5\n'
        )
        safe_violations = check_concept_bounds.check_text_concept_bounds(
            safe_code, guards=guards, allowed_concepts=allowed, markdown_mode=None
        )
        self.assertEqual(safe_violations, [])

        # Real control-flow & exception constructs MUST be rejected
        leaked_code = (
            "valor = -1\n"
            "if valor < 0:\n"
            "    try:\n"
            "        raise ValueError('invalido')\n"
            "    except ValueError:\n"
            "        valor = 0\n"
        )
        violations = check_concept_bounds.check_text_concept_bounds(
            leaked_code, guards=guards, allowed_concepts=allowed, markdown_mode=None
        )
        ids = {v["guard_id"] for v in violations}
        self.assertIn("control_flow_if", ids)
        self.assertIn("exceptions", ids)

    def test_readme_checked_boxes_and_duplicate_output_detection(self) -> None:
        # 1. Pre-checked acceptance box `[x]` / `[X]` MUST fail
        readme_checked = _clean_go_readme().replace(
            "- [ ] Compila con `go test -v ./...`",
            "- [x] Compila con `go test -v ./...`",
        )
        issues_box = check_concept_bounds.check_readme_quality(readme_checked)
        self.assertTrue(any(i["code"] == "readme_checked_acceptance_box" for i in issues_box))

        # 2. Duplicate fenced block across flexible headings (### Contrato tecnico & ## EJEMPLOS) MUST fail
        readme_dup = (
            "# Ejercicio\n\n"
            "### Contrato tecnico\n"
            "```text\n"
            "nombre=Go\n"
            "puerto=8080\n"
            "activo=true\n"
            "```\n\n"
            "## EJEMPLOS de entrada y salida esperada\n"
            "```text\n"
            "nombre=Go\n"
            "puerto=8080\n"
            "activo=true\n"
            "```\n\n"
            "## Criterios de aceptación\n"
            "- [ ] Todo en verde\n"
        )
        issues_dup = check_concept_bounds.check_readme_quality(readme_dup)
        self.assertTrue(any(i["code"] == "readme_duplicate_output_block" for i in issues_dup))

        # 3. Clean README with inline `if`/`for` prose and distinct examples MUST pass
        self.assertEqual(check_concept_bounds.check_readme_quality(_clean_go_readme()), [])

    def test_scaffold_practice_enforces_v11_gates_and_allows_test_boilerplate(self) -> None:
        validator_file = self.root / "validator.json"
        validator_file.write_text(
            json.dumps(_approved_validator_report("variables-tipos-y-constantes")),
            encoding="utf-8",
        )

        # Case A: starter leaks `if` before control flow -> rejected deterministically
        manifest_if = self.root / "m_if.json"
        manifest_if.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "concept_id": "variables-tipos-y-constantes",
                    "modality": "isolated",
                    "level": "basic",
                    "target_subdir": "01-ejercicios",
                    "folder_name": "01-fuga-if",
                    "files": [
                        {"path": "README.md", "role": "readme", "content": _clean_go_readme()},
                        {
                            "path": "main.go",
                            "role": "starter",
                            "content": (
                                "package main\n\n"
                                "func main() {\n"
                                "\t// TODO: completar\n"
                                "\tx := 1\n"
                                "\tif x > 0 {\n"
                                "\t\t_ = x\n"
                                "\t}\n"
                                "}\n"
                            ),
                        },
                        {
                            "path": "main_test.go",
                            "role": "test",
                            "content": 'package main\nimport "testing"\nfunc TestOk(t *testing.T) {}\n',
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_if:
            scaffold_practice.cmd_scaffold(
                self.root, manifest_path=str(manifest_if), validator_report_path=str(validator_file), rounds=1
            )
        self.assertEqual(ctx_if.exception.code, "concept_guard_violation")

        # Case B: README with `[x]` box -> rejected deterministically
        manifest_box = self.root / "m_box.json"
        manifest_box.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "concept_id": "variables-tipos-y-constantes",
                    "modality": "isolated",
                    "level": "basic",
                    "target_subdir": "01-ejercicios",
                    "folder_name": "01-casilla-marcada",
                    "files": [
                        {
                            "path": "README.md",
                            "role": "readme",
                            "content": _clean_go_readme().replace("- [ ]", "- [X]", 1),
                        },
                        {
                            "path": "main.go",
                            "role": "starter",
                            "content": 'package main\n\n// TODO: implementar\nconst Nombre = "Go"\n',
                        },
                        {
                            "path": "main_test.go",
                            "role": "test",
                            "content": 'package main\nimport "testing"\nfunc TestNombre(t *testing.T) {\n\tif Nombre != "Go" { t.Fail() }\n}\n',
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(scaffold_practice.ScaffoldError) as ctx_box:
            scaffold_practice.cmd_scaffold(
                self.root, manifest_path=str(manifest_box), validator_report_path=str(validator_file), rounds=1
            )
        self.assertEqual(ctx_box.exception.code, "readme_checked_acceptance_box")

        # Case C: Clean basic manifest (with `if` ONLY inside test boilerplate and `"if_valid"` string in starter) -> PASSES!
        manifest_ok = self.root / "m_ok.json"
        manifest_ok.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "concept_id": "variables-tipos-y-constantes",
                    "modality": "isolated",
                    "level": "basic",
                    "target_subdir": "01-ejercicios",
                    "folder_name": "01-constantes-limpias",
                    "files": [
                        {"path": "README.md", "role": "readme", "content": _clean_go_readme()},
                        {
                            "path": "main.go",
                            "role": "starter",
                            "content": (
                                "package main\n\n"
                                "// TODO: completar constantes segun README\n"
                                'const Estado = "if_valid"\n'
                                'const Etiqueta = "for_total"\n'
                            ),
                        },
                        {
                            "path": "main_test.go",
                            "role": "test",
                            "content": (
                                'package main\nimport "testing"\n'
                                "func TestConstantes(t *testing.T) {\n"
                                '\tif Estado != "if_valid" {\n\t\tt.Fatal("bad")\n\t}\n'
                                "}\n"
                            ),
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        res_ok = scaffold_practice.cmd_scaffold(
            self.root, manifest_path=str(manifest_ok), validator_report_path=str(validator_file), rounds=1
        )
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["relative_dir"], "practica/01-ejercicios/01-constantes-limpias")

    def test_backward_compatibility_adapter_without_concept_guards_and_invalid_regex(self) -> None:
        # Legacy adapter YAML (v1.0 without concept_guards) MUST validate cleanly and yield 0 guards
        legacy_adapter = self.root / "adapters" / "go.yaml"
        legacy_adapter.write_text(
            'schema_version: 1\n'
            'language: "Go"\n'
            'slug: "go"\n'
            'file_extension: ".go"\n'
            'version_cmd: "go version"\n'
            'test_cmd: "go test ./..."\n'
            'format_cmd: "gofmt -l ."\n'
            'lint_cmd: "go vet ./..."\n'
            'optional_lint_cmd: "golangci-lint run"\n'
            'context7_library: "golang/go"\n'
            'official_docs_url: "https://go.dev/doc/"\n',
            encoding="utf-8",
        )
        parsed = doctor.parse_adapter_yaml(legacy_adapter)
        self.assertEqual(doctor.validate_adapter_data(parsed, expected_slug="go"), [])
        self.assertEqual(check_concept_bounds.load_adapter_guards(legacy_adapter), [])

        # CLI `check_concept_bounds.py quiz` runs cleanly with 0 guards on legacy adapter
        draft_file = self.root / "quiz.md"
        draft_file.write_text("1. ¿Qué es `[]int{1, 2}`?\n", encoding="utf-8")
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS_DIR / "check_concept_bounds.py"),
                "quiz",
                "--repo-root",
                str(self.root),
                "--input",
                str(draft_file),
                "--concept",
                "variables-tipos-y-constantes",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["guards_loaded"], 0)

        # Malformed regex in concept_guards MUST be caught by validate_adapter_data
        bad_adapter = dict(parsed)
        bad_adapter["concept_guards"] = [
            {
                "id": "broken_regex",
                "description_es": "Regex roto",
                "unlock_any_keywords": ["foo"],
                "patterns": ["[unclosed"],
            }
        ]
        errs = doctor.validate_adapter_data(bad_adapter, expected_slug="go")
        self.assertTrue(any("regex inválido" in e for e in errs))

    def test_quiz_validator_subagent_and_srs_session_hook_contract(self) -> None:
        # Subagent contract check
        qv_path = REPO_ROOT / ".agents" / "agents" / "quiz-validator.md"
        self.assertTrue(qv_path.is_file())
        fm = validate_repo._parse_frontmatter(qv_path)
        self.assertIsNotNone(fm)
        assert fm is not None
        self.assertEqual(fm.get("name"), "quiz-validator")
        self.assertEqual(fm.get("subagent"), "true")
        self.assertEqual(fm.get("mainAgent"), "false")
        self.assertEqual(fm.get("tools"), ["read_file"])

        # SRS session-hook includes theory_file and boundary lock instructions
        hook_out = srs.build_session_hook_output(
            {"cwd": str(self.root)}, fallback_repo_root=self.root, today=date(2026, 12, 2)
        )
        self.assertIn("injectSteps", hook_out)
        msg = hook_out["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("vault/01-Bloques-Teoricos/01-go-toolchain-y-modulos.md", msg)
        self.assertIn("unlocked_concepts", msg)
        self.assertIn("quiz-validator", msg)
        self.assertIn("check_concept_bounds.py quiz", msg)


if __name__ == "__main__":
    unittest.main()
