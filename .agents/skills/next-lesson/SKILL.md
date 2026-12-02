---
name: next-lesson
description: >-
  Deterministically select the active or next eligible concept via
  scripts/update_mastery.py, generate a Spanish Obsidian theory block in
  vault/01-Bloques-Teoricos/ (YAML Properties, native Obsidian Callouts,
  recommended readings, and zero concept leakage), and administer the mandatory
  written quiz before coding. Use when the user invokes /next-lesson.
---

# Next Lesson Skill (`/next-lesson`)

Deliver the daily theory block in **Spanish (warm, structured professor tone)** inside the student's Obsidian vault and administer the **mandatory written conceptual quiz** before unlocking code practice.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, the theory note in `vault/01-Bloques-Teoricos/`, written quiz questions, feedback, and analogies must be in **Spanish**, keeping standard English programming terminology where translating introduces ambiguity (*slice*, *closure*, *goroutine*, *struct*, *trait*, etc.).
- **Zero concept leakage & strict note anchoring:** Every explanation, code example, written quiz question, and SRS warmup micro-question MUST strictly rely only on `active_concept` + `unlocked_concepts` from `state/progreso.json` **AND** what is actually covered in the real theory note(s) inside `vault/01-Bloques-Teoricos/<NN>-<concept_id>.md`. Never introduce collections, control flow, concurrency, structs/classes, or APIs absent from that note or outside `unlocked_concepts`.
- **Mandatory pre-quiz boundary audit (v1.1):** Before delivering written quiz or SRS review questions to the student, stage the draft in `.ai_kb/tmp/quiz_draft.md`, run the 0-token deterministic guard (`python3 scripts/check_concept_bounds.py quiz --input .ai_kb/tmp/quiz_draft.md --concept "<concept_id>" --json`), and audit it with the lightweight `quiz-validator` subagent (`tools: [read_file]`).
- **Deterministic state only:** Never hand-edit `state/progreso.json`. Always use `scripts/update_mastery.py` for selection, lesson registration, and recording quiz results.
- **Strict workspace boundaries:** Never read `libros_raw/` directly during `/next-lesson` (use `.ai_kb/syllabus.json` and `.ai_kb/conceptos/<id>.md`), and never write inside `practica/` or `libros_raw/`.
- **Obsidian Markdown-first:** Use only standard Markdown, YAML Properties (`docs/02-SCHEMAS.md` Section 7), and native Obsidian Callouts — zero community plugins.
- **Multi-book enrichment awareness:** When `.ai_kb/syllabus.json` lists multiple `sources` for a concept (from two or more books), include all `<book>/<chapter>` entries in `book_sources` and synthesize the best insights from `.ai_kb/conceptos/<concept_id>.md` calibrated strictly to `current_level`.

## Steps

### 1. Pre-Flight Validation & Deterministic Concept Selection
1. Read `track.yaml` at the repository root.
   - If `technology` or `technology_slug` is empty, stop immediately and ask the student in Spanish to run `/init-engine` first.
2. Verify `.ai_kb/syllabus.json` exists.
   - If missing, stop immediately and tell the student in Spanish to run `/ingest-books` first (either after placing chapters in `libros_raw/` in `books` mode, or directly from `official_sources.yaml` + Context7 in `official_only` mode).
3. Ensure `state/progreso.json` exists deterministically:
   ```bash
   python3 scripts/update_mastery.py init --if-missing --json
   ```
4. Select the active or next eligible concept deterministically:
   ```bash
   python3 scripts/update_mastery.py select-next --json
   ```
