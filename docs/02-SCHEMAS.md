# Study Engine — Esquemas y Contratos de Datos (Congelados)

Reglas generales para todos los esquemas:
- Todas las claves están en `snake_case` e **inglés**.
- Los textos destinados al estudiante (`title`, `description`, `notes`, `next_step`) van en **español**.
- Todos los archivos incluyen `schema_version: 1` para permitir migraciones futuras sin romper tracks existentes.
- Ningún JSON debe contener comentarios; solo JSON estricto UTF-8.

---

## 1. `track.yaml` (Configuración del repositorio)
Creado en Fase 0 por `/init-engine`. Siempre inicia en `basic`.

```yaml
schema_version: 1
technology: "Go"
technology_slug: "go"
focus: "Backend APIs y servicios CLI"
target_version: "1.24"
source_mode: "books"          # "books" | "official_only"
adapter: "adapters/go.yaml"   # Opcional en Fases 0-2, activo en Fase 4
initial_level: "basic"        # Inmutable: siempre arranca en basic
created_at: "2026-11-22"
languages:
  student_facing: "es"
  technical: "en"

```

---

## 2. `.ai_kb/ingestion_log.json` (Control de hashes de libros)

Creado y mantenido por `scripts/check_books_format.py` y `/ingest-books` (Fase 1). Evita reprocesar capítulos ya leídos.

```json
{
  "schema_version": 1,
  "last_ingestion_at": "2026-11-22T18:30:00Z",
  "books": {
    "learning-go": {
      "title": "Learning Go",
      "folder": "libros_raw/learning-go",
      "edition_version_hint": "Go 1.21",
      "chapters": {
        "01-entorno.md": {
          "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          "status": "processed",
          "processed_at": "2026-11-22T18:30:00Z",
          "extracted_concepts": ["go-toolchain", "modules-basics"]
        }
      }
    }
  }
}

```

Valores válidos de `status`: `"pending"`, `"processed"`, `"modified"`, `"error"`.

---

## 3. `.ai_kb/syllabus.json` (Grafo canónico de conceptos)

Cerebro estructurado de la IA (Fase 1 y fusión incremental en Fase 3). Un concepto existe **una sola vez** por `id`; si un segundo libro lo vuelve a cubrir, se agrega a `sources` y se amplían sus `depth_notes` sin duplicar el nodo.

```json
{
  "schema_version": 1,
  "technology_slug": "go",
  "verified_target_version": "1.24",
  "modules": [
    {
      "id": "mod-01-fundamentos",
      "order": 1,
      "title": "Fundamentos del lenguaje",
      "level": "basic",
      "concept_ids": ["go-toolchain", "variables-y-tipos", "slices-basico"]
    }
  ],
  "concepts": {
    "slices-basico": {
      "id": "slices-basico",
      "title": "Slices: longitud, capacidad y uso diario",
      "module_id": "mod-01-fundamentos",
      "level": "basic",
      "pedagogical_band": 4,
      "order": 3,
      "prerequisites": ["variables-y-tipos", "arrays-basico"],
      "kb_file": ".ai_kb/conceptos/slices-basico.md",
      "recommended_practice_types": ["isolated", "combined"],
      "sources": [
        {
          "book": "learning-go",
          "chapter": "03-composite-types.md",
          "depth": "basic",
          "section_hint": "Slices, len, cap y append"
        }
      ],
      "context7_errata": [
        {
          "checked_at": "2026-11-22",
          "target_version": "1.24",
          "note": "Mencionar el paquete estándar 'slices' introducido en Go 1.21 para comparaciones y búsqueda."
        }
      ],
      "pending_subtopics": []
    }
  }
}

```

Valores válidos de `level`: `"basic"`, `"intermediate"`, `"advanced"`.
Valores válidos de `recommended_practice_types`: `"isolated"`, `"combined"`, `"algorithm"`, `"debug"`, `"local_project"`, `"github_project"`.
Valores válidos de `pedagogical_band` (**opcional v1.1, retrocompatible**): entero del `1` al `6`:
1. `1`: Entorno y sintaxis mínima
2. `2`: Variables, tipos, booleanos y operadores
3. `3`: Control de flujo (`if`, `for`, `while`, `switch`)
4. `4`: Colecciones (listas, diccionarios, slices, maps, structs)
5. `5`: Funciones y módulos
6. `6`: Errores/excepciones, archivos, HTTP/APIs y concurrencia

