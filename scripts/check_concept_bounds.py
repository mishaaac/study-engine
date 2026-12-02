#!/usr/bin/env python3
"""Deterministic concept-boundary and practice-README auditor (v1.1, 0 tokens).

Strictly Python 3.9+ standard library. Designed to be 100% backward-compatible:
- If an adapter YAML file does not exist or omits `concept_guards`, guard loading
  returns `[]` cleanly without errors.
- Supports both practice manifests (`manifest`) and draft quiz / SRS review
  questions (`quiz`).

Key false-positive protections:
1. Strips comments and string literals from code before matching `concept_guards`
   so strings like `"if_valid"` or `"for_total"` never trigger false alarms.
2. In `README.md`, applies `concept_guards` strictly to fenced code blocks
   (```...```), avoiding false positives on single-word inline mentions (`if`,
   `for`, etc.) in Spanish prose. In `quiz` mode, scans fenced code blocks plus
   inline code spans containing syntax/types (e.g., `` `[]int{1,2}` ``).
3. Normalizes accents, casing, and heading levels (`##`, `###`, etc.) when
   checking duplicate expected-output blocks between Contract and Examples.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from doctor import parse_adapter_yaml, parse_simple_yaml  # noqa: E402
from official_sources import OfficialSourcesError  # noqa: E402

SCHEMA_VERSION = 1

CHECKED_BOX_RE = re.compile(r"^\s*[-*]\s+\[[xX]\]\s*(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
FENCE_LINE_RE = re.compile(r"^\s*(```+|~~~+)")
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
SINGLE_WORD_SPAN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
SYNTAX_HINT_RE = re.compile(r"[\[\]{}()<>:;=]|<-|=>|\s")
TIMED_DRILL_HINT_HEADING_RE = re.compile(
    r"\b(?:pista|pistas|hint|hints|sugerencia|sugerencias|ayuda|ayudas)\b"
)
TIMED_DRILL_HINT_CALLOUT_RE = re.compile(r"^\s*>\s*\[!(?:tip|hint)\]", re.IGNORECASE)


class BoundsError(ValueError):
    """Structured error carrying a Spanish explanation."""

    def __init__(self, message_es: str, code: str = "bounds_error") -> None:
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code


def _normalize_text(raw: str) -> str:
    """Lowercase and strip Spanish/Unicode combining accents for resilient matching."""
    decomposed = unicodedata.normalize("NFKD", raw or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped.casefold()).strip()


def _strip_code_comments_and_strings(code: str) -> str:
    """Replace comments and string literals with spaces while preserving newlines."""
    out: list[str] = []
    i = 0
    n = len(code)

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        # Block comment /* ... */
        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n:
                if code[i] == "*" and i + 1 < n and code[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if code[i] == "\n" else " ")
                i += 1
            continue

        # Line comment // ...
        if ch == "/" and nxt == "/":
            while i < n and code[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Python / shell line comment # ...
        if ch == "#":
            while i < n and code[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Triple-quoted string (Python """...""" or '''...''')
        if ch in ('"', "'") and code[i : i + 3] == ch * 3:
            delim = ch * 3
            out.append("   ")
            i += 3
            while i < n:
                if code[i] == "\\" and i + 1 < n:
                    out.append("  ")
                    i += 2
                    continue
                if code[i : i + 3] == delim:
                    out.append("   ")
                    i += 3
                    break
                out.append("\n" if code[i] == "\n" else " ")
                i += 1
            continue

        # Regular or raw/template string literals ("...", '...', `...`)
        if ch in ('"', "'", "`"):
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                cur = code[i]
                if cur == "\\" and quote != "`" and i + 1 < n:
                    out.append("  ")
                    i += 2
                    continue
                if cur == quote:
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if cur == "\n" else " ")
                i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def load_adapter_guards(adapter_path: Path | None) -> list[dict[str, Any]]:
    """Load optional `concept_guards` from an adapter YAML file (returns [] if absent)."""
    if adapter_path is None or not adapter_path.is_file():
        return []
    try:
        data = parse_adapter_yaml(adapter_path)
    except (OSError, UnicodeDecodeError, ValueError, OfficialSourcesError):
        return []

    raw_guards = data.get("concept_guards")
    if not isinstance(raw_guards, list):
        return []

    normalized: list[dict[str, Any]] = []
    for item in raw_guards:
        if not isinstance(item, dict):
            continue
        gid = str(item.get("id", "")).strip()
        desc = str(item.get("description_es", "")).strip()
        keywords = item.get("unlock_any_keywords")
        patterns = item.get("patterns")
        if not gid or not desc or not isinstance(keywords, list) or not isinstance(patterns, list):
            continue

        clean_keywords = [_normalize_text(str(k)) for k in keywords if str(k).strip()]
        compiled_patterns: list[tuple[str, re.Pattern[str]]] = []
        for pat in patterns:
            if not isinstance(pat, str) or not pat.strip():
                continue
            try:
                compiled_patterns.append((pat, re.compile(pat, re.MULTILINE)))
            except re.error:
                continue

        if not clean_keywords or not compiled_patterns:
            continue

        normalized.append(
            {
                "id": gid,
                "category": str(item.get("category") or "concept").strip(),
                "description_es": desc,
                "unlock_any_keywords": clean_keywords,
                "exclude_in_test_files": bool(item.get("exclude_in_test_files", False)),
                "patterns": compiled_patterns,
            }
        )
    return normalized


def resolve_adapter_path(repo_root: Path, explicit_adapter: Path | None = None) -> Path | None:
    """Resolve adapter path from explicit flag, track.yaml `adapter`, or `technology_slug`."""
    if explicit_adapter is not None:
        return explicit_adapter.resolve()

    track_path = repo_root / "track.yaml"
    if not track_path.is_file():
        return None
    try:
        track = parse_simple_yaml(track_path)
    except (OSError, UnicodeDecodeError):
        return None

    adapter_rel = str(track.get("adapter", "")).strip()
    if adapter_rel:
        cand = repo_root / adapter_rel
        return cand if cand.is_file() else None

    slug = str(track.get("technology_slug", "")).strip().lower()
    if slug:
        cand = repo_root / "adapters" / f"{slug}.yaml"
        return cand if cand.is_file() else None
    return None


def load_concept_titles(repo_root: Path) -> dict[str, str]:
    """Read optional concept titles from .ai_kb/syllabus.json for keyword unlock matching."""
    syllabus_path = repo_root / ".ai_kb" / "syllabus.json"
    if not syllabus_path.is_file():
        return {}
    try:
        data = json.loads(syllabus_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    concepts = data.get("concepts") if isinstance(data, dict) else None
    if not isinstance(concepts, dict):
        return {}
    titles: dict[str, str] = {}
    for cid, entry in concepts.items():
        if isinstance(entry, dict):
            titles[str(cid)] = str(entry.get("title") or cid)
    return titles


def is_guard_unlocked(
    guard: dict[str, Any],
    allowed_concepts: list[str],
    concept_titles: dict[str, str] | None = None,
) -> bool:
    """Return True if any allowed concept ID or syllabus title satisfies the guard keywords."""
    titles = concept_titles or {}
    haystacks: list[str] = []
    for cid in allowed_concepts:
        clean_id = _normalize_text(str(cid))
        if clean_id:
            haystacks.append(clean_id)
        title = titles.get(str(cid))
        if title:
            haystacks.append(_normalize_text(title))

    for kw in guard.get("unlock_any_keywords", []):
        clean_kw = _normalize_text(str(kw))
        if not clean_kw:
            continue
        if any(clean_kw in hay for hay in haystacks):
            return True
    return False


def _extract_markdown_code_segments(
    text: str,
    *,
    include_inline_syntax: bool,
) -> list[tuple[int, str, bool]]:
    """Extract fenced code blocks and (optionally) syntax-bearing inline code spans.

    Returns list of `(start_line_no, code_text, is_fenced)`.
    """
    segments: list[tuple[int, str, bool]] = []
    lines = text.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_start = 1
    fence_buf: list[str] = []

    for line_no, line in enumerate(lines, start=1):
        fence_match = FENCE_LINE_RE.match(line)
        if not in_fence and fence_match:
            marker = fence_match.group(1)
            in_fence = True
            fence_char = marker[0]
            fence_len = len(marker)
            fence_start = line_no + 1
            fence_buf = []
            continue

        if in_fence:
            stripped = line.strip()
            if (
                stripped
                and all(ch == fence_char for ch in stripped)
                and len(stripped) >= fence_len
            ):
                if fence_buf:
                    segments.append((fence_start, "\n".join(fence_buf), True))
                in_fence = False
                fence_buf = []
            else:
                fence_buf.append(line)
            continue

        if include_inline_syntax:
            for match in INLINE_CODE_RE.finditer(line):
                span = match.group(1).strip()
                if not span:
                    continue
                # Skip single-word prose mentions (e.g., `if`, `for`, `try`, `slice`)
                if SINGLE_WORD_SPAN_RE.match(span):
                    continue
                if SYNTAX_HINT_RE.search(span):
                    segments.append((line_no, span, False))

    if in_fence and fence_buf:
        segments.append((fence_start, "\n".join(fence_buf), True))

    return segments


def check_text_concept_bounds(
    text: str,
    *,
    guards: list[dict[str, Any]],
    allowed_concepts: list[str],
    markdown_mode: str | None = None,  # None (code) | "readme" | "quiz"
    is_test_file: bool = False,
    concept_titles: dict[str, str] | None = None,
    source_label: str = "input",
) -> list[dict[str, Any]]:
    """Audit code or Markdown text against locked `concept_guards`."""
    if not guards or not text.strip():
        return []

    active_guards = [
        g
        for g in guards
        if not (is_test_file and g.get("exclude_in_test_files", False))
        and not is_guard_unlocked(g, allowed_concepts, concept_titles=concept_titles)
    ]
    if not active_guards:
        return []

    if markdown_mode is None:
        segments: list[tuple[int, str, bool]] = [(1, text, True)]
    elif markdown_mode == "readme":
        # Adjustment #2: README checks fenced code blocks only (avoids inline prose false positives)
        segments = _extract_markdown_code_segments(text, include_inline_syntax=False)
    elif markdown_mode == "quiz":
        # Adjustment #2: quiz checks fenced blocks + inline spans carrying syntax/types
        segments = _extract_markdown_code_segments(text, include_inline_syntax=True)
    else:
        raise BoundsError(f"markdown_mode inválido: {markdown_mode!r}.", code="invalid_mode")

    violations: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, int]] = set()

    for start_line, raw_segment, _ in segments:
        cleaned = _strip_code_comments_and_strings(raw_segment)
        if not cleaned.strip():
            continue

        for guard in active_guards:
            for _, compiled in guard["patterns"]:
                match = compiled.search(cleaned)
                if not match:
                    continue
                rel_line_offset = cleaned[: match.start()].count("\n")
                line_no = start_line + rel_line_offset
                dedup_key = (source_label, guard["id"], line_no)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                raw_lines = raw_segment.splitlines()
                snippet_line = (
                    raw_lines[rel_line_offset].strip()
                    if 0 <= rel_line_offset < len(raw_lines)
                    else match.group(0).strip()
                )
                violations.append(
                    {
                        "code": "concept_guard_violation",
                        "guard_id": guard["id"],
                        "category": guard["category"],
                        "description_es": guard["description_es"],
                        "source": source_label,
                        "line": line_no,
                        "matched_snippet": snippet_line[:120],
                    }
                )
                break  # one finding per guard per segment is enough

    return violations


def _normalize_fenced_block(lines: list[str]) -> str:
    trimmed = [ln.rstrip() for ln in lines]
    while trimmed and not trimmed[0].strip():
        trimmed.pop(0)
    while trimmed and not trimmed[-1].strip():
        trimmed.pop()
    return "\n".join(trimmed)


def check_readme_quality(readme_text: str) -> list[dict[str, Any]]:
    """Deterministically audit README.md for clean `- [ ]` checkboxes and zero duplicate output blocks."""
    issues: list[dict[str, Any]] = []
    lines = readme_text.splitlines()

    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_start = 1
    fence_buf: list[str] = []

    current_bucket: str | None = None  # "contract" | "examples" | None
    contract_blocks: list[tuple[int, str]] = []
    example_blocks: list[tuple[int, str]] = []

    for line_no, line in enumerate(lines, start=1):
        fence_match = FENCE_LINE_RE.match(line)
        if not in_fence and fence_match:
            marker = fence_match.group(1)
            in_fence = True
            fence_char = marker[0]
            fence_len = len(marker)
            fence_start = line_no
            fence_buf = []
            continue

        if in_fence:
            stripped = line.strip()
            if (
                stripped
                and all(ch == fence_char for ch in stripped)
                and len(stripped) >= fence_len
            ):
                normalized_block = _normalize_fenced_block(fence_buf)
                if normalized_block and current_bucket == "contract":
                    contract_blocks.append((fence_start, normalized_block))
                elif normalized_block and current_bucket == "examples":
                    example_blocks.append((fence_start, normalized_block))
                in_fence = False
                fence_buf = []
            else:
                fence_buf.append(line)
            continue

        # Flexible heading detection (Adjustment #3: accents, case, ##/###/####, keywords)
        hmatch = HEADING_RE.match(line)
        if hmatch:
            h_norm = _normalize_text(hmatch.group(2))
            if "contrato" in h_norm:
                current_bucket = "contract"
            elif "ejemplo" in h_norm:
                current_bucket = "examples"
            else:
                current_bucket = None
            continue

        # Check for pre-checked boxes `- [x]` / `- [X]` / `* [x]` / `* [X]`
        box_match = CHECKED_BOX_RE.match(line)
        if box_match:
            issues.append(
                {
                    "code": "readme_checked_acceptance_box",
                    "line": line_no,
                    "detail_es": (
                        f"README.md línea {line_no} contiene una casilla ya marcada (`[x]`): "
                        f"{line.strip()[:100]}. Usa siempre `- [ ]` en Criterios de aceptación."
                    ),
                }
            )

    # Detect non-trivial fenced blocks duplicated verbatim between Contract and Examples
    contract_map: dict[str, int] = {}
    for line_no, block in contract_blocks:
        if len(block.splitlines()) >= 2 or len(block) >= 20:
            contract_map.setdefault(block, line_no)

    seen_dups: set[str] = set()
    for ex_line, block in example_blocks:
        if block in contract_map and block not in seen_dups:
            seen_dups.add(block)
            first_line = block.splitlines()[0][:80]
            issues.append(
                {
                    "code": "readme_duplicate_output_block",
                    "line": ex_line,
                    "contract_line": contract_map[block],
                    "detail_es": (
                        f"README.md duplica el mismo bloque cercado en Contrato técnico (línea {contract_map[block]}) "
                        f"y Ejemplos (línea {ex_line}): {first_line!r}. "
                        "Mantén la salida esperada en un solo lugar y usa Ejemplos para casos alternativos o borde."
                    ),
                }
            )

    return issues


def check_timed_drill_readme_no_hints(readme_text: str) -> list[dict[str, Any]]:
    """Deterministically reject hint/tip sections in timed_drill README.md files."""
    issues: list[dict[str, Any]] = []
    lines = readme_text.splitlines()
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line_no, line in enumerate(lines, start=1):
        fence_match = FENCE_LINE_RE.match(line)
        if not in_fence and fence_match:
            marker = fence_match.group(1)
            in_fence = True
            fence_char = marker[0]
            fence_len = len(marker)
            continue
        if in_fence:
            stripped = line.strip()
            if (
                stripped
                and all(ch == fence_char for ch in stripped)
                and len(stripped) >= fence_len
            ):
                in_fence = False
            continue

        hmatch = HEADING_RE.match(line)
        if hmatch:
            h_norm = _normalize_text(hmatch.group(2))
            if TIMED_DRILL_HINT_HEADING_RE.search(h_norm):
                issues.append(
                    {
                        "code": "timed_drill_hints_forbidden",
                        "line": line_no,
                        "detail_es": (
                            f"README.md de timed_drill línea {line_no} incluye una sección de pistas "
                            f"prohibida ({line.strip()[:100]}). Los ejercicios cronometrados deben "
                            "presentarse sin pistas ni ayudas previas."
                        ),
                    }
                )
            continue

        if TIMED_DRILL_HINT_CALLOUT_RE.match(line):
            issues.append(
                {
                    "code": "timed_drill_hints_forbidden",
                    "line": line_no,
                    "detail_es": (
                        f"README.md de timed_drill línea {line_no} contiene un callout de pista "
                        f"prohibido ({line.strip()[:100]}). Elimina cualquier [!tip]/[!hint] del enunciado."
                    ),
                }
            )

    return issues


def audit_practice_manifest(
    manifest: dict[str, Any],
    *,
    allowed_concepts: list[str],
    guards: list[dict[str, Any]],
    concept_titles: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run deterministic README quality and concept_guards checks on a practice manifest."""
    files = manifest.get("files") if isinstance(manifest, dict) else []
    modality = str(manifest.get("modality", "")).strip() if isinstance(manifest, dict) else ""
    readme_issues: list[dict[str, Any]] = []
    concept_violations: list[dict[str, Any]] = []

    if isinstance(files, list):
        for entry in files:
            if not isinstance(entry, dict):
                continue
            rel_path = str(entry.get("path", "")).strip()
            role = str(entry.get("role", "")).strip()
            content = entry.get("content")
            if not isinstance(content, str):
                continue

            if role == "readme":
                readme_issues.extend(check_readme_quality(content))
                if modality == "timed_drill":
                    readme_issues.extend(check_timed_drill_readme_no_hints(content))
                concept_violations.extend(
                    check_text_concept_bounds(
                        content,
                        guards=guards,
                        allowed_concepts=allowed_concepts,
                        markdown_mode="readme",
                        is_test_file=False,
                        concept_titles=concept_titles,
                        source_label=rel_path or "README.md",
                    )
                )
            elif role == "starter":
                concept_violations.extend(
                    check_text_concept_bounds(
                        content,
                        guards=guards,
                        allowed_concepts=allowed_concepts,
                        markdown_mode=None,
                        is_test_file=False,
                        concept_titles=concept_titles,
                        source_label=rel_path or "starter",
                    )
                )
            elif role == "test":
                concept_violations.extend(
                    check_text_concept_bounds(
                        content,
                        guards=guards,
                        allowed_concepts=allowed_concepts,
                        markdown_mode=None,
                        is_test_file=True,
                        concept_titles=concept_titles,
                        source_label=rel_path or "test",
                    )
                )

    return {
        "schema_version": SCHEMA_VERSION,
        "ok": not readme_issues and not concept_violations,
        "guards_loaded": len(guards),
        "allowed_concepts": list(allowed_concepts),
        "readme_issues": readme_issues,
        "concept_violations": concept_violations,
    }


