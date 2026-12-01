---
name: debug-kata
description: >-
  Create a symptom-only code reading and debugging challenge strictly within
  active_concept + unlocked_concepts, with a complete compilable broken starter
  (zero TODO/FIXME/BUG spoiler comments), audited through the 2-round
  exercise-generator <-> readme-validator loop and materialized exclusively via
  create-only scripts/scaffold_practice.py. Use when the user invokes
  /debug-kata.
---

# Debug Kata Skill (`/debug-kata`)

Design and materialize a realistic **code-reading and debugging kata** inside `practica/01-ejercicios/` that sharpens diagnostic thinking strictly inside `active_concept + unlocked_concepts`, enforcing the **symptom-only no-spoiler rule** and preserving the physical anti-cheat guardrails.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, `README.md`, and audit summaries must be in **Spanish** (warm professor tone).
- **Zero concept leakage & explicit control-flow lock:** The broken starter code, the bug itself, the fix, and the student-facing API tested MUST stay 100% inside `target_concept + unlocked_concepts` (never require `if`/`for`/`try` before control flow or exceptions are unlocked). Acceptance criteria in `README.md` MUST use unchecked `- [ ]` boxes and avoid duplicating expected-output blocks.
- **Symptom-only rule (ZERO SPOILERS):**
  - `README.md` MUST contain **ONLY**: brief realistic context, **Síntoma observado**, **Cómo reproducirlo** (exact offline `test_command`), **Comportamiento esperado** (concrete cases), **Conceptos permitidos**, and **Criterios de aceptación**.
  - **FORBIDDEN in `README.md`:** naming the root cause, hinting which line/variable/operator is broken, or prescribing how to fix it (`no_implementation_recipe: true`, `debug_symptom_only: true`).
  - **Starter files (`role: "starter"`):** complete, compilable/parseable implementation containing 1–2 realistic bugs and **ZERO `TODO`, `FIXME`, `BUG`, or `HACK` comments** (enforced deterministically by `scripts/scaffold_practice.py`).
- **Strict 2-round cap:** Run at most **2 rounds** of `exercise-generator` `<->` `readme-validator`. Never materialize an unapproved kata.
- **Preserve anti-cheat guardrails:**
  - **NEVER** use `write_file`, `edit_file`, or shell redirection targeting `practica/` or `libros_raw/`.
  - Stage manifests strictly inside git-ignored `.ai_kb/tmp/`.
  - Materialize **exclusively** via create-only `scripts/scaffold_practice.py`.

## Steps

### 1. Validate Preconditions & Select Target Concept
1. Read `track.yaml`, `.ai_kb/syllabus.json`, `state/progreso.json`, and `state/error_patterns.json` (if present).
2. Verify `track.yaml` is configured (`technology` non-empty) and `.ai_kb/syllabus.json` exists.
3. Determine `target_concept`:
   - If the student specified a concept (e.g., `/debug-kata slices-basico`), verify it exists in `state/progreso.json["concepts"]` and has `written_quiz_passed == true`.
   - Else if `active_concept` is set and has `written_quiz_passed == true`, use `active_concept` (or if SRS reviews are due via `python3 scripts/srs.py due --json`, offer choosing between `active_concept` and the most overdue mastered concept!).
   - Else if `active_concept` has `written_quiz_passed == false`, stop and tell the student in Spanish to pass the mandatory written quiz in `/next-lesson` first (or specify an already `mastered` concept for SRS debugging practice).
4. Compute `allowed_concepts = unlocked_concepts + [target_concept]` (deduplicated).
5. Check `state/error_patterns.json` for any `active` or `improving` patterns whose `related_concepts` overlap `allowed_concepts` so `exercise-generator` can craft a bug that directly reinforces real recurring weaknesses.

### 2. Query Next Available Folder Slot (Read-Only)
Run:
```bash
python3 scripts/scaffold_practice.py --next-slot --modality debug --json
```
Note `next_prefix`, `target_subdir` (`"01-ejercicios"`), and `existing_folders`. Instruct the generator to name the folder `<next_prefix>-debug-<short-slug>`.

### 3. Generator `<->` Validator Loop (Strict Max 2 Rounds)

