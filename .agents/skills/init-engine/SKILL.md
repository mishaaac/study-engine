---
name: init-engine
description: >-
  Initialize a Study Engine repository for a specific programming technology by
  populating track.yaml (always starting at basic level) and showing the
  required book chapter naming convention for libros_raw/. Use when the user
  invokes /init-engine or wants to set up a new learning track.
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
     1. **Tecnología objetivo (`technology`)**: e.g., `Go`, `Python`, `Rust`, `TypeScript`.
     2. **Enfoque práctico (`focus`)**: e.g., `"Backend APIs y servicios CLI"`, `"Automatización y datos"`.
     3. **Versión objetivo (`target_version`)**: optional; if the student is unsure,
        offer to detect the locally installed runtime version or record their
        preferred stable target version.
     4. **Modo de fuentes (`source_mode`)**: `"books"` (default: student's Markdown
        books in `libros_raw/` + Context7) or `"official_only"` (official docs via Context7).

3. **Populate `track.yaml` strictly following `docs/02-SCHEMAS.md` Section 1:**
   - Derive `technology_slug` as a lowercase alphanumeric/hyphen slug (e.g., `Go` -> `go`,
     `C++` -> `cpp`, `Node.js` -> `nodejs`).
   - Set `schema_version: 1`.
   - Set `initial_level: "basic"` (immutable).
   - Set `adapter: ""` unless `adapters/<technology_slug>.yaml` already exists in the repo.
   - Set `created_at` to today's date in `YYYY-MM-DD` format.
   - Keep:
     ```yaml
     languages:
       student_facing: "es"
       technical: "en"
     ```
   - Write `track.yaml` and re-read it to verify valid YAML structure and exact schema keys.

4. **Confirm setup and explain the `libros_raw/` convention (in Spanish):**
   - Summarize the configured track in Spanish in a warm professor tone,
     reminding the student that the track starts at level `basic`.
   - If `source_mode` is `"books"`, clearly display the chapter convention for `libros_raw/`:
     ```text
     libros_raw/
     └── <nombre-del-libro-en-kebab-case>/
         ├── 01-introduccion.md
         ├── 02-fundamentos.md
         └── 03-estructuras-de-control.md
     ```
     Explain briefly:
     - One folder per book in lowercase kebab-case.
     - One Markdown file per chapter with a two-digit numeric prefix (`01-nombre.md`, `02-nombre.md`).
     - `libros_raw/` is Git-ignored (copyright shield) and read-only for the agent.
   - Recommend running `/doctor` next to verify the environment and target language runtime.