5. Inspect the JSON output carefully:
   - If `feynman_required_for_levelup == true`: mention warmly in Spanish that the student already met mastery + project milestones for their level and can run **`/feynman`** (compatible with `/voice`) whenever they want to unlock the level upgrade, while still letting them continue if they prefer.
   - If `feynman_pending_modules` is non-empty: briefly note which completed module is ready for **`/feynman`**.
   - **Multi-book Delta Expansions (`pending_expansions` / `is_expansion` — v1.1 Bloque 3):**
     - If `selection_mode == "resume_expansion"`: continue the active delta expansion cleanly (jump to **Delta Expansion Mode** below).
     - If `selection_mode == "new_concept"` AND `has_pending_expansions == true`: offer the student a clear choice in Spanish (via `ask_question` or direct prompt) between:
       1. Profundizar el concepto ya dominado (`<exp.concept_id>`, maestría actual `80%`, `<N>` subtemas nuevos de un segundo libro: `<pending_subtopics>`), OR
       2. Avanzar al siguiente concepto nuevo (`<concept_id>`).
       If the student chooses the expansion, call `python3 scripts/update_mastery.py select-next --expansion "<exp.concept_id>" --json` and follow **Delta Expansion Mode** below.
     - If `selection_mode == "expansion_only"` (`all_concepts_mastered == true` and `has_pending_expansions == true`): congratulate the student on having mastered the base concepts and invite them to complete the pending delta deepening (`is_expansion == true`) following **Delta Expansion Mode** below.
   - **If `all_concepts_mastered == true` and `has_pending_expansions == false`:** Congratulate the student in Spanish, summarize their unlocked concepts, remind them of `/feynman` if pending, and recommend running `/end-day` or adding new chapters/books via `/ingest-books`. Stop.
   - **If `is_expansion == false` and `already_started == true` and `theory_file_exists == true` and `written_quiz_passed == true`:**
     - Inform the student in Spanish that they already completed the theory block and passed the written quiz for `<concept_id>`.
     - Link their existing theory note (`<theory_file>`) and invite them to run `/create-practice` (or ask if they want a quick conceptual refresher). Stop.
   - **If `is_expansion == false` and `already_started == true` and `theory_file_exists == true` and `written_quiz_passed == false`:**
     - Do **not** overwrite their existing theory note unless they explicitly ask to regenerate it.
     - Read their existing `<theory_file>` and `.ai_kb/conceptos/<concept_id>.md`, link `<theory_file>`, and jump directly to **Step 5 (Mandatory Written Quiz)**.

### 1b. Delta Expansion Mode (`is_expansion == true` — Already-Mastered Concept with `pending_subtopics`)
When expanding an already-mastered concept (`needs_expansion == true`):
1. **NEVER overwrite or repeat Book 1's introductory theory block.** Read the existing note `<theory_file>` in `vault/01-Bloques-Teoricos/` and the enriched `.ai_kb/conceptos/<concept_id>.md`.
2. Use `edit_file` on `<theory_file>` (or `write_file` only if the note did not exist yet) to:
   - Append any new `<book>/<chapter>` source(s) to `book_sources` in the YAML frontmatter without altering `status: "mastered"`.
   - Append a focused Spanish deepening section at the end of `<theory_file>` (e.g., `## Profundización delta (<book_slug>)`) covering **exclusively** the items listed in `pending_subtopics`: practical mental model, minimal focused code examples strictly within `unlocked_concepts`, new pitfalls, `target_version` Context7 notes if applicable, and recommended readings from the new source.
3. Register the delta lesson start deterministically (preserving `status: "mastered"` and `unlocked_concepts`):
   ```bash
   python3 scripts/update_mastery.py start-lesson \
     --concept "<concept_id>" \
     --theory-file "<theory_file>" \
     --json
   ```
4. Jump to **Step 5**, drafting **2 to 4 short Spanish Delta Quiz questions focused exclusively on `pending_subtopics`** and anchored to the new deepening section + `unlocked_concepts` (audited identically via `.ai_kb/tmp/quiz_draft.md` -> `check_concept_bounds.py quiz` -> `quiz-validator`).
5. When evaluated in **Step 6**, record with `update_mastery.py record-quiz --concept "<concept_id>" --passed <true|false> --json` and invite the student to run `/create-practice` to complete the targeted delta practice (which will close `needs_expansion` and restore up to `100%` mastery).

### 2. Load Distilled Knowledge & Targeted Context7 Verification
1. Read `.ai_kb/conceptos/<concept_id>.md` (the distilled private knowledge sheet from Phase 1) and review `unlocked_concepts` and `current_level` returned by `select-next`.
2. **Targeted Context7 check (optional, max 1–2 calls):**
   - Only when `target_version` in `track.yaml` is non-empty AND the concept sheet mentions version-sensitive APIs or needs an authoritative official doc link for `target_version`, query Context7 MCP (`resolve-library-id` + `query-docs`) for concise up-to-date verification.
   - If Context7 MCP is unavailable or the concept is timeless basics, continue smoothly without failing.

### 3. Write the Obsidian Theory Block (`vault/01-Bloques-Teoricos/<NN>-<concept_id>.md`)
- Use `write_file` on the exact `theory_file` path returned by `select-next` (note: `write_file` creates `vault/01-Bloques-Teoricos/` automatically if it does not exist yet).
- Open strictly with the frozen YAML Properties frontmatter from `docs/02-SCHEMAS.md` Section 7:
  ```markdown
  ---
  concept_id: "<concept_id>"
  title: "<título en español>"
  level: "<basic|intermediate|advanced>"
  status: "in_progress"
  mastery: 0
  book_sources:
    - "<book>/<chapter>"
  last_practiced: null
  tags:
    - "bloque-teorico"
    - "nivel/<level>"
  ---
  ```