def audit_quiz_text(
    text: str,
    *,
    allowed_concepts: list[str],
    guards: list[dict[str, Any]],
    concept_titles: dict[str, str] | None = None,
    source_label: str = "quiz_draft",
) -> dict[str, Any]:
    """Run deterministic concept_guards checks on draft written quiz or SRS review questions."""
    concept_violations = check_text_concept_bounds(
        text,
        guards=guards,
        allowed_concepts=allowed_concepts,
        markdown_mode="quiz",
        is_test_file=False,
        concept_titles=concept_titles,
        source_label=source_label,
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": not concept_violations,
        "guards_loaded": len(guards),
        "allowed_concepts": list(allowed_concepts),
        "concept_violations": concept_violations,
    }


def _resolve_allowed_concepts(
    repo_root: Path,
    *,
    explicit_allowed: str | None,
    target_concept: str | None,
) -> list[str]:
    if explicit_allowed is not None:
        items = [c.strip() for c in explicit_allowed.split(",") if c.strip()]
    else:
        items = []
        progress_path = repo_root / "state" / "progreso.json"
        if progress_path.is_file():
            try:
                prog = json.loads(progress_path.read_text(encoding="utf-8"))
                if isinstance(prog, dict):
                    unlocked = prog.get("unlocked_concepts", [])
                    if isinstance(unlocked, list):
                        items.extend(str(c).strip() for c in unlocked if str(c).strip())
                    active = prog.get("active_concept")
                    if isinstance(active, str) and active.strip() and not target_concept:
                        items.append(active.strip())
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass

    if target_concept and target_concept.strip():
        items.append(target_concept.strip())

    # Deduplicate preserving order
    seen: set[str] = set()
    result: list[str] = []
    for cid in items:
        if cid not in seen:
            seen.add(cid)
            result.append(cid)
    return result


