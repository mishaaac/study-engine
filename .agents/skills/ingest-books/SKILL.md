---
name: ingest-books
description: >-
  Ingest new or modified Markdown book chapters from libros_raw/ (source_mode:
  books) in two phases (Phase A full-batch atomic anti-teaser extraction +
  Context7 verification; Phase B single global topological + 6-band syllabus
  merge) OR build a canonical official syllabus from official_sources.yaml +
  Context7 MCP without local books (source_mode: official_only) into .ai_kb/
  without duplicating concepts or altering state/progreso.json. Use when the
  user invokes /ingest-books or adds chapters/books to libros_raw/.
---

# Ingest Books & Official Sources Skill (`/ingest-books`)

Build or incrementally enrich Study Engine's private knowledge base (`.ai_kb/syllabus.json`, `.ai_kb/conceptos/*.md`, and `.ai_kb/ingestion_log.json` in `books` mode):
- **`source_mode: "books"` (Two-Phase Map-Reduce):**
  - **Phase A:** Sequential `chapter-extractor` (1 chapter/call, atomic separation, `teaser: true` filter, delta classification) + Context7 verification staged in `.ai_kb/tmp/drafts/`.
  - **Phase B:** Single global merge via `scripts/merge_syllabus.py` (anti-teaser exclusion, topological + 6-band sort, deduplicated `pending_subtopics`, SHA-256 tracking) + deterministic `scripts/update_mastery.py sync-expansions`.
- **`source_mode: "official_only"` (Modo "Sin Libro"):** Canonical syllabus from `official_sources.yaml` + Context7 MCP merged via `scripts/merge_syllabus.py` without files in `libros_raw/`.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, summaries, titles, errata, and `.ai_kb/conceptos/*.md` must be in **Spanish** (professor tone), preserving standard English programming terms.
- **Strict workspace boundaries:** **Never** create, modify, rename, or delete anything inside `libros_raw/` or `practica/`.
- **Preserve student progress & deterministic delta sync (v1.1 Bloque 3):** `scripts/merge_syllabus.py` **never** mutates `state/progreso.json` or `state/error_patterns.json`. When merging additional books enriches an already-mastered concept:
  - **Minor nuance** (`expansion_type: "minor_nuance"`, `expansion_subtopics: []`): enriches `sources`/notes only; `mastery_score` untouched.
  - **Practical expansion** (`expansion_type: "practical_expansion"`, non-empty `expansion_subtopics`): persists deduplicated `pending_subtopics` in `.ai_kb/syllabus.json`; at the end of Phase B (or Branch A4), `scripts/update_mastery.py sync-expansions` flags `needs_expansion: true` with safe mastery floor `80%` (`min(mastery_score, 80)`) without changing `status` out of `mastered`, removing from `unlocked_concepts`, raising `70%` to `80%`, resetting streaks/SRS, or deleting rewards.
- **Context isolation (`books` mode):** **Never** read raw chapters from `libros_raw/` directly in the main context; delegate strictly **1 chapter per `invoke_subagent`** to `chapter-extractor`.
- **Deterministic merge & frozen schemas:** Always use `scripts/merge_syllabus.py` conforming to `docs/02-SCHEMAS.md` Sections 2–3 (`schema_version: 1`, strict UTF-8 JSON).

## Steps

### 1. Validate `track.yaml` & Route by `source_mode`
- Read `track.yaml` at the repository root.
- Verify `technology` and `technology_slug` are non-empty.
  - If `track.yaml` is still an empty template, stop immediately and ask the student in Spanish to run `/init-engine` first.
- Note `technology`, `technology_slug`, `target_version`, `focus`, `source_mode` (default `"books"`), and `adapter`.
- If `adapter` points to an existing YAML file (e.g., `adapters/go.yaml`), read it to note `context7_library` and `official_docs_url`.
- **Route cleanly:**
  - If `source_mode == "official_only"` -> execute **Branch A (`official_only` — Modo "Sin Libro")** below and skip Steps 2–7 of Branch B.
  - If `source_mode == "books"` -> execute **Branch B (`books` — Libros en `libros_raw/`)**.

---

## Branch A — Modo "Sin Libro" (`source_mode: "official_only"`)

### A1. Inspect Official Catalog & Idempotent Fast Exit
1. Query `official_sources.yaml` deterministically:
   ```bash
   python3 scripts/official_sources.py show --slug "<technology_slug>" --json
   ```
