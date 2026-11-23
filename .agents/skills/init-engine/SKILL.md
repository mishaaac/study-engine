---
name: init-engine
description: >-
  Initialize a Study Engine repository for a specific programming technology by
  populating track.yaml (always starting at basic level), auto-linking matching
  ecosystem adapters in adapters/, configuring source_mode (books or
  official_only), and showing quick-start next steps. Use when the user invokes
  /init-engine or wants to set up a new learning track.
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

4. **Confirm setup and show exact next steps (in Spanish):**
   - Summarize the configured track in Spanish in a warm professor tone,
     confirming `initial_level: "basic"` and (when linked) the active adapter's
     real commands (`test_cmd`, `format_cmd`, `lint_cmd`).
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
