---
name: review-work
description: >-
  Delegate Sandbox test execution and read-only senior code review to the
  senior-reviewer subagent, deterministically update mastery, unlocked_concepts,
  projects, and automatic level-up via scripts/update_mastery.py, and deliver
  clear pedagogical feedback in Spanish. Use when the user invokes /review-work.
---

# Review Work Skill (`/review-work`)

Evaluate the student's completed practice exercise inside the terminal Sandbox using an independent senior reviewer and deterministically update mastery evidence in `state/progreso.json`.

## Non-Negotiable Rules
- **Spanish for the student:** All feedback, Socratic hints, celebration of milestones, and next steps must be in **Spanish** (professor + supportive senior engineer tone).
- **Zero edits to `practica/`:** Never modify, auto-format, or patch any student file inside `practica/`. Guide with Socratic hints when tests fail or changes are requested.
- **Sandbox-only test execution:** Always delegate test execution and code review to `senior-reviewer` (which runs exclusively inside the standard Sandbox with read-only commands).
- **Deterministic state updates only:** Never hand-edit `state/progreso.json`. Always call `scripts/update_mastery.py record-review`.
- **Phase 2 scope:** Do not create `state/error_patterns.json` (that belongs to Phase 3).

## Steps

### 1. Identify Target Exercise & Concept
1. Read `track.yaml`, `state/progreso.json`, and `.ai_kb/syllabus.json`.
2. Verify `state/progreso.json` has been initialized and has at least one started concept (`active_concept` or entries in `concepts`).
3. Locate the target exercise directory inside `practica/`:
   - If the student specified a path (e.g., `/review-work practica/01-ejercicios/01-mi-ejercicio`), verify that it resides inside `practica/` and exists.
   - Otherwise, list existing exercise folders inside `practica/01-ejercicios/`, `practica/02-algoritmos/`, `practica/03-proyectos-locales/`, and `practica/04-proyectos-github/` (using a read-only `run_command` listing) and match the active/most recent exercise for `active_concept`.
   - If no exercise folder exists yet, tell the student in Spanish to run `/create-practice` first.
   - If multiple candidate folders exist and intent is ambiguous, ask the student briefly in Spanish which folder to review.
4. Determine:
   - `concept_id`: from `active_concept` (or from the exercise's `README.md` if reviewing an earlier started concept).
   - `hint_level`: `0` by default, or the highest hint level (`0..3`) the student used during this exercise (never lower an existing `max_hint_level_used` — `update_mastery.py` preserves the max).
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
     - `adapter_path` (if `adapters/<slug>.yaml` exists)
2. Wait reactively for the strict JSON review verdict.
   - If `senior-reviewer` is not registered in the active session, explain clearly in Spanish that Antigravity CLI needs a session reload to discover `.agents/agents/senior-reviewer.md`, and stop.
3. Validate the JSON fields (`tests_passed`, `tests_intact`, `senior_review_passed`, `test_output_summary`, `lint_checks`, `strengths_es`, `improvements_es`, `blocking_feedback_es`, `socratic_hints_es`).
   - Enforce safety rule: if `tests_passed == false` or `tests_intact == false`, treat `senior_review_passed` as `false`.

### 3. Record Evidence Deterministically (`scripts/update_mastery.py`)
Run:
```bash
python3 scripts/update_mastery.py record-review \
  --concept "<concept_id>" \
  --tests-passed <true|false> \
  --senior-passed <true|false> \
  --hint-level <0|1|2|3> \
  --json
```
When reviewing a `local_project` or `github_project`, also pass:
```bash
  --project-id "<project_id>" \
  --project-type "<local_project|github_project>" \
  --project-path "<exercise_path>"
```
Inspect the returned JSON carefully:
- `status` (`"mastered"` vs `"in_progress"`)
- `mastery_score` (`100`, `85`, `70`, or `0`)
- `newly_mastered` and `newly_unlocked`
- `leveled_up`, `previous_level`, `current_level`, and `level_progress`
- `frontmatter_synced` (Obsidian note YAML properties updated)

### 4. Deliver Review Feedback in Spanish
Present a structured, warm, actionable review in **Spanish**:
- **Resultado en Sandbox:** Test command executed, pass/fail summary, and read-only format/lint check outcomes.
- **Si fallaron los tests (`tests_passed == false`):**
  - Summarize what failed without giving away the solution.
  - Share graduated Socratic hints from `socratic_hints_es` and invite the student to fix and re-run `/review-work`.
- **Si los tests pasaron pero la revisión senior pide cambios (`senior_review_passed == false`):**
  - Acknowledge green tests and `strengths_es`.
  - List every item in `blocking_feedback_es` clearly so the student knows exactly what to refine before re-running `/review-work`.
- **Si tests y revisión senior aprobaron (`senior_review_passed == true`):**
  - Highlight `strengths_es` and optional `improvements_es`.
  - Report the exact deterministic update from `scripts/update_mastery.py`:
    - Estado del concepto (`mastered` / `in_progress`), `mastery_score`, y si acaba de entrar a `unlocked_concepts`.
    - Si `leveled_up == true`, celebrar explícitamente el ascenso automático (`previous_level` -> `current_level`).
    - Mostrar progreso hacia el siguiente nivel (`level_progress`).
  - Recommend clear next step: `/next-lesson` for the next concept, another practice modality via `/create-practice`, or `/end-day` to close the study session and view the DNI card.
