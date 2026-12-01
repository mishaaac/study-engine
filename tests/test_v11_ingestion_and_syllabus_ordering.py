"""Unit tests for v1.1 Bloque 2: two-phase ingestion, anti-teaser filtering,
6 pedagogical bands, global topological sort, scoped --replace-source, and v1.0 compatibility.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import merge_syllabus  # noqa: E402
import update_mastery  # noqa: E402
import validate_repo  # noqa: E402


class TestV11IngestionAndSyllabusOrdering(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".ai_kb").mkdir(parents=True)
        (self.root / "state").mkdir(parents=True)
        (self.root / "track.yaml").write_text(
            'schema_version: 1\n'
            'technology: "Python"\n'
            'technology_slug: "python"\n'
            'focus: "Backend y automatización"\n'
            'target_version: "3.12"\n'
            'source_mode: "books"\n'
            'adapter: "adapters/python.yaml"\n'
            'initial_level: "basic"\n'
            'created_at: "2026-11-30"\n'
            'languages:\n'
            '  student_facing: "es"\n'
            '  technical: "en"\n',
            encoding="utf-8",
        )
        update_mastery.cmd_init(self.root, if_missing=False, force=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _read_syllabus(self) -> dict:
        return json.loads((self.root / ".ai_kb" / "syllabus.json").read_text(encoding="utf-8"))

    def test_teaser_filtering_and_teaser_only_chapter(self) -> None:
        ch1_only_teasers = {
            "schema_version": 1,
            "book_slug": "libro-uno",
            "chapter_file": "01-intro.md",
            "suggested_module": {
                "id": "mod-01-intro-panoramica",
                "title_es": "Vistazo panorámico",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "consumo-api-http",
                    "title_es": "Consumo de APIs HTTP",
                    "level": "intermediate",
                    "pedagogical_band": 6,
                    "teaser": True,
                    "teaser_reason_es": "Demo motivacional del capítulo 1 sin explicación de red.",
                    "prerequisites": ["variables-y-tipos", "manejo-excepciones"],
                    "recommended_practice_types": ["combined"],
                    "section_hint": "Sección 1.4 Tour rápido",
                    "depth": "basic",
                },
                {
                    "id": "parseo-json",
                    "title_es": "Parseo de JSON",
                    "level": "intermediate",
                    "pedagogical_band": 6,
                    "teaser": True,
                    "teaser_reason_es": "Mencionado de pasada en el tour inicial.",
                    "prerequisites": ["diccionarios-y-listas"],
                    "recommended_practice_types": ["isolated"],
                    "section_hint": "Sección 1.4 Tour rápido",
                    "depth": "basic",
                },
            ],
        }
        res_teasers = merge_syllabus.merge_syllabus(self.root, input_payload=ch1_only_teasers)
        self.assertTrue(res_teasers["ok"])
        self.assertEqual(res_teasers["created_concepts"], [])
        self.assertEqual(res_teasers["created_modules"], [])
        self.assertEqual(len(res_teasers["skipped_teasers"]), 2)
        self.assertEqual(
            [t["id"] for t in res_teasers["skipped_teasers"]],
            ["consumo-api-http", "parseo-json"],
        )

        syllabus = self._read_syllabus()
        self.assertEqual(syllabus["concepts"], {})
        self.assertEqual(syllabus["modules"], [])

    def test_teaser_reappears_formally_in_later_chapter_or_second_book(self) -> None:
        # Same batch: Ch. 1 has teasers + Band 1; Ch. 2 has Band 2; Ch. 6 formally teaches HTTP
        batch = {
            "schema_version": 1,
            "technology_slug": "python",
            "verified_target_version": "3.12",
            "extractions": [
                {
                    "book_slug": "libro-uno",
                    "chapter_file": "01-bienvenida.md",
                    "suggested_module": {
                        "id": "mod-01-entorno",
                        "title_es": "Entorno y sintaxis mínima",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "entorno-python",
                            "title_es": "Instalación, intérprete y primer programa",
                            "level": "basic",
                            "pedagogical_band": 1,
                            "teaser": False,
                            "prerequisites": [],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.1 Instalación",
                            "depth": "basic",
                        },
                        {
                            "id": "consumo-api-http",
                            "title_es": "Consumo básico de APIs HTTP",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "teaser": True,
                            "teaser_reason_es": "Vistazo rápido en la introducción.",
                            "prerequisites": ["variables-y-operadores"],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "1.5 Demo HTTP",
                            "depth": "basic",
                        },
                        {
                            "id": "manejo-excepciones",
                            "title_es": "Manejo de excepciones try/except",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "teaser": True,
                            "teaser_reason_es": "Solo citado brevemente en el tour.",
                            "prerequisites": ["variables-y-operadores"],
                            "recommended_practice_types": ["debug"],
                            "section_hint": "1.5 Demo HTTP",
                            "depth": "basic",
                        },
                    ],
                },
                {
                    "book_slug": "libro-uno",
                    "chapter_file": "02-variables.md",
                    "suggested_module": {
                        "id": "mod-02-variables",
                        "title_es": "Variables y operadores",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "variables-y-operadores",
                            "title_es": "Variables, tipos primitivos y operadores",
                            "level": "basic",
                            "pedagogical_band": 2,
                            "teaser": False,
                            "prerequisites": ["entorno-python"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "2.1 Variables",
                            "depth": "basic",
                        }
                    ],
                },
                {
                    "book_slug": "libro-uno",
                    "chapter_file": "06-http-formal.md",
                    "suggested_module": {
                        "id": "mod-06-http",
                        "title_es": "HTTP y APIs",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "consumo-api-http",
                            "title_es": "Consumo básico de APIs HTTP",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "teaser": False,
                            "prerequisites": ["variables-y-operadores"],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "6.2 Peticiones GET y códigos de estado",
                            "depth": "basic",
                        }
                    ],
                },
            ],
        }

        res1 = merge_syllabus.merge_syllabus(self.root, input_payload=batch)
        self.assertTrue(res1["ok"])
        self.assertEqual(
            [t["id"] for t in res1["skipped_teasers"]],
            ["consumo-api-http", "manejo-excepciones"],
        )
        syllabus = self._read_syllabus()
        self.assertIn("consumo-api-http", syllabus["concepts"])
        self.assertNotIn("manejo-excepciones", syllabus["concepts"])
        # Only formal source (06-http-formal.md) is recorded — 01-bienvenida.md teaser is excluded
        self.assertEqual(
            [(s["book"], s["chapter"]) for s in syllabus["concepts"]["consumo-api-http"]["sources"]],
            [("libro-uno", "06-http-formal.md")],
        )

        # Second book: Ch. 1 teases `consumo-api-http` (must NOT pollute sources),
        # Ch. 4 formally teaches `manejo-excepciones` (must now enter cleanly)
        book2 = {
            "schema_version": 1,
            "extractions": [
                {
                    "book_slug": "libro-dos",
                    "chapter_file": "01-prefacio-tour.md",
                    "suggested_module": {
                        "id": "mod-01-entorno",
                        "title_es": "Entorno y sintaxis mínima",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "consumo-api-http",
                            "title_es": "Consumo básico de APIs HTTP",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "teaser": True,
                            "prerequisites": [],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "1.2 Spoiler HTTP",
                            "depth": "basic",
                        }
                    ],
                },
                {
                    "book_slug": "libro-dos",
                    "chapter_file": "04-excepciones.md",
                    "suggested_module": {
                        "id": "mod-06-http",
                        "title_es": "HTTP y APIs",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "manejo-excepciones",
                            "title_es": "Manejo de excepciones try/except",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "teaser": False,
                            "prerequisites": ["variables-y-operadores"],
                            "recommended_practice_types": ["debug"],
                            "section_hint": "4.1 Bloques try/except",
                            "depth": "basic",
                        }
                    ],
                },
            ],
        }
        res2 = merge_syllabus.merge_syllabus(self.root, input_payload=book2)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["created_concepts"], ["manejo-excepciones"])
        self.assertEqual(res2["merged_concepts"], [])
        syllabus2 = self._read_syllabus()
        self.assertEqual(
            [(s["book"], s["chapter"]) for s in syllabus2["concepts"]["consumo-api-http"]["sources"]],
            [("libro-uno", "06-http-formal.md")],
        )
        self.assertEqual(
            [(s["book"], s["chapter"]) for s in syllabus2["concepts"]["manejo-excepciones"]["sources"]],
            [("libro-dos", "04-excepciones.md")],
        )

    def test_global_topological_sort_with_six_pedagogical_bands(self) -> None:
        # Deliberately feed chapters in reverse pedagogical order (Band 6 in Ch. 1 ... Band 1 in Ch. 6)
        disordered_batch = {
            "schema_version": 1,
            "extractions": [
                {
                    "book_slug": "curso-desordenado",
                    "chapter_file": "01-apis-primero.md",
                    "suggested_module": {
                        "id": "mod-06-apis-errores",
                        "title_es": "Errores y APIs HTTP",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "consumo-api-http",
                            "title_es": "Consumo de APIs HTTP",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "prerequisites": [
                                "variables-y-operadores",
                                "colecciones-basicas",
                                "manejo-excepciones",
                            ],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "1.2 HTTP",
                            "depth": "basic",
                        },
                        {
                            "id": "manejo-excepciones",
                            "title_es": "Excepciones try/except",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "prerequisites": ["funciones-y-modulos"],
                            "recommended_practice_types": ["debug"],
                            "section_hint": "1.1 Excepciones",
                            "depth": "basic",
                        },
                    ],
                },
                {
                    "book_slug": "curso-desordenado",
                    "chapter_file": "02-colecciones.md",
                    "suggested_module": {
                        "id": "mod-04-colecciones",
                        "title_es": "Colecciones",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "colecciones-basicas",
                            "title_es": "Listas y diccionarios",
                            "level": "basic",
                            "pedagogical_band": 4,
                            "prerequisites": ["control-de-flujo"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "2.1 Colecciones",
                            "depth": "basic",
                        }
                    ],
                },
                {
                    "book_slug": "curso-desordenado",
                    "chapter_file": "03-funciones.md",
                    "suggested_module": {
                        "id": "mod-05-funciones",
                        "title_es": "Funciones y módulos",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "funciones-y-modulos",
                            "title_es": "Funciones, parámetros y módulos",
                            "level": "basic",
                            "pedagogical_band": 5,
                            "prerequisites": ["colecciones-basicas"],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "3.1 Funciones",
                            "depth": "basic",
                        }
                    ],
                },
                {
                    "book_slug": "curso-desordenado",
                    "chapter_file": "04-flujo.md",
                    "suggested_module": {
                        "id": "mod-03-flujo",
                        "title_es": "Control de flujo",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "control-de-flujo",
                            "title_es": "Condicionales if y bucles for/while",
                            "level": "basic",
                            "pedagogical_band": 3,
                            "prerequisites": ["variables-y-operadores"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "4.1 Flujo",
                            "depth": "basic",
                        }
                    ],
                },
                {
                    "book_slug": "curso-desordenado",
                    "chapter_file": "05-variables.md",
                    "suggested_module": {
                        "id": "mod-02-variables",
                        "title_es": "Variables y tipos",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "variables-y-operadores",
                            "title_es": "Variables, tipos, booleanos y operadores",
                            "level": "basic",
                            "pedagogical_band": 2,
                            "prerequisites": [],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "5.1 Variables",
                            "depth": "basic",
                        }
                    ],
                },
                {
                    "book_slug": "curso-desordenado",
                    "chapter_file": "06-entorno.md",
                    "suggested_module": {
                        "id": "mod-01-entorno",
                        "title_es": "Entorno y sintaxis mínima",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "entorno-minimo",
                            "title_es": "Instalación del entorno y primer programa",
                            "level": "basic",
                            "pedagogical_band": 1,
                            "prerequisites": [],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "6.1 Entorno",
                            "depth": "basic",
                        }
                    ],
                },
            ],
        }

        res = merge_syllabus.merge_syllabus(self.root, input_payload=disordered_batch)
        self.assertTrue(res["ok"])
        expected_order = [
            "entorno-minimo",
            "variables-y-operadores",
            "control-de-flujo",
            "colecciones-basicas",
            "funciones-y-modulos",
            "manejo-excepciones",
            "consumo-api-http",
        ]
        self.assertEqual(res["global_order"], expected_order)

        syllabus = self._read_syllabus()
        self.assertEqual(
            [m["id"] for m in syllabus["modules"]],
            [
                "mod-01-entorno",
                "mod-02-variables",
                "mod-03-flujo",
                "mod-04-colecciones",
                "mod-05-funciones",
                "mod-06-apis-errores",
            ],
        )
        # Verify update_mastery consumes the globally sorted syllabus in exact foundational order
        ordered_by_mastery = [c["id"] for c in update_mastery.ordered_syllabus_concepts(syllabus)]
        self.assertEqual(ordered_by_mastery, expected_order)
        next_sel = update_mastery.cmd_select_next(self.root)
        self.assertEqual(next_sel["concept_id"], "entorno-minimo")

    def test_fallback_band_inference_accuracy_and_word_boundaries(self) -> None:
        cases = [
            ("go-toolchain-y-modulos", "Entorno Go, módulos y estructura básica", "basic", 1),
            ("entorno-python-y-sintaxis", "Intérprete Python y sintaxis esencial", "basic", 1),
            ("variables-y-operadores", "Variables, tipos primitivos y booleanos", "basic", 2),
            # Must NOT trigger `if` inside "modificar" or `for` inside "formato"
            ("modificar-cadenas-formato", "Modificar texto y formato de cadenas", "basic", 2),
            ("control-de-flujo", "Condicionales if/else y bucles for/while", "basic", 3),
            # Must NOT trigger `io` inside "diccionario"
            ("listas-y-diccionarios", "Listas, tuplas y diccionarios en Python", "basic", 4),
            ("slices-y-maps", "Slices y maps con make", "basic", 4),
            ("funciones-y-modulos", "Funciones, parámetros, closures y módulos", "basic", 5),
            ("manejo-excepciones", "Manejo de excepciones try/except", "basic", 6),
            ("lectura-archivos-json", "Lectura de archivos y parseo JSON", "basic", 6),
            ("consumo-api-http", "Consumo de APIs REST por HTTP", "intermediate", 6),
            ("goroutines-y-canales", "Concurrencia con goroutines y channels", "intermediate", 6),
            # Level fallback when no keyword matches
            ("tema-neutro-basico", "Tema general sin palabras clave", "basic", 2),
            ("tema-neutro-intermedio", "Tema general sin palabras clave", "intermediate", 5),
            ("tema-neutro-avanzado", "Tema general sin palabras clave", "advanced", 6),
        ]
        for cid, title, level, expected_band in cases:
            with self.subTest(cid=cid):
                self.assertEqual(
                    merge_syllabus.infer_pedagogical_band(cid, title, level),
                    expected_band,
                )

    def test_safe_cycle_breaking_and_external_prerequisites_no_concept_loss(self) -> None:
        # Cycle 1 (2 nodes): variables (Band 2) <-> consumo-api-http (Band 6)
        # Cycle 2 (3 nodes): alpha (Band 2) -> gamma (Band 5) -> beta (Band 3) -> alpha
        # Plus self-prerequisite and an external/missing prerequisite
        cyclic_batch = {
            "schema_version": 1,
            "extractions": [
                {
                    "book_slug": "libro-ciclos",
                    "chapter_file": "01-mix.md",
                    "suggested_module": {
                        "id": "mod-01-mix",
                        "title_es": "Módulo mixto",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "consumo-api-http",
                            "title_es": "Consumo de APIs HTTP",
                            "level": "basic",
                            "pedagogical_band": 6,
                            "prerequisites": [
                                "variables-y-tipos",
                                "consumo-api-http",
                                "tema-externo-inexistente",
                            ],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "1.1",
                            "depth": "basic",
                        },
                        {
                            "id": "variables-y-tipos",
                            "title_es": "Variables y tipos",
                            "level": "basic",
                            "pedagogical_band": 2,
                            "prerequisites": ["consumo-api-http"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.2",
                            "depth": "basic",
                        },
                        {
                            "id": "alpha-operadores",
                            "title_es": "Operadores básicos",
                            "level": "basic",
                            "pedagogical_band": 2,
                            "prerequisites": ["gamma-funciones"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.3",
                            "depth": "basic",
                        },
                        {
                            "id": "beta-bucles",
                            "title_es": "Bucles for",
                            "level": "basic",
                            "pedagogical_band": 3,
                            "prerequisites": ["alpha-operadores"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.4",
                            "depth": "basic",
                        },
                        {
                            "id": "gamma-funciones",
                            "title_es": "Funciones reutilizables",
                            "level": "basic",
                            "pedagogical_band": 5,
                            "prerequisites": ["beta-bucles"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.5",
                            "depth": "basic",
                        },
                    ],
                }
            ],
        }

        res = merge_syllabus.merge_syllabus(self.root, input_payload=cyclic_batch)
        self.assertTrue(res["ok"])
        self.assertEqual(res["totals"]["concepts"], 5)

        warning_codes = {w["code"] for w in res["warnings"]}
        self.assertIn("self_prerequisite_ignored", warning_codes)
        self.assertIn("external_prerequisite_ignored", warning_codes)
        self.assertIn("cycle_edge_broken", warning_codes)

        syllabus = self._read_syllabus()
        # Resulting syllabus MUST pass strict validate_syllabus (0 cycles, 0 broken refs)
        val = merge_syllabus.validate_syllabus(syllabus)
        self.assertTrue(val["valid"])

        # Cycle broke on the most foundational pivot (`variables-y-tipos`), preserving
        # `consumo-api-http -> variables-y-tipos` and placing Band 2 before Band 6!
        self.assertEqual(syllabus["concepts"]["variables-y-tipos"]["prerequisites"], [])
        self.assertEqual(
            syllabus["concepts"]["consumo-api-http"]["prerequisites"],
            ["variables-y-tipos"],
        )
        order = res["global_order"]
        self.assertLess(order.index("variables-y-tipos"), order.index("consumo-api-http"))
        self.assertLess(order.index("alpha-operadores"), order.index("beta-bucles"))
        self.assertLess(order.index("beta-bucles"), order.index("gamma-funciones"))

    def test_batch_multi_input_cli_input_dir_single_draft_and_scoped_replace_source(self) -> None:
        drafts_dir = self.root / ".ai_kb" / "tmp" / "drafts"
        drafts_dir.mkdir(parents=True)

        d1 = drafts_dir / "libro-uno__01-intro.json"
        d1.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "book_slug": "libro-uno",
                    "chapter_file": "01-intro.md",
                    "suggested_module": {
                        "id": "mod-01-base",
                        "title_es": "Fundamentos",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "entorno-python",
                            "title_es": "Entorno Python",
                            "level": "basic",
                            "pedagogical_band": 1,
                            "prerequisites": [],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.1 Entorno v1",
                            "depth": "basic",
                        },
                        {
                            "id": "concepto-compartido",
                            "title_es": "Variables y tipos",
                            "level": "basic",
                            "pedagogical_band": 2,
                            "prerequisites": ["entorno-python"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.2 Intro v1",
                            "depth": "basic",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        d2 = drafts_dir / "libro-uno__02-profundo.json"
        d2.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "book_slug": "libro-uno",
                    "chapter_file": "02-profundo.md",
                    "suggested_module": {
                        "id": "mod-01-base",
                        "title_es": "Fundamentos",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "concepto-compartido",
                            "title_es": "Variables y tipos",
                            "level": "basic",
                            "pedagogical_band": 2,
                            "prerequisites": ["entorno-python"],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "2.1 Tipos en detalle",
                            "depth": "basic",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 1. Batch merge via --input-dir
        out_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf):
            rc = merge_syllabus.main(
                [
                    "--repo-root",
                    str(self.root),
                    "--input-dir",
                    str(drafts_dir),
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        res1 = json.loads(out_buf.getvalue())
        self.assertTrue(res1["ok"])
        self.assertEqual(res1["totals"]["concepts"], 2)

        # 2. Modify ONLY 01-intro.md (dropping `concepto-compartido` from 01-intro) and pass
        #    --replace-source for BOTH 01-intro.md (in batch) AND 02-profundo.md (NOT in batch!).
        #    Refinement #1: 02-profundo.md MUST NOT be stripped because it is not in the batch!
        d1_updated = self.root / ".ai_kb" / "tmp" / "d1_updated.json"
        d1_updated.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "book_slug": "libro-uno",
                    "chapter_file": "01-intro.md",
                    "suggested_module": {
                        "id": "mod-01-base",
                        "title_es": "Fundamentos",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "entorno-python",
                            "title_es": "Entorno Python",
                            "level": "basic",
                            "pedagogical_band": 1,
                            "prerequisites": [],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "1.1 Entorno v2",
                            "depth": "basic",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        d3 = self.root / ".ai_kb" / "tmp" / "d3_flujo.json"
        d3.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "book_slug": "libro-uno",
                    "chapter_file": "03-flujo.md",
                    "suggested_module": {
                        "id": "mod-01-base",
                        "title_es": "Fundamentos",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "control-de-flujo",
                            "title_es": "Control de flujo",
                            "level": "basic",
                            "pedagogical_band": 3,
                            "prerequisites": ["concepto-compartido"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "3.1 Condicionales",
                            "depth": "basic",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # Merge using multiple --input flags
        out_buf2 = io.StringIO()
        with contextlib.redirect_stdout(out_buf2):
            rc2 = merge_syllabus.main(
                [
                    "--repo-root",
                    str(self.root),
                    "--input",
                    str(d1_updated),
                    "--input",
                    str(d3),
                    "--replace-source",
                    "libro-uno/01-intro.md",
                    "--replace-source",
                    "libro-uno/02-profundo.md",
                    "--json",
                ]
            )
        self.assertEqual(rc2, 0)
        res2 = json.loads(out_buf2.getvalue())
        self.assertTrue(res2["ok"])
        warn_codes = [w["code"] for w in res2["warnings"]]
        self.assertIn("replace_source_not_in_batch", warn_codes)

        syllabus = self._read_syllabus()
        # 01-intro.md was replaced -> removed from concepto-compartido & refreshed on entorno-python
        self.assertEqual(
            syllabus["concepts"]["entorno-python"]["sources"][0]["section_hint"],
            "1.1 Entorno v2",
        )
        # 02-profundo.md was NOT in the batch -> MUST remain intact on concepto-compartido!
        self.assertEqual(
            [(s["book"], s["chapter"]) for s in syllabus["concepts"]["concepto-compartido"]["sources"]],
            [("libro-uno", "02-profundo.md")],
        )

    def test_backward_compatibility_v10_syllabus_and_second_book_preserves_mastered(self) -> None:
        # Pure v1.0 syllabus.json with NO pedagogical_band keys
        legacy_v10 = {
            "schema_version": 1,
            "technology_slug": "go",
            "verified_target_version": "1.24",
            "modules": [
                {
                    "id": "mod-01-fundamentos",
                    "order": 1,
                    "title": "Fundamentos Go",
                    "level": "basic",
                    "concept_ids": ["go-toolchain", "variables-y-tipos", "slices-basico"],
                }
            ],
            "concepts": {
                "go-toolchain": {
                    "id": "go-toolchain",
                    "title": "Entorno Go y módulos",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 1,
                    "prerequisites": [],
                    "kb_file": ".ai_kb/conceptos/go-toolchain.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [
                        {
                            "book": "learning-go",
                            "chapter": "01-entorno.md",
                            "depth": "basic",
                            "section_hint": "Cap 1",
                        }
                    ],
                    "context7_errata": [],
                },
                "variables-y-tipos": {
                    "id": "variables-y-tipos",
                    "title": "Variables y tipos primitivos",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 2,
                    "prerequisites": ["go-toolchain"],
                    "kb_file": ".ai_kb/conceptos/variables-y-tipos.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [
                        {
                            "book": "learning-go",
                            "chapter": "02-tipos.md",
                            "depth": "basic",
                            "section_hint": "Cap 2",
                        }
                    ],
                    "context7_errata": [],
                },
                "slices-basico": {
                    "id": "slices-basico",
                    "title": "Slices básicos",
                    "module_id": "mod-01-fundamentos",
                    "level": "basic",
                    "order": 3,
                    "prerequisites": ["variables-y-tipos"],
                    "kb_file": ".ai_kb/conceptos/slices-basico.md",
                    "recommended_practice_types": ["isolated"],
                    "sources": [
                        {
                            "book": "learning-go",
                            "chapter": "03-slices.md",
                            "depth": "basic",
                            "section_hint": "Cap 3",
                        }
                    ],
                    "context7_errata": [],
                },
            },
        }
        syllabus_path = self.root / ".ai_kb" / "syllabus.json"
        syllabus_path.write_text(json.dumps(legacy_v10, ensure_ascii=False, indent=2), encoding="utf-8")

        # Validate v1.0 syllabus directly (strictly backward compatible)
        val_legacy = merge_syllabus.validate_syllabus(legacy_v10)
        self.assertTrue(val_legacy["valid"])

        # Seed real student progress: go-toolchain & variables-y-tipos mastered, slices-basico in_progress
        progress = json.loads((self.root / "state" / "progreso.json").read_text(encoding="utf-8"))
        progress["active_concept"] = "slices-basico"
        progress["unlocked_concepts"] = ["go-toolchain", "variables-y-tipos"]
        progress["concepts"] = {
            "go-toolchain": {"status": "mastered", "mastery_score": 100},
            "variables-y-tipos": {"status": "mastered", "mastery_score": 100},
            "slices-basico": {"status": "in_progress", "mastery_score": 0},
        }
        progress_path = self.root / "state" / "progreso.json"
        progress_before = json.dumps(progress, ensure_ascii=False, indent=2) + "\n"
        progress_path.write_text(progress_before, encoding="utf-8")

        # Merge Book 2 enriching `slices-basico` + adding Band 3 `control-de-flujo` + Band 6 `cliente-http`
        book2 = {
            "schema_version": 1,
            "extractions": [
                {
                    "book_slug": "go-en-accion",
                    "chapter_file": "01-http-y-flujo.md",
                    "suggested_module": {
                        "id": "mod-01-fundamentos",
                        "title_es": "Fundamentos Go",
                        "level": "basic",
                    },
                    "concepts": [
                        {
                            "id": "cliente-http-go",
                            "title_es": "Cliente HTTP con net/http",
                            "level": "basic",
                            "prerequisites": ["variables-y-tipos"],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "Cap 1 HTTP",
                            "depth": "basic",
                        },
                        {
                            "id": "control-de-flujo-go",
                            "title_es": "Control de flujo if, for y switch",
                            "level": "basic",
                            "prerequisites": ["variables-y-tipos"],
                            "recommended_practice_types": ["isolated"],
                            "section_hint": "Cap 1 Flujo",
                            "depth": "basic",
                        },
                        {
                            "id": "slices-basico",
                            "title_es": "Slices básicos",
                            "level": "basic",
                            "prerequisites": ["variables-y-tipos"],
                            "recommended_practice_types": ["combined"],
                            "section_hint": "Cap 1 Slices",
                            "depth": "basic",
                        },
                    ],
                }
            ],
        }
        res = merge_syllabus.merge_syllabus(self.root, input_payload=book2)
        self.assertTrue(res["ok"])
        self.assertTrue(res["progress_preserved"])
        self.assertEqual(res["enriched_progressed_concepts"], ["slices-basico"])
        # state/progreso.json is 100% untouched byte-for-byte
        self.assertEqual(progress_path.read_text(encoding="utf-8"), progress_before)

        syllabus_after = self._read_syllabus()
        mod_cids = syllabus_after["modules"][0]["concept_ids"]
        # Mastered concepts stay first in exact prior order; unmastered ordered by band (3 < 4 < 6)
        self.assertEqual(
            mod_cids,
            [
                "go-toolchain",
                "variables-y-tipos",
                "control-de-flujo-go",
                "slices-basico",
                "cliente-http-go",
            ],
        )
        self.assertEqual(len(syllabus_after["concepts"]["slices-basico"]["sources"]), 2)

        # Invalid pedagogical_band (0, 7, True) rejected cleanly
        for bad_band in (0, 7, True, "high"):
            bad = json.loads(json.dumps(syllabus_after))
            bad["concepts"]["slices-basico"]["pedagogical_band"] = bad_band
            with self.assertRaises(merge_syllabus.SyllabusError) as ctx:
                merge_syllabus.validate_syllabus(bad)
            self.assertEqual(ctx.exception.code, "invalid_pedagogical_band")

    def test_agent_and_skill_v11_b2_contracts(self) -> None:
        extractor_path = REPO_ROOT / ".agents" / "agents" / "chapter-extractor.md"
        fm = validate_repo._parse_frontmatter(extractor_path)
        self.assertIsNotNone(fm)
        self.assertEqual(fm["name"], "chapter-extractor")
        self.assertEqual(fm["tools"], ["read_file"])

        extractor_text = extractor_path.read_text(encoding="utf-8")
        self.assertIn("teaser", extractor_text)
        self.assertIn("teaser_reason_es", extractor_text)
        self.assertIn("pedagogical_band", extractor_text)
        self.assertIn("NEVER bundle distinct topics", extractor_text)

        skill_path = REPO_ROOT / ".agents" / "skills" / "ingest-books" / "SKILL.md"
        skill_text = skill_path.read_text(encoding="utf-8")
        self.assertIn("Phase A", skill_text)
        self.assertIn("Phase B", skill_text)
        self.assertIn(".ai_kb/tmp/drafts", skill_text)
        self.assertIn("rm -rf .ai_kb/tmp/drafts", skill_text)
        self.assertIn("has_work == false", skill_text)
        self.assertIn("--input-dir .ai_kb/tmp/drafts", skill_text)


if __name__ == "__main__":
    unittest.main()
