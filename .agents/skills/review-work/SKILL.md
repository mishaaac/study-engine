---
name: review-work
description: >-
  Delegate Sandbox test execution and read-only senior code review to the
  senior-reviewer subagent, deterministically update mastery, unlocked_concepts,
  SM-2 SRS, projects, and automatic level-up via scripts/update_mastery.py,
  track anti-patterns in state/error_patterns.json via scripts/error_patterns.py,
  sync Labyrinth rewards via scripts/rewards.py, refresh vault/00-Mapa-Ruta.canvas,
  and deliver clear pedagogical feedback in Spanish. Use when the user invokes
  /review-work.
---

# Review Work Skill (`/review-work`)

Evaluate the student's completed practice exercise inside the terminal Sandbox using an independent senior reviewer, deterministically update mastery and SM-2 SRS in `state/progreso.json`, track recurring anti-patterns in `state/error_patterns.json`, and synchronize `vault/00-Mapa-Ruta.canvas`.

## Non-Negotiable Rules
- **Spanish for the student:** All feedback, Socratic hints, anti-pattern radar updates, celebration of milestones, and next steps must be in **Spanish** (professor + supportive senior engineer tone).
- **Zero edits to `practica/`:** Never modify, auto-format, or patch any student file inside `practica/`. Guide with Socratic hints (or remind them of `/hint`) when tests fail or changes are requested.
- **Sandbox-only test execution:** Always delegate test execution and code review to `senior-reviewer` (which runs exclusively inside the standard Sandbox with read-only commands).
- **Deterministic state updates only:** Never hand-edit `state/progreso.json` or `state/error_patterns.json`. Always call `scripts/update_mastery.py record-review` and `scripts/error_patterns.py sync-review`.

## Steps

### 1. Identify Target Exercise & Concept
1. Read `track.yaml`, `state/progreso.json`, `.ai_kb/syllabus.json`, and `state/error_patterns.json` (ensure it exists with `python3 scripts/error_patterns.py init --if-missing --json`).
2. Verify `state/progreso.json` has been initialized and has at least one started concept (`active_concept` or entries in `concepts`).
3. Locate the target exercise directory inside `practica/`:
   - If the student specified a path (e.g., `/review-work practica/01-ejercicios/01-mi-ejercicio`), verify that it resides inside `practica/` and exists.
   - Otherwise, list existing exercise folders inside `practica/01-ejercicios/`, `practica/02-algoritmos/`, `practica/03-proyectos-locales/`, and `practica/04-proyectos-github/` (using a read-only `run_command` listing) and match the active/most recent exercise for `active_concept`.
   - If no exercise folder exists yet, tell the student in Spanish to run `/create-practice` (or `/debug-kata`) first.
   - If multiple candidate folders exist and intent is ambiguous, ask the student briefly in Spanish which folder to review.
