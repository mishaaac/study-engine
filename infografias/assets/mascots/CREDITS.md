# Créditos y Licencias de Mascotas — Study Engine

Las infografías HTML de **El Laberinto** (`infografias/`) son 100% offline y resuelven automáticamente cada pose en `infografias/assets/mascots/<technology_slug>/` siguiendo el orden estricto de prioridad:

```text
.webp  →  .png  →  .svg  (respaldo vectorial garantizado)
```

## Packs vectoriales incluidos en la plantilla madre (`.svg`)

| Pack | Archivos incluidos | Autoría y licencia |
| :--- | :--- | :--- |
| `generic/` | `professor.svg`, `pointer.svg`, `warning.svg`, `celebrate.svg` | Ilustraciones vectoriales originales creadas para Study Engine (paleta Catppuccin Mocha Peach, sin scripts). Respaldo obligatorio para cualquier lenguaje. |
| `go/` | `professor.svg`, `pointer.svg`, `warning.svg`, `celebrate.svg`, `concurrency.svg`, `channels.svg` | Ilustraciones vectoriales originales creadas para Study Engine (respaldo SVG garantizado). |
| `python/` | `professor.svg`, `pointer.svg`, `warning.svg`, `celebrate.svg`, `async.svg`, `dataflow.svg` | Ilustraciones vectoriales originales creadas para Study Engine (respaldo SVG garantizado). |

> **Política de plantilla limpia:** la plantilla madre en Git conserva únicamente los packs vectoriales `.svg` originales y **no incluye imágenes raster (`.webp`/`.png`)** para mantener el repositorio ligero y libre de activos sin licencia verificada.

---

## Cómo instalar tus propias mascotas (`.webp`, `.png` o `.svg`)

En tu repositorio clonado de estudio (por ejemplo `study_engine_go` o `study_engine_rust`), prepara una carpeta local con las 4 poses base obligatorias (`professor`, `pointer`, `warning`, `celebrate`) y opcionalmente escenas extra en formato `.webp`, `.png` o `.svg`, y valida/instala atómicamente con:

```bash
python3 scripts/render_infographic.py install-mascot \
  --slug "go" \
  --source-dir ~/ruta/a/mis-mascotas \
  --credits-author "Nombre del autor (ej. Renee French para arte derivado del Go Gopher)" \
  --credits-license "CC BY 4.0" \
  --credits-source "https://go.dev/blog/gopher" \
  --force \
  --json
```

Reglas verificadas determinísticamente por `install-mascot`, `scripts/doctor.py` y `scripts/validate_repo.py`:
- **Magic bytes reales (Python stdlib, cero Pillow):** `RIFF....WEBP` (`VP8`/`VP8L`/`VP8X`) para `.webp`, `\x89PNG\r\n\x1a\n` + `IHDR` para `.png`, y XML whitelist sin `<script>`/`on*` para `.svg`.
- **Peso acotado:** límite por defecto de `1 MiB` por archivo (configurable con `--max-bytes`).
- **Respaldo intacto:** al usar `--force` sobre un pack existente (como `go/` o `python/`), los `.svg` de respaldo se preservan intactos junto a tus nuevos `.webp`/`.png`.

---

## Packs personalizados instalados

<!-- Las atribuciones añadidas con --credits-* o desde <source-dir>/CREDITS.md se registran automáticamente debajo de esta línea. -->