2. Check if `.ai_kb/syllabus.json` already exists:
   - If it exists for `<technology_slug>` with `verified_target_version == <target_version>`, already contains every canonical concept of `official_sources.yaml` (when `in_catalog == true`) or already has a populated `official-<technology_slug>` syllabus (when `in_catalog == false`), and every corresponding `.ai_kb/conceptos/<id>.md` exists (and the student did not explicitly ask to refresh):
     - **FAST EXIT:** Confirm concisely in Spanish that the official syllabus for `<technology> <target_version>` is already up to date with 0 pending changes (mentioning they can run `/next-lesson` right away or ask explicitly to refresh). Stop.

### A2. Stage Canonical Extraction Batch (`.ai_kb/tmp/official_batch.json`)
- **Case 1 — Technology cataloged in `official_sources.yaml` (`in_catalog == true`):**
  Export the deterministic batch directly:
  ```bash
  python3 scripts/official_sources.py export-batch \
    --slug "<technology_slug>" \
    --target-version "<target_version>" \
    --output .ai_kb/tmp/official_batch.json \
    --json
  ```
- **Case 2 — Custom / uncataloged technology (`in_catalog == false`, extensible):**
  1. Resolve the official documentation library once via Context7 MCP (`resolve-library-id`) and perform 1–3 focused `query-docs` calls for `<technology> <target_version>` official tutorials and core reference.
  2. Build a progressive 3-level (`basic`, `intermediate`, `advanced`) extraction batch JSON in `.ai_kb/tmp/official_batch.json` matching `scripts/merge_syllabus.py`'s exact batch contract (`book_slug: "official-<technology_slug>"`, `chapter_file: "<NN>-<module-slug>.md"`, valid DAG prerequisites, Spanish titles, and `section_hint` with official doc references).

### A3. Targeted Context7 Errata & Version Alignment
- When `target_version` is non-empty, resolve `context7_library` (from `adapters/<slug>.yaml` or `official_sources.yaml`, or via `resolve-library-id`) and run at most 1–3 focused `query-docs` calls for modern idioms/changes in `<target_version>`.
- Populate `context7_errata_by_concept` inside `.ai_kb/tmp/official_batch.json` only where concrete version notes apply.
- **Graceful fallback:** If Context7 MCP is unavailable, keep `"context7_errata_by_concept": {}` and report transparently in Spanish without failing.

### A4. Merge Deterministically, Write `.ai_kb/conceptos/*.md` & Sync Canvas
1. Merge into `.ai_kb/syllabus.json` using the exact same deterministic engine:
   ```bash
   python3 scripts/merge_syllabus.py --input .ai_kb/tmp/official_batch.json --json
   ```
   Verify `ok == true` and note `created_concepts`, `merged_concepts`, and `enriched_progressed_concepts`.
2. Create (or incrementally enrich without erasing prior book notes) `.ai_kb/conceptos/<concept_id>.md` in Spanish using the standard concept-sheet template from Branch B Step 6 (citing the official documentation URLs under `## Fuentes oficiales`).
3. Validate `.ai_kb/syllabus.json` deterministically:
   ```bash
   python3 scripts/merge_syllabus.py --validate --json
   ```
4. If `state/progreso.json` already exists, synchronize any newly added practical expansion `pending_subtopics` deterministically (safe 80% floor only on already-mastered concepts with non-empty `pending_subtopics`):
   ```bash
   python3 scripts/update_mastery.py sync-expansions --json
   ```
5. If `vault/00-Mapa-Ruta.canvas` already exists or `state/progreso.json` already has started concepts, refresh the visual map:
   ```bash
   python3 scripts/build_canvas.py --json
   ```
6. Present a clear, encouraging Spanish summary reporting:
   - Mode (`official_only`, zero files required in `libros_raw/`).
   - Modules and concepts created/enriched across `basic`, `intermediate`, and `advanced`.
   - Context7 version notes verified (or transparent fallback notice).
   - Next step: run **`/next-lesson`** to begin the first `basic` lesson.

---

