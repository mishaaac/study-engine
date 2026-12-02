#!/usr/bin/env python3
"""Validate libros_raw/ structure, compute SHA-256 hashes, and manage .ai_kb/ingestion_log.json.

Implements Study Engine Phase 1 deterministic book ingestion checks following
docs/02-SCHEMAS.md Section 2 (schema_version: 1, strict UTF-8 JSON).

Modes:
- Default (read-only): scans libros_raw/<book>/<NN-chapter.md>, validates naming
  and UTF-8 content, computes SHA-256 hashes, compares against
  .ai_kb/ingestion_log.json, and reports pending, modified, processed, or error
  chapters without modifying any files.
- --sync-log: after a clean validation, creates/updates .ai_kb/ingestion_log.json
  recording newly discovered pending/modified chapters while preserving already
  processed chapter metadata.
- --record-chapter: atomically updates one chapter in .ai_kb/ingestion_log.json
  as 'processed' or 'error', recomputing its exact SHA-256 from disk and setting
  UTC ISO-8601 timestamps.

Uses only the Python standard library (Python 3.9+). Never writes inside libros_raw/
or practica/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
IGNORED_NAMES: frozenset[str] = frozenset({".gitkeep", ".DS_Store", "Thumbs.db"})
VALID_STATUSES: frozenset[str] = frozenset({"pending", "processed", "modified", "error"})

BOOK_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
CHAPTER_FILE_RE = re.compile(r"^([0-9]{2})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
CONCEPT_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LEADING_DIGITS_RE = re.compile(r"^([0-9]+)[-_.\s]*(.*)$")


@dataclass
class FormatIssue:
    path: str
    code: str
    message_es: str
    hint_es: str = ""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ascii_kebab(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")
    return slug


def _suggest_book_slug(raw_name: str) -> str:
    return _ascii_kebab(raw_name) or "mi-libro"


def _suggest_chapter_name(raw_name: str) -> str:
    stem = Path(raw_name).stem
    match = LEADING_DIGITS_RE.match(stem.strip())
    if match:
        digits, rest = match.group(1), match.group(2)
        prefix = digits.zfill(2)[:2]
        slug = _ascii_kebab(rest) or "capitulo"
    else:
        prefix = "01"
        slug = _ascii_kebab(stem) or "capitulo"
    return f"{prefix}-{slug}.md"


def _slug_to_title(slug: str) -> str:
    return " ".join(part.capitalize() for part in slug.split("-") if part)


def compute_sha256(file_path: Path) -> str:
    """Compute lowercase SHA-256 hex digest using 64 KiB streaming reads."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _validate_chapter_content(file_path: Path) -> tuple[bool, str | None, str | None]:
    """Verify chapter file is readable valid UTF-8 and non-empty.

    Returns (ok, error_code, error_message_es).
    """
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        return False, "unreadable_chapter_file", f"No se pudo leer el capítulo: {exc}"

    if len(raw) == 0:
        return False, "empty_chapter_file", "El archivo del capítulo está vacío (0 bytes)."

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return (
            False,
            "invalid_utf8_encoding",
            f"El archivo no es UTF-8 válido ({exc.reason}).",
        )

    if not text.strip():
        return (
            False,
            "empty_chapter_file",
            "El archivo del capítulo solo contiene espacios en blanco.",
        )

    return True, None, None


