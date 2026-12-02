# Study Engine

Plantilla **Open-Source**, replicable y agnóstica al lenguaje para dominar cualquier tecnología de programación desde cero (`basic` -> `intermediate` -> `advanced`) usando exclusivamente **Antigravity CLI (`agy`)**, archivos Markdown compatibles con **Obsidian** (cero plugins comunitarios), estado determinista JSON/YAML y scripts pequeños en librería estándar Python.

> **Cero CLI propia. Cero TUI propia. Cero trampa.**
> Toda la interacción ocurre dentro de Antigravity CLI (`agy`) mediante *slash skills* (`/init-engine`, `/doctor`, `/ingest-books`, `/next-lesson`, `/create-practice`, `/review-work`, `/end-day`, etc.).

---

## Principios clave

- **Arranque siempre en `basic`:** sin entrevistas diagnósticas subjetivas; el progreso, los desbloqueos (`unlocked_concepts`), las rachas, el repaso espaciado SM-2 y los ascensos de nivel se calculan determinísticamente con scripts en `scripts/`.
- **Cero fuga de conceptos:** ningún bloque teórico, enunciado ni test exige características del lenguaje fuera del concepto activo + `unlocked_concepts`.
- **Especificar el *qué*, jamás el *cómo*:** los ejercicios evitan recetas algorítmicas paso a paso y aplican andamiaje gradual (`basic` con contrato compilable -> `intermediate` caja negra -> `advanced` y proyectos donde diseñas arquitectura y tests propios).
- **Bloqueo físico anti-trampa:** `.agents/hooks.json` (`PreToolUse` -> `scripts/guard_workspace.py`) impide que el agente escriba dentro de `practica/` o modifique `libros_raw/`.
- **Blindaje de copyright:** `libros_raw/` y `.ai_kb/` están ignorados en `.gitignore`; nunca subes libros con derechos de autor a GitHub.
- **Bóveda Obsidian Markdown-first:** notas con *YAML Properties*, *Callouts* nativos, `vault/00-Dashboard.md` y mapa visual `vault/00-Mapa-Ruta.canvas` (JSON Canvas 1.0).

---

## Requisitos previos

- **Antigravity CLI (`agy`)** instalado y operativo en `PATH`.
- **Python 3.9+** (todos los scripts de `scripts/` usan únicamente librería estándar Python).
- **Runtime del lenguaje que vas a estudiar** (por ejemplo `go`, `python3`, `node`/`tsc`, o `rustc`/`cargo`).
- *(Opcional)* **Context7 MCP** configurado en Antigravity para erratas de versión y modo Sin Libro (`official_only`).
- *(Opcional)* **Obsidian** apuntando a la carpeta `vault/` para leer tus notas y explorar `00-Mapa-Ruta.canvas`.

---

## Arranque rápido en menos de 5 minutos

Usa este repositorio como **GitHub Template** (un repositorio separado por tecnología, por ejemplo `study_engine_go` o `study_engine_python`).

### Camino A — Prueba completa con el mini-libro demo libre (Go, sin libros con copyright)

1. **Clona la plantilla y copia el libro demo CC0 incluido en `examples/demo-book/`:**
   ```bash
   git clone https://github.com/<tu-usuario>/study-engine.git study_engine_go
   cd study_engine_go
   cp -r examples/demo-book libros_raw/demo-go
   ```
2. **Inicia Antigravity CLI dentro del repositorio:**
   ```bash
   agy
   ```
3. **Ejecuta el flujo guiado en español:**
   1. `/init-engine` — elige `Go`, tu enfoque y modo `books` (autodetecta `adapters/go.yaml`).
   2. `/doctor` — verifica estructura, guardia anti-trampa (5/5), Sandbox, adaptador y runtime.
   3. `/ingest-books` — extrae los 2 capítulos demo (1 capítulo por subagente, SHA-256 sin reprocesar).
   4. `/next-lesson` — genera el bloque teórico en `vault/01-Bloques-Teoricos/` y aplica el test escrito obligatorio.
   5. `/create-practice` — diseña, audita (Generador `<->` Validador, máx. 2 rondas) y materializa el reto en `practica/`.
   6. Resuelve el código en `practica/` y corre `/review-work` — ejecuta tests y linters reales en Sandbox.
   7. `/end-day` — actualiza `vault/00-Dashboard.md`, `vault/00-Mapa-Ruta.canvas` y muestra tu **DNI de progreso**.

