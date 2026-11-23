---
name: doctor
description: >-
  Diagnose the Study Engine environment and Phase 0 foundations by running
  scripts/doctor.py and cross-checking live Antigravity CLI session state
  (Context7 MCP, terminal sandbox, security guard hook, and target language
  runtime). Use when the user invokes /doctor or asks to verify setup health.
---

# Doctor Skill (`/doctor`)

Run deterministic environment and repository checks and present a clear,
actionable report to the student in **Spanish** (professor tone).

## Steps

1. **Execute the diagnostic script:**
   - Run `python3 scripts/doctor.py` from the repository root using `run_command`.
   - Do not modify files in `practica/` or `libros_raw/` during diagnosis.

2. **Cross-check live Antigravity session context:**
   - Because `scripts/doctor.py` runs inside the terminal sandbox, global files
     such as `~/.gemini/config/mcp_config.json` may not be visible to the script.
   - Check directly within the current `agy` session whether:
     - Context7 MCP tools (e.g., `resolve-library-id`, `query-docs` / `get-library-docs`)
       or the `context7-cli` skill are available in your active toolset/skills.
     - The terminal sandbox is active for command execution.
   - Reconcile any `WARN` reported by `scripts/doctor.py` for Context7 MCP with
     what you observe live in the session so the student gets an accurate status.

3. **Report results in Spanish:**
   - Summarize every check clearly (estructura, `.gitignore`, hook anti-trampa
     `.agents/hooks.json` + `scripts/guard_workspace.py`, Antigravity CLI,
     Context7 MCP, Sandbox, Python y runtime de `track.yaml`).
   - For every `WARN` or `FAIL`, provide concrete, copy-pasteable next steps in
     Spanish.
   - If `track.yaml` is still an empty template, remind the student to run `/init-engine`.
