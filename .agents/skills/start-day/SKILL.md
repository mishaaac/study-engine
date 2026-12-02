---
name: start-day
description: >-
  Run the read-only deterministic daily briefing via scripts/daily_briefing.py,
  present a clean Spanish session overview (last activity, progress & streak,
  priority vs non-blocking SRS triage, open practices and active timed drills,
  multi-book delta expansions, Labyrinth rewards, proactive timed-drill notice,
  and a single recommended next command), and optionally administer a
  boundary-audited SRS warmup. Use when the user invokes /start-day.
---

# Start Day Skill (`/start-day`)

Open the student's daily study session with a clean, scannable, deterministic briefing in **Spanish** — the counterpart to `/end-day` — without duplicating the `SessionStart` SRS hook notice and with minimal token overhead.

## Non-Negotiable Rules
- **Spanish for the student:** All conversation, briefing presentation, SRS warmup questions, and guidance must be in **Spanish** (warm, concise professor tone).
- **Single deterministic source of truth (0 manual counting):** Always run `python3 scripts/daily_briefing.py` and display its terminal briefing verbatim inside a fenced `text` block. Never estimate progress, streaks, SRS counts, or next steps manually.
- **Strictly read-only briefing:** `scripts/daily_briefing.py` never writes to disk and works safely on brand-new tracks and legacy v1.0 repos (even without `state/progreso.json`, `state/rewards.json`, or `.ai_kb/syllabus.json`). Never touch `libros_raw/` or `practica/`.
- **Clean compatibility with `SessionStart` hook (`scripts/srs.py session-hook`):** Do **not** repeat or duplicate the `SessionStart` SRS reminder as a second wall of text; `/start-day` already consolidates due SRS reviews and their priority inside Section 3 of the briefing.
- **Mandatory Block 1 concept-boundary audit for SRS warmups:** If the student accepts an SRS warmup, NEVER draft questions from memory or outside `unlocked_concepts`. Read `state/progreso.json` (`unlocked_concepts`) AND the real theory note(s) in `vault/01-Bloques-Teoricos/`, stage the draft in `.ai_kb/tmp/quiz_draft.md`, validate with `python3 scripts/check_concept_bounds.py quiz`, and audit with `quiz-validator`.

## Steps

### 1. Generate the Deterministic Daily Briefing (Read-Only)
1. Run:
   ```bash
   python3 scripts/daily_briefing.py
   ```
   Capture the **exact** terminal briefing emitted to stdout.
2. If you need structured paths or `theory_file` metadata (for example, to link an open practice or run an SRS warmup), you may also inspect:
   ```bash
   python3 scripts/daily_briefing.py --json
   ```

### 2. Present the Clean Briefing to the Student (Spanish)
1. Show the exact output of `scripts/daily_briefing.py` verbatim inside a fenced `text` code block (do not reformat numbers, priorities, or commands).
2. Add a concise Spanish closing line (2–3 lines max) with:
   - Clickable `file://` links to `vault/00-Dashboard.md` (when present) and to any open practice folder in `practica/` reported by Section 4.
   - **If there are due SRS reviews (`due_count > 0`):** explicitly offer a clear, non-blocking choice:
     - Hacer un **calentamiento rápido SRS (2 min)** (1–2 micro-preguntas conceptuales empezando por los marcados `[PRIORITARIO]`), **o**
     - **Saltarlo** e ir directo al comando recomendado (`recommended_next_step.command`).
   - **If there are NO due SRS reviews (`due_count == 0`):** invite the student directly to run `recommended_next_step.command`.

### 3. Optional Quick SRS Warmup (Only if the Student Accepts)
If the student chooses to do the quick SRS warmup:
1. Select 1–2 due concepts (starting with `[PRIORITARIO]` items, or the most overdue item).
2. Read `unlocked_concepts` in `state/progreso.json` **and** read the real theory note(s) in `vault/01-Bloques-Teoricos/` for the selected concept(s) (`theory_file` from `daily_briefing.py --json` or `scripts/srs.py due --json`).
3. Draft 1–2 short, high-signal Spanish conceptual questions strictly anchored to `unlocked_concepts` and the actual content of those notes, save them to `.ai_kb/tmp/quiz_draft.md`, and validate deterministically:
   ```bash
   python3 scripts/check_concept_bounds.py quiz \
     --input .ai_kb/tmp/quiz_draft.md \
     --concept "<concept_id>" \
     --json
   ```
   Rewrite immediately if any `concept_violations` appear.
4. Delegate `.ai_kb/tmp/quiz_draft.md` to the lightweight `quiz-validator` subagent (`invoke_subagent`, `TypeName: "quiz-validator"`, `Role: "Quiz Validator (SRS <concept_id>)"`, `Workspace: "inherit"`, `mode: "srs_review"`, `target_concepts: ["<concept_id>"]`, passing the real `theory_file` path). Apply `fix_instructions` if `approved == false` (max 1 retry).
5. Deliver the validated micro-questions in Spanish and wait for the student's response.
6. After evaluating their response warmly in Spanish, persist the SM-2 update deterministically:
   ```bash
   python3 scripts/srs.py review --concept "<concept_id>" --quality <0..5> --json
   ```
   - If the concept had `mastery_score < 90` and recovered to `95`/`100` (`quality >= 4`), synchronize Labyrinth rewards:
     ```bash
     python3 scripts/rewards.py sync --json
     ```
7. Congratulate the student briefly and point them straight to `recommended_next_step.command` to continue their session.
