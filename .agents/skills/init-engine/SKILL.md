---
name: init-engine
description: >-
  Initialize a Study Engine repository for a specific programming technology by
  populating track.yaml (always starting at basic level), auto-linking matching
  ecosystem adapters in adapters/, configuring source_mode (books or
  official_only), activating the clean student view in .vscode/settings.json,
  and showing quick-start next steps. Use when the user invokes /init-engine or
  wants to set up a new learning track.
---

# Init Engine Skill (`/init-engine`)

Configure `track.yaml` for a new learning track while enforcing Study Engine's
core rules: **always interact with the student in Spanish** (professor tone) and
**always start at `initial_level: "basic"` without any diagnostic interview**.

## Steps

1. **Inspect existing `track.yaml`:**
   - Read `track.yaml` at the repository root.
   - If `technology` is already non-empty, warn the student in Spanish showing
     the current track configuration and ask for explicit confirmation before
     overwriting it.

2. **Collect track information from the student (in Spanish, NO diagnostic quiz):**
   - **Never ask** about the student's current level or experience. Every track
     strictly starts at `basic`.
   - Ask concisely in Spanish for:
     1. **Tecnología objetivo (`technology`)**: e.g., `Go`, `Python`, `TypeScript`, `Rust`, etc.
     2. **Enfoque práctico (`focus`)**: e.g., `"Backend APIs y servicios CLI"`, `"Automatización y datos"`.
     3. **Versión objetivo (`target_version`)**: optional; if the student is unsure,
        offer to detect the locally installed runtime version or record their
        preferred stable target version.
     4. **Modo de fuentes (`source_mode`)**:
        - `"books"` (por defecto): libros propios en Markdown dentro de `libros_raw/` + Context7 (también permite probar en < 5 min con `examples/demo-book/` o convertir PDF/EPUB/MD con `scripts/book_prep.py`).
        - `"official_only"` (Modo "Sin Libro"): temario canónico desde `official_sources.yaml` + documentación oficial vía Context7 sin necesidad de libros locales.

3. **Auto-detect ecosystem adapter & populate `track.yaml` (`docs/02-SCHEMAS.md` Section 1):**
   - Derive `technology_slug` as a lowercase ASCII kebab-case slug, normalizing common aliases:
     - `Go` / `Golang` -> `go`
     - `Python` / `Python 3` / `Py` -> `python`
     - `TypeScript` / `TS` -> `typescript`
     - `Rust` / `RS` -> `rust`
     - Other technologies: lowercase alphanumeric/hyphen slug (e.g., `C++` -> `cpp`, `Node.js` -> `nodejs`).
   - Check if `adapters/<technology_slug>.yaml` exists in the repository:
     - If it exists: automatically set `adapter: "adapters/<technology_slug>.yaml"` and read it to note `test_cmd`, `format_cmd`, `lint_cmd`, and `official_docs_url`.
     - If it does not exist: set `adapter: ""` (and inform the student they can optionally add `adapters/<technology_slug>.yaml` following `docs/02-SCHEMAS.md` Section 6).
   - If `source_mode` is `"official_only"`, run a quick read-only check:
     ```bash
     python3 scripts/official_sources.py show --slug "<technology_slug>" --json
     ```
     to see whether `<technology_slug>` has a pre-cataloged syllabus in `official_sources.yaml` or will use the extensible Context7 strategy.
   - Set:
     - `schema_version: 1`
     - `initial_level: "basic"` (immutable)
     - `created_at`: today's date (`YYYY-MM-DD`)
     - `languages: { student_facing: "es", technical: "en" }`
   - Write `track.yaml` and re-read it to verify valid YAML structure and exact schema keys.

