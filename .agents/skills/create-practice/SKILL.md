---
name: create-practice
description: >-
  Select a practice modality, orchestrate the exercise-generator <->
  readme-validator loop (strict cap of 2 rounds, zero concept leakage beyond
  active_concept + unlocked_concepts), run the /tmp Red -> Green -> Lint
  verification gate via scripts/verify_practice.py, and materialize brand-new
  exercises into practica/ exclusively through the create-only
  scripts/scaffold_practice.py without weakening the anti-cheat hook. Use when
  the user invokes /create-practice.
---

# Create Practice Skill (`/create-practice`)

Orchestrate practice creation with strict pedagogical calibration, an independent **Generator `<->` Validator** audit loop (max 2 rounds), an isolated **`/tmp` Red `->` Green `->` Lint verification gate** (max 2 rounds, `scripts/verify_practice.py`), and **anti-cheat-preserving create-only materialization** into `practica/`.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, modality options, `README.md`, and audit summaries must be in **Spanish** (professor tone).
- **Mandatory written quiz gate:** Never create a practice unless `concepts[active_concept].written_quiz_passed == true` in `state/progreso.json`.
- **Zero concept leakage & explicit control-flow lock:** Exercises (`README.md`, starter code, and tests) may ONLY rely on `active_concept + unlocked_concepts`. If control flow / conditionals / exception handling is NOT yet unlocked, reject any exercise whose natural solution requires `if`, `for`, `while`, `switch`, or `try/except`.
- **README & basic-test quality (v1.1):** Require clean unchecked `- [ ]` boxes in *Criterios de aceptación* (never `[x]`), zero verbatim duplication of expected-output blocks between *Contrato técnico* and *Ejemplos*, and compact non-fragile `stdout` (`clave=valor`, 6–10 lines max) or direct variable/constant assertions in `basic` exercises without functions.
- **Specify the *what*, never the *how* (`no_implementation_recipe: true`):** Never dictate algorithmic recipes or internal control-flow structures in `README.md`.
- **Progressive scaffolding by level & modality:**
  - `debug`: symptom-only README + complete broken starter (zero `TODO`/`FIXME`/`BUG` comments) + reproducing tests (or invoke `/debug-kata` directly).
  - `basic` (`isolated`/`combined`/`algorithm`): exact signatures + compilable starter with simple `TODO` + automated tests.
  - `intermediate` (`isolated`/`combined`/`algorithm`): problem statement + acceptance criteria + public boundary contract only + black-box tests (optional minimal boundary starter stub with `TODO`).
  - `advanced`, `local_project`, `github_project`: problem statement + acceptance criteria + public contract + student testing requirements; `0` starter files and `0` pre-written test files allowed so the student designs the architecture and writes their own tests from scratch.
- **Strict 2-round cap:** Run at most **2 rounds** of `exercise-generator` `<->` `readme-validator` AND at most **2 rounds** of the `/tmp` Red `->` Green `->` Lint verification gate. Never loop infinitely and never materialize an exercise without `validator_report.approved == true` (and `verify_practice.py` `ok == true` whenever executable tests exist).
- **Ephemeral `/tmp` Red `->` Green `->` Lint gate (v1.2):**
  - After `readme-validator` approves `.ai_kb/tmp/practice_manifest.json` and **before** invoking `scripts/scaffold_practice.py`, every executable practice with automated tests (`test_count >= 1`) MUST pass `scripts/verify_practice.py --staging-dir /tmp/study_engine_verify_* --cleanup --json`.
  - Stage `README.md`, stubs, tests, config, and the ephemeral reference solution **exclusively inside `/tmp/study_engine_verify_*`** — **NEVER** write the reference solution inside the repository (not in `.ai_kb/tmp/`, not in `practice_manifest.json`, and never in `practica/`), and **NEVER** reveal it to the student.
  - **Backward-compatible explicit skip:** If the exercise is purely theoretical/written with no executable code, or has `test_count == 0` (`level == "advanced"`, `local_project`, `github_project`), explicitly skip the Red `->` Green gate and state why.
- **Preserve anti-cheat guardrails:**
  - **NEVER** call `write_file` or `edit_file` targeting `practica/` (physically blocked by `.agents/hooks.json` + `scripts/guard_workspace.py`).
  - **NEVER** use shell redirection (`>`, `tee`, inline Python/Node, etc.) to write inside `practica/`.
  - Materialize new exercises **exclusively** via `scripts/scaffold_practice.py` (which is strictly create-only, auto-creates the category folder such as `practica/01-ejercicios/` if missing, and hard-fails if the target exercise folder already exists).
  - Stage temporary JSON manifests strictly inside git-ignored `.ai_kb/tmp/`.

## Steps

