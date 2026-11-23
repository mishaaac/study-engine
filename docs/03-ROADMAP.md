# Study Engine — Plan de Implementación por Fases

Regla de avance: ninguna fase se da por cerrada hasta pasar su prueba de fuego real y actualizar `docs/STATUS.md` con un `git commit`.

---

## Fase 0 — Cimientos, seguridad y arranque
**Objetivo:** Tener la plantilla base segura, validada y lista para clonarse a cualquier tecnología.

**Archivos a crear:**
- `AGENTS.md`: identidad del sistema, política español/inglés, arranque siempre en `basic` y tono profesor.
- `.agents/hooks.json` + `scripts/guard_workspace.py`: bloqueo físico anti-trampa (`PreToolUse` con `{"decision": "deny", "reason": "..."}` sobre escritura en `practica/` y `libros_raw/`).
- `.gitignore`: blindaje de copyright ignorando `libros_raw/*` y `.ai_kb/*` (manteniendo `.gitkeep`).
- `track.yaml`: plantilla inicial vacía.
- Carpetas base con `.gitkeep`: `libros_raw/`, `.ai_kb/`, `state/`, `vault/`, `practica/`, `adapters/`, `scripts/`.
- `.agents/skills/init-engine/SKILL.md`: pregunta tecnología + enfoque, llena `track.yaml` y muestra la convención de capítulos.
- `scripts/doctor.py` + `.agents/skills/doctor/SKILL.md`: verifica Antigravity CLI, MCP de Context7, Sandbox y runtime del lenguaje.

**Prueba de fuego:**
1. Clonar `study_engine` a una carpeta de prueba (`study_engine_test`).
2. Ejecutar `/doctor` y `/init-engine`.
3. Pedir explícitamente a `agy` que escriba un archivo dentro de `practica/test.txt` (y comprobar también `libros_raw/`) verificando que el hook `PreToolUse` (`.agents/hooks.json` + `scripts/guard_workspace.py`) lo bloquea con `deny`.

---

## Fase 1 — Ingesta de libros + Context7 + `.ai_kb/`
**Objetivo:** Convertir capítulos Markdown en conocimiento interno limpio sin saturar contexto ni reprocesar archivos.

**Archivos a crear:**
- `scripts/check_books_format.py`: valida formato `01-nombre.md` y calcula hashes SHA-256 en `.ai_kb/ingestion_log.json`.
- `.agents/agents/chapter-extractor.md`: subagente que procesa un solo capítulo por invocación y devuelve una ficha técnica estructurada.
- `.agents/skills/ingest-books/SKILL.md`: corre `check_books_format.py`, delega cada capítulo nuevo a `chapter-extractor`, consulta Context7 para erratas de versión y genera `.ai_kb/syllabus.json` y `.ai_kb/conceptos/*.md`.

**Prueba de fuego:**
1. Colocar 2 capítulos reales en `libros_raw/mi-libro/` y ejecutar `/ingest-books`.
2. Verificar generación correcta de `.ai_kb/syllabus.json`, fichas de conceptos y erratas de Context7.
3. Volver a ejecutar `/ingest-books` sin cambios y confirmar que detecta 0 archivos nuevos sin reprocesar ni gastar tokens.

---

## Fase 2 — Ciclo diario completo + DNI de progreso (MVP listo para estudiar)
**Objetivo:** Completar el ciclo de estudio diario con control estricto de dificultad y seguimiento determinista.

