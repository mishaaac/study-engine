---
project_id: "{{project_id}}"
title: "{{project_title}}"
technology: "{{technology}}"
target_version: "{{target_version}}"
level: "{{level}}"
published_at: "{{date}}"
tags:
  - "retrospectiva"
  - "portafolio"
  - "nivel/{{level}}"
---

# Retrospectiva Técnica — {{project_title}}

> [!info] Ficha del proyecto
> - **ID del proyecto:** `{{project_id}}`
> - **Tecnología y versión:** {{technology}} (`{{target_version}}`)
> - **Nivel de estudio:** `{{level}}`
> - **Fecha de cierre:** {{date}}
> - **Ruta en el workspace:** `{{project_path}}`

## 1. Resumen ejecutivo

Describe en 3–5 líneas qué problema real resuelve el proyecto, a quién le sirve y cuál fue su alcance mínimo viable.

{{executive_summary}}

## 2. Decisiones de arquitectura y trade-offs

Registra las 2–4 decisiones técnicas más relevantes que tomaste al diseñar el proyecto desde cero:

| Decisión | Alternativa descartada | Por qué elegí este enfoque | Trade-off aceptado |
| :--- | :--- | :--- | :--- |
| {{decision_1}} | {{alternative_1}} | {{rationale_1}} | {{tradeoff_1}} |
| {{decision_2}} | {{alternative_2}} | {{rationale_2}} | {{tradeoff_2}} |

## 3. Conceptos aplicados (`unlocked_concepts`)

Conecta qué conceptos del plan de estudios se materializaron en código real dentro de este proyecto:

- `{{concept_id_1}}`: {{concept_usage_1}}
- `{{concept_id_2}}`: {{concept_usage_2}}

## 4. Bugs difíciles y lecciones aprendidas

- **Problema más retador encontrado:** {{hardest_bug}}
- **Cómo lo diagnostiqué y corregí:** {{diagnosis_and_fix}}
- **Anti-patrones del radar superados (`state/error_patterns.json`):** {{resolved_error_patterns}}

## 5. Estrategia de pruebas y calidad

- **Comando de pruebas ejecutado:** `{{test_cmd}}`
- **Formato y análisis estático:** `{{format_cmd}}` / `{{lint_cmd}}`
- **Casos borde cubiertos por mis propios tests:**
  - {{edge_case_1}}
  - {{edge_case_2}}

## 6. Qué mejoraría en una v2

Lista consciente de mejoras futuras o deuda técnica que decidiste dejar fuera del alcance actual:

- {{v2_improvement_1}}
- {{v2_improvement_2}}