def load_ingestion_log(log_path: Path) -> tuple[dict[str, Any] | None, list[FormatIssue]]:
    """Load and validate .ai_kb/ingestion_log.json according to docs/02-SCHEMAS.md."""
    errors: list[FormatIssue] = []
    rel_log = ".ai_kb/ingestion_log.json"

    if not log_path.exists():
        return None, errors

    try:
        raw_text = log_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(
            FormatIssue(
                path=rel_log,
                code="unreadable_ingestion_log",
                message_es=f"No se pudo leer {rel_log} como UTF-8: {exc}",
                hint_es="Verifica los permisos y la codificación UTF-8 de .ai_kb/ingestion_log.json.",
            )
        )
        return None, errors

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        errors.append(
            FormatIssue(
                path=rel_log,
                code="corrupted_ingestion_log",
                message_es=f"{rel_log} no es JSON estricto válido: {exc}",
                hint_es="Corrige la sintaxis JSON (sin comentarios) o elimina el archivo para re-ingestar desde cero.",
            )
        )
        return None, errors

    if not isinstance(data, dict):
        errors.append(
            FormatIssue(
                path=rel_log,
                code="invalid_ingestion_log_schema",
                message_es=f"{rel_log} debe contener un objeto JSON en la raíz.",
                hint_es="Revisa el contrato de .ai_kb/ingestion_log.json en docs/02-SCHEMAS.md.",
            )
        )
        return None, errors

    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            FormatIssue(
                path=rel_log,
                code="invalid_ingestion_log_schema",
                message_es=(
                    f"{rel_log} tiene schema_version={data.get('schema_version')!r} "
                    f"(se esperaba {SCHEMA_VERSION})."
                ),
                hint_es="Asegura schema_version: 1 según docs/02-SCHEMAS.md.",
            )
        )
        return None, errors

    last_ing = data.get("last_ingestion_at")
    if last_ing is not None and not isinstance(last_ing, str):
        errors.append(
            FormatIssue(
                path=rel_log,
                code="invalid_ingestion_log_schema",
                message_es=f"{rel_log}: 'last_ingestion_at' debe ser string ISO-8601 o null.",
                hint_es="Revisa el esquema de .ai_kb/ingestion_log.json en docs/02-SCHEMAS.md.",
            )
        )
        return None, errors

    books = data.get("books")
    if not isinstance(books, dict):
        errors.append(
            FormatIssue(
                path=rel_log,
                code="invalid_ingestion_log_schema",
                message_es=f"{rel_log}: la clave 'books' debe ser un objeto JSON.",
                hint_es="Revisa el esquema de .ai_kb/ingestion_log.json en docs/02-SCHEMAS.md.",
            )
        )
        return None, errors

    for book_slug, book_obj in books.items():
        if not isinstance(book_obj, dict) or not isinstance(book_obj.get("chapters"), dict):
            errors.append(
                FormatIssue(
                    path=rel_log,
                    code="invalid_ingestion_log_schema",
                    message_es=(
                        f"{rel_log}: entrada inválida para el libro '{book_slug}' "
                        "(se esperaba un objeto con 'chapters')."
                    ),
                    hint_es="Revisa el esquema de .ai_kb/ingestion_log.json en docs/02-SCHEMAS.md.",
                )
            )
            return None, errors

        for chapter_name, ch_obj in book_obj["chapters"].items():
            if not isinstance(ch_obj, dict):
                errors.append(
                    FormatIssue(
                        path=rel_log,
                        code="invalid_ingestion_log_schema",
                        message_es=(
                            f"{rel_log}: capítulo '{book_slug}/{chapter_name}' "
                            "debe ser un objeto JSON."
                        ),
                        hint_es="Revisa el esquema de .ai_kb/ingestion_log.json en docs/02-SCHEMAS.md.",
                    )
                )
                return None, errors
            status = ch_obj.get("status")
            if status is not None and status not in VALID_STATUSES:
                errors.append(
                    FormatIssue(
                        path=rel_log,
                        code="invalid_ingestion_log_schema",
                        message_es=(
                            f"{rel_log}: capítulo '{book_slug}/{chapter_name}' tiene "
                            f"status inválido {status!r}."
                        ),
                        hint_es=(
                            "Valores permitidos en docs/02-SCHEMAS.md: "
                            "pending, processed, modified, error."
                        ),
                    )
                )
                return None, errors

    return data, errors