## Branch B — Libros en `libros_raw/` (`source_mode: "books"`)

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
     - Stop immediately. Tell the student in Spanish that `libros_raw/` has no chapters yet and show:
       - Folder/chapter convention (`libros_raw/<libro>/01-capitulo.md`),
       - Quick demo option (`cp -r examples/demo-book libros_raw/demo-go`),
       - Optional local converter (`python3 scripts/book_prep.py --input <libro.epub|pdf|md> --book-slug <slug>`),
       - Or switching `source_mode: "official_only"` in `track.yaml` to study without books.
  3. **If `has_work == false` (`pending == 0`, `modified == 0`, `error == 0`):**
     - **FAST EXIT — ZERO EXTRA WORK:** Stop immediately without calling `chapter-extractor`, without calling Context7 MCP, and without editing any files.
     - Report concisely in Spanish how many books and chapters are already `processed` and confirm that 0 new or modified files were detected.

### 3. Sync Pending Hashes, Clean Staging Directory & Load Existing Syllabus Index
- Only when `has_work == true`:
  1. Sync newly discovered `pending` / `modified` SHA-256 hashes into `.ai_kb/ingestion_log.json`:
     ```bash
     python3 scripts/check_books_format.py --sync-log --json
     ```
  2. **Hygiene of `.ai_kb/tmp/drafts/` (MANDATORY before starting Phase A):**
     - Clear any stale draft files from previous runs before staging the new batch so old chapter drafts can never bleed into this ingestion:
       ```bash
       rm -rf .ai_kb/tmp/drafts && mkdir -p .ai_kb/tmp/drafts
       ```
  3. Check if `.ai_kb/syllabus.json` already exists. If it does:
     - Read `.ai_kb/syllabus.json` and build two compact reference lists for canonical ID reuse and delta detection:
       - `existing_concepts`: `["<id>: <title> [level=<level>, band=<pedagogical_band|auto>, module=<module_id>, covered='<resumen de section_hint de sources>']", ...]`
       - `existing_modules`: `["<id>: <title> (level=<level>)", ...]`
     - Remember: when ingesting chapters from a **second (or Nth) book**, every overlapping topic MUST map to its exact existing canonical `id` (never invent synonyms like `slices-go` when `slices-basico` already exists!), while genuinely new topics receive clean new `kebab-case` IDs.

---

### Phase A — Full-Batch Extraction, Anti-Teaser Audit & Context7 Verification
*(Never modify `.ai_kb/syllabus.json` during Phase A; extract and verify every pending chapter in the batch first.)*

### 4. Phase A.1 (Map) — Delegate Sequentially (1 Chapter per Subagent Call)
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
      - `existing_concepts`: compact list from Step 3 (updated as earlier chapters in this batch introduce new **non-teaser** IDs!)
      - `existing_modules`: compact list from Step 3
      - Explicit reminders:
        1. Extract strictly **atomic** concepts (never bundle unrelated topics or mixed bands/levels into one concept).
        2. Mark introductory panoramic mentions/demos with **`teaser: true`** + `teaser_reason_es` (do not inflate teasers into formal lessons).
        3. Declare real conceptual `prerequisites` and `pedagogical_band` (`1..6`) for every concept.
        4. Reuse exact `existing_concepts` IDs whenever the chapter revisits or deepens an already-indexed concept, setting `depth` (`basic|intermediate|advanced`) to reflect this chapter's depth and classifying `expansion_type` (`"minor_nuance"` vs. `"practical_expansion"`) + `expansion_subtopics` strictly for genuinely new practical mechanics/APIs/traps beyond `covered`.
  - Wait reactively for the subagent to reply (end your turn without polling).
  - **If `chapter-extractor` is not registered in the active session:** Do **not** read the raw chapter in the main agent context. Explain clearly in Spanish that Antigravity CLI needs a session reload to discover `.agents/agents/chapter-extractor.md`, and stop.
  - Validate the JSON returned by `chapter-extractor` (`schema_version == 1`, `concepts` is a list — note that a chapter whose concepts are all `teaser: true` or `concepts: []` for a pure preface is **valid**, not an error — and every concept has valid `level`/`depth`/`recommended_practice_types`/`pedagogical_band` in `1..6` and boolean `teaser`).
    - If malformed, ask that subagent once via `send_message` to return strict valid JSON matching its contract.
    - If extraction still fails, record the chapter deterministically as `"error"` and continue with remaining chapters:
      ```bash
      python3 scripts/check_books_format.py --record-chapter --book <book> --chapter <chapter> --status error
      ```
  - Immediately stage the raw chapter draft in `.ai_kb/tmp/drafts/<book_slug>__<chapter_stem>.json` (preserving deterministic naming order across the batch).