### Camino B — Modo "Sin Libro" (`source_mode: "official_only"`)

¿No tienes libros locales todavía? Estudia directamente con documentación oficial y Context7 usando `official_sources.yaml` (catálogo inicial para **Go, Python, TypeScript y Rust**, extensible a cualquier lenguaje):

```bash
git clone https://github.com/<tu-usuario>/study-engine.git study_engine_python
cd study_engine_python
agy
```

Dentro de `agy`:
1. `/init-engine` — elige tecnología (ej. `Python`) y selecciona `source_mode: "official_only"`.
2. `/doctor` — confirma que el modo `official_only`, `official_sources.yaml` y el adaptador están en verde.
3. `/ingest-books` — construye `.ai_kb/syllabus.json` y `.ai_kb/conceptos/*.md` sin requerir archivos en `libros_raw/`.
4. `/next-lesson` — comienza tu primera lección básica.

---

## Preparación opcional de tus propios libros (`scripts/book_prep.py`)

Si tienes un libro personal en `.epub`, `.pdf` o `.md` monolítico, puedes dividirlo localmente en capítulos `libros_raw/<libro>/NN-<capitulo>.md` compatibles al 100% con `scripts/check_books_format.py`:

```bash
# Comprobar motores disponibles (MD y EPUB usan librería estándar; PDF detecta pdftotext/pypdf)
python3 scripts/book_prep.py --check-backends

# Previsualizar división sin escribir archivos
python3 scripts/book_prep.py --input ~/Descargas/mi-libro.epub --book-slug learning-go --dry-run

# Generar capítulos en libros_raw/learning-go/
python3 scripts/book_prep.py --input ~/Descargas/mi-libro.epub --book-slug learning-go

# Validar formato antes de ejecutar /ingest-books
python3 scripts/check_books_format.py
```

---

## Comandos disponibles (Skills en `.agents/skills/`)

| Comando | Qué hace |
| :--- | :--- |
| `/start-day` | Punto de entrada recomendado al abrir sesión: ejecuta el briefing diario determinista de solo lectura (`scripts/daily_briefing.py`) con última actividad, progreso y racha, triaje SRS, prácticas abiertas/drills activos, expansiones delta, recompensas de *El Laberinto* y un único siguiente paso recomendado. |
| `/init-engine` | Configura `track.yaml` (siempre iniciando en `basic`), enlaza `adapters/<slug>.yaml` y configura `books` u `official_only`. |
| `/doctor` | Diagnostica entorno, guardia anti-trampa (5/5), Sandbox, Context7 MCP, runtime, adaptador y modo de fuentes. |
| `/ingest-books` | Ingesta incremental de capítulos en `libros_raw/` (dos fases + SHA-256 + ordenación topológica global multi-libro) o construye temario en modo `official_only`. |
| `/next-lesson` | Selecciona determinísticamente el siguiente concepto (o expansión delta), crea la nota Obsidian en `vault/01-Bloques-Teoricos/` y toma el test escrito obligatorio auditado por `quiz-validator`. |
| `/create-practice` | Orquesta el bucle Generador `<->` Validador (tope 2 rondas, cero fuga de conceptos) y materializa prácticas vía `scripts/scaffold_practice.py`. |
| `/debug-kata` | Crea retos de lectura y depuración solo-síntoma (sin comentarios `TODO`/`FIXME`/`BUG` delatores). |
| `/timed-drill` | Desbloqueo gradual de simulacros cronometrados estilo entrevista (*Warm-up Sprint* / *Interview Drill* / *Live Coding*) en `practica/05-timed-drills/` con reloj UTC offline. |
| `/hint` | Entrega pistas graduadas en 3 niveles (1 conceptual, 2 dirección estructural, 3 guía fuerte sin solución) con impacto determinista en maestría y SRS. |
| `/review-work` | Delega pruebas y linters del adaptador en Sandbox a `senior-reviewer`, evalúa prácticas y timed drills, actualiza maestría, SM-2 SRS, `state/error_patterns.json` y Canvas. |
| `/feynman` | Administra la prueba de comprensión Feynman (compatible con `/voice`) al cerrar módulos o desbloquear ascensos de nivel. |
| `/publish-project` | Audita proyectos de `practica/04-proyectos-github/<slug>` en Sandbox, genera el kit de portafolio (`README.md`, `RETRO.md`, `ci.yml`) en `vault/03-Portafolio/<slug>/`, registra `record-project` y sincroniza vistas. |
| `/labyrinth` | Explora los 4 niveles de recompensas (*El Laberinto*), compila o recompila cartas HTML Catppuccin Mocha Peach offline (`>= 90%`), lanza Boss Fights + Cheat Sheets imprimibles, desbloquea Salas Secretas (*Deep Dives*), gestiona mascotas multi-formato y conduce Dossiers + Simulaciones de Entrevista Técnica. |
| `/end-day` | Cierra la jornada, sincroniza recompensas, `vault/00-Dashboard.md` y `vault/00-Mapa-Ruta.canvas`, e imprime tu tarjeta DNI de progreso. |

