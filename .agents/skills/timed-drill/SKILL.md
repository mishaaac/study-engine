---
name: timed-drill
description: >-
  Verify gradual interview-drill eligibility via scripts/timed_drill.py, select
  target concepts strictly within unlocked_concepts, generate a no-hint timed
  challenge through the 2-round exercise-generator <-> readme-validator loop
  plus scripts/check_concept_bounds.py, materialize create-only into
  practica/05-timed-drills/ via scripts/scaffold_practice.py, and start the
  deterministic offline UTC clock. Use when the user invokes /timed-drill.
---

# Timed Interview Drill Skill (`/timed-drill`)

Orchestrate a realistic, offline **interview-style timed coding drill** inside `practica/05-timed-drills/`, strictly unlocked by deterministic mastery milestones, constrained exclusively to `unlocked_concepts`, free of pre-built hints, and backed by an offline UTC clock evaluated in `/review-work`.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, eligibility feedback, `README.md`, clock notices, and instructions must be in **Spanish** (warm, motivating professor + technical interviewer tone).
- **Deterministic eligibility gate (NEVER bypass):**
  - Always check `python3 scripts/timed_drill.py status --json` first.
  - **Early `basic` is locked:** If `eligibility.eligible == false`, explain clearly in Spanish what is still missing (`eligibility.missing_requirements_es`) and STOP without generating any challenge.
  - **Gradual tiers:**
    - `basic` avanzado (`>= 75%` `basic` mastered + control de flujo, colecciones y funciones en `unlocked_concepts`): *Warm-up Sprint* opcional (**15 min**, lógica limpia y casos borde).
    - `intermediate`: *Interview Drill* (**20–30 min**, por defecto 25 min; integrador con estructuras de datos, errores y código idiomático, **cero stubs de ayuda**).
    - `advanced`: *Live Coding / Assessment* (**30–45 min**, por defecto 40 min; diseño, concurrencia/optimización y justificación breve de complejidad temporal/espacial, **cero stubs de ayuda**).
- **Single active clock lock:** Never start a second timed drill while `active_drill` has `status == "active"`. Guide the student to evaluate it via `/review-work` or mark it abandoned explicitly first (`python3 scripts/timed_drill.py finish --id <id> --abandoned true --json`).
- **Strict `unlocked_concepts` only:** Every concept in `target_concepts` (and the entire `README.md`, config, starter, and tests) MUST stay 100 % inside `unlocked_concepts`. NEVER include an unmastered `active_concept`.
- **Zero hints in the problem statement:** `README.md` MUST contain zero hint/tip sections (`timed_drill_no_hints: true`) and zero implementation recipes (`no_implementation_recipe: true`).
- **Preserve anti-cheat guardrails:**
  - **NEVER** use `write_file`, `edit_file`, or shell redirection targeting `practica/` or `libros_raw/`.
  - Stage temporary JSON manifests strictly inside git-ignored `.ai_kb/tmp/`.
  - Materialize exclusively via create-only `scripts/scaffold_practice.py` (which auto-creates `practica/05-timed-drills/` safely on first use).

## Steps

### 1. Check Eligibility & Active Clock (Deterministic)
1. Read `track.yaml`, `state/progreso.json`, `.ai_kb/syllabus.json`, and `state/error_patterns.json` (if present).
2. Run:
   ```bash
   python3 scripts/timed_drill.py status --json
   ```
3. Inspect `eligibility` and `active_drill`:
   - If `eligibility.eligible == false`:
     - Present a concise, encouraging Spanish explanation listing every item in `eligibility.missing_requirements_es`, showing current basic mastery (`basic_mastered`/`basic_total`, `basic_pct`%) and pillar status (`control_flow`, `collections`, `functions`).
     - Suggest continuing with `/next-lesson` or `/create-practice` and STOP.
   - If `active_drill` is not `null`:
     - Inform the student in Spanish of their currently active drill (`active_drill.id`, `active_drill.path`, `active_drill.started_at`, `active_drill.time_limit_minutes`).
     - Ask whether they want to evaluate it with `/review-work <active_drill.path>` or abandon it first (`python3 scripts/timed_drill.py finish --id "<active_drill.id>" --abandoned true --json`). Do NOT start a second clock while one is active.

### 2. Select Target Concepts & Time Limit
1. Determine `target_concepts` (strictly a non-empty subset of `state/progreso.json["unlocked_concepts"]`):
   - Default to `recommendation.suggested_concepts` (2–3 unlocked concepts prioritizing active anti-patterns and current-level mastery).
   - If the student requested specific concept(s), verify EVERY requested concept is in `unlocked_concepts`; reject any unmastered concept transparently in Spanish.
   - Choose `primary_concept = target_concepts[0]` as the manifest's `concept_id`.
2. Determine `time_limit_minutes` strictly within `[eligibility.min_minutes, eligibility.max_minutes]`:
   - Default to `eligibility.default_time_limit_minutes` (`15` for `warmup_sprint`, `25` for `interview_drill`, `40` for `live_coding`), or accept a student-specified duration inside the tier's allowed range (`20–30` in `intermediate`, `30–45` in `advanced`).

### 3. Query Next Available Folder Slot (Read-Only)
Run:
```bash
python3 scripts/scaffold_practice.py --next-slot --modality timed_drill --json
```
Note `next_prefix`, `target_subdir` (`"05-timed-drills"`), and `existing_folders`.

### 4. Generator `<->` Validator Loop (Strict Max 2 Rounds)

