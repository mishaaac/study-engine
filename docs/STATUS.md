# Study Engine — Estado Actual

- **Última actualización:** 2026-11-22
- **Fase actual:** **Fase 0** completada -> Lista para iniciar **Fase 1**
- **Último hito cerrado:** **Fase 0 — Cimientos, seguridad y arranque** (`AGENTS.md`, `.agents/hooks.json` + `scripts/guard_workspace.py`, `.gitignore`, `track.yaml` plantilla vacía, carpetas base, `/init-engine`, `/doctor` y `scripts/doctor.py`). Prueba de fuego completa superada: hook `workspace-guard` bloqueando `practica/` y `libros_raw/`, `/init-engine` probado en copia temporal, Context7 MCP activo en vivo y `/doctor` en verde.
- **Decisiones vigentes clave:**
  - Plantilla replicable por tecnología (cero CLI/TUI propia; Antigravity CLI + scripts Python + Markdown).
  - Español para el alumno, inglés para archivos técnicos/skills/esquemas.
  - Arranque siempre en `basic` y lista blanca estricta `unlocked_concepts`.
  - Bloqueo físico anti-trampa mediante `PreToolUse` hook (`.agents/hooks.json` + `scripts/guard_workspace.py`).
- **Siguiente paso exacto:** Planificar e implementar la **Fase 1 — Ingesta de libros + Context7 + `.ai_kb/`** (`scripts/check_books_format.py`, `.agents/agents/chapter-extractor.md` y `.agents/skills/ingest-books/SKILL.md`) y pasar su prueba de fuego con 2 capítulos reales en `libros_raw/`.
- **Bloqueos / pendientes:** Ninguno (listo para `git commit` de cierre de Fase 0).
