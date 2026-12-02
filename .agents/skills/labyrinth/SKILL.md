---
name: labyrinth
description: >-
  Explore Study Engine's 4-tier deterministic rewards system (El Laberinto),
  compile Catppuccin Mocha Peach offline HTML concept cards (mastery_score >= 90),
  launch module Boss Fights and 1-page printable Cheat Sheets, unlock Secret Room
  Deep Dives and Side Quests, compile Level Dossiers, or run a 5-question
  real-world Technical Interview Simulation in Spanish. Use when the user invokes
  /labyrinth.
---

# The Labyrinth Skill (`/labyrinth`)

Guide the student through Study Engine's 4-tier deterministic reward system (**El Laberinto**) using `scripts/rewards.py` and the 100% deterministic, zero-JS HTML compiler `scripts/render_infographic.py`.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, Labyrinth maps, Boss Fight / Side Quest intros, 5 interview questions, senior interview feedback, and compiled infographic text fields must be in **Spanish** (warm, encouraging professor + senior-engineer tone).
- **Zero LLM-invented HTML:** NEVER write `.html` files directly with `write_file`. Always draft a compact UTF-8 JSON specification inside git-ignored `.ai_kb/tmp/` and compile deterministically via `python3 scripts/render_infographic.py <concept|cheatsheet|deep-dive|dossier|index> ... --json`.
- **Zero concept leakage:** Every card, Boss Fight, Cheat Sheet, Deep Dive, Side Quest, and Technical Interview question MUST stay strictly within `unlocked_concepts` (plus official runtime/internals explanations that do not require unstudied syntax).
- **Anti-cheat intact:** NEVER write inside `practica/` or `libros_raw/` directly. Any Boss Fight or Side Quest coding challenge MUST go through the 2-round `exercise-generator` `<->` `readme-validator` loop and create-only `scripts/scaffold_practice.py`, then be audited in Sandbox via `senior-reviewer`.
- **Deterministic gates only:** Never hand-edit `state/rewards.json` or bypass `draft_locked` (`mastery_score < 90`), Boss Fight, Secret Room, or Level Ascent gates.

## Steps

### 1. Synchronize & Inspect the Labyrinth Map
1. Read `track.yaml`, `state/progreso.json`, `.ai_kb/syllabus.json` (if present), and `state/error_patterns.json` (if present).
2. Run deterministic sync:
   ```bash
   python3 scripts/rewards.py sync --json
   ```
   Verify `ok == true` and inspect `summary`, `deltas`, `outdated_cards`, `locked_secret_rooms`, and `rewards`:
   - **Nivel 1 (`cards`):** `unlocked` (ready to compile), `compiled` (HTML ready — check `outdated: true` and `outdated_cards` for compiled cards whose concept gained new multi-book sources, Context7 errata, or delta expansions!), `draft_locked` (`mastery_score` is `85` or `70` — requires independent SRS review `python3 scripts/srs.py review --concept <id> --quality 4|5` to recover to `95`/`100`).
   - **Nivel 2 (`boss_fights`):** `available` (module 100% mastered, Boss Fight ready), `defeated` (Cheat Sheet ready to compile), `cheat_sheet_compiled`.
   - **Nivel 3 (`secret_rooms`):** `unlocked` (Deep Dive ready + optional Side Quest), `deep_dive_compiled`, `completed`, plus `locked_secret_rooms` showing how many keys remain.
   - **Nivel 4 (`level_dossiers` & `interviews`):** unlocked per closed/ascended level (`basic`, `intermediate`, `advanced`).
3. Determine requested mode:
   - Direct argument (e.g., `/labyrinth card <id>`, `/labyrinth boss <module_id>`, `/labyrinth secret <quest_id>`, `/labyrinth dossier <level>`, `/labyrinth interview <level>`, `/labyrinth mascot`, `/labyrinth album`), OR
   - If invoked with no arguments (`/labyrinth`): present a clean Spanish overview of all 4 tiers (highlighting clickable `file://` link to `infografias/index.html` if compiled). **If `outdated_cards` is non-empty**, prominently list the outdated cards (`concept_id`, `title_es`, `reason_es`) and offer a 1-step option to recompile them with the enriched multi-book / delta-expansion insights! Offer actionable next choices (via `ask_question` when multiple actions are available), including creating/importing the track's mascot pack.

### 2. Mode A — Compile or Recompile Collectible Concept Card (Level 1)
1. Confirm `rewards.cards[<concept_id>].status` is `"unlocked"` or `"compiled"` (if `"draft_locked"`, explain warmly in Spanish why it is locked at `85%`/`70%` and offer a quick independent SRS review right now to recover to `95%`/`100%` via `scripts/srs.py review --quality 4|5` — anchoring the 1–2 SRS micro-questions strictly to `unlocked_concepts` in `state/progreso.json` + the real theory note in `vault/01-Bloques-Teoricos/` and auditing them with `scripts/check_concept_bounds.py quiz` and `quiz-validator` first!).
   - **If `rewards.cards[<concept_id>].outdated == true`:** explain clearly in Spanish why the card is flagged `outdated` (`outdated_reason_es`) and confirm you will recompile it in one step incorporating the enriched multi-book notes / closed delta expansion without losing the previous foundation.
