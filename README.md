# Tale Star Backend

Backend de Tale Star, plataforma educativa para crear cuentos ilustrados y gestionar imágenes y música generadas con IA.

## Technologies

Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · SQLite WAL · Docker · Docker Compose · PyTorch · CUDA · Diffusers · Z-Image-Turbo · ACE-Step 1.5 · Pytest · Ruff · Mypy

## API

- Health: `GET /health`, `GET /api/v1/health`
- Authentication: `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `PUT /api/v1/auth/parental-pin`, `POST /api/v1/auth/parental-pin/validate`
- Creative Authoring: `POST/GET` `/api/v1/characters`, `/api/v1/scenarios`, `/api/v1/style-profiles`, `/api/v1/stories`; `GET/PATCH/DELETE` on their item routes.
- Story Pages: `POST/GET /api/v1/stories/{story_id}/pages`; `GET/PATCH/DELETE /api/v1/stories/{story_id}/pages/{page_id}`
- Generative Media: `POST /api/v1/generations/images`, `POST /api/v1/generations/music`, `GET /api/v1/generations/{job_id}`
- Content Library: `GET/POST /api/v1/library`, `GET/PATCH/DELETE /api/v1/library/{item_id}`
- Media: `GET /api/v1/media/assets/{asset_id}`, `GET /api/v1/media/{asset_key}`

## Local API documentation

- `http://<host>:<port>/docs` — Swagger UI
- `http://<host>:<port>/redoc` — ReDoc
- `http://<host>:<port>/openapi.json` — OpenAPI schema

## Docker

```sh
docker compose build
docker compose run --rm api alembic upgrade head
docker compose up
```

## Model weights

The repository contains model configuration and verified download metadata only. Do not commit
model weights. Copy `.env.example` to `.env` and set `ACESTEP_PROJECT_ROOT` to an installed
ACE-Step 1.5 source checkout. On the first generation, the worker downloads the selected ACE-Step
1.5 Turbo checkpoint, its 5 Hz language model, the Qwen3 0.6B embedder, and VAE into the Hugging
Face cache. Z-Image-Turbo is fetched by Diffusers on the first image generation. Selected LoRAs
are fetched on demand and SHA-256 checked before use.

The three registered profiles are `Flat Anime Style`, `Amelicart Illustration`, and `Flat Color`.
Create a Tale Star StyleProfile with one of these names to select that LoRA from the UI. Its
`visual_settings` may override `zimage_lora_asset` (`flat_anime_style_zit`,
`amelicart_illustration`, or `flat_color_zimage_base`) and `zimage_lora_scale` (0 through 2).
The configured cache, LoRA directory, and ACE-Step checkpoint directory are outside this
checkout by default. A local copy in the Tale Star workspace is reused after checksum validation.

To prefetch ACE-Step checkpoints and the registered LoRAs before the first generation, run from this directory:

```sh
python -m scripts.download_models
```

The ACE-Step prefetch needs several gigabytes of disk space and an internet connection.
Z-Image-Turbo and its translation model are fetched lazily by their adapters. You may set
`MODEL_DOWNLOADS_ENABLED=false` to require all weights to be preloaded. The prompt translator
`Helsinki-NLP/opus-mt-es-en` is fetched only when a Spanish image prompt needs translation; it
runs on CPU. Character `@mentions` are resolved against the authenticated user's stored
characters before a generation job is queued, so the saved job contains the actual character
descriptions rather than only their names.


## Generación de imágenes y música: configuración de octubre de 2026

- Imágenes: Z-Image-Turbo BF16, 512 × 512, 8 pasos, una imagen por solicitud.
  Se mantienen los tres LoRA, sus pesos y su selección existentes. El text encoder
  y VAE se cargan desde el paquete Diffusers del modelo; no se sustituyen por archivos
  CLIP/VAE de un workflow ComfyUI sin identificar y verificar su compatibilidad.
- Reescalado: Pillow/Lanczos en CPU, factor 2, salida PNG de 1024 × 1024.
  `ZIMAGE_UPSCALE_FACTOR=1` permite desactivarlo. No descarga otro modelo ni inventa
  detalle: es interpolación, no superresolución neuronal. Las dimensiones en el
  resultado del job corresponden al PNG final.