4. **Check, generate, or import track mascot pack (`infografias/assets/mascots/<technology_slug>/`):**
   - Inspect whether `infografias/assets/mascots/<technology_slug>/` already exists with its 4 base poses (`professor`, `pointer`, `warning`, `celebrate` in `.webp`, `.png`, or `.svg`, resolved offline in strict `.webp` -> `.png` -> `.svg` order):
     - **If it already exists** (e.g., native bundled packs `go` or `python`, or an already-installed custom pack): inform the student warmly in Spanish that their native visual mascot pack is ready for **El Laberinto** (`/labyrinth`) and mention they can optionally upgrade it with local `.webp`/`.png` artwork via `/labyrinth mascot` (`install-mascot --source-dir`, keeping `.svg` fallbacks intact).
     - **If it does NOT exist** (e.g., `rust`, `typescript`, `elixir`, `java`, etc.):
       - Explain briefly in Spanish that Study Engine includes a fallback `generic/` mascot, and **offer to either generate a custom Catppuccin Mocha Peach vector SVG pack** (4 base poses: `professor`, `pointer`, `warning`, `celebrate`, plus optional themed scenes) **or import a local folder of `.webp`/`.png`/`.svg` images** (`--source-dir`, with optional attribution in `infografias/assets/mascots/CREDITS.md`) specifically for `<technology>`.
       - If the student accepts:
         1. Draft a compact UTF-8 JSON spec in `.ai_kb/tmp/mascot_<technology_slug>.json` containing `"poses"` (`professor`, `pointer`, `warning`, `celebrate`, plus optional scenes) with clean, lightweight Catppuccin Mocha Peach SVGs (`xmlns="http://www.w3.org/2000/svg"`, `viewBox="0 0 220 220"`, `role="img"`, `<title>`, palette `#181825`/`#313244`/`#fab387`/`#a6e3a1`/`#f38ba8`/`#cba6f7`, zero `<script>`, zero `on*`, zero `<foreignObject>`).
         2. Install deterministically via:
            ```bash
            python3 scripts/render_infographic.py install-mascot \
              --slug "<technology_slug>" \
              --input .ai_kb/tmp/mascot_<technology_slug>.json \
              --json
            ```
            Verify `ok == true` (never bypass `install-mascot` and never overwrite `generic`).
       - If the student declines: confirm that `infografias/assets/mascots/generic/` will be used automatically and remind them they can create or regenerate a custom mascot anytime via **`/labyrinth`**.

5. **Activate clean student workspace view in VS Code (`.vscode/settings.json`):**
   - Run the deterministic, non-destructive workspace view configurator:
     ```bash
     python3 scripts/setup_workspace_view.py --mode student --json
     ```
   - Inspect the JSON response (`ok`, `changed`, `settings_path`, `errors`):
     - If `ok == true`: `.vscode/settings.json` (Git-ignored so it never dirties `git status`) now hides Study Engine's internal files (`.agents`, `.ai_kb`, `.github`, `adapters`, `docs`, `examples`, `scripts`, `state`, `tests`, `AGENTS.md`, `official_sources.yaml`) so the student sees a clean VS Code sidebar (`libros_raw/`, `practica/`, `vault/`, `infografias/`, and `track.yaml`).
     - If `ok == false` (e.g., an existing `.vscode/settings.json` contains malformed JSON or JSONC comments): inform the student clearly in Spanish that their existing file was **not** overwritten, show the reported `errors`, and explain they can re-run `python3 scripts/setup_workspace_view.py --mode student` once the file is valid JSON.

6. **Confirm setup and show exact next steps (in Spanish):**
   - Summarize the configured track in Spanish in a warm professor tone,
     confirming `initial_level: "basic"` and (when linked) the active adapter's
     real commands (`test_cmd`, `format_cmd`, `lint_cmd`).
   - Confirm that the **clean VS Code student view** is active (hiding the engine's internal directories while keeping `libros_raw/`, `practica/`, `vault/`, `infografias/`, and `track.yaml` visible) and clearly tell the student they can switch back to the full view at any time with:
     - `python3 scripts/setup_workspace_view.py --mode dev`
     - (or apply the clean view to existing study tracks with `python3 scripts/setup_workspace_view.py --mode student`).
   - **If `source_mode` is `"books"`**, clearly display the chapter convention for `libros_raw/`:
     ```text
     libros_raw/
     └── <nombre-del-libro-en-kebab-case>/
         ├── 01-introduccion.md
         ├── 02-fundamentos.md
         └── 03-estructuras-de-control.md
     ```
     Explain briefly:
     - One folder per book in lowercase ASCII kebab-case, one `.md` per chapter with two-digit prefix (`01-nombre.md`).
     - `libros_raw/` is Git-ignored (copyright shield) and strictly read-only for the agent.
     - Mention the two optional shortcuts:
       - **Demo libre en < 5 min (Go):** `cp -r examples/demo-book libros_raw/demo-go`
       - **Conversor local opcional (PDF/EPUB/MD):** `python3 scripts/book_prep.py --input <ruta-libro> --book-slug <slug> --dry-run`
   - **If `source_mode` is `"official_only"`**, explain cleanly:
     - No files are needed in `libros_raw/`.
     - Confirm whether `<technology_slug>` is pre-cataloged in `official_sources.yaml` (or will be built via Context7 MCP + official docs).
   - Recommend running **`/doctor`** next to verify the environment, adapter toolchain, and security guard, followed by **`/ingest-books`**.
