# Study Engine — Arquitectura Maestra (Congelada)

## 1. Propósito y modelo de distribución
`study_engine` es una plantilla replicable y agnóstica al lenguaje para aprender cualquier tecnología de programación desde cero hasta nivel avanzado, combinando libros propios en Markdown con documentación oficial actualizada vía Context7.

- **Aislamiento por tecnología:** Esta plantilla se clona o copia en repositorios separados por lenguaje (ej. `study_engine_go`, `study_engine_python`). Cada copia mantiene su propio entorno, dependencias, historial Git y bóveda de Obsidian.
- **Distribución futura (Fase 4):** GitHub Template Repository + plugin de Antigravity CLI (`agy plugin`) para propagar mejoras de `.agents/` a repositorios ya creados.

## 2. Principio técnico: Cero CLI, cero TUI
No se construye ninguna aplicación CLI ni interfaz TUI propia. **Antigravity CLI (`agy`)** es la única interfaz de usuario. Todo el motor vive en 3 capas ligeras:

1. **Markdown (`.agents/`, `AGENTS.md`, `vault/`):** Reglas pedagógicas, skills, subagentes y lecciones del alumno.
2. **JSON / YAML (`track.yaml`, `state/`, `.ai_kb/`, `adapters/`):** Memoria estructurada y determinista del sistema.
3. **Scripts pequeños (`scripts/*.py`):** Herramientas de un solo propósito en Python (priorizando librería estándar) ejecutadas por la IA o mediante hooks para cálculos exactos, validaciones y generación de vistas.

## 3. Política de idiomas
- **Español:** Clases teóricas en `vault/`, `README.md` de cada práctica, preguntas de tests escritos, pistas, feedback de revisiones, resúmenes diarios y credencial DNI en terminal.
- **Inglés:** Nombres de skills, hooks, subagentes, claves JSON/YAML, scripts, identificadores de código y terminología técnica estándar del lenguaje cuando traducirla genere ambigüedad (*slice*, *closure*, *goroutine*, *middleware*, etc.).

## 4. Reglas pedagógicas inquebrantables
1. **Arranque siempre en nivel Básico:** No se realiza entrevista diagnóstica inicial. Todo track inicia en `basic`.
2. **Cero fuga de conceptos:** Ningún ejercicio, código base ni test puede exigir características del lenguaje que no pertenezcan al tema actual o a la lista blanca `unlocked_concepts` en `state/progreso.json`.
3. **Bloqueo físico anti-trampa:** `.agents/hooks.json` (hook `PreToolUse` ejecutando `scripts/guard_workspace.py`) bloquea la escritura del agente dentro de `practica/` (solo lectura para guiar) y protege `libros_raw/` como solo lectura devolviendo `{"decision": "deny", "reason": "..."}`.
4. **Progresión determinista:** Los niveles (`basic` -> `intermediate` -> `advanced`), la racha y el repaso espaciado (SRS) se calculan exclusivamente mediante scripts sobre `state/progreso.json`, nunca a criterio subjetivo del LLM.
5. **Tono profesor:** Las lecciones en `vault/` se escriben de forma clara, humana y progresiva, con analogías prácticas y enlaces puntuales a capítulos del libro o documentación oficial, evitando bloques de texto enciclopédicos.
6. **Práctica graduada:** Según el avance, el motor selecciona entre tests escritos obligatorios (antes de programar), ejercicios aislados, ejercicios combinados (con temas de `unlocked_concepts`), retos estilo LeetCode, debugging (`debug-kata`), proyectos locales y proyectos de portafolio para GitHub.
7. **Cierre de jornada (DNI):** Al terminar el día (`/end-day`), la IA resume lo aprendido y ejecuta `scripts/render_card.py` para mostrar una tarjeta de progreso tipo DNI en terminal y sincronizar `vault/00-Dashboard.md`.

## 5. Separación estricta de espacios
- `libros_raw/` **(Solo lectura para la IA / Ignorado en Git):** Carpeta donde el alumno coloca sus libros en carpetas separadas divididas por capítulos (`01-nombre.md`). Inmutable.
- `.ai_kb/` **(Cerebro privado de la IA / Ignorado en Git):** Conocimiento destilado (`syllabus.json`, fichas por concepto con erratas de Context7, `ingestion_log.json` con hashes SHA-256). El estudiante no necesita abrirla.
- `vault/` **(Bóveda de Obsidian del alumno):** Espacio Markdown-first (cero plugins comunitarios obligatorios). Usa *YAML Properties*, *Callouts* nativos y `00-Mapa-Ruta.canvas` generado automáticamente.
- `state/` **(Estado persistente):** `progreso.json` y `error_patterns.json`.
- `practica/` **(Zona de código del alumno):** Subcarpetas `01-ejercicios/`, `02-algoritmos/`, `03-proyectos-locales/` y `04-proyectos-github/`. Cada reto incluye su `README.md` en español validado.

## 6. Arquitectura agéntica en Antigravity CLI
- **Interacción por comandos cortos (Skills):** Evita prompts largos; el alumno invoca objetivos cortos (`/init-engine`, `/ingest-books`, `/next-lesson`, `/create-practice`, `/review-work`, `/end-day`, `/doctor`, y luego `/hint`, `/debug-kata`, `/publish-project`).
- **Ingesta Map-Reduce + Context7 en 2 fases:**
  - `chapter-extractor.md` (subagente) lee **un solo capítulo por vez** para no saturar la ventana de contexto y detecta archivos ya procesados por hash SHA-256.
  - Context7 se consulta en ingesta solo para erratas de versión/APIs obsoletas, y de forma puntual al generar cada lección diaria.
  - Libros añadidos posteriormente se fusionan contra `.ai_kb/syllabus.json` (enriqueciendo temas existentes sin duplicarlos ni perder progreso).
- **Bucle Generador <-> Validador:**
  - `exercise-generator.md` crea el enunciado, `README.md` y tests base.
  - `readme-validator.md` (subagente independiente con contexto limpio) audita 4 criterios: claridad en español, cero conceptos fuera de `unlocked_concepts`, calibración de dificultad según `progreso.json` y alineación con el bloque teórico.
  - Tope estricto de **2 rondas** de corrección para evitar bucles infinitos.
- **Evaluación independiente:** `senior-reviewer.md` revisa soluciones solo cuando pasan los tests en Sandbox, apoyándose en linters reales definidos en `adapters/*.yaml`, y registra fallos recurrentes en `state/error_patterns.json`.

## 7. Estructura objetivo del repositorio
```text
study_engine/
├── AGENTS.md
├── track.yaml
├── .gitignore
├── docs/
│   ├── 01-ARCHITECTURE.md
│   ├── 02-SCHEMAS.md
│   ├── 03-ROADMAP.md
│   └── STATUS.md
├── .agents/
│   ├── skills/
│   ├── agents/
│   └── hooks.json
├── adapters/
├── scripts/
├── libros_raw/
├── .ai_kb/
├── state/
├── vault/
│   ├── 00-Dashboard.md
│   ├── 00-Mapa-Ruta.canvas
│   ├── 01-Bloques-Teoricos/
│   └── 02-Bitacora-Errores/
└── practica/
    ├── 01-ejercicios/
    ├── 02-algoritmos/
    ├── 03-proyectos-locales/
    └── 04-proyectos-github/