def _atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
        os.replace(str(tmp_path), str(target_path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _build_log_entry_from_existing(
    existing_log: dict[str, Any] | None,
) -> dict[str, Any]:
    if existing_log is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "last_ingestion_at": None,
            "books": {},
        }

    copied_books: dict[str, Any] = {}
    for book_slug, book_data in sorted(existing_log.get("books", {}).items()):
        copied_chapters: dict[str, Any] = {}
        for ch_name, ch_data in sorted(book_data.get("chapters", {}).items()):
            copied_chapters[ch_name] = {
                "sha256": str(ch_data.get("sha256", "")),
                "status": str(ch_data.get("status", "pending")),
                "processed_at": ch_data.get("processed_at"),
                "extracted_concepts": list(ch_data.get("extracted_concepts", []))
                if isinstance(ch_data.get("extracted_concepts"), list)
                else [],
            }
        copied_books[book_slug] = {
            "title": str(book_data.get("title") or _slug_to_title(book_slug)),
            "folder": str(book_data.get("folder") or f"libros_raw/{book_slug}"),
            "edition_version_hint": str(book_data.get("edition_version_hint", "")),
            "chapters": copied_chapters,
        }

    return {
        "schema_version": SCHEMA_VERSION,
        "last_ingestion_at": existing_log.get("last_ingestion_at"),
        "books": copied_books,
    }


def scan_books(repo_root: Path) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Validate libros_raw/ and compare chapter hashes against .ai_kb/ingestion_log.json.

    Returns (report_dict, synced_log_payload_or_None).
    """
    libros_dir = repo_root / "libros_raw"
    log_path = repo_root / ".ai_kb" / "ingestion_log.json"

    format_errors: list[FormatIssue] = []
    warnings: list[FormatIssue] = []

    existing_log, log_errors = load_ingestion_log(log_path)
    format_errors.extend(log_errors)

    if not libros_dir.is_dir():
        format_errors.append(
            FormatIssue(
                path="libros_raw",
                code="missing_libros_raw_dir",
                message_es="No se encontró la carpeta 'libros_raw/' en la raíz del repositorio.",
                hint_es="Crea la carpeta 'libros_raw/' y coloca tus libros en subcarpetas kebab-case.",
            )
        )
        return _finalize_report(
            repo_root=repo_root,
            format_errors=format_errors,
            warnings=warnings,
            books_report={},
            chapters_to_process=[],
        ), None

    top_entries = sorted(
        (entry for entry in libros_dir.iterdir() if entry.name not in IGNORED_NAMES),
        key=lambda p: p.name,
    )

    discovered_books: dict[str, list[tuple[str, Path, str]]] = {}

    for entry in top_entries:
        rel_entry = f"libros_raw/{entry.name}"
        if not entry.is_dir():
            suggested_ch = _suggest_chapter_name(entry.name)
            format_errors.append(
                FormatIssue(
                    path=rel_entry,
                    code="loose_file_in_root",
                    message_es=(
                        f"Archivo suelto en libros_raw/: '{entry.name}'. "
                        "Cada libro debe vivir en su propia subcarpeta."
                    ),
                    hint_es=f"Muévelo a 'libros_raw/mi-libro/{suggested_ch}'.",
                )
            )
            continue

        book_slug = entry.name
        if not BOOK_SLUG_RE.match(book_slug):
            suggested_slug = _suggest_book_slug(book_slug)
            format_errors.append(
                FormatIssue(
                    path=rel_entry,
                    code="invalid_book_folder_name",
                    message_es=(
                        f"Nombre de carpeta de libro inválido: '{book_slug}'. "
                        "Debe usar kebab-case ASCII en minúsculas (solo a-z, 0-9 y guiones)."
                    ),
                    hint_es=f"Renombra la carpeta a 'libros_raw/{suggested_slug}'.",
                )
            )
            continue

        book_children = sorted(
            (child for child in entry.iterdir() if child.name not in IGNORED_NAMES),
            key=lambda p: p.name,
        )

        if not book_children:
            format_errors.append(
                FormatIssue(
                    path=rel_entry,
                    code="empty_book_folder",
                    message_es=f"La carpeta '{rel_entry}' no contiene capítulos Markdown.",
                    hint_es=f"Agrega capítulos con formato '01-capitulo.md' dentro de '{rel_entry}/'.",
                )
            )
            continue

        seen_prefixes: dict[str, str] = {}
        valid_chapters: list[tuple[str, Path, str]] = []

        for child in book_children:
            rel_child = f"libros_raw/{book_slug}/{child.name}"
            if child.is_dir():
                format_errors.append(
                    FormatIssue(
                        path=rel_child,
                        code="nested_directory_not_allowed",
                        message_es=(
                            f"Subcarpeta anidada no permitida dentro del libro: '{rel_child}'."
                        ),
                        hint_es=(
                            "Coloca todos los capítulos directamente en "
                            f"'libros_raw/{book_slug}/<NN-capitulo.md>'."
                        ),
                    )
                )
                continue

            match = CHAPTER_FILE_RE.match(child.name)
            if not match:
                suggested_ch = _suggest_chapter_name(child.name)
                format_errors.append(
                    FormatIssue(
                        path=rel_child,
                        code="invalid_chapter_filename",
                        message_es=(
                            f"Nombre de capítulo inválido: '{child.name}'. "
                            "Se exige prefijo de 2 dígitos + kebab-case ASCII + '.md' "
                            "(ejemplo: '01-introduccion.md')."
                        ),
                        hint_es=f"Renombra el archivo a 'libros_raw/{book_slug}/{suggested_ch}'.",
                    )
                )
                continue

            prefix = match.group(1)
            if prefix in seen_prefixes:
                format_errors.append(
                    FormatIssue(
                        path=rel_child,
                        code="duplicate_chapter_number",
                        message_es=(
                            f"Prefijo numérico duplicado '{prefix}-' en '{book_slug}' "
                            f"(colisiona con '{seen_prefixes[prefix]}')."
                        ),
                        hint_es="Asigna un prefijo numérico único de dos dígitos a cada capítulo.",
                    )
                )
                continue
            seen_prefixes[prefix] = child.name

            content_ok, err_code, err_msg = _validate_chapter_content(child)
            if not content_ok:
                format_errors.append(
                    FormatIssue(
                        path=rel_child,
                        code=err_code or "invalid_chapter_content",
                        message_es=err_msg or "Contenido de capítulo inválido.",
                        hint_es="Asegúrate de que el capítulo contenga texto Markdown en UTF-8.",
                    )
                )
                continue

            sha256_hex = compute_sha256(child)
            valid_chapters.append((child.name, child, sha256_hex))

        if valid_chapters:
            discovered_books[book_slug] = valid_chapters

    if not top_entries:
        warnings.append(
            FormatIssue(
                path="libros_raw",
                code="no_books_found",
                message_es="No hay libros en 'libros_raw/' todavía.",
                hint_es="Coloca capítulos en 'libros_raw/<nombre-libro>/01-capitulo.md' y ejecuta /ingest-books.",
            )
        )

    existing_books: dict[str, Any] = (
        existing_log.get("books", {}) if isinstance(existing_log, dict) else {}
    )

    # Warn about logged books/chapters that disappeared from libros_raw/
    for logged_book_slug, logged_book_data in sorted(existing_books.items()):
        disk_chapters = {name for name, _, _ in discovered_books.get(logged_book_slug, [])}
        for logged_ch_name in sorted(logged_book_data.get("chapters", {}).keys()):
            if logged_ch_name not in disk_chapters:
                warnings.append(
                    FormatIssue(
                        path=f"libros_raw/{logged_book_slug}/{logged_ch_name}",
                        code="missing_on_disk",
                        message_es=(
                            f"El capítulo '{logged_book_slug}/{logged_ch_name}' figura en "
                            ".ai_kb/ingestion_log.json pero ya no existe en libros_raw/."
                        ),
                        hint_es="Se conserva su historial en ingestion_log.json sin borrarlo automáticamente.",
                    )
                )

    books_report: dict[str, Any] = {}
    chapters_to_process: list[dict[str, Any]] = []
    synced_log = _build_log_entry_from_existing(existing_log) if not format_errors else None

    for book_slug, chapters_list in sorted(discovered_books.items()):
        existing_book = existing_books.get(book_slug, {})
        existing_chapters = (
            existing_book.get("chapters", {}) if isinstance(existing_book, dict) else {}
        )
        book_title = str(existing_book.get("title") or _slug_to_title(book_slug))
        edition_hint = str(existing_book.get("edition_version_hint", ""))
        folder_posix = f"libros_raw/{book_slug}"

        chapters_report: dict[str, Any] = {}
        synced_book_chapters: dict[str, Any] = {}
        if synced_log is not None:
            synced_book_chapters = dict(
                synced_log["books"].get(book_slug, {}).get("chapters", {})
            )

        for chapter_name, chapter_path, sha256_hex in chapters_list:
            prev = existing_chapters.get(chapter_name)
            previous_sha256: str | None = None
            processed_at: str | None = None
            extracted_concepts: list[str] = []

            if not isinstance(prev, dict):
                status = "pending"
            else:
                prev_status = str(prev.get("status", "pending"))
                previous_sha256 = (
                    str(prev.get("sha256")) if prev.get("sha256") is not None else None
                )
                processed_at = prev.get("processed_at")
                raw_concepts = prev.get("extracted_concepts")
                extracted_concepts = (
                    list(raw_concepts) if isinstance(raw_concepts, list) else []
                )

                if prev_status == "processed":
                    status = "processed" if previous_sha256 == sha256_hex else "modified"
                elif prev_status == "modified":
                    status = "modified"
                elif prev_status == "error":
                    status = (
                        "modified"
                        if (previous_sha256 and previous_sha256 != sha256_hex)
                        else "error"
                    )
                else:
                    status = "pending"

            rel_posix = f"libros_raw/{book_slug}/{chapter_name}"
            chapters_report[chapter_name] = {
                "sha256": sha256_hex,
                "previous_sha256": previous_sha256,
                "status": status,
                "processed_at": processed_at,
                "extracted_concepts": extracted_concepts,
                "path": str(chapter_path.resolve()),
                "relative_path": rel_posix,
            }

            if synced_log is not None:
                synced_book_chapters[chapter_name] = {
                    "sha256": sha256_hex,
                    "status": status,
                    "processed_at": processed_at,
                    "extracted_concepts": extracted_concepts,
                }

            if status in ("pending", "modified", "error"):
                chapters_to_process.append(
                    {
                        "book": book_slug,
                        "book_title": book_title,
                        "edition_version_hint": edition_hint,
                        "chapter": chapter_name,
                        "path": str(chapter_path.resolve()),
                        "relative_path": rel_posix,
                        "sha256": sha256_hex,
                        "previous_sha256": previous_sha256,
                        "status": status,
                        "previous_extracted_concepts": extracted_concepts,
                    }
                )

        books_report[book_slug] = {
            "title": book_title,
            "folder": folder_posix,
            "edition_version_hint": edition_hint,
            "chapters": chapters_report,
        }

        if synced_log is not None:
            synced_log["books"][book_slug] = {
                "title": book_title,
                "folder": folder_posix,
                "edition_version_hint": edition_hint,
                "chapters": dict(sorted(synced_book_chapters.items())),
            }

    if synced_log is not None:
        synced_log["books"] = dict(sorted(synced_log["books"].items()))

    report = _finalize_report(
        repo_root=repo_root,
        format_errors=format_errors,
        warnings=warnings,
        books_report=books_report,
        chapters_to_process=chapters_to_process,
    )
    return report, synced_log


def _finalize_report(
    *,
    repo_root: Path,
    format_errors: list[FormatIssue],
    warnings: list[FormatIssue],
    books_report: dict[str, Any],
    chapters_to_process: list[dict[str, Any]],
) -> dict[str, Any]:
    counts = {
        "books_count": len(books_report),
        "total_chapters": 0,
        "pending": 0,
        "modified": 0,
        "processed": 0,
        "error": 0,
        "needs_processing": len(chapters_to_process),
    }

    for book_data in books_report.values():
        for ch_data in book_data["chapters"].values():
            counts["total_chapters"] += 1
            st = ch_data["status"]
            if st in counts:
                counts[st] += 1

    valid = len(format_errors) == 0
    has_work = valid and counts["needs_processing"] > 0

    return {
        "schema_version": SCHEMA_VERSION,
        "repo_root": str(repo_root),
        "valid": valid,
        "has_work": has_work,
        "summary": counts,
        "format_errors": [asdict(err) for err in format_errors],
        "warnings": [asdict(warn) for warn in warnings],
        "books": books_report,
        "chapters_to_process": chapters_to_process,
    }


def record_chapter(
    *,
    repo_root: Path,
    book_slug: str,
    chapter_name: str,
    status: str,
    concepts: list[str] | None,
    book_title: str | None,
    edition_hint: str | None,
) -> tuple[bool, dict[str, Any]]:
    """Deterministically record one chapter outcome in .ai_kb/ingestion_log.json."""
    if status not in ("processed", "error"):
        return False, {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "error_es": f"Estado inválido para --record-chapter: {status!r} (usa 'processed' o 'error').",
        }

    if not BOOK_SLUG_RE.match(book_slug):
        return False, {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "error_es": f"Slug de libro inválido: {book_slug!r}.",
        }

    if not CHAPTER_FILE_RE.match(chapter_name):
        return False, {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "error_es": f"Nombre de capítulo inválido: {chapter_name!r}.",
        }

    chapter_path = repo_root / "libros_raw" / book_slug / chapter_name
    if not chapter_path.is_file():
        return False, {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "error_es": f"No existe el capítulo 'libros_raw/{book_slug}/{chapter_name}'.",
        }

    content_ok, _, content_err = _validate_chapter_content(chapter_path)
    if not content_ok:
        return False, {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "error_es": content_err or "El capítulo no es válido.",
        }

    clean_concepts: list[str] | None = None
    if concepts is not None:
        deduped: list[str] = []
        seen: set[str] = set()
        for raw_cid in concepts:
            cid = raw_cid.strip()
            if not cid:
                continue
            if not CONCEPT_ID_RE.match(cid):
                return False, {
                    "schema_version": SCHEMA_VERSION,
                    "ok": False,
                    "error_es": (
                        f"ID de concepto inválido: {cid!r}. "
                        "Debe estar en kebab-case ASCII en minúsculas."
                    ),
                }
            if cid not in seen:
                seen.add(cid)
                deduped.append(cid)
        clean_concepts = deduped

    log_path = repo_root / ".ai_kb" / "ingestion_log.json"
    existing_log, log_errors = load_ingestion_log(log_path)
    if log_errors:
        return False, {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "error_es": log_errors[0].message_es,
        }

    log_data = _build_log_entry_from_existing(existing_log)
    sha256_hex = compute_sha256(chapter_path)
    now_iso = _utc_now_iso()

    book_entry = log_data["books"].get(
        book_slug,
        {
            "title": _slug_to_title(book_slug),
            "folder": f"libros_raw/{book_slug}",
            "edition_version_hint": "",
            "chapters": {},
        },
    )
    if book_title is not None and book_title.strip():
        book_entry["title"] = book_title.strip()
    book_entry["folder"] = f"libros_raw/{book_slug}"
    if edition_hint is not None:
        book_entry["edition_version_hint"] = edition_hint.strip()

    prev_ch = book_entry["chapters"].get(chapter_name, {})
    prev_processed_at = prev_ch.get("processed_at") if isinstance(prev_ch, dict) else None
    prev_concepts = (
        list(prev_ch.get("extracted_concepts", []))
        if isinstance(prev_ch, dict) and isinstance(prev_ch.get("extracted_concepts"), list)
        else []
    )

    if status == "processed":
        processed_at = now_iso
        final_concepts = clean_concepts if clean_concepts is not None else []
        log_data["last_ingestion_at"] = now_iso
    else:
        processed_at = prev_processed_at
        final_concepts = clean_concepts if clean_concepts is not None else prev_concepts

    chapter_entry = {
        "sha256": sha256_hex,
        "status": status,
        "processed_at": processed_at,
        "extracted_concepts": final_concepts,
    }
    book_entry["chapters"][chapter_name] = chapter_entry
    book_entry["chapters"] = dict(sorted(book_entry["chapters"].items()))
    log_data["books"][book_slug] = book_entry
    log_data["books"] = dict(sorted(log_data["books"].items()))

    _atomic_write_json(log_path, log_data)

    return True, {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "log_path": str(log_path),
        "book": book_slug,
        "chapter": chapter_name,
        "entry": chapter_entry,
        "last_ingestion_at": log_data["last_ingestion_at"],
    }


def render_human_report(report: dict[str, Any], *, synced: bool = False) -> str:
    summary = report["summary"]
    lines = [
        "=== Study Engine — Verificación de libros (Fase 1) ===",
        f"Repositorio: {report['repo_root']}",
        "",
    ]

    if report["format_errors"]:
        lines.append(f"Errores de formato detectados ({len(report['format_errors'])}):")
        for err in report["format_errors"]:
            lines.append(f"  [ERROR] {err['path']}: {err['message_es']}")
            if err.get("hint_es"):
                lines.append(f"          -> Sugerencia: {err['hint_es']}")
        lines.append("")

    if report["warnings"]:
        lines.append(f"Avisos ({len(report['warnings'])}):")
        for warn in report["warnings"]:
            lines.append(f"  [AVISO] {warn['path']}: {warn['message_es']}")
            if warn.get("hint_es"):
                lines.append(f"          -> Sugerencia: {warn['hint_es']}")
        lines.append("")

    if report["books"]:
        lines.append("Estado por libro:")
        for book_slug, book_data in report["books"].items():
            edition = (
                f" ({book_data['edition_version_hint']})"
                if book_data.get("edition_version_hint")
                else ""
            )
            lines.append(f"  - {book_slug} [{book_data['title']}{edition}]")
            for ch_name, ch_data in book_data["chapters"].items():
                short_hash = ch_data["sha256"][:12]
                lines.append(
                    f"      [{ch_data['status'].upper():9s}] {ch_name} (sha256:{short_hash})"
                )
        lines.append("")

    lines.append(
        "Resumen: "
        f"{summary['books_count']} libros | {summary['total_chapters']} capítulos | "
        f"{summary['pending']} pending | {summary['modified']} modified | "
        f"{summary['processed']} processed | {summary['error']} error"
    )
    if synced:
        lines.append("Log sincronizado en .ai_kb/ingestion_log.json.")
    elif report["valid"] and not report["has_work"]:
        lines.append("Sin capítulos nuevos ni modificados por procesar.")

    return "\n".join(lines)


def _parse_concepts_arg(raw_values: list[str] | None) -> list[str] | None:
    if raw_values is None:
        return None
    collected: list[str] = []
    for raw in raw_values:
        for item in raw.split(","):
            stripped = item.strip()
            if stripped:
                collected.append(stripped)
    return collected


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Valida la estructura de libros_raw/<libro>/<NN-capitulo.md>, calcula "
            "hashes SHA-256 y compara/mantiene .ai_kb/ingestion_log.json (Fase 1)."
        )
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emite la salida en JSON UTF-8 estricto (schema_version: 1).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Ruta raíz alternativa del repositorio (útil para pruebas en /tmp).",
    )
    parser.add_argument(
        "--sync-log",
        action="store_true",
        help=(
            "Sincroniza capítulos pending/modified descubiertos en .ai_kb/ingestion_log.json "
            "si la validación no tiene errores."
        ),
    )
    parser.add_argument(
        "--record-chapter",
        action="store_true",
        help="Registra de forma atómica un capítulo como 'processed' o 'error' en ingestion_log.json.",
    )
    parser.add_argument("--book", type=str, default=None, help="Slug del libro (para --record-chapter).")
    parser.add_argument(
        "--chapter", type=str, default=None, help="Nombre del capítulo NN-nombre.md (para --record-chapter)."
    )
    parser.add_argument(
        "--status",
        choices=("processed", "error"),
        default=None,
        help="Estado final del capítulo (para --record-chapter).",
    )
    parser.add_argument(
        "--concepts",
        action="append",
        default=None,
        help="IDs de conceptos extraídos separados por comas (para --record-chapter).",
    )
    parser.add_argument(
        "--book-title",
        type=str,
        default=None,
        help="Título humano del libro inferido/verificado (para --record-chapter).",
    )
    parser.add_argument(
        "--edition-hint",
        type=str,
        default=None,
        help="Pista de versión/edición del libro, p. ej. 'Go 1.21' (para --record-chapter).",
    )

    args = parser.parse_args()
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    if args.sync_log and args.record_chapter:
        parser.error("No combines --sync-log con --record-chapter en la misma ejecución.")

    if args.record_chapter:
        if not args.book or not args.chapter or not args.status:
            parser.error("--record-chapter requiere --book, --chapter y --status.")
        concepts = _parse_concepts_arg(args.concepts)
        ok, payload = record_chapter(
            repo_root=repo_root,
            book_slug=args.book,
            chapter_name=args.chapter,
            status=args.status,
            concepts=concepts,
            book_title=args.book_title,
            edition_hint=args.edition_hint,
        )
        if args.as_json:
            sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        else:
            if ok:
                entry = payload["entry"]
                sys.stdout.write(
                    f"[OK] Registrado {args.book}/{args.chapter} como '{entry['status']}' "
                    f"(sha256:{entry['sha256'][:12]}, conceptos: {len(entry['extracted_concepts'])}).\n"
                )
            else:
                sys.stdout.write(f"[ERROR] {payload['error_es']}\n")
        return 0 if ok else 1

    report, synced_log = scan_books(repo_root)
    did_sync = False
    if args.sync_log and report["valid"] and synced_log is not None:
        _atomic_write_json(repo_root / ".ai_kb" / "ingestion_log.json", synced_log)
        did_sync = True
        report["log_synced"] = True

    if args.as_json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_human_report(report, synced=did_sync) + "\n")

    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
