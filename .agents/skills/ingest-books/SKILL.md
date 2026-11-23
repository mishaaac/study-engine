---
name: ingest-books
description: >-
  Ingest new or modified Markdown book chapters from libros_raw/ into .ai_kb/
  (syllabus.json, conceptos/*.md, and ingestion_log.json) using deterministic
  SHA-256 detection, the chapter-extractor subagent (one chapter per call),
  targeted Context7 MCP errata checks against track.yaml target_version, and
  deterministic incremental multi-book merging via scripts/merge_syllabus.py
  without duplicating concepts or altering state/progreso.json. Use when the
  user invokes /ingest-books or adds chapters/books to libros_raw/.
---

# Ingest Books Skill (`/ingest-books`)

Distill Markdown book chapters from `libros_raw/` into Study Engine's private knowledge base (`.ai_kb/syllabus.json`, `.ai_kb/conceptos/*.md`, and `.ai_kb/ingestion_log.json`) using a strict **Map-Reduce + targeted Context7 + deterministic multi-book merge** pipeline.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, error messages, progress summaries, syllabus titles, errata notes, and distilled `.ai_kb/conceptos/*.md` content must be in **Spanish** (warm, structured professor tone), preserving standard English programming terms where appropriate.
- **Strict workspace boundaries:** **Never** create, modify, rename, or delete anything inside `libros_raw/` or `practica/`.
- **Preserve student progress 100% intact:** **Never** modify `state/progreso.json` or `state/error_patterns.json` during `/ingest-books`. Adding a second book enriches `.ai_kb/syllabus.json` (`sources`, `context7_errata`, `recommended_practice_types`) and `.ai_kb/conceptos/<id>.md` without ever resetting mastery, streaks, SRS intervals, or `unlocked_concepts`.
- **Context isolation (Map-Reduce):** **Never** read raw chapter files from `libros_raw/` directly in the main conversation context. Always delegate reading and extracting to the `chapter-extractor` subagent — strictly **one chapter per `invoke_subagent` call**.
- **Deterministic syllabus merge:** Always merge into `.ai_kb/syllabus.json` via `scripts/merge_syllabus.py` so concepts are never duplicated by `id`, `sources` accumulate cleanly across books, and DAG/module integrity is enforced deterministically.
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

### 3. Sync Pending Hashes & Load Existing Syllabus Index (Multi-Book Deduplication)
- Only when `has_work == true`:
  1. Sync newly discovered `pending` / `modified` SHA-256 hashes into `.ai_kb/ingestion_log.json`:
     ```bash
     python3 scripts/check_books_format.py --sync-log --json
     ```
  2. Check if `.ai_kb/syllabus.json` already exists. If it does:
     - Read `.ai_kb/syllabus.json` and build two compact reference lists for canonical ID reuse:
       - `existing_concepts`: `["<id>: <title> [level=<level>, module=<module_id>]", ...]`
       - `existing_modules`: `["<id>: <title> (level=<level>)", ...]`
     - Remember: when ingesting chapters from a **second (or Nth) book**, every overlapping topic MUST map to its exact existing canonical `id` (never invent synonyms like `slices-go` when `slices-basico` already exists!), while genuinely new topics receive clean new `kebab-case` IDs.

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
      - `existing_concepts`: compact list from Step 3 (updated as earlier chapters in the same run introduce new IDs!)
      - `existing_modules`: compact list from Step 3
      - Explicit instruction for multi-book ingestion: reuse exact `existing_concepts` IDs whenever the chapter revisits or deepens an already-indexed concept, setting `depth` (`basic|intermediate|advanced`) to reflect this chapter's depth.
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
  3. **Do not** query Context7 for timeless language basics and respect Context7's limit of at most 3 calls per topic.
  4. Compare the book's claim against official docs for `target_version`. Only when a real deprecation, behavior change, or modern standard-library alternative exists, create a `context7_errata` entry (`checked_at`, `target_version`, `note`).
  5. **Graceful fallback:** If Context7 MCP is unavailable or returns no authoritative match, continue smoothly with `"context7_errata": []` and note this transparently in the final Spanish report.

### 6. Reduce Phase — Deterministic Merge into `.ai_kb/syllabus.json`, Enrich `.ai_kb/conceptos/*.md`, and Record Hashes
1. **Stage extraction batch & merge deterministically via `scripts/merge_syllabus.py`:**
   - Write the batch JSON to `.ai_kb/tmp/ingestion_batch.json`:
     ```json
     {
       "schema_version": 1,
       "technology_slug": "<technology_slug>",
       "verified_target_version": "<target_version>",
       "extractions": [ ... ],
       "context7_errata_by_concept": {
         "<concept_id>": [
           {"checked_at": "YYYY-MM-DD", "target_version": "<target_version>", "note": "..."}
         ]
       }
     }
     ```
   - Execute `scripts/merge_syllabus.py` (passing `--replace-source "<book>/<chapter>"` for every chapter whose incoming status was `"modified"`):
     ```bash
     python3 scripts/merge_syllabus.py \
       --input .ai_kb/tmp/ingestion_batch.json \
       [--replace-source "<book>/<chapter>"] \
       --json
     ```
   - Verify `ok == true` and note `created_concepts`, `merged_concepts`, `created_modules`, and `enriched_progressed_concepts`.
   - If `merge_syllabus.py` rejects due to a prerequisite cycle or invalid reference, resolve the graph inconsistency in `.ai_kb/tmp/ingestion_batch.json` and re-run `scripts/merge_syllabus.py`.

2. **Create or incrementally enrich distilled concept sheets (`.ai_kb/conceptos/<concept_id>.md`):**
   - **For every concept in `created_concepts`:** create `.ai_kb/conceptos/<concept_id>.md` (private AI knowledge, concise and original — never raw book dumps):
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
   - **For every concept in `merged_concepts` (second book / multi-chapter enrichment):**
     - Read the existing `.ai_kb/conceptos/<concept_id>.md` first!
     - **NEVER erase or overwrite Book 1's distilled knowledge.** Instead:
       - Sync the frontmatter `sources` and `prerequisites` lists to match the merged entry in `.ai_kb/syllabus.json`.
       - Append new non-duplicate bullet points to `## Ideas clave`, `## Patrones y sintaxis`, `## Trampas comunes`, `## Erratas y novedades de Context7`, and `## Fuentes en libros_raw`.
       - Add a focused subsection `## Perspectiva adicional (<book_slug>)` when the second book provides deeper mental models, trade-offs, or intermediate/advanced nuances.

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
   - Never hand-edit SHA-256 hashes in `.ai_kb/ingestion_log.json`.

### 7. Post-Verification, Optional Canvas Sync & Spanish Report
1. Validate `.ai_kb/syllabus.json` and `.ai_kb/ingestion_log.json` deterministically:
   ```bash
   python3 scripts/merge_syllabus.py --validate --json && python3 scripts/check_books_format.py --json
   ```
   Confirm `valid == true` and `has_work == false`.
2. If `vault/00-Mapa-Ruta.canvas` already exists (or if the student has already started studying in `state/progreso.json`), refresh the Obsidian visual map without touching `state/progreso.json`:
   ```bash
   python3 scripts/build_canvas.py --json
   ```
3. Present a concise, encouraging summary to the student in **Spanish**:
   - Books and chapters processed (`processed`, `modified`, `error`).
   - Concepts **created** vs. **enriched from multiple books without duplicates** (`merged_concepts`), noting explicitly that `state/progreso.json` remained 100% intact (`enriched_progressed_concepts`).
   - Key Context7 errata verified for `target_version` (or transparent warning if Context7 was unavailable).
   - Confirmation that SHA-256 hashes were saved so re-running `/ingest-books` without changes exits immediately with 0 reprocessing.