### 5. Phase A.2 — Anti-Teaser Audit & Full-Batch Context7 Verification
- After **all** chapters in `chapters_to_process` have been extracted into `.ai_kb/tmp/drafts/`:
  1. **Atomic, Anti-Teaser & Multi-Book Delta Audit (across all staged drafts):**
     - Skip Context7 queries for any concept marked `teaser: true` (keep them marked `teaser: true` in the staged draft so `scripts/merge_syllabus.py` deterministically filters and reports them under `skipped_teasers`, without wasting Context7 tokens).
     - If any formal (`teaser: false`) concept still bundles multiple unrelated topics/bands (e.g., HTTP + JSON + exceptions in a single node), split it into atomic concepts with explicit `prerequisites` and accurate `pedagogical_band` (`1..6`) before verification.
     - **Multi-book delta audit (for every formal concept whose `id` already exists in `.ai_kb/syllabus.json`):** read the existing distilled sheet `.ai_kb/conceptos/<id>.md` and audit `expansion_type` + `expansion_subtopics` against what Book 1 already taught:
       - Strip any subtopic already covered in `.ai_kb/conceptos/<id>.md`.
       - If only wording, analogies, or bibliographic references are added -> set `"expansion_type": "minor_nuance"` and `"expansion_subtopics": []`.
       - If genuinely new practical subtopics, APIs, terms, or technical pitfalls remain -> set `"expansion_type": "practical_expansion"` and keep only those concrete new subtopics in `"expansion_subtopics"`.
  2. **Targeted Context7 Verification (`target_version` in `track.yaml`):**
     - Execute when `target_version` is non-empty and there are formal (`teaser: false`) concepts in the batch that either flagged `version_sensitive_apis`, have an older `edition_version_hint`, or need confirmation of real scope / pedagogical level (`basic` / `intermediate` / `advanced`) against current official docs.
     - Resolve the official library ID **once** per `/ingest-books` run (preferring `context7_library` from `adapters/<technology_slug>.yaml` when present):
       - Call `call_mcp_tool` with `ServerName: "context7"`, `ToolName: "resolve-library-id"`, `Arguments: {"libraryName": "<technology>", "query": "<technology> <target_version> official documentation and language/stdlib changes"}`.
     - Deduplicate flagged topics across all formal (`teaser: false`) concepts in the batch and query **only** concrete version/scope topics via:
       - `call_mcp_tool` with `ServerName: "context7"`, `ToolName: "query-docs"`, `Arguments: {"libraryId": "<resolved_id>", "query": "<focused single-topic version/scope query for target_version>", "language": "<technology>"}`.
     - **Do not** query Context7 for `teaser: true` items or timeless language basics, and respect Context7's limit of at most 3 calls per topic.
     - Update the verified drafts in `.ai_kb/tmp/drafts/` with:
       - Confirmed `level` (`basic|intermediate|advanced`) and `pedagogical_band` (`1..6`),
       - Confirmed `context7_errata` entries (`checked_at`, `target_version`, `note`) wherever a real deprecation, behavior change, or modern standard-library alternative applies.
     - **Graceful fallback:** If Context7 MCP is unavailable or returns no authoritative match, keep `"context7_errata": []` and note this transparently in the final Spanish report.

---

### Phase B — Global Assembly at the End of the Batch

### 6. Phase B (Reduce) — Global Syllabus Merge, Concept Sheets, SHA-256 Log & Delta Sync
1. **Single Global Merge via `scripts/merge_syllabus.py`:**
   - Run `scripts/merge_syllabus.py` **once** over `.ai_kb/tmp/drafts/` (passing `--replace-source "<book>/<chapter>"` for every `"modified"` chapter in the batch):
     ```bash
     python3 scripts/merge_syllabus.py \
       --input-dir .ai_kb/tmp/drafts \
       [--replace-source "<book>/<chapter>"] \
       --json
     ```
   - `scripts/merge_syllabus.py` filters `teaser: true` (`skipped_teasers`), scopes `--replace-source` strictly to batch pairs, resolves cross-chapter prerequisites/cycles, sorts globally by prerequisites + 6 pedagogical bands preserving mastered order, and persists deduplicated `pending_subtopics` in `.ai_kb/syllabus.json` without touching `state/progreso.json`.
   - Verify `ok == true` and note `created_concepts`, `merged_concepts`, `expanded_concepts`, `minor_nuance_concepts`, `pending_subtopics_by_concept`, `created_modules`, `skipped_teasers`, `warnings`, and `enriched_progressed_concepts`.

