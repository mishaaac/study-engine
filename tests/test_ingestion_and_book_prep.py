"""Unit tests for check_books_format.py, book_prep.py, official_sources.py, and merge_syllabus.py."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import book_prep  # noqa: E402
import check_books_format  # noqa: E402
import merge_syllabus  # noqa: E402
import official_sources  # noqa: E402
import update_mastery  # noqa: E402


def _create_synthetic_epub(epub_path: Path, *, encrypted: bool = False) -> None:
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        "<rootfiles>"
        '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles>"
        "</container>"
    )
    opf_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Libro Demo</dc:title></metadata>'
        "<manifest>"
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
        "</manifest>"
        "<spine>"
        '<itemref idref="nav"/>'
        '<itemref idref="ch1"/>'
        '<itemref idref="ch2"/>'
        "</spine>"
        "</package>"
    )
    nav_xhtml = "<html><body><nav><h1>Indice</h1><ul><li>Cap 1</li></ul></nav></body></html>"
    ch1_xhtml = (
        "<html><head><title>Cap 1</title><style>body{color:red;}</style></head><body>"
        "<h1>Capítulo 1: Variables y Tipos</h1>"
        "<p>En este capítulo introducimos tipos estáticos, <strong>valores cero</strong> y constantes "
        "con ejemplos claros en código ejecutable para practicar fundamentos.</p>"
        "<pre><code>var x int = 42\nfmt.Println(x)</code></pre>"
        "<ul><li>Tipado fuerte</li><li>Valores cero deterministas</li></ul>"
        "</body></html>"
    )
    ch2_xhtml = (
        "<html><body>"
        "<h1>Capítulo 2: Funciones y Errores</h1>"
        "<p>Las funciones en Go soportan retornos múltiples y errores explícitos como valores "
        "sin necesidad de excepciones ocultas en el flujo de control.</p>"
        "<blockquote>Comprueba siempre err != nil antes de usar el valor.</blockquote>"
        "</body></html>"
    )
    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", opf_xml)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml)
        zf.writestr("OEBPS/ch1.xhtml", ch1_xhtml)
        zf.writestr("OEBPS/ch2.xhtml", ch2_xhtml)
        if encrypted:
            zf.writestr(
                "META-INF/encryption.xml",
                "<encryption><EncryptedData><CipherData/></EncryptedData></encryption>",
            )


class TestBookPrepAndFormatChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "libros_raw").mkdir()
        (self.root / ".ai_kb").mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_demo_book_passes_check_books_format_and_hash_dedup(self) -> None:
        shutil.copytree(REPO_ROOT / "examples" / "demo-book", self.root / "libros_raw" / "demo-go")
        report, synced = check_books_format.scan_books(self.root)
        self.assertTrue(report["valid"])
        self.assertTrue(report["has_work"])
        self.assertEqual(report["summary"]["total_chapters"], 2)
        self.assertIsNotNone(synced)

        for ch_name in ("01-fundamentos-y-tipos.md", "02-funciones-y-errores.md"):
            ok, _ = check_books_format.record_chapter(
                repo_root=self.root,
                book_slug="demo-go",
                chapter_name=ch_name,
                status="processed",
                concepts=["concepto-demo"],
                book_title="Demo Go",
                edition_hint="Go 1.21+",
            )
            self.assertTrue(ok)

        report2, _ = check_books_format.scan_books(self.root)
        self.assertTrue(report2["valid"])
        self.assertFalse(report2["has_work"])
        self.assertEqual(report2["summary"]["processed"], 2)

        # Modifying a chapter flips status to 'modified'
        ch1 = self.root / "libros_raw" / "demo-go" / "01-fundamentos-y-tipos.md"
        ch1.write_text(ch1.read_text(encoding="utf-8") + "\nNota extra.\n", encoding="utf-8")
        report3, _ = check_books_format.scan_books(self.root)
        self.assertTrue(report3["has_work"])
        self.assertEqual(report3["summary"]["modified"], 1)

    def test_book_prep_markdown_preserves_code_fences_and_passes_validator(self) -> None:
        mono_md = self.root / "mi-libro-go.md"
        mono_md.write_text(
            "# Capítulo 1: Entorno y Tipos\n\n"
            "Introducción detallada al compilador y tipos básicos.\n\n"
            "```python\n"
            "# Este comentario dentro de un bloque de código NO debe dividir capítulos\n"
            "x = 10\n"
            "```\n\n"
            "Texto adicional para asegurar longitud suficiente del primer capítulo.\n\n"
            "# Capítulo 2: Funciones y Errores\n\n"
            "Explicación completa sobre funciones, retornos múltiples y manejo explícito de errores.\n",
            encoding="utf-8",
        )

        # Dry run writes nothing
        dry = book_prep.prepare_book(
            input_path=mono_md,
            repo_root=self.root,
            book_slug="mi-libro-go",
            dry_run=True,
        )
        self.assertTrue(dry["ok"])
        self.assertEqual(dry["chapters_count"], 2)
        self.assertFalse((self.root / "libros_raw" / "mi-libro-go").exists())

        # Actual split
        res = book_prep.prepare_book(
            input_path=mono_md,
            repo_root=self.root,
            book_slug="mi-libro-go",
        )
        self.assertEqual(res["chapters_count"], 2)
        self.assertEqual(res["chapters"][0]["filename"], "01-entorno-y-tipos.md")
        self.assertEqual(res["chapters"][1]["filename"], "02-funciones-y-errores.md")

        # Must pass check_books_format 100%
        scan, _ = check_books_format.scan_books(self.root)
        self.assertTrue(scan["valid"])
        self.assertEqual(scan["summary"]["total_chapters"], 2)

        # Overwrite refused without --force, allowed with --force
        with self.assertRaises(book_prep.BookPrepError) as ctx:
            book_prep.prepare_book(input_path=mono_md, repo_root=self.root, book_slug="mi-libro-go")
        self.assertEqual(ctx.exception.code, "destination_not_empty")

        forced = book_prep.prepare_book(
            input_path=mono_md, repo_root=self.root, book_slug="mi-libro-go", force=True
        )
        self.assertTrue(forced["ok"])

    def test_book_prep_epub_stdlib_and_drm_rejection(self) -> None:
        epub_ok = self.root / "curso-go.epub"
        _create_synthetic_epub(epub_ok, encrypted=False)

        res = book_prep.prepare_book(
            input_path=epub_ok,
            repo_root=self.root,
            book_slug="curso-go",
        )
        self.assertEqual(res["input_format"], "epub")
        self.assertEqual(res["backend"], "stdlib-zipfile-htmlparser")
        self.assertEqual(res["chapters_count"], 2)
        self.assertEqual(res["chapters"][0]["filename"], "01-variables-y-tipos.md")
        self.assertEqual(res["chapters"][1]["filename"], "02-funciones-y-errores.md")

        ch1_text = (self.root / "libros_raw" / "curso-go" / "01-variables-y-tipos.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("**valores cero**", ch1_text)
        self.assertIn("```", ch1_text)
        self.assertNotIn("color:red", ch1_text)

        scan, _ = check_books_format.scan_books(self.root)
        self.assertTrue(scan["valid"])

        # DRM-protected EPUB fails cleanly
        epub_drm = self.root / "drm.epub"
        _create_synthetic_epub(epub_drm, encrypted=True)
        with self.assertRaises(book_prep.BookPrepError) as ctx:
            book_prep.prepare_book(input_path=epub_drm, repo_root=self.root, book_slug="drm")
        self.assertEqual(ctx.exception.code, "drm_protected_epub")

    def test_book_prep_pdf_missing_backend_and_page_splitting(self) -> None:
        fake_pdf = self.root / "manual.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4\n")

        with self.assertRaises(book_prep.BookPrepError) as ctx:
            book_prep.prepare_book(
                input_path=fake_pdf,
                repo_root=self.root,
                book_slug="manual-pdf",
                pdf_backends_override=[],
            )
        self.assertEqual(ctx.exception.code, "missing_pdf_backend")
        self.assertIn("poppler-utils", ctx.exception.hint_es)
        self.assertIn("pypdf", ctx.exception.hint_es)

        # Heading-based split
        pages_with_chapters = [
            "Capítulo 1: Fundamentos\n\n" + ("Texto detallado del primer capítulo. " * 6),
            "Capítulo 2: Estructuras\n\n" + ("Texto detallado del segundo capítulo. " * 6),
        ]
        chs = book_prep.split_pdf_pages(pages_with_chapters, fallback_title="Manual")
        self.assertEqual(len(chs), 2)

        # Page chunk fallback when no chapter headings exist
        plain_pages = [f"Contenido técnico de la página {i}. " * 5 for i in range(1, 6)]
        chunked = book_prep.split_pdf_pages(
            plain_pages, fallback_title="Manual", pages_per_chapter=2
        )
        self.assertEqual(len(chunked), 3)


class TestOfficialSourcesAndSyllabusMerge(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".ai_kb").mkdir()
        (self.root / "state").mkdir()
        shutil.copy2(REPO_ROOT / "official_sources.yaml", self.root / "official_sources.yaml")
        update_mastery.cmd_init(self.root, if_missing=False, force=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_validate_bundled_official_sources_and_export_merge(self) -> None:
        data, summary = official_sources.load_official_sources(self.root, require_bundled=True)
        self.assertTrue(summary["valid"])
        self.assertEqual(set(summary["technologies"].keys()), {"go", "python", "typescript", "rust"})

        # Verify CLI accepts --repo-root and --file both before and after subcommands
        out_before = self.root / ".ai_kb" / "batch_before.json"
        out_after = self.root / ".ai_kb" / "batch_after.json"
        catalog = self.root / "official_sources.yaml"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                official_sources.main(
                    [
                        "--repo-root",
                        str(self.root),
                        "--file",
                        str(catalog),
                        "export-batch",
                        "--slug",
                        "python",
                        "--output",
                        str(out_before),
                        "--json",
                    ]
                ),
                0,
            )
            self.assertEqual(
                official_sources.main(
                    [
                        "export-batch",
                        "--repo-root",
                        str(self.root),
                        "--file",
                        str(catalog),
                        "--slug",
                        "python",
                        "--output",
                        str(out_after),
                        "--json",
                    ]
                ),
                0,
            )
            self.assertEqual(
                official_sources.main(
                    ["validate", "--file", str(catalog), "--require-bundled", "--json"]
                ),
                0,
            )
            self.assertEqual(
                official_sources.main(
                    ["show", "--file", str(catalog), "--slug", "python", "--json"]
                ),
                0,
            )
        self.assertEqual(
            out_before.read_text(encoding="utf-8"),
            out_after.read_text(encoding="utf-8"),
        )

        batch = official_sources.build_official_batch(data, tech_slug="go", target_version="1.24")
        merge_res = merge_syllabus.merge_syllabus(self.root, input_payload=batch)
        self.assertTrue(merge_res["ok"])
        self.assertGreaterEqual(len(merge_res["created_concepts"]), 10)
        self.assertTrue(merge_res["progress_preserved"])

        # Add a real book later covering an existing official concept -> enriches without duplicates
        progress_before = (self.root / "state" / "progreso.json").read_text(encoding="utf-8")
        book2_extraction = {
            "schema_version": 1,
            "book_slug": "learning-go",
            "chapter_file": "02-types.md",
            "suggested_module": {
                "id": "mod-01-fundamentos-go",
                "title_es": "Fundamentos y tipos en Go",
                "level": "basic",
            },
            "concepts": [
                {
                    "id": "variables-tipos-y-constantes",
                    "title_es": "Variables, tipos básicos, valores cero y constantes",
                    "level": "basic",
                    "depth": "basic",
                    "prerequisites": ["go-toolchain-y-modulos"],
                    "recommended_practice_types": ["isolated", "combined"],
                    "section_hint": "Cap. 2 Predeclared Types",
                }
            ],
        }
        merge_res2 = merge_syllabus.merge_syllabus(self.root, input_payload=book2_extraction)
        self.assertEqual(merge_res2["created_concepts"], [])
        self.assertEqual(merge_res2["merged_concepts"], ["variables-tipos-y-constantes"])

        syllabus = json.loads((self.root / ".ai_kb" / "syllabus.json").read_text(encoding="utf-8"))
        sources = syllabus["concepts"]["variables-tipos-y-constantes"]["sources"]
        self.assertEqual(len(sources), 2)
        self.assertEqual(
            (self.root / "state" / "progreso.json").read_text(encoding="utf-8"),
            progress_before,
        )

    def test_official_sources_rejects_prerequisite_cycle(self) -> None:
        bad_yaml = (
            'schema_version: 1\n'
            'default_strategy:\n'
            '  context7_enabled: true\n'
            '  fallback_behavior: "use_context7"\n'
            '  notes_es: "Nota"\n'
            'technologies:\n'
            '  demo:\n'
            '    technology: "Demo"\n'
            '    slug: "demo"\n'
            '    context7_library: "demo/demo"\n'
            '    official_docs:\n'
            '      - title: "Docs"\n'
            '        url: "https://example.com"\n'
            '        level: "basic"\n'
            '    modules:\n'
            '      - id: "mod-01-demo"\n'
            '        order: 1\n'
            '        title: "Demo"\n'
            '        level: "basic"\n'
            '        concepts:\n'
            '          - id: "a"\n'
            '            title: "A"\n'
            '            level: "basic"\n'
            '            prerequisites: ["b"]\n'
            '            recommended_practice_types: ["isolated"]\n'
            '            section_hint: "Ref A"\n'
            '            context7_query: "q a"\n'
            '          - id: "b"\n'
            '            title: "B"\n'
            '            level: "basic"\n'
            '            prerequisites: ["a"]\n'
            '            recommended_practice_types: ["isolated"]\n'
            '            section_hint: "Ref B"\n'
            '            context7_query: "q b"\n'
        )
        parsed = official_sources.parse_yaml_text(bad_yaml)
        with self.assertRaises(official_sources.OfficialSourcesError) as ctx:
            official_sources.validate_official_sources(parsed)
        self.assertEqual(ctx.exception.code, "prerequisite_cycle")


if __name__ == "__main__":
    unittest.main()
