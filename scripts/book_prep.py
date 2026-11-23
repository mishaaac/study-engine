#!/usr/bin/env python3
"""Optional local book converter & chapter splitter for Study Engine (Phase 4).

Converts a monolithic `.md`/`.markdown`, `.epub`, or `.pdf` file into numbered
chapters `NN-<slug>.md` inside `libros_raw/<book-slug>/` that are 100%
compatible with `scripts/check_books_format.py`.

Backend priority (zero hard third-party dependencies):
- Markdown (`.md`, `.markdown`): Python standard library (fence-aware heading split).
- EPUB (`.epub`): Python standard library (`zipfile` + `xml.etree.ElementTree` + `html.parser`).
- PDF (`.pdf`): Optional external tools detected cleanly without crashing:
  1. `pdftotext` (Poppler CLI)
  2. `pypdf` / `PyPDF2` / `fitz` (PyMuPDF) if installed in Python
  3. `mutool` (MuPDF CLI)
  If none is installed, returns a clear actionable Spanish guide.

Designed to be run locally by the student from their terminal. Uses only the
Python 3 standard library (Python 3.9+).
"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".md", ".markdown", ".epub", ".pdf"})
BOOK_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CHAPTER_FILE_RE = re.compile(r"^([0-9]{2})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
IGNORED_NAMES: frozenset[str] = frozenset({".gitkeep", ".DS_Store", "Thumbs.db"})

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
CHAPTER_PREFIX_STRIP_RE = re.compile(
    r"^(?:cap[ií]tulo|chapter|parte|part|unidad|unit|secci[oó]n|section|lecci[oó]n|lesson)?\s*"
    r"(?:[0-9]+|[ivxlcdm]+)?\s*[:.\-–—]+\s*",
    re.IGNORECASE,
)
PDF_CHAPTER_HEADING_RE = re.compile(
    r"^\s*(?:(?:CHAPTER|Chapter|CAP[IÍ]TULO|Cap[ií]tulo|PART|Part|PARTE|Parte)\s+"
    r"(?:[0-9]{1,3}|[IVXLCDM]{1,6})\b.*)\s*$"
)
PDF_NUMBERED_HEADING_RE = re.compile(r"^\s*([0-9]{1,2})\.\s+([A-ZÁÉÍÓÚÑ][^\n]{3,90})\s*$")


class BookPrepError(ValueError):
    """Structured error carrying a Spanish message and optional actionable hint."""

    def __init__(self, message_es: str, code: str = "book_prep_error", hint_es: str = "") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code
        self.hint_es = hint_es


@dataclass
class PreparedChapter:
    title: str
    content: str
    filename: str = ""


def ascii_kebab(text: str, *, max_len: int = 50) -> str:
    """Convert arbitrary text to lowercase ASCII kebab-case matching check_books_format.py."""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")
    if len(slug) > max_len:
        truncated = slug[:max_len].rstrip("-")
        if "-" in truncated and len(truncated) > 12:
            truncated = truncated.rsplit("-", 1)[0]
        slug = truncated.strip("-")
    return slug


def _clean_chapter_slug(title: str, fallback: str) -> str:
    stripped = CHAPTER_PREFIX_STRIP_RE.sub("", title.strip()).strip()
    slug = ascii_kebab(stripped) or ascii_kebab(title) or ascii_kebab(fallback) or "capitulo"
    return slug


def _normalize_markdown(text: str) -> str:
    clean = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in clean.splitlines()]
    collapsed: list[str] = []
    blank_run = 0
    for line in lines:
        if not line.strip():
            blank_run += 1
            if blank_run <= 1:
                collapsed.append("")
        else:
            blank_run = 0
            collapsed.append(line)
    return "\n".join(collapsed).strip() + "\n"


def _assign_chapter_filenames(chapters: list[PreparedChapter]) -> list[PreparedChapter]:
    if not chapters:
        raise BookPrepError(
            "No se extrajo contenido suficiente para generar capítulos.",
            code="no_chapters_extracted",
            hint_es="Verifica que el archivo de entrada contenga texto legible o reduce --min-chars.",
        )
    if len(chapters) > 99:
        raise BookPrepError(
            f"Se detectaron {len(chapters)} capítulos, superando el máximo permitido de 99 (prefijos 01..99).",
            code="too_many_chapters",
            hint_es="Aumenta --pages-per-chapter (en PDF), usa --split-level 1 (en MD) o agrupa capítulos.",
        )

    assigned: list[PreparedChapter] = []
    for idx, ch in enumerate(chapters, start=1):
        slug = _clean_chapter_slug(ch.title, fallback=f"capitulo-{idx}")
        filename = f"{idx:02d}-{slug}.md"
        if not CHAPTER_FILE_RE.match(filename):
            filename = f"{idx:02d}-capitulo-{idx}.md"
        assigned.append(
            PreparedChapter(
                title=ch.title.strip() or f"Capítulo {idx}",
                content=_normalize_markdown(ch.content),
                filename=filename,
            )
        )
    return assigned


# ---------------------------------------------------------------------------
# 1. Markdown splitter (100% stdlib, fenced-code-block aware)
# ---------------------------------------------------------------------------


def _scan_markdown_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return list of (line_idx, level, heading_text) strictly outside code fences."""
    headings: list[tuple[int, int, str]] = []
    fence_char: str | None = None
    fence_len = 0

    for idx, line in enumerate(lines):
        fmatch = FENCE_RE.match(line)
        if fmatch:
            marker = fmatch.group(1)
            ch = marker[0]
            if fence_char is None:
                fence_char = ch
                fence_len = len(marker)
            elif fence_char == ch and len(marker) >= fence_len:
                fence_char = None
                fence_len = 0
            continue

        if fence_char is not None:
            continue

        hmatch = ATX_HEADING_RE.match(line)
        if hmatch:
            headings.append((idx, len(hmatch.group(1)), hmatch.group(2).strip()))

    return headings


