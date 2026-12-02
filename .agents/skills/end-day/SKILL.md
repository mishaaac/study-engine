---
name: end-day
description: >-
  Close the daily study session by persisting a Spanish summary and next step
  via scripts/update_mastery.py close-day, synchronizing vault/00-Dashboard.md,
  regenerating vault/00-Mapa-Ruta.canvas (when syllabus.json exists), and
  printing the deterministic terminal DNI progress card via
  scripts/render_card.py --sync-dashboard. Use when the user invokes /end-day.
---

# End Day Skill (`/end-day`)

Close the student's daily study session with an encouraging summary in **Spanish**, synchronize their Obsidian dashboard (`vault/00-Dashboard.md`) and visual roadmap (`vault/00-Mapa-Ruta.canvas`), and display the deterministic terminal **DNI de progreso** matching `state/progreso.json` and `state/error_patterns.json` 1:1.

## Non-Negotiable Rules
- **Spanish for the student:** Summary, next step, DNI card, Dashboard, and closing encouragement must be in **Spanish** (warm professor tone).
- **Single source of truth:** Never invent, estimate, or round progress numbers manually. Always persist via `scripts/update_mastery.py close-day`, render via `scripts/render_card.py --sync-dashboard`, and refresh the canvas via `scripts/build_canvas.py`.
- **Exact parity:** Present the **exact** DNI card emitted by `scripts/render_card.py --sync-dashboard` verbatim in a fenced `text` code block so terminal output, `vault/00-Dashboard.md`, `vault/00-Mapa-Ruta.canvas`, `state/progreso.json`, and `state/error_patterns.json` match 100%.
- **Strict workspace boundaries:** Never touch `libros_raw/` or `practica/`.

## Steps

### 1. Inspect Current Day State
1. Read `track.yaml`, `state/progreso.json`, `state/error_patterns.json` (if present), and `.ai_kb/syllabus.json` (if present).
   - If `state/progreso.json` does not exist yet, initialize it cleanly first:
     ```bash
     python3 scripts/update_mastery.py init --if-missing --json
     ```
2. Review what happened in today's session:
   - `daily_session.concepts_practiced`
   - `daily_session.concepts_mastered_today`
   - `daily_session.exercises_completed_today`
   - `active_concept` and its status (`written_quiz_passed`, `exercises_passed`, `senior_review_passed`, `feynman_passed`, `mastery_score`)
   - `streak`, `current_level`, due SRS reviews, and active anti-patterns.
   - Run `python3 scripts/timed_drill.py recommend --json` (read-only) to check if `/timed-drill` is recommended (`recommendation.should_suggest == true` or `reason_code == "active_drill_in_progress"`). Ignore silently when locked in early `basic` (`reason_code == "locked_early_basic"`).

### 2. Compose Concise Spanish Summary & Next Step
Draft two brief, concrete Spanish strings grounded strictly in verified session progress:
- `summary_es` (1–2 crisp sentences): What the student actually studied, practiced, debugged, or mastered today (or an honest note if today was only setup/planning).
- `next_step_es` (1 concrete actionable sentence): Exact command and focus for the next session (e.g., `"Ejecuta /feynman para cerrar el bloque básico y subir a intermediate."` or `"Ejecuta /next-lesson para avanzar al siguiente concepto del plan."`).

### 3. Persist Day Closure Deterministically
Run:
```bash
python3 scripts/update_mastery.py close-day \
  --summary-es "<summary_es>" \
  --next-step-es "<next_step_es>" \
  --json
```
Verify `ok == true`.

### 4. Synchronize Rewards, `vault/00-Dashboard.md`, `vault/00-Mapa-Ruta.canvas` & Render Terminal DNI Card
1. Synchronize Labyrinth rewards deterministically so DNI and Dashboard match `state/rewards.json` 1:1:
   ```bash
   python3 scripts/rewards.py sync --json
   ```
2. Run:
   ```bash
   python3 scripts/render_card.py --sync-dashboard
   ```
   Capture the **exact** terminal DNI card printed to stdout.
3. If `.ai_kb/syllabus.json` exists, regenerate the Obsidian visual roadmap:
   ```bash
   python3 scripts/build_canvas.py --json
   ```

### 5. Present Closing Report to the Student (Spanish)
1. Display the **exact** DNI card output verbatim inside a fenced `text` block (do not reformat, re-wrap, or alter any number or border).
2. Add a concise, warm Spanish closing note with:
   - Clickable `file://` link to `vault/00-Dashboard.md` (and `vault/00-Mapa-Ruta.canvas` and `infografias/index.html` when generated) using the repository's actual absolute path.
   - Brief highlight if any Labyrinth cards, Boss Fights, Secret Rooms, or Level Dossiers are ready to claim via `/labyrinth`.
   - If `timed_drill.py recommend` returned `should_suggest == true` (or `reason_code == "active_drill_in_progress"`), include `recommendation.message_es` concisely (never mention `/timed-drill` while locked in early `basic`).
   - Quick reminder of the exact `next_step_es` for tomorrow.