> **Retrocompatibilidad (v1.1 Bloque 2):** `pedagogical_band` en `.ai_kb/syllabus.json` y los campos `teaser` (`boolean`, por defecto `false`), `teaser_reason_es` (`string`) y `pedagogical_band` (`1..6`) en borradores de `chapter-extractor` son **opcionales**. Si un `syllabus.json` v1.0 o un borrador legacy los omite, `scripts/merge_syllabus.py` infiere determinísticamente la banda pedagógica por fallback (`infer_pedagogical_band`) y aplica el ordenamiento topológico global sin romper tracks existentes. Los conceptos marcados con `teaser: true` nunca ingresan a `.ai_kb/syllabus.json`, pero pueden incorporarse formalmente (`teaser: false`) cuando aparecen enseñados en un capítulo o libro posterior.

> **Retrocompatibilidad y Expansión Delta Multi-Libro (v1.1 Bloque 3):** El campo `pending_subtopics` (`list[str]`, opcional, valor por defecto `[]`) en `.ai_kb/syllabus.json` y los campos opcionales de borrador `expansion_type` (`"minor_nuance"` | `"practical_expansion"`) y `expansion_subtopics` (`list[str]`) permiten diferenciar entre un matiz menor (que solo enriquece `sources` y notas sin afectar el dominio) y una expansión práctica real de un libro adicional. `scripts/merge_syllabus.py` deduplica y persiste `pending_subtopics` únicamente en `.ai_kb/syllabus.json` (sin mutar jamás `state/progreso.json`). Si un `syllabus.json` v1.0 omite `pending_subtopics`, todos los scripts lo leen de forma segura como `[]`.

---

## 4. `state/progreso.json` (Estado del alumno y lista blanca)

Fuente única de verdad para el tutor, el generador, el validador, `update_mastery.py`, `srs.py`, `render_card.py` (DNI) y `daily_briefing.py` (`/start-day`).

```json
{
  "schema_version": 1,
  "current_level": "basic",
  "active_concept": "slices-basico",
  "unlocked_concepts": [
    "go-toolchain",
    "variables-y-tipos",
    "arrays-basico"
  ],
  "streak": {
    "current_days": 1,
    "best_days": 1,
    "last_study_date": "2026-11-22"
  },
  "concepts": {
    "slices-basico": {
      "status": "in_progress",
      "theory_file": "vault/01-Bloques-Teoricos/03-slices-basico.md",
      "written_quiz_passed": false,
      "exercises_passed": 0,
      "senior_review_passed": false,
      "feynman_passed": false,
      "max_hint_level_used": 0,
      "mastery_score": 0,
      "last_practiced": null,
      "srs": {
        "interval_days": 1,
        "ease_factor": 2.5,
        "repetitions": 0,
        "next_review_date": null
      }
    }
  },
  "projects": [
    {
      "id": "proj-01-cli-tareas",
      "type": "local_project",
      "level": "basic",
      "path": "practica/03-proyectos-locales/01-cli-tareas",
      "status": "completed",
      "completed_at": "2026-12-05"
    }
  ],
  "daily_session": {
    "date": "2026-11-22",
    "concepts_practiced": [],
    "concepts_mastered_today": [],
    "exercises_completed_today": 0,
    "summary_es": "",
    "next_step_es": "Completar la primera lección y test escrito."
  }
}

```

### Reglas deterministas para `scripts/update_mastery.py`