2. Read `.ai_kb/conceptos/<concept_id>.md` (including any `## Perspectiva adicional (...)` and `## Erratas y novedades de Context7` sections) and `vault/01-Bloques-Teoricos/...` (including any appended delta deepening section, if present).
3. Choose the best mascot pose for the concept (resolved deterministically offline in `.webp` -> `.png` -> `.svg` priority order):
   - Base poses (all languages & custom packs): `"professor"`, `"pointer"`, `"warning"`, `"celebrate"`.
   - Bundled composite scenes: `"concurrency"`, `"channels"` (`go`); `"async"`, `"dataflow"` (`python`); plus any custom extra scene installed in `infografias/assets/mascots/<technology_slug>/`.
4. Stage a compact JSON spec in `.ai_kb/tmp/card_<concept_id>.json` (`concept_id`, `tagline_es`, `mental_model_es`, `mascot_pose`, `mascot_caption_es`, `layout: "auto"`, `key_points`, `code_example`, `pitfalls`, optional `comparison_rows`, optional clean `diagram_svg`, `quick_check_es`).
   - Keep concise concepts genuinely brief so `render_infographic.py` automatically triggers **compact postcard mode + illustrated mascot vignette**.
5. Compile deterministically:
   ```bash
   python3 scripts/render_infographic.py concept --input .ai_kb/tmp/card_<concept_id>.json --json
   ```
   Verify `ok == true` (this automatically updates `sources_count` / `syllabus_hash`, clears `outdated: false`, and rebuilds `infografias/index.html`).
6. Share clickable `file://` links to the compiled `infografias/conceptos/<concept_id>.html` and updated `infografias/index.html` (highlighting that the card is now up to date if `was_outdated == true`).

### 3. Mode B — Module Boss Fight & 1-Page Printable Cheat Sheet (Level 2)
1. **If `boss_fights[<module_id>].status == "available"` (Launch Boss Fight):**
   - Ask briefly in Spanish whether the student prefers a short integrative **`debug_kata`** (recommended for rapid diagnosis) or **`mini_service`** (compact integrative service/CLI) strictly inside the module's `unlocked_concepts`.
   - Query the next slot via `python3 scripts/scaffold_practice.py --next-slot --modality <debug|combined> --json`.
   - Run the strict max-2-round `exercise-generator` `<->` `readme-validator` loop (`no_implementation_recipe: true`, zero concept leakage, symptom-only if `debug_kata`), materialize exclusively via `scripts/scaffold_practice.py`, and invite the student to solve it in `practica/`.
   - Once the student returns after solving, audit inside Sandbox via `senior-reviewer` (`invoke_subagent`), then record the Boss Fight result deterministically:
     ```bash
     python3 scripts/rewards.py record-boss \
       --module "<module_id>" \
       --challenge-type "<debug_kata|mini_service>" \
       --challenge-path "<practica/...>" \
       --passed <true|false> \
       --json
     ```
2. **If `boss_fights[<module_id>].status in ("defeated", "cheat_sheet_compiled")` (Compile 1-Page Cheat Sheet):**
   - Read the `.ai_kb/conceptos/*.md` files belonging to `<module_id>`.
   - Stage `.ai_kb/tmp/cheatsheet_<module_id>.json` (`module_id`, `subtitle_es`, `mascot_pose`, `sections`, `decision_matrix`, `gotchas_es`) concise enough to print cleanly on 1 A4 page.
   - Compile deterministically:
     ```bash
     python3 scripts/render_infographic.py cheatsheet --input .ai_kb/tmp/cheatsheet_<module_id>.json --json
     ```
   - Share clickable `file://` links to `infografias/cheatsheets/<module_id>.html` and `infografias/index.html`.

### 4. Mode C — Secret Room: Deep Dive "Bajo el Capó" & Optional Side Quest (Level 3)
1. Verify `quest_id` is unlocked in `rewards.secret_rooms` (never spoil locked rooms).
2. **Compile Deep Dive:**
   - Read the `.ai_kb/conceptos/<id>.md` sheets for `required_concepts` (and optionally verify runtime internals with Context7 MCP if available).
   - Stage `.ai_kb/tmp/deep_dive_<quest_id>.json` (`quest_id`, `subtitle_es`, `mascot_pose`, `hook_es`, `under_the_hood_sections`, optional clean `diagram_svg`, `tradeoffs`, `side_quest_pitch_es`).
   - Compile deterministically:
     ```bash
     python3 scripts/render_infographic.py deep-dive --input .ai_kb/tmp/deep_dive_<quest_id>.json --json
     ```