**Archivos a crear:**
- `state/progreso.json`: inicializado según `docs/02-SCHEMAS.md`.
- `.agents/skills/next-lesson/SKILL.md`: genera el bloque teórico en español en `vault/01-Bloques-Teoricos/` (con YAML Properties, Callouts nativos de Obsidian y lecturas recomendadas) y ejecuta el test escrito obligatorio.
- `.agents/agents/exercise-generator.md`: diseña `README.md` en español, plantilla base y tests usando exclusivamente `tema_actual` + `unlocked_concepts`.
- `.agents/agents/readme-validator.md`: subagente independiente que audita claridad en español, cero fuga de conceptos, calibración de dificultad y alineación teórica.
- `.agents/skills/create-practice/SKILL.md`: orquesta el bucle Generador <-> Validador (tope 2 rondas) y elige modalidad (aislado, combinado, algoritmo o proyecto).
- `.agents/agents/senior-reviewer.md` + `.agents/skills/review-work/SKILL.md`: ejecuta tests en Sandbox, revisa calidad y actualiza evidencia.
- `scripts/update_mastery.py`: actualiza `unlocked_concepts` y calcula subida automática de nivel (`basic` -> `intermediate` -> `advanced`).
- `scripts/render_card.py` + `.agents/skills/end-day/SKILL.md`: resume el día, actualiza `vault/00-Dashboard.md` e imprime el cuadro tipo DNI en terminal.

**Prueba de fuego:**
1. Ejecutar un ciclo completo con el Capítulo 1: `/next-lesson` -> abrir nota en Obsidian -> responder test escrito -> `/create-practice` -> verificar que el `README.md` no exige conceptos no vistos -> resolver -> `/review-work` -> `/end-day`.
2. Verificar que el DNI en terminal y `vault/00-Dashboard.md` coinciden exactamente con `state/progreso.json`.

---

## Fase 3 — Retención a largo plazo, segundo libro y mapa visual
**Objetivo:** Escalar a meses de estudio, múltiples libros y refuerzo dirigido a debilidades reales.

**Archivos a crear o ampliar:**
- Fusión incremental en `.agents/skills/ingest-books/SKILL.md` para añadir nuevos libros sin duplicar conceptos ni perder progreso.
- `scripts/srs.py` (SM-2/FSRS) + `.agents/hooks.json` (`SessionStart` para mostrar calentamiento de repasos vencidos).
- `.agents/skills/hint/SKILL.md`: pistas en 3 niveles registradas en `progreso.json` con impacto en maestría y SRS.
- `.agents/skills/debug-kata/SKILL.md`: retos de lectura y depuración respetando `unlocked_concepts`.
- `state/error_patterns.json`: radar de anti-patrones alimentado por `senior-reviewer` y leído por `exercise-generator`.
- Prueba Feynman al cerrar módulo o subir de nivel (compatible con `/voice`).
- `scripts/build_canvas.py`: genera automáticamente `vault/00-Mapa-Ruta.canvas` coloreado por estado en Obsidian.

**Prueba de fuego:**
1. Añadir 1 capítulo de un segundo libro con un tema ya existente y confirmar fusión sin duplicados.
2. Usar una pista nivel 3 y confirmar que `srs.py` acorta el intervalo de repaso.
3. Abrir `vault/00-Mapa-Ruta.canvas` en Obsidian y validar nodos y conexiones.

---

## Fase 4 — Mundo real y lanzamiento Open-Source en GitHub
**Objetivo:** Pulir la plantilla para que cualquier desarrollador en GitHub pueda clonarla y usarla en menos de 5 minutos.

**Archivos a crear:**
- `adapters/go.yaml`, `adapters/python.yaml`, `adapters/typescript.yaml`, `adapters/rust.yaml` con comandos reales de tests y linters.
- `scripts/book_prep.py`: conversor y divisor local opcional de PDF/EPUB a capítulos Markdown.
- `official_sources.yaml`: modo "Sin Libro" basado en documentación oficial vía Context7.
- `.agents/skills/publish-project/SKILL.md` + plantilla `RETRO.md` para publicar proyectos de `practica/04-proyectos-github/` con README y GitHub Actions CI.
- `examples/demo-book/`: mini-libro libre de 2 capítulos (MIT/CC0) para pruebas rápidas.
- Manifiesto de plugin (`agy plugin validate`) + `.github/workflows/ci.yml` con `pytest` para `scripts/` y validación de esquemas JSON.

**Prueba de fuego:**
1. Clonar el repositorio en limpio como usuario nuevo.
2. Ejecutar `/doctor` y completar el track demo sin editar ningún archivo interno.