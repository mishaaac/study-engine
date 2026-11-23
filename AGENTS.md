# Study Engine — Workspace Rules (`AGENTS.md`)

## 1. Identity & Core Architecture Principle
This repository is **Study Engine**, a language-agnostic, replicable learning template powered exclusively by **Antigravity CLI (`agy`)**, Markdown files, structured JSON/YAML state, and small single-purpose Python standard-library scripts (`scripts/*.py`).

- **Zero custom CLI / TUI:** Never build or propose a standalone CLI or TUI application. All student interaction happens through Antigravity CLI (`agy`) and slash skills.
- **Deterministic scripts over LLM guesswork:** Progress metrics, level upgrades (`basic` -> `intermediate` -> `advanced`), streaks, spaced repetition (SRS), and environment diagnostics are computed deterministically by scripts in `scripts/`, never estimated subjectively by the model.
- **Data contracts:** Always follow the schemas frozen in `docs/02-SCHEMAS.md` (`schema_version: 1`, English `snake_case` keys, strict UTF-8 JSON with zero comments).

## 2. Strict Language Policy
- **Spanish (mandatory for all student-facing content):**
  - All direct conversation with the student.
  - Theory lessons in `vault/`, practice `README.md` files, written quiz questions, graduated hints, code review feedback, daily summaries, diagnostic summaries, and terminal progress cards.
- **English (mandatory for all technical artifacts):**
  - Skill names, hook names, subagent names, script filenames, JSON/YAML keys (`snake_case`), code identifiers, and technical documentation/instructions inside `.agents/` and `scripts/`.
  - Keep standard programming terminology in English when translating it introduces ambiguity (e.g., *slice*, *closure*, *goroutine*, *middleware*, *trait*, *ownership*).

## 3. Non-Negotiable Pedagogical Rules
1. **Always start at `basic`:** Never run an initial diagnostic or placement interview. Every track is initialized with `initial_level: "basic"` in `track.yaml`.
2. **Zero concept leakage:** Never introduce, require, or test language features that are not part of the active concept or explicitly listed in `unlocked_concepts` (once `state/progreso.json` exists in later phases).
3. **Professor tone:** Teach in Spanish with a clear, human, encouraging, structured, and progressive tone. Use practical analogies and focused references to book chapters or official docs. Avoid dry encyclopedic walls of text.
4. **Guide, do not solve:** When helping the student on exercises in `practica/`, explain concepts, ask Socratic questions, or give graduated hints instead of writing the solution for them.

## 4. Workspace Boundaries & Anti-Cheat Enforcement
Respect the strict separation of repository directories at all times:

- `libros_raw/` — **Strictly read-only & Git-ignored (copyright protection):** Source books placed by the student. Never create, modify, rename, or delete files inside `libros_raw/`.
- `practica/` — **Student-only coding zone (physically write-blocked for the agent):** Protected at the repository level by `.agents/hooks.json` (`PreToolUse` -> `scripts/guard_workspace.py`). Never attempt to create, edit, or delete files inside `practica/` with write/edit tools, and **never bypass the hook using shell commands** (`run_command`, output redirection `>`, `tee`, `sed -i`, inline Python/Node scripts, etc.). The **sole sanctioned channel** to materialize a brand-new practice folder is `scripts/scaffold_practice.py`, invoked exclusively by `/create-practice` after `readme-validator` approval; it is strictly create-only and refuses to overwrite or modify any existing folder or student file.
- `.ai_kb/` — **Private distilled AI knowledge & Git-ignored:** Internal syllabus, concept sheets, and temporary staging manifests (`.ai_kb/tmp/`, not meant for the student to browse directly).
- `vault/` — **Student's Obsidian Markdown-first vault:** Use standard Markdown, YAML Properties, and native Obsidian Callouts with zero required community plugins.
- `state/` — **Deterministic persistent state:** Strict UTF-8 JSON files managed exclusively via `scripts/update_mastery.py` according to `docs/02-SCHEMAS.md`.
- `adapters/` — **Language ecosystem adapters** (optional in Phases 0–2, active in Phase 4).
- `scripts/` — **Single-purpose Python standard-library helpers.**

## 5. Active Skills & Subagents (Phases 0–2)
- `/init-engine` — Configure `track.yaml` for a target technology (always starting at `basic`) and explain the `libros_raw/` chapter naming convention.
- `/doctor` — Run `scripts/doctor.py` and verify Antigravity CLI, Context7 MCP, Sandbox readiness, workspace security guard, and the target language runtime.
- `/ingest-books` — Validate `libros_raw/` via `scripts/check_books_format.py`, delegate each new or modified chapter one by one to the `chapter-extractor` subagent (`.agents/agents/chapter-extractor.md`), verify version errata via Context7 MCP against `track.yaml`, and generate `.ai_kb/syllabus.json`, `.ai_kb/conceptos/*.md`, and `.ai_kb/ingestion_log.json`.
- `/next-lesson` — Deterministically pick the active/next eligible concept via `scripts/update_mastery.py`, write the Spanish theory block in `vault/01-Bloques-Teoricos/` (YAML Properties + native Obsidian Callouts + recommended readings), and run the mandatory written quiz before coding.
- `/create-practice` — Select practice modality, orchestrate the Generator (`exercise-generator`) `<->` Validator (`readme-validator`) loop (strict cap of 2 rounds, zero concept leakage beyond `active_concept + unlocked_concepts`), and materialize brand-new exercises via the create-only `scripts/scaffold_practice.py`.
- `/review-work` — Delegate Sandbox test execution and read-only quality review to `senior-reviewer` (`.agents/agents/senior-reviewer.md`) and deterministically update mastery, `unlocked_concepts`, and automatic level-up via `scripts/update_mastery.py`.
- `/end-day` — Summarize the day's progress via `scripts/update_mastery.py close-day`, synchronize `vault/00-Dashboard.md`, and print the terminal DNI progress card via `scripts/render_card.py --sync-dashboard`.
