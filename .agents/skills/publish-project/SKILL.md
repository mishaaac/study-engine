---
name: publish-project
description: >-
  Audit a student portfolio project under practica/04-proyectos-github/<slug>
  inside the Sandbox via senior-reviewer (adapter tests, format, and lint),
  generate a complete GitHub publication kit (portfolio README.md, technical
  RETRO.md from docs/templates/RETRO.md, and project ci.yml) outside practica/
  in vault/03-Portafolio/<slug>/ without weakening guard_workspace.py, record
  project completion and automatic level-up via scripts/update_mastery.py
  record-project, and synchronize Dashboard and Canvas. Use when the user
  invokes /publish-project.
---

# Publish Project Skill (`/publish-project`)

Prepare a completed student project in `practica/04-proyectos-github/<slug>` for real-world open-source publication on GitHub, preserving Study Engine's physical anti-cheat boundary (`practica/` remains strictly read-only for the agent) while archiving the student's technical retrospective in Obsidian.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, audit reports, reflective questions, portfolio `README.md` (or bilingual if the student requests English for GitHub), `RETRO.md`, and publication instructions must be clear, structured, and written in **Spanish** (warm senior-mentor tone).
- **Zero writes inside `practica/` (ANTI-CHEAT INTACT):**
  - **NEVER** create, modify, format, or delete any file inside `practica/` or `libros_raw/` (neither with write/edit tools nor via shell commands).
  - Never overwrite the original assignment specification in `practica/04-proyectos-github/<slug>/README.md`.
  - Generate the complete **Kit de Publicación** cleanly on demand in **`vault/03-Portafolio/<slug>/`**:
    - `vault/03-Portafolio/<slug>/README.md` (portfolio README ready for GitHub)
    - `vault/03-Portafolio/<slug>/RETRO.md` (technical retrospective instantiated from `docs/templates/RETRO.md`)
    - `vault/03-Portafolio/<slug>/ci.yml` (ready-to-use `.github/workflows/ci.yml` tailored to `adapters/<slug>.yaml` and `track.yaml`'s `target_version`)
- **Sandbox audit hard gate:** Never generate publication artifacts or call `record-project --status completed` unless `senior-reviewer` passes tests, adapter read-only format/lint checks, student-authored test audit, and repository hygiene checks in Sandbox (`BypassSandbox: false`).
- **Deterministic state persistence:** Always record completion via `python3 scripts/update_mastery.py record-project` — never hand-edit `state/progreso.json`.

## Steps

### 1. Locate & Inspect Target GitHub Project
1. Read `track.yaml`, `state/progreso.json`, `state/error_patterns.json` (if present), `docs/templates/RETRO.md`, and the active ecosystem adapter (`track.yaml`'s `adapter` or `adapters/<technology_slug>.yaml` if present).
2. Identify the target project folder inside `practica/04-proyectos-github/`:
   - If the student specified a folder or slug (e.g., `/publish-project 01-api-tareas` or `/publish-project practica/04-proyectos-github/01-api-tareas`), verify it exists inside `practica/04-proyectos-github/`.
   - Otherwise list existing project directories inside `practica/04-proyectos-github/` via a read-only `run_command`:
     - If none exists yet, explain warmly in Spanish that `/publish-project` publishes projects from `practica/04-proyectos-github/` and suggest creating one with `/create-practice` (modality `github_project`). Stop.
     - If multiple folders exist and intent is ambiguous, ask briefly in Spanish which project to audit and publish.
3. Derive:
   - `slug`: folder basename (e.g., `01-api-tareas`)
   - `project_path`: `practica/04-proyectos-github/<slug>`
   - `project_id`: `proj-<slug>` (validated ASCII kebab-case)

### 2. Mandatory Sandbox Publication Audit (`senior-reviewer`)
1. Invoke `senior-reviewer` via `invoke_subagent`:
   - `TypeName`: `"senior-reviewer"`
   - `Role`: `"Publication Auditor (<slug>)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Provide:
     - `exercise_path`: `<project_path>`
     - `audit_mode`: `"publish_project"`
     - `technology`, `technology_slug`, `target_version`, `current_level`, `unlocked_concepts`
     - `adapter_path` (from `track.yaml` or `adapters/<slug>.yaml`)
     - `error_patterns_path`: `"state/error_patterns.json"`
     - Explicit audit checklist: run adapter `test_cmd`, `format_cmd`, `lint_cmd`, and optional `optional_lint_cmd` inside Sandbox (`BypassSandbox: false`); verify meaningful student-authored tests covering requirements & edge cases; verify hygiene (no secrets/API keys, no leftover temporary binaries/caches, clean structure).
2. Wait reactively for the strict JSON review verdict.
3. Enforce hard gate:
   - **If `tests_passed != true` or `tests_intact != true` or `senior_review_passed != true`:**
     - **STOP publication.** Do NOT generate the publication kit and do NOT mark the project as `completed`.
     - Present the Sandbox test/lint outcomes, `strengths_es`, `blocking_feedback_es`, and `socratic_hints_es` clearly in Spanish so the student can fix issues inside `practica/` and re-run `/publish-project`.

### 3. Co-Author Authentic Retrospective Inputs (3 Brief Questions in Spanish)
Once the Sandbox audit passes (`senior_review_passed == true`):
- Congratulate the student concisely on passing the Sandbox publication audit (showing test + adapter lint results).
- Ask **3 brief, concrete questions in Spanish** (inviting typed answers or `/voice`) so `RETRO.md` reflects their real engineering thinking rather than boilerplate:
  1. **Decisión clave de arquitectura:** ¿Cuál fue la decisión de diseño más importante (y qué alternativa descartaste)?
  2. **Mayor obstáculo o bug superado:** ¿Qué problema técnico te hizo pensar más y cómo lo diagnosticaste?
  3. **Mejora para una v2:** Si tuvieras una semana extra para este proyecto, ¿qué mejorarías o añadirías primero?
- Wait for the student's response.

### 4. Generate the Publication Kit in `vault/03-Portafolio/<slug>/`
Using `write_file` strictly under **`vault/03-Portafolio/<slug>/`** (auto-created on demand; never touching `practica/`):

1. **`vault/03-Portafolio/<slug>/README.md` (Portfolio GitHub README):**
   - Clear project title, concise problem statement, key features, architecture overview (grounded in the actual files inspected), technology & `target_version`, exact installation/run instructions, exact offline test/format/lint commands from `adapters/<slug>.yaml`, and link to `RETRO.md`.
2. **`vault/03-Portafolio/<slug>/RETRO.md` (Technical Retrospective):**
   - Instantiate `docs/templates/RETRO.md` replacing EVERY `{{...}}` placeholder cleanly with:
     - Verified project metadata (`project_id`, `technology`, `target_version`, `level`, today's date, `project_path`),
     - The student's authentic answers from Step 3 (architecture trade-offs, hardest bug, v2 roadmap),
     - Real `unlocked_concepts` applied in the code and any `resolved`/`improving` patterns from `state/error_patterns.json`,
     - Exact adapter `test_cmd`, `format_cmd`, `lint_cmd` and real edge cases verified in their test suite.
3. **`vault/03-Portafolio/<slug>/ci.yml` (Standalone GitHub Actions CI):**
   - Generate a clean, valid GitHub Actions workflow (`on: [push, pull_request]`, `runs-on: ubuntu-latest`) ready to live at `.github/workflows/ci.yml` in the student's standalone published repository:
     - Sets up the exact runtime version (`track.yaml` `target_version`) using the official setup action (`actions/setup-go@v5`, `actions/setup-python@v5`, `actions/setup-node@v4`, or `dtolnay/rust-toolchain@stable`).
     - Runs the exact read-only `format_cmd`, `lint_cmd`, and `test_cmd` from `adapters/<slug>.yaml` (for Go `gofmt -l .`, fail CI if output is non-empty: `test -z "$(gofmt -l .)"`).

### 5. Persist Project Completion & Synchronize Views Deterministically
1. Record the completed `github_project` in `state/progreso.json` (which also evaluates automatic level-up `intermediate -> advanced`!):
   ```bash
   python3 scripts/update_mastery.py record-project \
     --id "<project_id>" \
     --type github_project \
     --path "<project_path>" \
     --status completed \
     --json
   ```
   Verify `ok == true` and inspect `leveled_up`, `previous_level`, `current_level`, and `level_progress`.
2. If `senior-reviewer` detected or saw avoided anti-patterns, stage the verdict to `.ai_kb/tmp/publish_verdict.json` and sync:
   ```bash
   python3 scripts/error_patterns.py sync-review --input .ai_kb/tmp/publish_verdict.json --json
   ```
3. Synchronize Labyrinth rewards, Dashboard, and Obsidian visual roadmap:
   ```bash
   python3 scripts/rewards.py sync --json
   python3 scripts/render_card.py --sync-dashboard
   python3 scripts/build_canvas.py --json
   ```

### 6. Deliver Publication Checklist & Next Steps (Spanish)
Present a crisp, celebratory summary in **Spanish**:
- Clickable `file://` links to:
  - `vault/03-Portafolio/<slug>/README.md`
  - `vault/03-Portafolio/<slug>/RETRO.md`
  - `vault/03-Portafolio/<slug>/ci.yml`
  - `vault/00-Dashboard.md` and `vault/00-Mapa-Ruta.canvas`
- Exact copy-paste terminal commands for the student to assemble and publish their clean standalone GitHub repository outside Study Engine:
  ```bash
  mkdir -p ../<slug>/.github/workflows
  cp -r practica/04-proyectos-github/<slug>/. ../<slug>/
  cp vault/03-Portafolio/<slug>/README.md ../<slug>/README.md
  cp vault/03-Portafolio/<slug>/RETRO.md ../<slug>/RETRO.md
  cp vault/03-Portafolio/<slug>/ci.yml ../<slug>/.github/workflows/ci.yml
  cd ../<slug> && git init && git add . && git commit -m "feat: initial portfolio release"
  ```
- Level progression update:
  - If `leveled_up == true`: celebrate the automatic level upgrade (`previous_level` -> `current_level`) and highlight the newly unlocked **Dossier Visual** & **Simulación de Entrevista Técnica** in **`/labyrinth`**!
  - Else if `level_progress.feynman_required_for_levelup == true`: invite them to run **`/feynman`** to unlock the level upgrade!
  - Otherwise suggest `/end-day` to view the updated DNI card or `/next-lesson` to keep advancing.