def split_markdown_text(
    text: str,
    *,
    fallback_title: str,
    split_level: str = "auto",
    min_chars: int = 80,
) -> list[PreparedChapter]:
    """Split a monolithic Markdown document into chapters without breaking code fences."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.splitlines()
    headings = _scan_markdown_headings(lines)

    h1 = [h for h in headings if h[1] == 1]
    h2 = [h for h in headings if h[1] == 2]

    if split_level == "1":
        chosen_splits = h1
    elif split_level == "2":
        chosen_splits = h2
    else:
        if len(h1) >= 2:
            chosen_splits = h1
        elif len(h2) >= 2:
            chosen_splits = h2
        else:
            chosen_splits = h1 or h2

    if len(chosen_splits) < 2:
        title = chosen_splits[0][2] if chosen_splits else fallback_title
        body = normalized.strip()
        if not body:
            return []
        if not body.startswith("#"):
            body = f"# {title}\n\n{body}"
        return [PreparedChapter(title=title, content=body)]

    chapters: list[PreparedChapter] = []

    # Check preamble before first chosen split heading
    first_idx = chosen_splits[0][0]
    preamble = "\n".join(lines[:first_idx]).strip()
    preamble_non_heading = "\n".join(
        ln for ln in lines[:first_idx] if ln.strip() and not ATX_HEADING_RE.match(ln)
    ).strip()

    if len(preamble_non_heading) >= max(min_chars, 200):
        pre_title = h1[0][2] if (h1 and h1[0][0] < first_idx) else "Introducción"
        pre_body = preamble if preamble.startswith("#") else f"# {pre_title}\n\n{preamble}"
        chapters.append(PreparedChapter(title=pre_title, content=pre_body))

    for pos, (start_idx, lvl, heading_text) in enumerate(chosen_splits):
        end_idx = chosen_splits[pos + 1][0] if pos + 1 < len(chosen_splits) else len(lines)
        section_lines = lines[start_idx:end_idx]
        section_body = "\n".join(section_lines).strip()
        # Promote H2 split boundary to H1 in its standalone chapter file for consistency
        if lvl == 2 and section_body.startswith("## "):
            section_body = "# " + section_body[3:]
        if len(section_body) >= min_chars or len(chosen_splits) <= 2:
            chapters.append(PreparedChapter(title=heading_text, content=section_body))

    return chapters


# ---------------------------------------------------------------------------
# 2. EPUB extractor & XHTML->Markdown converter (100% stdlib)
# ---------------------------------------------------------------------------


class _HtmlToMarkdownParser(HTMLParser):
    """Minimal, reliable stdlib XHTML/HTML to Markdown converter for EPUB chapters."""

    SKIP_TAGS = frozenset({"script", "style", "head", "nav", "svg"})
    HEADING_LEVELS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0
        self.in_pre = False
        self.in_code = False
        self.in_title = False
        self.doc_title_parts: list[str] = []
        self.first_heading: str = ""
        self._current_heading_level: int | None = None
        self._current_heading_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = True
            return
        if t in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return

        if t in self.HEADING_LEVELS:
            lvl = self.HEADING_LEVELS[t]
            self._current_heading_level = lvl
            self._current_heading_buf = []
            self.parts.append(f"\n\n{'#' * lvl} ")
        elif t == "p":
            self.parts.append("\n\n")
        elif t == "br":
            self.parts.append("\n")
        elif t == "pre":
            self.in_pre = True
            self.parts.append("\n\n```\n")
        elif t == "code":
            self.in_code = True
            if not self.in_pre:
                self.parts.append("`")
        elif t == "li":
            self.parts.append("\n- ")
        elif t == "blockquote":
            self.parts.append("\n\n> ")
        elif t in ("strong", "b") and not self.in_pre:
            self.parts.append("**")
        elif t in ("em", "i") and not self.in_pre:
            self.parts.append("*")
        elif t == "hr":
            self.parts.append("\n\n---\n\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
            return
        if t in self.SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth > 0:
            return

        if t in self.HEADING_LEVELS:
            heading_txt = " ".join("".join(self._current_heading_buf).split())
            if heading_txt and not self.first_heading:
                self.first_heading = heading_txt
            self._current_heading_level = None
            self._current_heading_buf = []
            self.parts.append("\n\n")
        elif t == "p":
            self.parts.append("\n\n")
        elif t == "pre":
            self.in_pre = False
            self.parts.append("\n```\n\n")
        elif t == "code":
            if not self.in_pre:
                self.parts.append("`")
            self.in_code = False
        elif t in ("ul", "ol", "blockquote"):
            self.parts.append("\n\n")
        elif t in ("strong", "b") and not self.in_pre:
            self.parts.append("**")
        elif t in ("em", "i") and not self.in_pre:
            self.parts.append("*")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.doc_title_parts.append(data)
            return
        if self.skip_depth > 0:
            return
        if self.in_pre:
            self.parts.append(data)
            return
        # Collapse whitespace outside <pre>
        cleaned = re.sub(r"[ \t\r\n]+", " ", data)
        if self._current_heading_level is not None:
            self._current_heading_buf.append(cleaned)
        self.parts.append(cleaned)

    def get_markdown(self) -> tuple[str, str]:
        raw = html.unescape("".join(self.parts))
        title = self.first_heading or " ".join("".join(self.doc_title_parts).split())
        return title.strip(), _normalize_markdown(raw)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def extract_epub_chapters(epub_path: Path, *, min_chars: int = 80) -> list[PreparedChapter]:
    """Extract ordered chapters from a DRM-free EPUB using Python stdlib only."""
    try:
        zf = zipfile.ZipFile(epub_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise BookPrepError(
            f"El archivo EPUB '{epub_path.name}' no es un contenedor ZIP válido: {exc}",
            code="invalid_epub",
        ) from exc

    with zf:
        names = set(zf.namelist())
        if "META-INF/encryption.xml" in names:
            enc_raw = zf.read("META-INF/encryption.xml").decode("utf-8", errors="ignore")
            if "EncryptedData" in enc_raw:
                raise BookPrepError(
                    "El archivo EPUB contiene cifrado/DRM (META-INF/encryption.xml) y no puede convertirse.",
                    code="drm_protected_epub",
                    hint_es="Usa una edición libre de DRM o exporta tus capítulos a Markdown UTF-8.",
                )

        if "META-INF/container.xml" not in names:
            raise BookPrepError(
                "EPUB inválido: falta META-INF/container.xml.",
                code="invalid_epub",
            )

        try:
            container_root = ET.fromstring(zf.read("META-INF/container.xml"))
        except ET.ParseError as exc:
            raise BookPrepError(
                f"EPUB inválido: error al leer META-INF/container.xml ({exc}).",
                code="invalid_epub",
            ) from exc

        opf_rel: str | None = None
        for elem in container_root.iter():
            if _local_tag(elem.tag) == "rootfile" and elem.attrib.get("full-path"):
                opf_rel = elem.attrib["full-path"].strip()
                break
        if not opf_rel or opf_rel not in names:
            raise BookPrepError(
                "EPUB inválido: no se encontró el manifiesto OPF referenciado en container.xml.",
                code="invalid_epub",
            )

        try:
            opf_root = ET.fromstring(zf.read(opf_rel))
        except ET.ParseError as exc:
            raise BookPrepError(
                f"EPUB inválido: error al parsear el archivo OPF '{opf_rel}' ({exc}).",
                code="invalid_epub",
            ) from exc

        opf_dir = posixpath.dirname(opf_rel)
        manifest: dict[str, tuple[str, str, str]] = {}
        spine_ids: list[str] = []

        for elem in opf_root.iter():
            tag = _local_tag(elem.tag)
            if tag == "item":
                item_id = elem.attrib.get("id", "").strip()
                href = elem.attrib.get("href", "").strip()
                media_type = elem.attrib.get("media-type", "").strip()
                props = elem.attrib.get("properties", "").strip()
                if item_id and href:
                    manifest[item_id] = (href, media_type, props)
            elif tag == "itemref":
                idref = elem.attrib.get("idref", "").strip()
                linear = elem.attrib.get("linear", "yes").strip().lower()
                if idref and linear != "no":
                    spine_ids.append(idref)

        all_extracted: list[PreparedChapter] = []
        filtered: list[PreparedChapter] = []

        for idref in spine_ids:
            meta = manifest.get(idref)
            if not meta:
                continue
            href, media_type, props = meta
            if "nav" in props.split():
                continue
            if media_type and not (
                "html" in media_type.lower() or "xml" in media_type.lower()
            ):
                continue
            if "dtbncx" in media_type.lower():
                continue

            member_path = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else href
            member_path = member_path.lstrip("/")
            if member_path not in names:
                continue

            raw_bytes = zf.read(member_path)
            xhtml_text = raw_bytes.decode("utf-8", errors="replace")
            parser = _HtmlToMarkdownParser()
            parser.feed(xhtml_text)
            parser.close()

            title, md_body = parser.get_markdown()
            plain_len = len(re.sub(r"\s+", " ", md_body).strip())
            if plain_len == 0:
                continue
            if not title:
                title = Path(href).stem
            if not md_body.lstrip().startswith("#"):
                md_body = f"# {title}\n\n{md_body}"

            ch = PreparedChapter(title=title, content=md_body)
            all_extracted.append(ch)
            if plain_len >= min_chars:
                filtered.append(ch)

        return filtered if filtered else all_extracted


# ---------------------------------------------------------------------------
# 3. PDF extractor (graceful optional backend detection, zero hard deps)
# ---------------------------------------------------------------------------


def detect_pdf_backends() -> list[str]:
    """Return available optional PDF text extractors in priority order."""
    found: list[str] = []
    if shutil.which("pdftotext"):
        found.append("pdftotext")
    for mod_name in ("pypdf", "PyPDF2", "fitz"):
        if importlib.util.find_spec(mod_name) is not None:
            found.append(mod_name)
    if shutil.which("mutool"):
        found.append("mutool")
    return found


def _extract_pdf_pages_with_backend(pdf_path: Path, backend: str) -> list[str]:
    if backend == "pdftotext":
        proc = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            raise BookPrepError(
                f"pdftotext falló al extraer '{pdf_path.name}' (exit {proc.returncode}): {proc.stderr.strip()}",
                code="pdf_extraction_failed",
            )
        return proc.stdout.split("\x0c")

    if backend in ("pypdf", "PyPDF2"):
        mod = __import__(backend)
        reader = mod.PdfReader(str(pdf_path))
        return [(page.extract_text() or "") for page in reader.pages]

    if backend == "fitz":
        fitz = __import__("fitz")
        doc = fitz.open(str(pdf_path))
        try:
            return [page.get_text("text") for page in doc]
        finally:
            doc.close()

    if backend == "mutool":
        proc = subprocess.run(
            ["mutool", "draw", "-F", "txt", str(pdf_path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            raise BookPrepError(
                f"mutool falló al extraer '{pdf_path.name}' (exit {proc.returncode}): {proc.stderr.strip()}",
                code="pdf_extraction_failed",
            )
        return proc.stdout.split("\x0c")

    raise BookPrepError(f"Backend PDF desconocido: {backend!r}.", code="unknown_pdf_backend")


def split_pdf_pages(
    pages: list[str],
    *,
    fallback_title: str,
    pages_per_chapter: int = 20,
    min_chars: int = 80,
) -> list[PreparedChapter]:
    """Split extracted PDF pages by detected chapter headings or page chunks."""
    clean_pages = [p.replace("\r\n", "\n").strip() for p in pages if p.strip()]
    if not clean_pages:
        return []

    full_lines: list[str] = []
    for page_text in clean_pages:
        full_lines.extend(page_text.splitlines())
        full_lines.append("")

    # Detect explicit chapter headings ("Chapter 1 ...", "Capítulo 2 ...")
    heading_positions: list[tuple[int, str]] = []
    for idx, line in enumerate(full_lines):
        stripped = line.strip()
        if not stripped or len(stripped) > 120:
            continue
        if PDF_CHAPTER_HEADING_RE.match(stripped):
            heading_positions.append((idx, stripped))

    if len(heading_positions) < 2:
        numbered_positions: list[tuple[int, str]] = []
        for idx, line in enumerate(full_lines):
            stripped = line.strip()
            if PDF_NUMBERED_HEADING_RE.match(stripped):
                numbered_positions.append((idx, stripped))
        if len(numbered_positions) >= 2:
            heading_positions = numbered_positions

    if len(heading_positions) >= 2:
        chapters: list[PreparedChapter] = []
        for pos, (start_idx, heading) in enumerate(heading_positions):
            end_idx = (
                heading_positions[pos + 1][0]
                if pos + 1 < len(heading_positions)
                else len(full_lines)
            )
            body_lines = full_lines[start_idx + 1 : end_idx]
            body = "\n".join(body_lines).strip()
            section_md = f"# {heading}\n\n{body}" if body else f"# {heading}\n"
            if len(section_md.strip()) >= min_chars or len(heading_positions) <= 2:
                chapters.append(PreparedChapter(title=heading, content=section_md))
        if chapters:
            return chapters

    # Deterministic page-chunk fallback
    chunk_size = max(1, int(pages_per_chapter))
    chapters = []
    for part_idx, offset in enumerate(range(0, len(clean_pages), chunk_size), start=1):
        chunk = clean_pages[offset : offset + chunk_size]
        start_p = offset + 1
        end_p = offset + len(chunk)
        title = (
            fallback_title
            if len(clean_pages) <= chunk_size
            else f"Parte {part_idx:02d} (páginas {start_p}-{end_p})"
        )
        body = f"# {title}\n\n" + "\n\n".join(chunk)
        chapters.append(PreparedChapter(title=title, content=body))
    return chapters


def extract_pdf_chapters(
    pdf_path: Path,
    *,
    fallback_title: str,
    pages_per_chapter: int = 20,
    min_chars: int = 80,
    backends_override: list[str] | None = None,
) -> tuple[list[PreparedChapter], str]:
    backends = detect_pdf_backends() if backends_override is None else list(backends_override)
    if not backends:
        raise BookPrepError(
            "No se encontró ninguna herramienta opcional instalada para convertir archivos PDF.",
            code="missing_pdf_backend",
            hint_es=(
                "Instala una de estas opciones y vuelve a ejecutar scripts/book_prep.py:\n"
                "  - Ubuntu/Debian: sudo apt install poppler-utils   (habilita 'pdftotext')\n"
                "  - macOS:         brew install poppler             (habilita 'pdftotext')\n"
                "  - Python:        pip install pypdf"
            ),
        )
    backend = backends[0]
    pages = _extract_pdf_pages_with_backend(pdf_path, backend)
    chapters = split_pdf_pages(
        pages,
        fallback_title=fallback_title,
        pages_per_chapter=pages_per_chapter,
        min_chars=min_chars,
    )
    return chapters, backend


# ---------------------------------------------------------------------------
# 4. Orchestrator & CLI
# ---------------------------------------------------------------------------


def _atomic_write_text(target_path: Path, text: str) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(str(tmp_path), str(target_path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def prepare_book(
    *,
    input_path: Path,
    repo_root: Path,
    book_slug: str | None = None,
    output_dir: Path | None = None,
    split_level: str = "auto",
    pages_per_chapter: int = 20,
    min_chars: int = 80,
    dry_run: bool = False,
    force: bool = False,
    pdf_backends_override: list[str] | None = None,
) -> dict[str, Any]:
    if not input_path.is_file():
        raise BookPrepError(
            f"No se encontró el archivo de entrada: '{input_path}'.",
            code="missing_input",
        )

    ext = input_path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise BookPrepError(
            f"Formato no soportado '{ext}'. Formatos admitidos: .md, .markdown, .epub y .pdf.",
            code="unsupported_format",
        )

    resolved_slug = (book_slug.strip() if book_slug else ascii_kebab(input_path.stem)) or "mi-libro"
    if not BOOK_SLUG_RE.match(resolved_slug):
        raise BookPrepError(
            f"book_slug inválido: {resolved_slug!r}. Debe usar kebab-case ASCII en minúsculas (ej. 'learning-go').",
            code="invalid_book_slug",
        )

    dest_dir = output_dir if output_dir is not None else (repo_root / "libros_raw" / resolved_slug)

    if ext in (".md", ".markdown"):
        try:
            raw_text = input_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise BookPrepError(
                f"No se pudo leer '{input_path.name}' como Markdown UTF-8: {exc}",
                code="unreadable_input",
            ) from exc
        raw_chapters = split_markdown_text(
            raw_text,
            fallback_title=input_path.stem,
            split_level=split_level,
            min_chars=min_chars,
        )
        input_format = "markdown"
        backend = "stdlib-markdown-splitter"
    elif ext == ".epub":
        raw_chapters = extract_epub_chapters(input_path, min_chars=min_chars)
        input_format = "epub"
        backend = "stdlib-zipfile-htmlparser"
    else:
        raw_chapters, pdf_backend = extract_pdf_chapters(
            input_path,
            fallback_title=input_path.stem,
            pages_per_chapter=pages_per_chapter,
            min_chars=min_chars,
            backends_override=pdf_backends_override,
        )
        input_format = "pdf"
        backend = pdf_backend

    chapters = _assign_chapter_filenames(raw_chapters)

    if not dry_run:
        if dest_dir.exists():
            if not dest_dir.is_dir():
                raise BookPrepError(
                    f"La ruta destino '{dest_dir}' existe y no es una carpeta.",
                    code="invalid_destination",
                )
            existing_items = [p for p in dest_dir.iterdir() if p.name not in IGNORED_NAMES]
            if existing_items and not force:
                raise BookPrepError(
                    f"La carpeta destino '{dest_dir}' ya contiene {len(existing_items)} archivo(s).",
                    code="destination_not_empty",
                    hint_es="Usa --force para reemplazar los capítulos Markdown existentes o elige otro --book-slug.",
                )
            if force:
                for item in existing_items:
                    if item.is_file() and item.suffix.lower() == ".md":
                        item.unlink()
        else:
            dest_dir.mkdir(parents=True, exist_ok=True)

        for ch in chapters:
            _atomic_write_text(dest_dir / ch.filename, ch.content)

    try:
        rel_out = str(dest_dir.resolve().relative_to(repo_root.resolve())).replace(os.sep, "/")
    except ValueError:
        rel_out = str(dest_dir)

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "dry_run": bool(dry_run),
        "input_path": str(input_path),
        "input_format": input_format,
        "backend": backend,
        "book_slug": resolved_slug,
        "output_dir": rel_out,
        "chapters_count": len(chapters),
        "chapters": [
            {
                "filename": ch.filename,
                "title": ch.title,
                "chars": len(ch.content),
            }
            for ch in chapters
        ],
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Conversor y divisor local opcional de libros (.md, .epub, .pdf) "
            "a capítulos libros_raw/<book-slug>/NN-<slug>.md compatibles con Study Engine."
        )
    )
    parser.add_argument(
        "--check-backends",
        action="store_true",
        help="Muestra los motores disponibles en el equipo (MD, EPUB y PDF opcionales).",
    )
    parser.add_argument("--input", type=Path, default=None, help="Archivo .md, .epub o .pdf a dividir.")
    parser.add_argument(
        "--book-slug",
        default=None,
        help="Nombre de subcarpeta kebab-case en libros_raw/ (por defecto derivado del archivo).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Carpeta destino alternativa (por defecto libros_raw/<book-slug>).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz del repositorio (por defecto se infiere desde scripts/).",
    )
    parser.add_argument(
        "--split-level",
        choices=("auto", "1", "2"),
        default="auto",
        help="Nivel de encabezado Markdown para dividir archivos .md (por defecto: auto).",
    )
    parser.add_argument(
        "--pages-per-chapter",
        type=int,
        default=20,
        help="Páginas por capítulo en PDF cuando no se detectan encabezados explícitos (por defecto: 20).",
    )
    parser.add_argument(
        "--min-chars",
        type=int,
        default=80,
        help="Mínimo de caracteres visibles para conservar una sección como capítulo (por defecto: 80).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Analiza y previsualiza los capítulos resultantes sin escribir archivos en disco.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Permite sobrescribir archivos .md existentes dentro de la carpeta destino.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite resultado en JSON UTF-8 estricto (schema_version: 1).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    if args.check_backends:
        pdf_backends = detect_pdf_backends()
        payload = {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "backends": {
                "markdown": "stdlib-markdown-splitter",
                "epub": "stdlib-zipfile-htmlparser",
                "pdf": pdf_backends,
            },
        }
        if args.as_json:
            sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        else:
            pdf_str = ", ".join(pdf_backends) if pdf_backends else "ninguno (instala poppler-utils o pypdf)"
            sys.stdout.write(
                "Backends disponibles en scripts/book_prep.py:\n"
                f"  - Markdown (.md) : stdlib (siempre disponible)\n"
                f"  - EPUB (.epub)   : stdlib zipfile+html.parser (siempre disponible)\n"
                f"  - PDF (.pdf)     : {pdf_str}\n"
            )
        return 0

    try:
        if args.input is None:
            raise BookPrepError(
                "Debes indicar --input <archivo.md|epub|pdf> o usar --check-backends.",
                code="missing_input_arg",
            )
        result = prepare_book(
            input_path=args.input,
            repo_root=repo_root,
            book_slug=args.book_slug,
            output_dir=args.output_dir,
            split_level=args.split_level,
            pages_per_chapter=args.pages_per_chapter,
            min_chars=args.min_chars,
            dry_run=args.dry_run,
            force=args.force,
        )
    except BookPrepError as exc:
        err_payload = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "code": exc.code,
            "error_es": exc.message_es,
            "hint_es": exc.hint_es,
        }
        if args.as_json:
            sys.stdout.write(json.dumps(err_payload, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stderr.write(f"[ERROR] {exc.message_es}\n")
            if exc.hint_es:
                sys.stderr.write(f"Sugerencia:\n{exc.hint_es}\n")
        return 1

    if args.as_json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        mode = "Previsualización (--dry-run)" if result["dry_run"] else "Generados"
        sys.stdout.write(
            f"[OK] {mode}: {result['chapters_count']} capítulo(s) en {result['output_dir']}/ "
            f"(formato={result['input_format']}, backend={result['backend']})\n"
        )
        for ch in result["chapters"]:
            sys.stdout.write(f"  - {ch['filename']} ({ch['chars']} chars) — {ch['title']}\n")
        if not result["dry_run"]:
            sys.stdout.write(
                "Siguiente paso: valida con 'python3 scripts/check_books_format.py' y ejecuta /ingest-books.\n"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