* **Dominio de un concepto (`status: "mastered"`):** Requiere `written_quiz_passed == true`, al menos 1 ejercicio en verde (`exercises_passed >= 1`) y `senior_review_passed == true`.
* Si `max_hint_level_used == 0` o `1`: `mastery_score = 100`.
* Si `max_hint_level_used == 2`: `mastery_score = 85`.
* Si `max_hint_level_used == 3`: `mastery_score = 70` y `srs.interval_days = 1` (repaso forzado pronto).
* **Recuperación independiente vía SRS (Fase 5):** si un concepto en estado `mastered` con `mastery_score < 90` aprueba un repaso SRS independiente (`scripts/srs.py review --quality 4|5`, sin pista nivel 2/3 ni `--force-interval-1`, o un repaso práctico sin pistas en `update_mastery.py record-review`), su `mastery_score` se recupera a **`95`** (`quality == 4`) o **`100`** (`quality == 5`) y se preserva en recálculos posteriores mientras `srs.repetitions >= 1` (limitado al tope de `80` si el concepto tiene `needs_expansion == true`).
* **Expansión Delta Multi-Libro y Piso Seguro del `80%` (v1.1 Bloque 3, campos opcionales retrocompatibles):** cada entrada `concepts[cid]` soporta los campos opcionales `needs_expansion` (`boolean`, defecto `false`) y `pending_subtopics` (`list[str]`, defecto `[]`).
  * `scripts/update_mastery.py sync-expansions` (y `recalculate`) cruza `.ai_kb/syllabus.json` con `state/progreso.json`: si un concepto ya `mastered` tiene `pending_subtopics` no vacíos en el syllabus, activa `needs_expansion: true`, refleja `pending_subtopics` y ajusta suavemente `mastery_score = min(mastery_score, 80)` **sin nunca** bajar de `80` si ya estaba en `70`/`80` (jamás sube `70` a `80`), **sin nunca** sacar el concepto de `unlocked_concepts`, **sin nunca** degradar `status` fuera de `mastered` ni borrar/bloquear recompensas o cartas ya obtenidas.
  * Si la fusión fue solo un matiz menor (`pending_subtopics` vacío), no modifica `mastery_score` ni activa `needs_expansion`.
  * Al aprobar la práctica delta en `scripts/update_mastery.py record-review` (`tests_passed == true` y `senior_passed == true`), limpia atómicamente `pending_subtopics` tanto en `state/progreso.json` como en `.ai_kb/syllabus.json`, restaura `needs_expansion: false` y recalcula `mastery_score` permitiendo recuperar `100` (`hint_level == 0`) o `95`/`100` (`hint_level == 1`) — preservando esa puntuación recuperada en recálculos posteriores incluso si existía historial previo de `max_hint_level_used >= 2`.
  * Si un `state/progreso.json` v1.0 omite `needs_expansion` y `pending_subtopics`, todos los scripts operan normalmente asumiendo `false` y `[]`.


* **Ingreso a `unlocked_concepts`:** Ocurre automáticamente cuando un concepto pasa a `mastered` (siendo el único permiso para usarlo en futuros ejercicios combinados).
* **Subida automática de nivel (`current_level`):**
* `basic` a `intermediate`: al menos **85%** de los conceptos `basic` del `syllabus.json` en estado `mastered` + al menos **1 `local_project**` completado (y en Fase 3, prueba Feynman del bloque aprobada).
* `intermediate` a `advanced`: al menos **85%** de los conceptos `intermediate` en estado `mastered` + al menos **1 `github_project**` completado.

### Ejercicios Cronometrados Estilo Entrevista (`timed_drills` — v1.1 Bloque 5, campo opcional retrocompatible)

`state/progreso.json` soporta el arreglo opcional de nivel raíz `"timed_drills"` (omitido en la plantilla limpia y en tracks v1.0; todos los scripts lo leen de forma segura como `[]` cuando no existe), gestionado determinísticamente por `scripts/timed_drill.py`. Los ejercicios se materializan exclusivamente vía `scripts/scaffold_practice.py` (`create-only`) dentro de `practica/05-timed-drills/NN-slug` (creada bajo demanda de forma simétrica a `01..04`).

```json
"timed_drills": [
  {
    "id": "drill-01-agrupador-metricas",
    "path": "practica/05-timed-drills/01-agrupador-metricas",
    "tier": "interview_drill",
    "level": "intermediate",
    "title_es": "Agrupador de métricas por ventana",
    "started_at": "2026-12-01T20:00:00Z",
    "finished_at": "2026-12-01T20:22:30Z",
    "time_limit_minutes": 25,
    "elapsed_minutes": 22.5,
    "target_concepts": ["control-de-flujo-go", "slices-y-maps-go", "errores-envueltos-y-sentinel"],
    "hints_used": 0,
    "max_hint_level_used": 0,
    "status": "completed",
    "verdict": "on_time",
    "tests_passed": true,
    "senior_review_passed": true,
    "complexity_question_es": "¿Cuál es la complejidad temporal y espacial en el peor caso?",
    "notes_es": "Solución limpia e idiomática dentro del límite.",
    "unlocked_count_snapshot": 8
  }
]
```