3. **Optional Practical Side Quest:**
   - If the student wants to tackle the practical Side Quest, materialize it via the 2-round `exercise-generator` `<->` `readme-validator` + `scripts/scaffold_practice.py` pipeline and register progress/completion via:
     ```bash
     python3 scripts/rewards.py record-side-quest \
       --quest "<quest_id>" \
       --status "<in_progress|completed>" \
       --path "<practica/...>" \
       --json
     ```

### 5. Mode D — Level Dossier & Technical Interview Simulation (Level 4)
1. **Compile Level Dossier (`basic`, `intermediate`, or `advanced`):**
   - Optionally stage `.ai_kb/tmp/dossier_<level>.json` with a brief celebratory `quote_es` and `mascot_pose: "celebrate"`.
   - Compile deterministically (pulls verified streak, mastered concepts, completed projects, and resolved anti-patterns directly from `state/`):
     ```bash
     python3 scripts/render_infographic.py dossier --level "<level>" [--input .ai_kb/tmp/dossier_<level>.json] --json
     ```
   - Share clickable `file://` link to `infografias/dossiers/nivel-<level>.html`.
2. **Technical Interview Simulation (5 Real-World Engineering Questions):**
   - Verify `<level>` is present in `rewards.interviews`.
   - Invite the student in **Spanish** to answer by typing or via **`/voice`** (do not penalize speech-to-text typos or filler words; judge engineering criteria, trade-offs, edge cases, and clarity).
   - Design **5 concrete, real-world engineering judgment questions** strictly grounded in `<level>` and `unlocked_concepts` (e.g., debugging a production symptom, choosing a data structure/error strategy, explaining a subtle runtime trade-off, reviewing a realistic 5-line snippet, designing a clean boundary).
   - Conduct the interview interactively (either 1 question at a time or in 2 crisp blocks of 3 + 2 questions), giving brief constructive senior-engineer feedback in Spanish after each answer and scoring each question honestly (`0` or `1` -> total `0..5`, pass threshold `>= 4/5`).
   - Persist deterministically:
     ```bash
     python3 scripts/rewards.py record-interview \
       --level "<level>" \
       --score <0..5> \
       --topics "<cid1,cid2,...>" \
       --summary-es "<concise Spanish senior evaluation>" \
       --json
     ```
   - Refresh the Level Dossier (if already compiled) and `infografias/index.html` (`python3 scripts/render_infographic.py index --json`), then deliver a clear senior summary in Spanish with strengths, blind spots, and next steps.

### 6. Mode E — Crear, Regenerar o Importar Mascota del Track (`/labyrinth mascot`)
Allow the student to create, regenerate, or import a custom mascot pack (`.webp`, `.png`, or `.svg`, resolved in strict `.webp` -> `.png` -> `.svg` priority order) for their current `technology_slug` at any time:
1. Read `track.yaml` (`technology`, `technology_slug`) and inspect `infografias/assets/mascots/<technology_slug>/`.
   - If `technology_slug` is empty, instruct the student in Spanish to run `/init-engine` first.
   - Never overwrite `generic` (enforced deterministically by `install-mascot`).
   - Never download unverified images from the internet or invent synthetic raster binaries.
2. Ask briefly in Spanish whether the student wants to:
   - **Option 1 — Generate/regenerate a vector SVG pack (`--input`):** confirm the mascot character/theme and optional extra scenes beyond the 4 mandatory base poses (`professor`, `pointer`, `warning`, `celebrate`). Stage a compact JSON spec in `.ai_kb/tmp/mascot_<technology_slug>.json` (clean Catppuccin Mocha Peach SVGs with `viewBox`, `role="img"`, `<title>`, zero `<script>`, zero `on*`, zero `<foreignObject>`) and install atomically:
     ```bash
     python3 scripts/render_infographic.py install-mascot \
       --slug "<technology_slug>" \
       --input .ai_kb/tmp/mascot_<technology_slug>.json \
       [--force] \
       --json
     ```
   - **Option 2 — Import a local image folder (`--source-dir`, `.webp` / `.png` / `.svg`):** ask for the local directory path (containing at least `professor`, `pointer`, `warning`, `celebrate`) and optional attribution metadata (author, license, source) for `infografias/assets/mascots/CREDITS.md`. Install atomically (validates real magic bytes, size limit, and preserves existing `.svg` fallbacks when `--force` is used):
     ```bash
     python3 scripts/render_infographic.py install-mascot \
       --slug "<technology_slug>" \
       --source-dir "<ruta/local/mascotas>" \
       [--credits-author "<autor>" --credits-license "<licencia>" --credits-source "<url>"] \
       [--force] \
       --json
     ```
   Verify `ok == true` (use `--force` only when updating/regenerating an existing pack after user confirmation).
3. If `infografias/index.html` already exists, refresh it via `python3 scripts/render_infographic.py index --json`, and report the installed asset paths (and `CREDITS.md` update if applicable) cleanly in Spanish.