### 1. Validate Preconditions
1. Read `track.yaml`, `.ai_kb/syllabus.json`, `state/progreso.json`, and `state/error_patterns.json` (if present).
2. Verify `track.yaml` is configured (`technology` non-empty) and `.ai_kb/syllabus.json` exists.
3. Verify `state/progreso.json` has a non-null `active_concept`:
   - If `active_concept` is `null`, stop and tell the student in Spanish to run `/next-lesson` first.
4. Check `concepts[active_concept].written_quiz_passed`:
   - If `false`, stop immediately and explain in Spanish that the mandatory written quiz in `/next-lesson` must be passed before generating a coding practice.
5. Note `active_concept`, `current_level`, `unlocked_concepts`, `concepts[active_concept]`, the concept's `recommended_practice_types` from `.ai_kb/syllabus.json`, and any `active`/`improving` patterns in `state/error_patterns.json` overlapping `active_concept + unlocked_concepts`.
6. **Delta Expansion Detection (v1.1 Bloque 3):** Check `concepts[active_concept].needs_expansion` (default `false`) and `concepts[active_concept].pending_subtopics` (falling back to `.ai_kb/syllabus.json["concepts"][active_concept].pending_subtopics`, default `[]`). When `needs_expansion == true` and `pending_subtopics` is non-empty, enable **`delta_expansion_mode: true`** so the generated practice targets **exclusively** the new mechanics, APIs, terms, and pitfalls in `pending_subtopics` instead of repeating Book 1's basic exercise.

### 2. Choose Practice Modality
Available modalities:
- `isolated` (`practica/01-ejercicios/`) — Focused practice on `active_concept` only.
- `combined` (`practica/01-ejercicios/`) — Combines `active_concept` with previously mastered concepts in `unlocked_concepts` (**only valid when `len(unlocked_concepts) >= 1`**).
- `debug` (`practica/01-ejercicios/`) — Diagnose and fix intentional bug(s) strictly within allowed concepts (symptom-only without spoilers; also available directly via `/debug-kata`).
- `algorithm` (`practica/02-algoritmos/`) — Focused algorithmic challenge strictly within allowed concepts.
- `local_project` (`practica/03-proyectos-locales/`) — Realistic local project integrating `unlocked_concepts + active_concept` where the student designs architecture and writes their own tests (required once for `basic -> intermediate`).
- `github_project` (`practica/04-proyectos-github/`) — Portfolio-grade project for `intermediate`/`advanced` levels where the student designs architecture and writes their own tests (required once for `intermediate -> advanced`).

Selection rules:
- If the student explicitly requested a modality in their message, validate that it is eligible (e.g., reject `combined` if `unlocked_concepts` is empty and suggest `isolated`).
- Otherwise, determine the recommended default:
  - If `len(unlocked_concepts) == 0`: recommend **`isolated`** (the only natural first modality).
  - Otherwise: prefer the first eligible modality from `recommended_practice_types` (typically `isolated` if `exercises_passed == 0`, or `combined` / `algorithm` / `local_project` as progress grows).
- Present the eligible options concisely in Spanish (putting the recommended option first via `ask_question` when multiple valid modalities exist, or confirm cleanly if only `isolated` / `debug` apply on Concept 1).

### 3. Query Next Available Folder Slot (Read-Only)
Run:
```bash
python3 scripts/scaffold_practice.py --next-slot --modality "<modality>" --json
```
Note `next_prefix`, `target_subdir`, and `existing_folders`.

### 4. Generator `<->` Validator Loop (Strict Max 2 Rounds)