* **Valores válidos:**
  * `tier`: `"warmup_sprint"` (`basic` avanzado: `>= 75%` `basic` dominados + pilares de control de flujo, colecciones y funciones en `unlocked_concepts`, **15 min**), `"interview_drill"` (`intermediate`, **20–30 min**, sin stubs), `"live_coding"` (`advanced`, **30–45 min**, sin stubs + complejidad).
  * `status`: `"active"` (candado de reloj único: impide iniciar otro drill mientras exista uno activo) | `"completed"` | `"incomplete"` | `"abandoned"`.
  * `verdict`: `null` (mientras está activo) | `"on_time"` (tests + revisión aprobados con `elapsed_seconds <= time_limit_minutes * 60`) | `"overtime"` (aprobados excediendo el límite) | `"incomplete"` (tests/revisión no aprobados o abandonado).
* **Uso de `/hint` en un drill activo:** incrementa `hints_used` y `max_hint_level_used` en la entrada del drill vía `scripts/timed_drill.py record-hint` sin degradar `mastery_score` ni las cartas compiladas de conceptos ya dominados.




---

## 5. `state/error_patterns.json` (Radar de anti-patrones — Fase 3)

Alimentado por `senior-reviewer.md` y leído por `exercise-generator.md` y `render_card.py`.

```json
{
  "schema_version": 1,
  "patterns": [
    {
      "id": "err-ignored-error",
      "category": "error-handling",
      "description_es": "Ignorar el valor de error devuelto usando '_'",
      "occurrences": 3,
      "related_concepts": ["manejo-errores", "slices-basico"],
      "first_seen": "2026-11-25",
      "last_seen": "2026-12-01",
      "status": "active"
    }
  ]
}

```

Valores válidos de `status`: `"active"`, `"improving"`, `"resolved"`.

---

## 6. `adapters/<lang>.yaml` (Herramientas reales del ecosistema — Fase 4)

Permite que `senior-reviewer.md` y `scripts/doctor.py` ejecuten pruebas y linters reales de cada lenguaje.

```yaml
schema_version: 1
language: "Go"
slug: "go"
file_extension: ".go"
version_cmd: "go version"
test_cmd: "go test ./..."
format_cmd: "gofmt -l ."
lint_cmd: "go vet ./..."
optional_lint_cmd: "golangci-lint run"
context7_library: "golang/go"
official_docs_url: "[https://go.dev/doc/](https://go.dev/doc/)"
# Opcional (v1.1, retrocompatible: omitir equivale a []):
concept_guards:
  - id: "slices"
    category: "collections"
    description_es: "Slices ([]T, make([]...), append)"
    unlock_any_keywords: ["slice", "coleccion", "collection"]
    exclude_in_test_files: false
    patterns:
      - '\[\]\s*[A-Za-z_][A-Za-z0-9_.*]*'

```

> **Retrocompatibilidad (`concept_guards`):** la sección `concept_guards` es **opcional**. Si un adaptador previo o personalizado no la define, `scripts/doctor.py`, `scripts/validate_repo.py`, `scripts/check_concept_bounds.py` y `scripts/scaffold_practice.py` funcionan sin errores tratando la lista como `[]`.

---

## 7. Frontmatter YAML de Obsidian (`vault/01-Bloques-Teoricos/*.md`)

Toda lección generada por `/next-lesson` debe abrir con estas propiedades para aprovechar Obsidian Properties sin plugins comunitarios:

```yaml
concept_id: "slices-basico"
title: "Slices: longitud, capacidad y uso diario"
level: "basic"
status: "in_progress"
mastery: 0
book_sources:
  - "learning-go/03-composite-types.md"
last_practiced: null
tags:
  - "bloque-teorico"
  - "nivel/basic"

```

---

## 8. `state/rewards.json` (Sistema de Recompensas — El Laberinto, Fase 5)

Evaluado y persistido exclusivamente por `scripts/rewards.py` y actualizado en compilaciones HTML por `scripts/render_infographic.py`. En plantilla limpia todas las colecciones inician vacías (`{}`) y `updated_at: null`.

