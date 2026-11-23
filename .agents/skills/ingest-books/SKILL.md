---
name: ingest-books
description: >-
  Ingest new or modified Markdown book chapters from libros_raw/ into .ai_kb/
  (syllabus.json, conceptos/*.md, and ingestion_log.json) using deterministic
  SHA-256 detection, the chapter-extractor subagent (one chapter per call),
  and targeted Context7 MCP errata checks against track.yaml target_version.
  Use when the user invokes /ingest-books or adds chapters to libros_raw/.
---

# Ingest Books Skill (`/ingest-books`)

Distill Markdown book chapters from `libros_raw/` into Study Engine's private knowledge base (`.ai_kb/syllabus.json`, `.ai_kb/conceptos/*.md`, and `.ai_kb/ingestion_log.json`) using a strict **Map-Reduce + targeted Context7** pipeline.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, error messages, progress summaries, syllabus titles, errata notes, and distilled `.ai_kb/conceptos/*.md` content must be in **Spanish** (warm, structured professor tone), preserving standard English programming terms where appropriate.
- **Strict workspace boundaries:** **Never** create, modify, rename, or delete anything inside `libros_raw/` or `practica/`. Only write inside `.ai_kb/`.
- **Context isolation (Map-Reduce):** **Never** read raw chapter files from `libros_raw/` directly in the main conversation context. Always delegate reading and extracting to the `chapter-extractor` subagent — strictly **one chapter per `invoke_subagent` call**.
- **Phase 1 boundary:** Do **not** create `state/progreso.json`, `vault/` lessons, or practice exercises during `/ingest-books`.
- **Frozen schemas:** Strictly conform to `docs/02-SCHEMAS.md` Sections 2 and 3 (`schema_version: 1`, English `snake_case` keys, strict UTF-8 JSON with zero comments).

## Steps

### 1. Validate `track.yaml`
- Read `track.yaml` at the repository root.
- Verify `technology` and `technology_slug` are non-empty.
  - If `track.yaml` is still an empty template, stop immediately and ask the student in Spanish to run `/init-engine` first.
- Note `technology`, `technology_slug`, `target_version`, `focus`, `source_mode`, and `adapter`.
- If `adapter` points to an existing YAML file (e.g., `adapters/go.yaml`), read it to note `context7_library` if present.

### 2. Run Deterministic Validation & Zero-Token Fast Exit
- Run:
  ```bash
  python3 scripts/check_books_format.py --json
  ```
- Inspect the JSON output carefully:
  1. **If `valid == false` (exit code 1):**
     - Stop immediately. Do **not** invoke subagents or Context7.
     - Present every item in `format_errors` clearly in Spanish along with its `hint_es`, reminding the student of the required convention: `libros_raw/<libro-en-kebab-case>/<NN-capitulo.md>`.
  2. **If `summary.total_chapters == 0`:**
     - Stop immediately. Tell the student in Spanish that `libros_raw/` has no chapters yet and display the expected folder/chapter convention (`libros_raw/<libro>/01-capitulo.md`). If `source_mode == "official_only"`, note that `/ingest-books` is specifically for local Markdown books in `libros_raw/`.
  3. **If `has_work == false` (`pending == 0`, `modified == 0`, `error == 0`):**
     - **FAST EXIT — ZERO EXTRA WORK:** Stop immediately without calling `chapter-extractor`, without calling Context7 MCP, and without editing any files.
     - Report concisely in Spanish how many books and chapters are already `processed` and confirm that 0 new or modified files were detected.

### 3. Sync Pending Hashes & Load Existing Syllabus Index
- Only when `has_work == true`:
  1. Sync newly discovered `pending` / `modified` SHA-256 hashes into `.ai_kb/ingestion_log.json`:
     ```bash
     python3 scripts/check_books_format.py --sync-log --json
     ```
  2. Check if `.ai_kb/syllabus.json` already exists. If it does, read it and extract a compact `concept_id: title` index plus existing module IDs/titles so `chapter-extractor` reuses canonical IDs without duplicating concepts.

### 4. Map Phase — Delegate Sequentially (1 Chapter per Subagent Call)
- Process `chapters_to_process` strictly **one chapter at a time** (sequentially, never batching multiple chapters into one invocation):
  - Invoke `chapter-extractor` via `invoke_subagent`:
    - `TypeName`: `"chapter-extractor"`
    - `Role`: `"Chapter Extractor (<book>/<chapter>)"`
    - `Workspace`: `"inherit"`
    - `Prompt`: Provide ONLY the focused metadata needed for that single chapter:
      - `book_slug`: `<book>`
      - `chapter_file`: `<chapter>`
      - `chapter_path`: `<exact absolute path from check_books_format.py>`
      - `technology`: `<technology>`
      - `technology_slug`: `<technology_slug>`
      - `target_version`: `<target_version>`
      - `focus`: `<focus>`
      - `existing_concepts`: compact list of `id: title` from `.ai_kb/syllabus.json` (or `[]` if none yet)
      - `existing_modules`: compact list of `id: title (level)` from `.ai_kb/syllabus.json` (or `[]` if none yet)
  - Wait reactively for the subagent to reply (end your turn without polling).
  - **If `chapter-extractor` is not registered in the active session:** Do **not** read the raw chapter in the main agent context. Explain clearly in Spanish that Antigravity CLI needs a session reload to discover `.agents/agents/chapter-extractor.md`, and stop.
  - Validate the JSON returned by `chapter-extractor` (`schema_version == 1`, non-empty `concepts`, valid `level`/`depth`/`recommended_practice_types`).
    - If malformed, ask that subagent once via `send_message` to return strict valid JSON matching its contract.
    - If extraction still fails, record the chapter deterministically as `"error"` and continue with remaining chapters:
      ```bash
      python3 scripts/check_books_format.py --record-chapter --book <book> --chapter <chapter> --status error
      ```

### 5. Targeted Context7 Errata Verification (Version Diffs Only)
- Execute this step **only** when `target_version` in `track.yaml` is non-empty **and** at least one extracted concept contains non-empty `version_sensitive_apis` (or the book's `edition_version_hint` indicates an older edition covering version-sensitive stdlib/language APIs).
- **Keep Context7 usage minimal and strictly scoped to version errata:**
  1. Resolve the official library ID **once** per `/ingest-books` run (skip if `adapters/<technology_slug>.yaml` already gives a Context7 `/org/project` ID):
     - Call `call_mcp_tool` with `ServerName: "context7"`, `ToolName: "resolve-library-id"`, `Arguments: {"libraryName": "<technology>", "query": "<technology> <target_version> official documentation and language/stdlib changes"}`.
  2. Deduplicate flagged `version_sensitive_apis` across the newly extracted concepts and query **only** concrete version-sensitive topics via:
     - `call_mcp_tool` with `ServerName: "context7"`, `ToolName: "query-docs"`, `Arguments: {"libraryId": "<resolved_id>", "query": "<focused single-topic version diff query for target_version>", "language": "<technology>"}`.
  3. **Do not** query Context7 for timeless language basics (e.g., `if/else`, basic variables, simple loops) and respect Context7's limit of at most 3 calls per topic.
  4. Compare the book's claim against official docs for `target_version`. Only when a real deprecation, behavior change, or modern standard-library alternative exists, create a `context7_errata` entry:
     ```json
     {
       "checked_at": "YYYY-MM-DD",
       "target_version": "<target_version>",
       "note": "<Nota concisa y práctica en español>"
     }
     ```
  5. **Graceful fallback:** If Context7 MCP is unavailable or returns no authoritative match, do not abort ingestion — keep `"context7_errata": []` for affected concepts and clearly notify the student in the final Spanish summary.

### 6. Reduce Phase — Write `.ai_kb/syllabus.json`, `.ai_kb/conceptos/*.md`, and Update `.ai_kb/ingestion_log.json`
1. **Merge and write `.ai_kb/syllabus.json`** strictly adhering to `docs/02-SCHEMAS.md` Section 3:
   - Required top-level keys: `schema_version` (`1`), `technology_slug`, `verified_target_version` (`target_version` from `track.yaml`), `modules`, `concepts`.
   - Each module in `modules`:
     - `id` (`mod-NN-slug`), `order` (1-based integer), `title` (Spanish), `level` (`"basic" | "intermediate" | "advanced"`), `concept_ids` (ordered list of concept IDs).
   - Each concept in `concepts` (keyed by `id`):
     - `id`, `title` (Spanish), `module_id`, `level`, `order` (1-based integer), `prerequisites` (array of valid concept IDs in `concepts`, DAG with no self-cycles), `kb_file` (`".ai_kb/conceptos/<id>.md"`), `recommended_practice_types` (subset of `["isolated", "combined", "algorithm", "debug", "local_project", "github_project"]`), `sources` (`[{book, chapter, depth, section_hint}]`), `context7_errata` (`[{checked_at, target_version, note}]`).
   - **Deduplication & modified-chapter merge rules:**
     - Every concept exists **once** by `id`.
     - When an existing concept is covered again by another chapter or second book, preserve its single node, append/update its entry in `sources` (deduplicated by `(book, chapter)`), merge `prerequisites` and `context7_errata` without duplicates, and enrich its `.ai_kb/conceptos/<id>.md` sheet.
     - When a chapter had `status == "modified"`, replace previous source contributions coming from that `(book, chapter)` before merging its new extraction.
     - Verify every `module.concept_ids` entry exists in `concepts` and every concept points to an existing `module_id`.
   - Write strict UTF-8 JSON with zero comments.

2. **Write distilled concept sheets in `.ai_kb/conceptos/<concept_id>.md`:**
   - One Markdown file per new or updated concept (private AI knowledge, concise and original — never raw book dumps):
     ```markdown
     ---
     concept_id: "<id>"
     title: "<título en español>"
     level: "<basic|intermediate|advanced>"
     module_id: "<mod-NN-slug>"
     prerequisites:
       - "<prereq-id>"
     target_version: "<target_version>"
     sources:
       - "<book>/<chapter>"
     ---

     # <título en español>

     ## Resumen técnico
     <Síntesis clara y concisa en español>

     ## Modelo mental y analogía
     <Analogía práctica en español>

     ## Ideas clave
     - ...

     ## Patrones y sintaxis
     ```<language>
     ...
     ```

     ## Trampas comunes
     - ...

     ## Erratas y novedades de Context7 (<target_version>)
     - <Notas verificadas en Context7, o "Sin erratas relevantes detectadas para <target_version>.">

     ## Fuentes en libros_raw
     - `<book>/<chapter>` — <section_hint> (`depth: <level>`)
     ```

3. **Record every processed chapter deterministically in `.ai_kb/ingestion_log.json`:**
   - For each successfully ingested chapter, execute:
     ```bash
     python3 scripts/check_books_format.py --record-chapter \
       --book "<book_slug>" \
       --chapter "<chapter_file>" \
       --status processed \
       --concepts "<id1,id2,...>" \
       --book-title "<book_title_inferred>" \
       --edition-hint "<edition_version_hint>"
     ```
   - Never hand-edit SHA-256 hashes in `.ai_kb/ingestion_log.json`; always let `scripts/check_books_format.py --record-chapter` compute them from disk.

### 7. Post-Verification & Spanish Report
- Validate that `.ai_kb/syllabus.json` and `.ai_kb/ingestion_log.json` parse as strict UTF-8 JSON and run:
  ```bash
  python3 scripts/check_books_format.py --json
  ```
  Confirm that all successfully ingested chapters now report `status: "processed"` and `has_work: false` (unless any chapter intentionally failed with `status: "error"`).
- Present a concise, encouraging summary to the student in **Spanish**:
  - Books and chapters processed (with counts of `processed`, `modified`, `error`).
  - Modules and concepts created or updated in `.ai_kb/syllabus.json` and `.ai_kb/conceptos/`.
  - Key Context7 version errata verified for `target_version` (or transparent warning if Context7 was unavailable).
  - Confirmation that SHA-256 hashes were saved in `.ai_kb/ingestion_log.json`, so re-running `/ingest-books` without changes will exit immediately with 0 reprocessing.