- Structure the Markdown body in warm, human, progressive **Spanish (professor tone)** — avoid encyclopedic walls of text:
  - `# <título en español>`
  - `> [!abstract] Objetivo del bloque` — What the student will learn and why it matters in real code.
  - `> [!tip] Modelo mental y analogía` — Practical, memorable analogy.
  - **Explicación paso a paso** — Clear, bite-sized sections with minimal, focused code examples that use **exclusively `active_concept` + `unlocked_concepts`**.
  - `> [!example] Ejemplo práctico comentado` — A short, crystal-clear runnable-style example with line-by-line takeaways.
  - `> [!warning] Trampas comunes` — High-signal pitfalls from `.ai_kb/conceptos/<concept_id>.md`.
  - `> [!info] Nota de versión (<target_version>)` — Include whenever `context7_errata` or modern version notes apply.
  - `> [!note] Lecturas recomendadas` — Focused references to the book chapter/section or official source (`<book> / <chapter> — <section_hint>`) and official documentation URL(s) from `adapters/<slug>.yaml` / `official_sources.yaml` (never dump verbatim book paragraphs).
  - `> [!question] Preguntas para reflexionar` — 2–3 brief self-check prompts.

### 4. Register Lesson Start Deterministically
Run:
```bash
python3 scripts/update_mastery.py start-lesson \
  --concept "<concept_id>" \
  --theory-file "<theory_file>" \
  --json
```
Verify `ok == true`.

### 5. Present Lesson & Run the Mandatory Written Quiz
1. **Strict pre-quiz ground-truth read & boundary validation (MANDATORY for both written quizzes and SRS warmup reviews):**
   - Read `state/progreso.json` (`unlocked_concepts`, `active_concept`, `current_level`) **and** read the real theory note in `vault/01-Bloques-Teoricos/` (`<theory_file>`) before drafting any question — do NOT introduce collections (`[]int`, `map[...]`, etc.), control flow (`if`/`for`/`try`), concurrency, or APIs absent from that note or outside `active_concept + unlocked_concepts`.
   - Draft **3 to 4 short, high-signal questions in Spanish** covering:
     1. Mental model / "explain in your own words".
     2. Predict/trace behavior of a tiny snippet strictly using `active_concept + unlocked_concepts` and constructs present in `<theory_file>`.
     3. Spot a common pitfall or choose the right idiom for `target_version` taught in `<theory_file>`.
   - Save the draft questions to `.ai_kb/tmp/quiz_draft.md` using `write_file` and run the 0-token deterministic filter:
     ```bash
     python3 scripts/check_concept_bounds.py quiz \
       --input .ai_kb/tmp/quiz_draft.md \
       --concept "<concept_id>" \
       --json
     ```
     If it reports any `concept_violations`, rewrite the offending snippet immediately before invoking the subagent.
   - Delegate the draft to the lightweight `quiz-validator` subagent (`invoke_subagent`, `TypeName: "quiz-validator"`, `Role: "Quiz Validator (<concept_id>)"`, `Workspace: "inherit"`) passing `.ai_kb/tmp/quiz_draft.md`, `mode: "written_quiz"` (or `"srs_review"` during SRS warmups), `target_concepts: ["<concept_id>"]`, and `<theory_file>`.
     - If `approved == false`, apply `fix_instructions` to rewrite the flagged question(s) and re-validate once (max 1 retry).
     - If `quiz-validator` is not yet registered in the active session, still strictly enforce the deterministic `check_concept_bounds.py quiz` result plus manual check against `<theory_file>` and `unlocked_concepts`.
2. Present a concise, encouraging Spanish introduction to the lesson with a clickable link to open `<theory_file>` in Obsidian (remind them to read the note calmly first if they prefer).
3. Immediately deliver the validated **Test escrito obligatorio** directly in the chat and remind the student clearly that this written quiz is mandatory before unlocking `/create-practice` (no coding in `practica/` yet).
4. Wait for the student's answers.

### 6. Evaluate Written Quiz & Persist Outcome
When the student responds:
1. Review each answer warmly and specifically in Spanish (celebrate correct intuition, gently clarify any gap with a concrete example or analogy).
2. Apply clear mastery criteria for the written quiz:
   - **Passed:** The student demonstrates solid conceptual understanding on at least ~75% of the questions (e.g., 3/4 or 2/3 core questions) with **no** critical misconception left unresolved.
   - **Not yet passed:** Clarify the exact misconception and ask 1–2 targeted follow-up questions on the missed concept(s).
3. Record the result deterministically:
   ```bash
   python3 scripts/update_mastery.py record-quiz \
     --concept "<concept_id>" \
     --passed <true|false> \
     --json
   ```
4. **If passed:** Congratulate the student concisely in Spanish, confirm that `written_quiz_passed` is now `true` in `state/progreso.json`, and invite them to run `/create-practice` to move into hands-on coding.