#### Round 1
1. Invoke `exercise-generator` via `invoke_subagent`:
   - `TypeName`: `"exercise-generator"`
   - `Role`: `"Timed Drill Generator (<tier> - R1)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Pass exact structured context:
     - `modality`: `"timed_drill"`
     - `tier`: `<eligibility.tier>` (`warmup_sprint` | `interview_drill` | `live_coding`)
     - `level`: `<eligibility.current_level>`
     - `time_limit_minutes`: `<time_limit_minutes>`
     - `concept_id`: `<primary_concept>`
     - `target_concepts`: `<target_concepts>` (strict subset of `unlocked_concepts`)
     - `unlocked_concepts`: `<unlocked_concepts>` (strict ceiling — DO NOT include unmastered `active_concept`)
     - `target_subdir`: `"05-timed-drills"`
     - `next_prefix`: `<next_prefix>`
     - `existing_folders`: `<existing_folders>`
     - `technology`, `technology_slug`, `target_version`
     - `error_patterns_path`: `"state/error_patterns.json"` (if present)
     - Explicit rules: **ZERO hints/tips sections in `README.md`**, `no_implementation_recipe: true`, **ZERO `role: "starter"` stubs in `intermediate` and `advanced`**, realistic interview problem calibrated to `<tier>`, and in `live_coding` require a brief time/space complexity justification.
     - `round`: `1`
   - Wait reactively for the strict JSON Practice Manifest and save it to `.ai_kb/tmp/practice_manifest.json` using `write_file`.
2. Run the 0-token deterministic pre-check:
   ```bash
   python3 scripts/check_concept_bounds.py manifest --manifest .ai_kb/tmp/practice_manifest.json --json
   ```
   Pass any reported `readme_issues` or `concept_violations` to `readme-validator`.
3. Invoke `readme-validator` via `invoke_subagent` (clean independent context!):
   - `TypeName`: `"readme-validator"`
   - `Role`: `"Timed Drill Validator (<tier> - R1)"`
   - `Workspace`: `"inherit"`
   - `Prompt`: Audit `.ai_kb/tmp/practice_manifest.json` (`modality: "timed_drill"`, `tier`, `level`, `target_concepts`) verifying strict `unlocked_concepts`-only whitelist, `target_subdir == "05-timed-drills"`, zero starter stubs in `intermediate`/`advanced`, `no_solution_spoiler`, `no_implementation_recipe`, `runnable_offline_tests`, and **`timed_drill_no_hints: true`**.
   - Wait reactively for the strict JSON Validator Report and save it to `.ai_kb/tmp/validator_report.json`.
4. Check `approved`:
   - If `approved == true` -> **EXIT LOOP** with `rounds_used = 1` and jump to **Step 5**.
   - If `approved == false` -> proceed to **Round 2 (final round)**.

#### Round 2 (Hard Cap = 2)
1. Send Round 1 feedback (`blocking_issues_es`, `leaked_concepts`, `fix_instructions_for_generator`) to `exercise-generator` to produce a corrected manifest fixing EVERY issue.
2. Overwrite `.ai_kb/tmp/practice_manifest.json`, re-run `scripts/check_concept_bounds.py manifest`, and invoke a fresh `readme-validator` (`Role: "Timed Drill Validator (<tier> - R2)"`).
3. Overwrite `.ai_kb/tmp/validator_report.json`.
4. Check Round 2 `approved`:
   - If `approved == true` -> **EXIT LOOP** with `rounds_used = 2` and proceed to **Step 5**.
   - If `approved == false` -> **HARD STOP (NEVER EXCEED 2 ROUNDS, NEVER MATERIALIZE UNAPPROVED DRILL):** explain transparently in Spanish which gate failed and stop cleanly.

### 5. Deterministic Create-Only Materialization
Run:
```bash
python3 scripts/scaffold_practice.py \
  --manifest .ai_kb/tmp/practice_manifest.json \
  --validator-report .ai_kb/tmp/validator_report.json \
  --rounds <1|2> \
  --json
```
Verify `ok == true` and note `relative_dir` (`practica/05-timed-drills/NN-slug`) and `files_created`. If rejected, report `error_es` transparently in Spanish without workarounds.

### 6. Start Deterministic Offline Clock
Immediately after materialization succeeds, start the UTC clock:
```bash
python3 scripts/timed_drill.py start \
  --path "<relative_dir>" \
  --concepts "<comma_separated_target_concepts>" \
  --title-es "<title_es>" \
  --minutes <time_limit_minutes> \
  --json
```
Verify `ok == true` and capture `drill.id`, `drill.started_at`, `drill.time_limit_minutes`, and `tier_label_es`.

### 7. Present the Timed Drill to the Student (Spanish)
Deliver a crisp, motivating briefing in **Spanish** (without any solution hints):
- **Reto cronometrado iniciado:** Tier (`Warm-up Sprint` / `Interview Drill` / `Live Coding`), `drill.id` y enlace clicable `file://` a `<relative_dir>/README.md` (+ lista de archivos creados).
- **Reloj offline activo:**
  - Hora de inicio UTC: `drill.started_at`
  - Tiempo límite: `drill.time_limit_minutes` minutos
  - Conceptos evaluados (100 % dentro de `unlocked_concepts`): lista exacta de `target_concepts`.
- **Cómo probar localmente:** comando exacto offline de tests dentro de `<relative_dir>` (y en `live_coding`, recordatorio de escribir sus propios tests y una nota breve de complejidad temporal/espacial).
- **Reglas de simulación:** no hay pistas previas en el enunciado; si necesitas `/hint`, quedará registrado en la evaluación de entrevista (sin penalizar tus conceptos ya dominados).
- **Cómo entregar:** cuando termines, ejecuta **`/review-work <relative_dir>`** para detener el reloj, correr los tests en Sandbox, recibir tu evaluación (`on_time` / `overtime` / `incomplete`) y responder 1 pregunta breve sobre complejidad Big-O o trade-offs.
