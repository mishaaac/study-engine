---
name: hint
description: >-
  Deliver graduated pedagogical hints in 3 levels (Level 1 conceptual, Level 2
  structural direction without solved code, Level 3 strong guidance without a
  complete solution), deterministically recording max_hint_level_used in
  state/progreso.json via scripts/update_mastery.py record-hint with exact
  mastery_score (100/85/70) and SM-2 SRS interval impact. Use when the user
  invokes /hint or asks for a graduated hint on their active practice.
---

# Graduated Hint Skill (`/hint`)

Guide the student when stuck on a coding practice or debug kata using **3 strictly calibrated hint levels** in **Spanish (warm professor tone)**, recording hint usage deterministically in `state/progreso.json` along with its exact impact on `mastery_score` and SM-2 spaced repetition (`scripts/srs.py`).

## Non-Negotiable Rules
- **Spanish for the student:** All hints, Socratic questions, impact notices, and explanations must be in **Spanish** (preserving standard English programming terms where translating introduces ambiguity).
- **NEVER solve the exercise or edit `practica/`:**
  - Never write or paste the complete working solution — not even at Level 3.
  - Never modify, format, or create files inside `practica/` or `libros_raw/`.
- **Zero concept leakage:** Every hint MUST rely strictly on `active_concept + unlocked_concepts` from `state/progreso.json`. Never suggest language features the student has not unlocked yet.
- **Deterministic state persistence only:** Never hand-edit `state/progreso.json`. Always record hints via `python3 scripts/update_mastery.py record-hint`.

## The 3 Graduated Hint Levels (Strict Contract)

| Level | Pedagogical Scope | Mastery Impact | SRS Impact |
| :---: | :--- | :---: | :--- |
| **1** | **Conceptual / Socrático:** Recuerda el modelo mental, una pregunta guía o la propiedad clave del concepto activo. **Cero pseudocódigo, cero estructura de solución.** | **100** (sin penalización) | Sin penalización |
| **2** | **Dirección estructural (sin código resuelto):** Señala el área del problema (caso borde faltante, invariante roto, responsabilidad o frontera de datos a revisar) y por dónde empezar a razonar, **sin entregar código resuelto ni receta paso a paso copiable.** | **85** (si domina el tema) | Calidad SM-2 moderada (`q=3`) |
| **3** | **Orientación fuerte (sin solución completa):** Explica paso a paso el razonamiento necesario y puede mostrar un **mini-ejemplo análogo en otro dominio** (o acotar la condición/zona exacta en un `/debug-kata`), **pero JAMÁS entrega la solución completa lista para copiar y pegar.** | **70** (si domina el tema) | **`interval_days = 1` forzado** (repaso mañana vía `scripts/srs.py`) |

## Steps

### 1. Inspect Current Context (Strictly Read-Only)
1. Read `state/progreso.json` and `.ai_kb/syllabus.json`.
   - Also run `python3 scripts/timed_drill.py status --json` (read-only) to check whether there is an `active_drill` inside `practica/05-timed-drills/`.
   - Determine whether the student is asking for a hint on the **`active_drill`** (e.g., they referenced a path inside `practica/05-timed-drills/`, or an `active_drill` is currently running and they did not name another concept/path) versus a **regular practice** (`active_concept` or explicitly named started concept).
   - If neither an `active_drill` nor a started concept exists, tell the student in Spanish to run `/next-lesson` first and stop.
2. Note:
   - For a regular practice: `concept_id`, `current_max = concepts[concept_id].max_hint_level_used` (`0..3`), `unlocked_concepts`, and `current_level`.
   - For an active timed drill: `active_drill.id`, `active_drill.path`, `active_drill.target_concepts`, `current_max = active_drill.max_hint_level_used`, and `unlocked_concepts` (strict concept ceiling — NEVER leak concepts outside `unlocked_concepts`).
3. Read `.ai_kb/conceptos/<concept_id>.md` (or target concept sheets) and (strictly read-only!) read the student's current exercise `README.md`, implementation files, and test output/files inside `practica/` so your hint addresses their actual attempt rather than generic advice.

### 2. Determine Requested Hint Level & Confirm Impact Transparently
- If the student specified a level explicitly (e.g., `/hint 1`, `/hint 2`, `/hint 3`): use that level (`1`, `2`, or `3`).
- If the student did not specify a level:
  - Suggest the next progressive level: `suggested_level = min(3, current_max + 1)`.
  - **Transparency rule:**
    - If working on an **active timed drill**: inform them transparently that using `/hint` increments `hints_used` on the active drill for the interview review (without penalizing `mastery_score` of already-mastered concepts).
    - If working on a **regular practice** and `suggested_level == 1`: proceed directly (zero mastery/SRS penalty).
    - If working on a **regular practice** and `suggested_level == 2` or `3` (and the student did not explicitly ask for that level): briefly inform them in Spanish of the exact impact (`Nivel 2 -> mastery máximo 85%`; `Nivel 3 -> mastery máximo 70% + repaso SRS forzado mañana`) and ask them to confirm (or offer to stay at a lower level).

### 3. Record Hint Deterministically
Once the level (`1`, `2`, or `3`) is confirmed:
- **If targeting an active timed drill (`practica/05-timed-drills/`):**
  ```bash
  python3 scripts/timed_drill.py record-hint \
    --id "<active_drill.id>" \
    --level <1|2|3> \
    --json
  ```
  Verify `ok == true` and capture `hints_used` and `max_hint_level_used` (do NOT run `update_mastery.py record-hint` so already-mastered concepts' `mastery_score` and compiled cards remain intact).
- **Otherwise (regular practice or debug kata):**
  ```bash
  python3 scripts/update_mastery.py record-hint \
    --concept "<concept_id>" \
    --level <1|2|3> \
    --json
  ```
  Verify `ok == true` and capture `max_hint_level_used`, `projected_mastery_score` (`100`, `85`, or `70`), `srs_shortened` (`true` when `level == 3`), `previous_interval_days`, and `srs.next_review_date`.

### 4. Deliver the Calibrated Spanish Hint
Present a concise, warm, encouraging response in **Spanish**:
1. **Nivel de pista entregado (`Nivel 1/2/3`)** and **impacto registrado** (`max_hint_level_used`, `mastery` proyectado y, si es Nivel 3, confirmación de que `scripts/srs.py` acortó el intervalo a `1` día para repasar mañana).
2. **La pista calibrada** strictly obeying the level's boundaries (and zero concept leakage).
3. **Siguiente paso:** Invite the student to test their hypothesis locally, run the offline test command, and invoke `/review-work` once tests are green (or ask for the next hint level only if truly blocked).