```json
{
  "schema_version": 1,
  "updated_at": "2026-11-24",
  "cards": {
    "slices-y-maps-go": {
      "concept_id": "slices-y-maps-go",
      "title_es": "Slices, maps y paquete estándar slices/maps",
      "module_id": "mod-02-funciones-y-colecciones-go",
      "level": "basic",
      "status": "compiled",
      "mastery_score": 100,
      "unlocked_at": "2026-11-23",
      "compiled_at": "2026-11-23",
      "html_path": "infografias/conceptos/slices-y-maps-go.html",
      "mascot_pose": "pointer",
      "layout_mode": "bento",
      "sources_count": 1,
      "syllabus_hash": "9a4f1c2e7b3081d5",
      "outdated": false,
      "outdated_reason_es": ""
    }
  },
  "boss_fights": {
    "mod-01-fundamentos-go": {
      "module_id": "mod-01-fundamentos-go",
      "title_es": "Fundamentos y tipos en Go",
      "level": "basic",
      "status": "cheat_sheet_compiled",
      "unlocked_at": "2026-11-24",
      "challenge_type": "debug_kata",
      "challenge_path": "practica/01-ejercicios/04-boss-mod-01-fundamentos-go",
      "defeated_at": "2026-11-24",
      "cheat_sheet_path": "infografias/cheatsheets/mod-01-fundamentos-go.html",
      "cheat_sheet_compiled_at": "2026-11-24"
    }
  },
  "secret_rooms": {
    "go-bajo-el-capo-memoria": {
      "quest_id": "go-bajo-el-capo-memoria",
      "title_es": "Bajo el Capó: Cabecera de Slices, Backing Array y Escape Analysis",
      "technology_slug": "go",
      "required_concepts": ["slices-y-maps-go", "structs-y-metodos-go"],
      "status": "deep_dive_compiled",
      "unlocked_at": "2026-11-24",
      "deep_dive_path": "infografias/deep-dives/go-bajo-el-capo-memoria.html",
      "deep_dive_compiled_at": "2026-11-24",
      "side_quest_status": "available",
      "side_quest_path": null,
      "side_quest_completed_at": null
    }
  },
  "level_dossiers": {
    "basic": {
      "level": "basic",
      "title_es": "Dossier Visual — Nivel Básico",
      "status": "compiled",
      "unlocked_at": "2026-11-24",
      "compiled_at": "2026-11-24",
      "html_path": "infografias/dossiers/nivel-basic.html",
      "snapshot": {
        "mastered_concepts": 6,
        "total_concepts": 6,
        "streak_best_days": 3,
        "projects_completed": 1,
        "resolved_error_patterns": 1,
        "cards_compiled": 6
      }
    }
  },
  "interviews": {
    "basic": {
      "level": "basic",
      "status": "completed",
      "unlocked_at": "2026-11-24",
      "attempts": 1,
      "best_score": 5,
      "max_score": 5,
      "passed": true,
      "last_attempt_at": "2026-11-24",
      "topics_evaluated": ["variables-tipos-y-constantes", "slices-y-maps-go"],
      "summary_es": "Criterio sólido en tipos, slices y manejo explícito de errores."
    }
  }
}
```

Valores válidos de estado:
- `cards[id].status`: `"draft_locked"` (`mastery_score < 90`) | `"unlocked"` (`>= 90`) | `"compiled"`
- `boss_fights[id].status`: `"available"` | `"defeated"` | `"cheat_sheet_compiled"` (`challenge_type`: `"debug_kata"` | `"mini_service"`)
- `secret_rooms[id].status`: `"unlocked"` | `"deep_dive_compiled"` | `"completed"` (`side_quest_status`: `"available"` | `"in_progress"` | `"completed"`)
- `level_dossiers[level].status`: `"unlocked"` | `"compiled"`
- `interviews[level].status`: `"available"` | `"completed"` (`passed == true` cuando `best_score >= 4` de `5`)

> **Retrocompatibilidad y Alerta de Cartas Desactualizadas (v1.1 Bloque 4):** en cada entrada de `cards[id]`, los campos `sources_count` (`int | null`), `syllabus_hash` (`str | null`, huella SHA-256 determinista de `sources`, `context7_errata` sin `checked_at`, y `pending_subtopics`), `outdated` (`boolean`, defecto `false`) y `outdated_reason_es` (`str`, defecto `""`) son **opcionales**.
> - Cuando una carta se compila (`scripts/render_infographic.py concept`), registra `sources_count`, `syllabus_hash` y limpia `outdated: false`.
> - Si `.ai_kb/syllabus.json` recibe nuevas fuentes, cambios de erratas o una expansión delta en un concepto cuya carta ya estaba `compiled`, `scripts/rewards.py sync` mantiene **siempre** `status: "compiled"` (jamás borra ni degrada la carta) y marca `outdated: true` hasta su recompilación en `/labyrinth`.
> - **Migración segura desde `rewards.json` v1.0:** si una carta `compiled` previa carece de `sources_count` y `syllabus_hash`, `rewards.py sync` ancla la huella actual con `outdated: false` cuando el concepto no tiene expansión pendiente (evitando falsos positivos masivos), y la marca `outdated: true` si ya tiene `needs_expansion: true` o `pending_subtopics` activos.

---