#### Round 1
1. Invoke `exercise-generator` via `invoke_subagent`:
   - `TypeName`: `"exercise-generator"`
   - `Role`: `"Debug Kata Generator (<target_concept> - R1)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Pass exact structured context:
     - `concept_id`: `<target_concept>`
     - `modality`: `"debug"`
     - `level`: `<current_level>`
     - `target_subdir`: `"01-ejercicios"`
     - `next_prefix`: `<next_prefix>`
     - `folder_name_pattern`: `"<next_prefix>-debug-<short-slug>"`
     - `existing_folders`: `<existing_folders>`
     - `theory_file`: `<concepts[target_concept].theory_file>`
     - `technology`, `technology_slug`, `target_version`, `current_level`, `unlocked_concepts`
     - `error_patterns_path`: `"state/error_patterns.json"` (if present)
     - Explicit reminder: **symptom-only README (no root-cause spoilers, no implementation recipe) + complete broken starter with ZERO `TODO`/`FIXME`/`BUG`/`HACK` comments + offline failing tests**.
     - `round`: `1`
   - Wait reactively for the strict JSON Practice Manifest and save it to `.ai_kb/tmp/practice_manifest.json`.
   - Run the 0-token deterministic pre-check (`python3 scripts/check_concept_bounds.py manifest --manifest .ai_kb/tmp/practice_manifest.json --json`) and pass any findings into `readme-validator`.
2. Invoke `readme-validator` via `invoke_subagent` (clean independent context!):
   - `TypeName`: `"readme-validator"`
   - `Role`: `"Debug Kata Validator (<target_concept> - R1)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Audit `.ai_kb/tmp/practice_manifest.json` (`concept_id`, `modality: "debug"`, `level`, `<theory_file>`) against all 4 criteria + `no_solution_spoiler`, `no_implementation_recipe`, `runnable_offline_tests`, and **`debug_symptom_only`**.
   - Wait reactively for the strict JSON Validator Report and save it to `.ai_kb/tmp/validator_report.json`.
3. Check `approved`:
   - If `approved == true` -> **EXIT LOOP** with `rounds_used = 1` and jump to **Step 4**.
   - If `approved == false` -> proceed to **Round 2 (final round)**.

#### Round 2 (Hard Cap = 2)
1. Send Round 1 feedback (`blocking_issues_es`, `leaked_concepts`, `fix_instructions_for_generator`) to `exercise-generator` via `send_message` (or fresh `invoke_subagent`) to produce a corrected manifest fixing EVERY issue.
2. Overwrite `.ai_kb/tmp/practice_manifest.json` and invoke a fresh `readme-validator` (`Role: "Debug Kata Validator (<target_concept> - R2)"`).
3. Overwrite `.ai_kb/tmp/validator_report.json`.
4. Check Round 2 `approved`:
   - If `approved == true` -> **EXIT LOOP** with `rounds_used = 2` and proceed to **Step 4**.
   - If `approved == false` -> **HARD STOP (NEVER MATERIALIZE UNAPPROVED KATA):** explain transparently in Spanish which gate failed after 2 rounds and suggest next steps.

### 4. Deterministic Create-Only Materialization
Run:
```bash
python3 scripts/scaffold_practice.py \
  --manifest .ai_kb/tmp/practice_manifest.json \
  --validator-report .ai_kb/tmp/validator_report.json \
  --rounds <1|2> \
  --json
```
Verify `ok == true` and capture `relative_dir` and `files_created`. If rejected, report `error_es` transparently in Spanish without attempting any workaround.

### 5. Sandbox Red-Phase Verification (Read-Only)
- Run the kata's `test_command` once inside `<relative_dir>` via `run_command` (`BypassSandbox: false`, strictly read-only) to verify:
  1. The broken starter compiles/parses cleanly (no accidental syntax error unless intentional and documented), AND
  2. The automated tests genuinely **FAIL**, reproducing the exact symptom described in `README.md`.
- If the test harness passes unexpectedly or has an unintended tooling error, notify the student honestly in Spanish rather than editing `practica/`.

### 6. Present the Debug Kata to the Student (Spanish)
Report concisely in Spanish (professor tone, **without spoiling the bug!**):
- Clickable `file://` link to `<relative_dir>/README.md` and list of created files.
- Confirmation of the independent audit (`Rondas: <1|2>/2`, `0 conceptos fugados`, `solo-síntoma verificado`, `0 comentarios delatores`).
- Exact offline command to reproduce the failure inside `<relative_dir>`.
- Reminder that they can inspect and fix the code in `practica/`, ask for `/hint` if stuck, and run `/review-work` once all tests pass without altering the tests.