#### Round 1
1. Invoke `exercise-generator` via `invoke_subagent`:
   - `TypeName`: `"exercise-generator"`
   - `Role`: `"Exercise Generator (<concept_id> - R1)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Pass exact structured context:
     - `concept_id`: `<active_concept>`
     - `modality`: `<modality>`
     - `target_subdir`: `<target_subdir>`
     - `next_prefix`: `<next_prefix>`
     - `existing_folders`: `<existing_folders>`
     - `theory_file`: `<concepts[active_concept].theory_file>`
     - `technology`, `technology_slug`, `target_version`, `current_level`, `unlocked_concepts`
     - `error_patterns_path`: `"state/error_patterns.json"` (if present)
     - `delta_expansion_mode`: `true` or `false` (and `pending_subtopics`: `[...]` when `needs_expansion == true`, instructing the generator to design a targeted delta exercise covering those new subtopics without repeating Book 1's introductory exercise)
     - Progressive scaffolding rule for `(current_level, modality)` and strict `no_implementation_recipe` ("specify the what, never the how")
     - `round`: `1`
   - Wait reactively for the subagent's strict JSON Practice Manifest.
   - If `exercise-generator` or `readme-validator` is not registered in the active session, explain clearly in Spanish that Antigravity CLI needs a session reload to discover `.agents/agents/exercise-generator.md` and `.agents/agents/readme-validator.md`, and stop.
2. Parse the returned JSON and save it to `.ai_kb/tmp/practice_manifest.json` using `write_file`.
   - Immediately run the 0-token deterministic pre-check:
     ```bash
     python3 scripts/check_concept_bounds.py manifest --manifest .ai_kb/tmp/practice_manifest.json --json
     ```
     Include any reported `readme_issues` or `concept_violations` in the prompt to `readme-validator` (they are also enforced deterministically by `scripts/scaffold_practice.py`).
3. Invoke `readme-validator` via `invoke_subagent` (clean independent context!):
   - `TypeName`: `"readme-validator"`
   - `Role`: `"README Validator (<concept_id> - R1)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Provide `.ai_kb/tmp/practice_manifest.json`, `concept_id`, `modality`, `current_level`, `<theory_file>`, and (when active) `delta_expansion_mode: true` + `pending_subtopics`, reminding it to verify all 4 criteria + `no_solution_spoiler`, `no_implementation_recipe`, `runnable_offline_tests`, and (`debug_symptom_only` if `modality == "debug"`).
   - Wait reactively for the strict JSON Validator Report.
4. Parse the returned JSON and save it to `.ai_kb/tmp/validator_report.json` using `write_file`.
5. Check `approved`:
   - If `approved == true` -> **EXIT LOOP** with `rounds_used = 1` and jump to **Step 5**.
   - If `approved == false` -> proceed to **Round 2 (final round)**.

