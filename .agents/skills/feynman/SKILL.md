---
name: feynman
description: >-
  Administer an interactive Feynman Technique comprehension check (compatible
  with /voice spoken input) when closing a syllabus module or qualifying for a
  level-up (basic -> intermediate -> advanced), deterministically persisting
  feynman_passed and automatic level-up via scripts/update_mastery.py
  record-feynman and synchronizing vault/00-Mapa-Ruta.canvas. Use when the user
  invokes /feynman.
---

# Feynman Technique Test Skill (`/feynman`)

Verify deep, intuitive mastery when closing a syllabus module or qualifying for a level upgrade (`basic -> intermediate` or `intermediate -> advanced`) by asking the student to **teach the concepts back in simple Spanish** — fully compatible with both typed answers and Antigravity CLI's **`/voice`** mode.

## Non-Negotiable Rules
- **Spanish for the student:** All prompts, Socratic counter-examples, evaluation feedback, and celebrations must be in **Spanish** (warm, encouraging professor tone).
- **`/voice` friendly evaluation:** Explicitly invite the student to answer by typing or by using **`/voice`** to explain out loud. When evaluating spoken transcripts, judge **mental model accuracy, clarity, analogies, and trade-offs** — **NEVER** penalize oral filler words, punctuation, or minor speech-to-text transcription artifacts.
- **Zero concept leakage:** Every question and counter-example MUST stay strictly inside the target mastered concepts and `unlocked_concepts`. Never test concepts the student has not mastered yet.
- **Deterministic persistence only:** Never hand-edit `state/progreso.json`. Always record pass/fail via `python3 scripts/update_mastery.py record-feynman`.
- **Strict workspace boundaries:** Never modify `practica/` or `libros_raw/`.

## Steps

### 1. Inspect Readiness & Determine Target Scope
1. Read `track.yaml`, `.ai_kb/syllabus.json`, and `state/progreso.json`.
   - If `state/progreso.json` has no `mastered` concepts yet, explain warmly in Spanish that `/feynman` unlocks once they master at least one concept or complete a module, and suggest `/next-lesson` or `/create-practice`. Stop.
2. Run deterministic check:
   ```bash
   python3 scripts/update_mastery.py recalculate --json
   ```
   Inspect `level_progress`:
   - `feynman_required_for_levelup` (`true` when the student already hit `>= 85%` mastery + required project for their current level and only needs Feynman to level up!)
   - `feynman_pending_modules` (modules where 100% of concepts are `mastered` and at least one lacks `feynman_passed: true`)
   - `levels[current_level]` (`mastered`, `total`, `feynman_passed`, `feynman_pct`)
3. Resolve the evaluation scope:
   - If the student passed an explicit target (e.g., `/feynman mod-01-fundamentos`, `/feynman basic`, or `/feynman slices-basico`): validate that target scope has at least 1 `mastered` concept.
   - Otherwise pick automatically in priority order:
     1. If `feynman_required_for_levelup == true`: target `--level <current_level>` (batch-evaluating the mastered concepts of the closing level!).
     2. Else if `feynman_pending_modules` is non-empty: target `--module <first_pending_module.module_id>`.
     3. Else: list mastered concepts/modules lacking `feynman_passed` and ask briefly in Spanish which scope they want to validate.
4. Read the relevant `.ai_kb/conceptos/<id>.md` sheets for the target concepts (never read raw `libros_raw/`).

### 2. Deliver the Feynman Challenge (Spanish + `/voice` Prompt)
Present a friendly, structured Feynman prompt in **Spanish**:
- State clearly which module or level block is being validated and list the exact concepts included.
- Remind them explicitly: *"Puedes responder escribiendo aquí o usar `/voice` para explicarlo en voz alta como si se lo enseñaras a alguien que está empezando hoy."*
- Ask for **2 concise parts first** (keep it human and conversational, not an intimidating exam):
  1. **Explícalo simple (sin jerga innecesaria):** ¿Qué problema resuelven estos conceptos y cómo funcionan en tus propias palabras?
  2. **Conexión y analogía práctica:** ¿Cómo se conectan entre sí en un ejemplo o analogía cotidiana/real?
- Wait for the student's response.

### 3. Socratic Counter-Example Probe (1 Short Round)
Once the student responds:
- Acknowledge what they explained accurately and clearly (ignoring any `/voice` transcription typos).
- Pose **2 focused Socratic "¿Qué pasaría si...?" / edge-case questions** targeting subtle pitfalls or trade-offs from `.ai_kb/conceptos/<id>.md` (strictly within `unlocked_concepts`).
- Wait for their follow-up response.

### 4. Evaluate Understanding & Persist Deterministically
Apply a fair, authentic Feynman rubric:
- **Passed (`--passed true`):** The student explains the core mental models accurately in their own words, connects concepts coherently, and resolves the edge-case probes with no major conceptual misconception remaining (minor imprecisions clarified cleanly do NOT fail the test).
- **Not yet passed (`--passed false`):** A core mental model is inverted or critical misconceptions remain. Gently explain the exact gap with a vivid analogy and point to the specific note(s) in `vault/01-Bloques-Teoricos/` to review before retrying `/feynman`.

Record the result deterministically using the matching scope flag (`--level`, `--module`, or `--concepts`):
```bash
# By level (marks all mastered concepts of that level in one batch):
python3 scripts/update_mastery.py record-feynman \
  --level "<basic|intermediate|advanced>" \
  --passed <true|false> \
  --json

# OR by module:
python3 scripts/update_mastery.py record-feynman \
  --module "<module_id>" \
  --passed <true|false> \
  --json

# OR by specific mastered concepts:
python3 scripts/update_mastery.py record-feynman \
  --concepts "<cid1,cid2>" \
  --passed <true|false> \
  --json
```
Verify `ok == true`.

### 5. Synchronize Visual Map, Rewards & Report Outcome (Spanish)
1. If `.ai_kb/syllabus.json` exists, synchronize the Obsidian visual roadmap:
   ```bash
   python3 scripts/build_canvas.py --json
   ```
2. Synchronize Labyrinth rewards deterministically:
   ```bash
   python3 scripts/rewards.py sync --json
   ```
3. Report concisely in **Spanish**:
   - Resumen de fortalezas en su explicación y cualquier matiz afinado.
   - Conceptos actualizados con `feynman_passed: true` (`updated_concepts`).
   - **Si `leveled_up == true`:** Celebrar explícitamente el ascenso automático de nivel (`previous_level` -> `current_level`), anunciar que se desbloquearon el **Dossier Visual de Nivel** y la **Simulación de Entrevista Técnica** (5 preguntas de criterio real) en **`/labyrinth`**, y mostrar el nuevo horizonte!
   - Si `rewards.py sync` reporta nuevos Boss Fights o Salas Secretas en `deltas`, mencionarlos brevemente.
   - Confirmación de que `vault/00-Mapa-Ruta.canvas` quedó actualizado y sugerencia de siguiente paso (`/labyrinth`, `/next-lesson` o `/end-day`).