---

## Adaptadores de ecosistema (`adapters/`)

| Tecnología | Archivo | Pruebas (`test_cmd`) | Formato solo lectura (`format_cmd`) | Linter (`lint_cmd`) |
| :--- | :--- | :--- | :--- | :--- |
| **Go** | `adapters/go.yaml` | `go test ./...` | `gofmt -l .` | `go vet ./...` |
| **Python** | `adapters/python.yaml` | `python3 -m unittest discover -v` | `ruff format --check .` | `python3 -m compileall -q .` |
| **TypeScript** | `adapters/typescript.yaml` | `npm test` | `prettier --check .` | `tsc --noEmit` |
| **Rust** | `adapters/rust.yaml` | `cargo test` | `cargo fmt -- --check` | `cargo clippy --no-deps` |

Para añadir otro lenguaje, crea `adapters/<slug>.yaml` siguiendo el contrato de [docs/02-SCHEMAS.md](docs/02-SCHEMAS.md) sección 6 (siempre con comandos de formato y lint en modo **solo lectura**).

---

## Arquitectura, seguridad y plugin de Antigravity

```text
study_engine/
├── AGENTS.md                  # Reglas pedagógicas y límites de workspace
├── track.yaml                 # Configuración del track (plantilla vacía en Git)
├── official_sources.yaml      # Catálogo oficial para modo "Sin Libro" (official_only)
├── adapters/                  # Herramientas reales de Go, Python, TypeScript y Rust
├── .agents/                   # Skills (14), subagentes (5), hooks, MCP y plugin.json
├── scripts/                   # Motores deterministas en librería estándar Python
├── infografias/               # Tema Catppuccin Mocha Peach + mascotas SVG y álbum offline
├── docs/                      # Arquitectura, esquemas congelados, roadmap y templates/RETRO.md
├── examples/demo-book/        # Mini-libro libre CC0 de 2 capítulos sobre Go
├── tests/                     # Suite unitaria aislada (unittest y pytest)
├── state/                     # Estado persistente JSON (progreso, error_patterns, rewards)
├── libros_raw/                # [Git-ignored & solo lectura] Libros del alumno
├── .ai_kb/                    # [Git-ignored] Cerebro privado destilado por la IA
├── vault/                     # Bóveda de Obsidian del alumno
└── practica/                  # [Escritura bloqueada para la IA] Zona de código del alumno
```

### Reglas de seguridad
- `.agents/hooks.json` ejecuta `scripts/guard_workspace.py` en `PreToolUse` (bloquea escritura directa en `practica/` y `libros_raw/`) y `scripts/srs.py session-hook` en `SessionStart`.
- El único canal autorizado para materializar carpetas nuevas en `practica/` es `scripts/scaffold_practice.py` (estrictamente *create-only* con `os.mkdir` + `O_CREAT | O_EXCL | O_NOFOLLOW`, exigiendo test escrito y aprobación de `readme-validator`).

### Validación local y manifiesto de plugin

```bash
# Suite completa de pruebas unitarias (cero dependencias externas)
python3 -m unittest discover -s tests -v

# Validación de esquemas JSON/YAML, adaptadores, seguridad y plantilla limpia
python3 scripts/validate_repo.py --check-clean-template --json

# Diagnóstico del entorno
python3 scripts/doctor.py

# Validación estricta del paquete de plugin en Antigravity CLI
agy plugin validate --strict --json .agents
```
