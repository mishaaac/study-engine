# Study Engine — Estado Actual

- **Última actualización:** 2026-11-22
- **Fase actual:** **Fase 1** completada -> Lista para iniciar **Fase 2**
- **Último hito cerrado:** **Fase 1 — Ingesta de libros + Context7 + `.ai_kb/`** (`scripts/check_books_format.py`, `.agents/agents/chapter-extractor.md`, `.agents/skills/ingest-books/SKILL.md` y actualización de sección 5 en `AGENTS.md`). Suite unitaria en `/tmp` superada (`9/9 OK`) y prueba de fuego completa superada en copia temporal: `/ingest-books` procesó 2 capítulos reales con `chapter-extractor` (`tools: [read_file]`) sin colgarse, consultó Context7 MCP para erratas de Go `1.27.4`, generó `.ai_kb/syllabus.json` y 11 fichas en `.ai_kb/conceptos/`, y en la segunda ejecución salió al instante con `has_work: false` (0 subagentes, 0 llamadas MCP).
- **Decisiones vigentes clave:**
  - Plantilla replicable por tecnología (cero CLI/TUI propia; Antigravity CLI + scripts Python + Markdown).
  - Español para el alumno, inglés para archivos técnicos/skills/esquemas.
  - Arranque siempre en `basic` y lista blanca estricta `unlocked_concepts`.
  - Bloqueo físico anti-trampa mediante `PreToolUse` hook (`.agents/hooks.json` + `scripts/guard_workspace.py`).
  - Ingesta Map-Reduce estricta (1 capítulo por invocación con `chapter-extractor` de solo lectura usando `tools: [read_file]` en `agy 1.5.14`), SHA-256 determinista en `scripts/check_books_format.py` y consultas Context7 MCP solo para erratas de versión.
- **Siguiente paso exacto:** Planificar e implementar la **Fase 2 — Ciclo diario completo + DNI de progreso (MVP listo para estudiar)** (`state/progreso.json`, `/next-lesson`, `exercise-generator`, `readme-validator`, `/create-practice`, `senior-reviewer`, `/review-work`, `scripts/update_mastery.py`, `scripts/render_card.py` y `/end-day`) y pasar su prueba de fuego con el Capítulo 1.
- **Bloqueos / pendientes:** Ninguno (listo para `git commit` de cierre de Fase 1).