2. **Create or incrementally enrich `.ai_kb/conceptos/<concept_id>.md`:**
   - Only for `created_concepts` and `merged_concepts` (never for `skipped_teasers`).
   - **New concepts (`created_concepts`):** write concise original Spanish sheet with YAML frontmatter (`concept_id`, `title`, `level`, `pedagogical_band`, `module_id`, `prerequisites`, `target_version`, `sources`) and sections: `## Resumen técnico`, `## Modelo mental y analogía`, `## Ideas clave`, `## Patrones y sintaxis`, `## Trampas comunes`, `## Erratas y novedades de Context7 (<target_version>)`, `## Fuentes`.
   - **Merged concepts (`merged_concepts`):** read existing `.ai_kb/conceptos/<concept_id>.md` first; **never erase prior notes** — sync frontmatter `sources`/`prerequisites`, append non-duplicate bullets, and add `## Perspectiva adicional (<book_slug>)` when deeper nuances apply.

3. **Record processed chapters in `.ai_kb/ingestion_log.json`:**
   - For each ingested chapter run:
     ```bash
     python3 scripts/check_books_format.py --record-chapter \
       --book "<book_slug>" --chapter "<chapter_file>" --status processed \
       --concepts "<id1,id2,...>" --book-title "<book_title_inferred>" --edition-hint "<edition_version_hint>"
     ```
   - Pass only non-teaser IDs (omit `--concepts` for teaser-only/preface chapters so SHA-256 is still recorded for 0-token fast exit). Never hand-edit hashes.

4. **Cleanup `.ai_kb/tmp/drafts/` (MANDATORY after Phase B succeeds):**
   ```bash
   rm -rf .ai_kb/tmp/drafts
   ```

5. **Deterministic Delta Expansion & Outdated Cards Sync (`state/progreso.json` + `state/rewards.json` — v1.1 Bloques 3–4):**
   - If `state/progreso.json` exists, run:
     ```bash
     python3 scripts/update_mastery.py sync-expansions --json
     ```
   - Inspect `newly_flagged`, `pending_expansions`, and `unchanged_mastered` (mastered concepts with new `pending_subtopics` receive `needs_expansion: true` + safe floor `80%` while remaining `mastered` and in `unlocked_concepts`; minor nuances stay untouched).
   - If `state/rewards.json` exists, also synchronize Labyrinth rewards so any previously compiled concept card enriched by the new book is deterministically flagged `outdated: true` (never deleted or downgraded):
     ```bash
     python3 scripts/rewards.py sync --json
     ```
     Note `deltas.newly_outdated_cards` and `outdated_cards` to mention briefly in the Spanish summary (inviting the student to recompile via `/labyrinth` when ready).

### 7. Post-Verification, Optional Canvas Sync & Spanish Report
1. Validate `.ai_kb/syllabus.json` and `.ai_kb/ingestion_log.json` deterministically:
   ```bash
   python3 scripts/merge_syllabus.py --validate --json && python3 scripts/check_books_format.py --json
   ```
   Confirm `valid == true` and `has_work == false`.
2. If `vault/00-Mapa-Ruta.canvas` already exists (or if the student has already started studying in `state/progreso.json`), refresh the Obsidian visual map:
   ```bash
   python3 scripts/build_canvas.py --json
   ```
3. Present a concise, encouraging summary to the student in **Spanish**:
   - Books and chapters processed (`processed`, `modified`, `error`).
   - Concepts **created** vs. **enriched from multiple books without duplicates** (`merged_concepts`), clearly separating:
     - **Matices menores (`minor_nuance_concepts`):** solo enriquecieron referencias/notas, sin alterar `mastery_score`.
     - **Expansiones prácticas delta (`newly_flagged` / `pending_expansions`):** conceptos ya `mastered` marcados con `needs_expansion: true` y piso seguro del `80%` (manteniendo `status: "mastered"`, `unlocked_concepts` y recompensas intactas), listando sus `pending_subtopics` disponibles para profundizar en `/next-lesson`.
   - Introductory **teasers omitted** (`skipped_teasers`) so advanced topics never jump ahead of fundamentals, plus any topological/prerequisite `warnings` resolved deterministically.
   - Key Context7 errata and version confirmations for `target_version` (or transparent warning if Context7 was unavailable).
   - Confirmation that SHA-256 hashes were saved and `.ai_kb/tmp/drafts/` cleaned so re-running `/ingest-books` without changes exits immediately with 0 reprocessing.
