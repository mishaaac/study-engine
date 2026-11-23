# Study Engine — Estado Actual

- **Última actualización:** 2026-11-22
- **Fase actual:** **Fase 2** completada -> Lista para iniciar **Fase 3**
- **Último hito cerrado:** **Fase 2 — Ciclo diario completo + DNI de progreso (MVP listo para estudiar)** (`state/progreso.json`, `scripts/update_mastery.py`, `scripts/scaffold_practice.py`, `scripts/render_card.py`, `.agents/agents/{exercise-generator,readme-validator,senior-reviewer}.md`, `.agents/skills/{next-lesson,create-practice,review-work,end-day}/SKILL.md` y actualización de secciones 4–5 en `AGENTS.md`). Suite unitaria en `/tmp` superada (`10/10 OK`) y prueba de fuego End-to-End superada en copia temporal (`/tmp/study_engine_p2`): `/next-lesson` generó la nota en Obsidian y validó el test escrito, `/create-practice` aprobó en Ronda `1/2` vía `exercise-generator` `<->` `readme-validator` y materializó con `scripts/scaffold_practice.py`, `/review-work` aprobó con `senior-reviewer` en Sandbox actualizando `state/progreso.json` a `mastered` (`100/100`) y `unlocked_concepts`, y `/end-day` imprimió el DNI exacto sincronizando `vault/00-Dashboard.md`.
- **Decisiones vigentes clave:**
  - Plantilla replicable por tecnología (cero CLI/TUI propia; Antigravity CLI + scripts Python + Markdown).
  - Español para el alumno, inglés para archivos técnicos/skills/esquemas.
  - Arranque siempre en `basic` y lista blanca estricta `unlocked_concepts`.
  - Bloqueo físico anti-trampa mediante `PreToolUse` hook (`.agents/hooks.json` + `scripts/guard_workspace.py`).
  - Ingesta Map-Reduce estricta (1 capítulo por invocación con `chapter-extractor` de solo lectura usando `tools: [read_file]` en `agy 1.5.14`), SHA-256 determinista en `scripts/check_books_format.py` y consultas Context7 MCP solo para erratas de versión.
  - Materialización segura en `practica/` sin debilitar `guard_workspace.py` mediante `scripts/scaffold_practice.py` (estrictamente *create-only*, compuerta `written_quiz_passed`, veredicto aprobatorio de `readme-validator` en `1..2` rondas y marcador `TODO` en `starter` salvo `debug`), manteniendo la plantilla limpia en Git (`state/progreso.json` inicial, `track.yaml` vacío y `vault/`/`practica/` solo con `.gitkeep`).
- **Siguiente paso exacto:** Planificar e implementar la **Fase 3 — Retención a largo plazo, segundo libro y mapa visual** según `docs/03-ROADMAP.md`.
- **Bloqueos / pendientes:** Ninguno (plantilla limpia y lista para `git commit` de cierre de Fase 2).