def _read_text_input(path_str: str) -> tuple[str, str]:
    if path_str == "-":
        return sys.stdin.read(), "stdin"
    p = Path(path_str)
    if not p.is_file():
        raise BoundsError(f"No se encontró el archivo de entrada: {path_str}", code="missing_input")
    try:
        return p.read_text(encoding="utf-8"), p.name
    except (OSError, UnicodeDecodeError) as exc:
        raise BoundsError(f"No se pudo leer '{path_str}': {exc}", code="unreadable_input") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validador determinista (0 tokens) de frontera conceptual y calidad de README/Quiz."
    )
    parser.add_argument("--repo-root", type=Path, default=None)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--repo-root",
        type=Path,
        default=argparse.SUPPRESS,
        help="Ruta raíz del repositorio.",
    )
    common.add_argument("--adapter", type=Path, default=None, help="Ruta explícita a adapters/<slug>.yaml.")
    common.add_argument(
        "--allowed",
        default=None,
        help="Lista coma-separada de concept_ids permitidos (por defecto se lee de state/progreso.json).",
    )
    common.add_argument("--json", action="store_true", dest="as_json")

    sub = parser.add_subparsers(dest="command", required=True)

    p_man = sub.add_parser("manifest", parents=[common], help="Audita un manifiesto JSON de práctica.")
    p_man.add_argument("--manifest", required=True, help="Ruta al manifiesto JSON (o '-').")
    p_man.add_argument("--concept", default=None, help="concept_id adicional si difiere del manifiesto.")

    p_quiz = sub.add_parser(
        "quiz", parents=[common], help="Audita un borrador Markdown de quiz escrito o repaso SRS."
    )
    p_quiz.add_argument("--input", required=True, help="Ruta al borrador Markdown (o '-').")
    p_quiz.add_argument("--concept", default=None, help="concept_id objetivo del quiz/repaso.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    repo_root = (
        args.repo_root.resolve()
        if args.repo_root is not None
        else Path(__file__).resolve().parent.parent
    )

    try:
        adapter_path = resolve_adapter_path(repo_root, explicit_adapter=args.adapter)
        guards = load_adapter_guards(adapter_path)
        titles = load_concept_titles(repo_root)

        if args.command == "manifest":
            raw_text, _ = _read_text_input(args.manifest)
            try:
                manifest = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                raise BoundsError(f"El manifiesto no es JSON válido: {exc}", code="invalid_json") from exc
            if not isinstance(manifest, dict):
                raise BoundsError("El manifiesto debe ser un objeto JSON.", code="invalid_manifest")
            modality = str(manifest.get("modality", "")).strip()
            if modality == "timed_drill" and args.allowed is None:
                # Timed drills are strictly constrained to unlocked_concepts only (never active_concept).
                progress_path = repo_root / "state" / "progreso.json"
                allowed = []
                if progress_path.is_file():
                    try:
                        prog = json.loads(progress_path.read_text(encoding="utf-8"))
                        if isinstance(prog, dict) and isinstance(prog.get("unlocked_concepts"), list):
                            allowed = [str(c).strip() for c in prog["unlocked_concepts"] if str(c).strip()]
                    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                        allowed = []
            else:
                target_cid = args.concept or str(manifest.get("concept_id", "")).strip() or None
                allowed = _resolve_allowed_concepts(
                    repo_root, explicit_allowed=args.allowed, target_concept=target_cid
                )
            result = audit_practice_manifest(
                manifest, allowed_concepts=allowed, guards=guards, concept_titles=titles
            )
            result["action"] = "manifest"
            result["adapter"] = str(adapter_path) if adapter_path else None
        elif args.command == "quiz":
            raw_text, label = _read_text_input(args.input)
            allowed = _resolve_allowed_concepts(
                repo_root, explicit_allowed=args.allowed, target_concept=args.concept
            )
            result = audit_quiz_text(
                raw_text,
                allowed_concepts=allowed,
                guards=guards,
                concept_titles=titles,
                source_label=label,
            )
            result["action"] = "quiz"
            result["adapter"] = str(adapter_path) if adapter_path else None
        else:  # pragma: no cover
            raise BoundsError(f"Subcomando no soportado: {args.command}", code="unknown_command")
    except BoundsError as exc:
        err_payload = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "code": exc.code,
            "error_es": exc.message_es,
        }
        if args.as_json:
            sys.stdout.write(json.dumps(err_payload, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stderr.write(f"[ERROR] {exc.message_es}\n")
        return 1

    if args.as_json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        if result["ok"]:
            sys.stdout.write(
                f"[OK] Auditoría determinista '{result['action']}' aprobada "
                f"(guards={result['guards_loaded']}, allowed={len(result['allowed_concepts'])}).\n"
            )
        else:
            sys.stderr.write(f"[FAIL] Auditoría determinista '{result['action']}' detectó violaciones:\n")
            for issue in result.get("readme_issues", []):
                sys.stderr.write(f"  - [{issue['code']}] {issue['detail_es']}\n")
            for viol in result.get("concept_violations", []):
                sys.stderr.write(
                    f"  - [{viol['guard_id']}] {viol['source']}:{viol['line']} — "
                    f"{viol['description_es']} ({viol['matched_snippet']})\n"
                )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