4. Determine:
   - `concept_id`: from `active_concept` (or from the exercise's `README.md` if reviewing an earlier started concept or `/debug-kata`).
   - `hint_level`: `0` by default for this review attempt, or the highest hint level (`0..3`) used during this exercise (note: any hint already recorded via `/hint` is preserved by `update_mastery.py`).
   - Optional project metadata if the exercise lives under:
     - `practica/03-proyectos-locales/<folder>` -> `project_type = "local_project"`, `project_id = "proj-<folder>"`
     - `practica/04-proyectos-github/<folder>` -> `project_type = "github_project"`, `project_id = "proj-<folder>"`
   - Optional `adapters/<technology_slug>.yaml` commands if an adapter file exists.

### 2. Delegate Review to `senior-reviewer` Subagent
1. Invoke `senior-reviewer` via `invoke_subagent`:
   - `TypeName`: `"senior-reviewer"`
   - `Role`: `"Senior Reviewer (<exercise_folder>)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Pass:
     - `exercise_path`: `<relative POSIX path inside practica/>`
     - `concept_id`: `<concept_id>`
     - `technology`, `technology_slug`, `target_version`
     - `current_level` and `unlocked_concepts`
     - `error_patterns_path`: `"state/error_patterns.json"`
     - `adapter_path` (if `adapters/<slug>.yaml` exists)
     - Note if the exercise is `advanced`, `local_project`, or `github_project` so the reviewer audits both student architecture and student-authored tests.
2. Wait reactively for the strict JSON review verdict.
   - If `senior-reviewer` is not registered in the active session, explain clearly in Spanish that Antigravity CLI needs a session reload to discover `.agents/agents/senior-reviewer.md`, and stop.
3. Validate the JSON fields (`tests_passed`, `tests_intact`, `senior_review_passed`, `test_output_summary`, `lint_checks`, `strengths_es`, `improvements_es`, `blocking_feedback_es`, `socratic_hints_es`, `error_patterns_detected`, `error_patterns_avoided`).
   - Enforce safety rule: if `tests_passed == false` or `tests_intact == false`, treat `senior_review_passed` as `false`.
4. Stage the parsed verdict JSON to `.ai_kb/tmp/review_verdict.json` using `write_file`.

### 3. Record Evidence & Anti-Patterns Deterministically
1. Update `state/progreso.json` (mastery, `unlocked_concepts`, SM-2 SRS, projects, automatic level-up):
   ```bash
   python3 scripts/update_mastery.py record-review \
     --concept "<concept_id>" \
     --tests-passed <true|false> \
     --senior-passed <true|false> \
     --hint-level <0|1|2|3> \
     [--project-id "<project_id>" --project-type "<local_project|github_project>" --project-path "<exercise_path>"] \
     --json
   ```
2. Synchronize `state/error_patterns.json` (`active` / `improving` / `resolved`):
   ```bash
   python3 scripts/error_patterns.py sync-review \
     --input .ai_kb/tmp/review_verdict.json \
     --concept "<concept_id>" \
     --json
   ```
3. If `.ai_kb/syllabus.json` exists, refresh `vault/00-Mapa-Ruta.canvas`:
   ```bash
   python3 scripts/build_canvas.py --json
   ```
4. Synchronize Labyrinth rewards deterministically:
   ```bash
   python3 scripts/rewards.py sync --json
   ```

Inspect the JSON outputs carefully:
- `status`, `mastery_score`, `srs`, `newly_mastered`, `newly_unlocked`
- `expansion_completed`, `completed_subtopics`, `needs_expansion`, `syllabus_synced`, `card_recompile_recommended` (v1.1 Bloque 3: aprobar una práctica delta cierra automáticamente la expansión limpiando `pending_subtopics` en `state/progreso.json` y `.ai_kb/syllabus.json`, restaurando `needs_expansion: false` y permitiendo recuperar `100%` según las pistas usadas)
- `leveled_up`, `previous_level`, `current_level`, `level_progress` (`feynman_pending_modules`, `feynman_required_for_levelup`)
- `recorded`, `improved`, `resolved` from `error_patterns.py`
- `deltas` (`newly_unlocked_cards`, `draft_locked_cards`, `newly_outdated_cards`, `newly_available_boss_fights`, `newly_unlocked_secret_rooms`, `newly_unlocked_levels`) and `outdated_cards` from `rewards.py`

### 4. Deliver Review Feedback in Spanish
Present a structured, warm, actionable review in **Spanish**:
- **Resultado en Sandbox:** Test command executed, pass/fail summary, and read-only format/lint check outcomes.
- **Si fallaron los tests (`tests_passed == false`):**
  - Summarize what failed without giving away the solution.
  - Share graduated Socratic hints from `socratic_hints_es` (reminding them of `/hint` if stuck) and invite them to fix and re-run `/review-work`.
- **Si los tests pasaron pero la revisión senior pide cambios (`senior_review_passed == false`):**
  - Acknowledge green tests and `strengths_es`.
  - List every item in `blocking_feedback_es` clearly so the student knows what to refine before re-running `/review-work`.
- **Si tests y revisión senior aprobaron (`senior_review_passed == true`):**
  - Highlight `strengths_es` and optional `improvements_es`.
  - Report the exact deterministic update from `scripts/update_mastery.py`:
    - Estado del concepto (`mastered` / `in_progress`), `mastery_score`, próxima fecha SRS (`srs.next_review_date`) y si acaba de entrar a `unlocked_concepts`.
    - **Si `expansion_completed == true` (cierre de expansión delta v1.1 Bloque 3):** celebrar explícitamente el cierre de la profundización multi-libro, enumerar los `completed_subtopics` ahora dominados, confirmar `needs_expansion: false` y la nueva puntuación recuperada (`mastery_score`, ej. `80% -> 100%`), y confirmar que `.ai_kb/syllabus.json` quedó limpio y sincronizado.
    - Si `leveled_up == true`, celebrar explícitamente el ascenso automático (`previous_level` -> `current_level`).
    - Mostrar progreso hacia el siguiente nivel (`level_progress`).
- **Radar de anti-patrones:** If `recorded`, `improved`, or `resolved` is non-empty, mention clearly in Spanish which anti-pattern was logged, moved to `improving`, or celebrated as `resolved`.
- **Recompensas de El Laberinto:**
  - If `card_recompile_recommended == true` or `outdated_cards` includes this concept: avisar al alumno en español que su carta HTML compilada quedó marcada como `outdated` (`Desactualizada`) en `state/rewards.json` y que puede ejecutar **`/labyrinth`** para recompilarla en un paso incorporando la nueva profundidad multi-libro.
  - If `newly_unlocked_cards` is non-empty: announce in Spanish that the concept's collectible HTML card unlocked (`mastery_score >= 90%`) and can be compiled via **`/labyrinth`**.
  - If the concept landed in `draft_locked_cards` (`85%` or `70%` due to hint level 2/3): explain warmly that its card is saved as `"draft_locked"` and will unlock once they pass an independent SRS review (`quality >= 4` -> `95%`/`100%`).
  - If `newly_available_boss_fights`, `newly_unlocked_secret_rooms`, or `newly_unlocked_levels` is non-empty: celebrate those new Labyrinth rooms and invite the student to explore **`/labyrinth`**!
- **Siguiente paso recomendado:**
  - If `level_progress.feynman_required_for_levelup == true`: invite the student explicitly to run **`/feynman`** to unlock their level upgrade!
  - Else if `level_progress.feynman_pending_modules` is non-empty: mention they just completed a module and can run **`/feynman`** to lock it in (compatible with `/voice`).
  - Otherwise recommend `/next-lesson`, another practice via `/create-practice` or `/debug-kata`, or `/end-day` to close the session and see the DNI card.