#### Round 2 (Hard Cap = 2)
1. Send the Round 1 validator feedback (`blocking_issues_es`, `leaked_concepts`, `fix_instructions_for_generator`) to the `exercise-generator` subagent via `send_message` (or a fresh `invoke_subagent` including the Round 1 manifest path and Round 1 validator report path), instructing it to produce a corrected Practice Manifest JSON fixing EVERY blocking issue.
2. Wait reactively, parse the revised JSON, and overwrite `.ai_kb/tmp/practice_manifest.json`.
3. Invoke a fresh `readme-validator` via `invoke_subagent`:
   - `TypeName`: `"readme-validator"`
   - `Role`: `"README Validator (<concept_id> - R2)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Audit the revised `.ai_kb/tmp/practice_manifest.json` against all 4 criteria + integrity checks.
4. Wait reactively, parse the Round 2 verdict, and overwrite `.ai_kb/tmp/validator_report.json`.
5. Check Round 2 `approved`:
   - If `approved == true` -> **EXIT LOOP** with `rounds_used = 2` and proceed to **Step 5**.
   - If `approved == false` -> **HARD STOP (NEVER EXCEED 2 ROUNDS, NEVER MATERIALIZE UNAPPROVED PRACTICE):**
     - Explain transparently in Spanish which validation criterion failed after 2 rounds (e.g., concept dependency mismatch or missing prerequisite).
     - Suggest concrete next options (e.g., switch to a simpler `isolated` exercise or review the prerequisite concept). Stop cleanly.

### 5. Red `->` Green `->` Lint Verification Gate in `/tmp` (Strict Max 2 Rounds — v1.2)
Prevent broken, untestable, or lint-failing exercises (such as Go tests relying on compile-time untyped float constants like `0.1 + 0.2`) from ever reaching `practica/`.

#### Explicit Skip Rule (Backward Compatibility)
- **Skip this gate explicitly** if:
  1. The exercise is purely theoretical/written with no executable code, OR
  2. `test_count == 0` (e.g., `level == "advanced"`, `local_project`, or `github_project`, where the student designs architecture and writes their own automated tests from scratch).
- When skipped, note the explicit reason and jump directly to **Step 6**.

#### Verification Loop (When `test_count >= 1`, Hard Cap = 2 Rounds)

##### Verification Round 1
1. Obtain an **ephemeral reference solution** from `exercise-generator` (message the existing generator via `send_message` or invoke a fresh `exercise-generator` with `mode: "reference_solution"`, passing `.ai_kb/tmp/practice_manifest.json`, `allowed_concepts`, and the active adapter).
   - **CONFIDENTIALITY RULE:** NEVER save the reference solution inside the repository (not even inside `.ai_kb/tmp/practice_manifest.json`), and NEVER print or show it to the student.
2. Materialize an isolated temporary staging directory strictly inside `/tmp` (e.g., `/tmp/study_engine_verify_<unique>/`) containing:
   - `stubs/` — all files from the approved manifest (`README.md`, `config`, `starter`, `test`).
   - `solution/` — ONLY the ephemeral reference solution file(s) matching the relative paths inside `stubs/`.
3. Execute the language-agnostic verifier (it reads `test_cmd` and `lint_cmd` from `adapters/<tech>.yaml` via `track.yaml`, or pass `--adapter <slug>` if needed):
   ```bash
   python3 scripts/verify_practice.py \
     --staging-dir /tmp/study_engine_verify_<unique> \
     --cleanup \
     --json
   ```
   (`--cleanup` guarantees `verify_practice.py` deletes both its isolated working copy and `/tmp/study_engine_verify_<unique>` inside its `finally:` block, even on failure.)
4. Inspect the deterministic JSON result `{ "ok", "red", "green", "lint", "cleanup", "errors" }`:
   - Confirm `cleanup.work_dir_removed == true` and `cleanup.staging_removed == true` (if staging still exists for any reason, remove `/tmp/study_engine_verify_<unique>` immediately before proceeding).
   - If `ok == true` -> **EXIT VERIFICATION LOOP** with `verify_rounds_used = 1` and proceed to **Step 6**.
   - If `ok == false` -> proceed to **Verification Round 2 (final round)**.

##### Verification Round 2 (Hard Cap = 2)
1. Send the exact `verify_practice.py` JSON failure output (`red`, `green`, `lint`, `errors`) to `exercise-generator` instructing it to fix the root cause:
   - `red.passed == false` (`trivial_pass` or `compile_error`): fix broken stub signatures/imports/syntax or strengthen tests so stubs compile cleanly and fail only assertions.
   - `green.passed == false`: fix impossible/buggy test assertions (e.g., untyped constants vs runtime variables) or fix the reference solution without weakening pedagogical requirements.
   - `lint.passed == false`: fix linter diagnostics (`go vet`, `clippy`, `tsc`, `compileall`, etc.) while remaining strictly inside `allowed_concepts`.
2. If any student-facing manifest file (`README.md`, `config`, `starter`, `test`) was updated:
   - Overwrite `.ai_kb/tmp/practice_manifest.json` (still **ZERO** reference solution inside the manifest!).
   - Re-run `python3 scripts/check_concept_bounds.py manifest --manifest .ai_kb/tmp/practice_manifest.json --json`.
   - Re-run `readme-validator` on the revised manifest and overwrite `.ai_kb/tmp/validator_report.json` (must remain `approved == true`).
3. Stage the revised `stubs/` and ephemeral `solution/` inside a fresh `/tmp/study_engine_verify_<unique>_r2/` and run:
   ```bash
   python3 scripts/verify_practice.py \
     --staging-dir /tmp/study_engine_verify_<unique>_r2 \
     --cleanup \
     --json
   ```
4. Check Round 2 `ok`:
   - If `ok == true` -> confirm `/tmp/study_engine_verify_*` is completely cleaned up and proceed to **Step 6** (`verify_rounds_used = 2`).
   - If `ok == false` -> **HARD STOP (NEVER EXCEED 2 ROUNDS, NEVER MATERIALIZE UNVERIFIED PRACTICE INTO `practica/`):**
     - Ensure no `/tmp/study_engine_verify_*` directory remains.
     - Explain transparently in Spanish which phase failed after 2 rounds (`Fase Roja`, `Fase Verde`, o `Linter`) without revealing any reference solution code, and suggest concrete next options. Stop cleanly.

### 6. Deterministic Create-Only Materialization
Run:
```bash
python3 scripts/scaffold_practice.py \
  --manifest .ai_kb/tmp/practice_manifest.json \
  --validator-report .ai_kb/tmp/validator_report.json \
  --rounds <1|2> \
  --json
```
- Verify `ok == true` and note `relative_dir` and `files_created`.
- Confirm zero reference solution files were created anywhere in the repository.
- If `scaffold_practice.py` rejects the manifest (exit code 1), report the exact `error_es` transparently in Spanish without attempting any workaround.

### 7. Present the Practice to the Student (Spanish)
Report concisely in Spanish (professor tone):
- Clickable `file://` link to `<relative_dir>/README.md` and list of created files.
- Modality, level scaffolding mode, and confirmation of both independent gates:
  - Pedagogical audit: `Rondas: <1|2>/2`, `0 conceptos fugados fuera de active_concept + unlocked_concepts`, `sin receta de implementación`.
  - Technical verification gate: `Compuerta Red -> Green -> Lint en /tmp: OK (rondas: <1|2>/2, staging efímero limpiado)` — OR explicit skip note when purely theoretical / `test_count == 0`.
- Exact command to run tests locally inside `<relative_dir>` (and for `advanced`/projects, reminder to design their own architecture and author their own offline test suite).
- Reminder that `practica/` is their hands-on coding zone (they can use `/hint` if stuck without spoiling the solution) and that once tests pass, they should run `/review-work`.