- Seed aleatoria por defecto en cada generación; una Seed explícita se respeta para
  reproducir un resultado, incluido el valor 0.
- Scheduler FlowMatchEulerDiscreteScheduler, shift estático 1.0
  (`ZIMAGE_SCHEDULER_SHIFT`), no 1 %. No se afirma equivalencia exacta con el
  scheduler `simple` de ComfyUI. Se conserva generación completa desde ruido.
- Música: ACE-Step 1.5 Turbo ya utilizaba 8 pasos y se mantiene en 8, con batch 1.
  `Duration` admite enteros entre 30 y 210 segundos (inclusive), para canciones e
  instrumentales. Las secciones Chorus no tienen un límite separado. La API
  rechaza duraciones fuera de rango con 422; el worker también valida jobs antiguos
  antes de cargar modelos y los marca Failed si son incompatibles, sin truncarlos.

La configuración anterior ya generaba imágenes a 512 × 512 con 8 pasos. Por tanto,
este cambio entrega un PNG mayor con un pequeño coste de reescalado; no demuestra
una reducción frente al tiempo previo. Ahorra difusión frente a generar nativamente
a 1024 × 1024, pero los tiempos dependen de GPU, offload, LoRA y calentamiento.
Los logs separan segundos de inferencia y de reescalado. La calidad y el rendimiento
con modelos reales deben medirse en el hardware donde se ejecutarán.

### Prompts y revisión adulta

`app/generative_media/domain/generation_policy.py` centraliza el negative prompt
en inglés solicitado, incluyendo contenido sexual, sangre, cadáveres, violencia y
defectos visuales. También incluye `background`, `objects` y `side view`: estos
términos pueden entrar en conflicto con escenas u objetos solicitados si se activa CFG.

Z-Image-Turbo se ejecuta por defecto con `ZIMAGE_GUIDANCE_SCALE=0.0`, conforme al
[modelo oficial](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo). En ese modo el
negative prompt no modifica la inferencia. El adaptador lo envía explícitamente y
añade una orientación positiva apropiada para niños. Configurar CFG mayor que cero
habilita condicionamiento negativo en Diffusers, a costa de cálculo adicional y
posibles cambios de calidad en Turbo; requiere evaluación previa.
Referencia de implementación: [ZImagePipeline v0.37](https://github.com/huggingface/diffusers/blob/v0.37.0/src/diffusers/pipelines/z_image/pipeline_z_image.py).

El control léxico de solicitudes detecta términos explícitos en español e inglés,
también en descripciones de personajes y estilos, antes de encolar y antes de inferir.
No es un clasificador semántico ni de imágenes: puede rechazar negaciones benignas
y no detectar eufemismos u ofuscaciones. No garantiza que la imagen generada sea
segura. La revisión adulta completa sigue siendo obligatoria.

### Términos del servicio

`GET /api/v1/legal/terms` publica sin autenticación la versión 1.1 (2026-10-30),
referenciada también desde OpenAPI. Define la responsabilidad del adulto por sus
instrucciones, revisión de todas las imágenes/textos y escucha completa del audio,
selección, publicación y uso supervisado con menores. Conserva responsabilidades
imperativas del proveedor y derechos irrenunciables; no promete exoneración total.
Referencia normativa: [Código de Protección y Defensa del Consumidor, Ley 29571](https://www.gob.pe/institucion/indecopi/normas-legales/1244218-29571/).
La publicación de términos no acredita aceptación individual; el backend actual
no registra versión ni fecha de aceptación de cada usuario. La pantalla de términos
del frontend debe mostrar la misma obligación y versión.

Al actualizar una instalación, revisar el `.env` real: sus valores prevalecen sobre
los defaults. Instalar las dependencias actualizadas y reiniciar API/worker; para
Docker reconstruir ambas imágenes. Los cambios en el repositorio no reinician una
instancia ya ejecutándose ni publican un despliegue.
