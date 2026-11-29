> This is the CPU demonstration branch. Generation replays recorded media; accounts and data remain real. See [DEPLOY.md](DEPLOY.md) for the deployment instructions. The real GPU backend is on main.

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
Face cache. With `IMAGE_GENERATOR=zimage`, Diffusers fetches Z-Image-Turbo on the first image
generation. The worker downloads selected LoRAs on demand and verifies their SHA-256 before use.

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
runs on CPU. `PROMPT_TRANSLATION_CPU_THREADS=2` caps PyTorch intra-op threads during
translation. The worker restores its previous thread count before model generation.
The logs report cold model loading and translation inference separately. Character `@mentions` are resolved against the authenticated user's stored
characters before a generation job is queued, so the saved job contains the actual character
descriptions rather than only their names.


## Generación con ComfyUI residente

Configura `IMAGE_GENERATOR=comfyui` en el worker para usar el grafo de inferencia de BUMBI.
El worker conserva la cola de Tale Star, la traducción de prompts, las políticas de contenido,
los LoRA seleccionados por StyleProfile, la semilla y la entrega del PNG autenticado. ComfyUI
mantiene los modelos en memoria entre imágenes consecutivas y los libera antes de que ACE-Step
use la GPU. Ejecuta un worker de Tale Star y una instancia privada de ComfyUI dedicada a ese worker
por GPU para que la transferencia de memoria y las mediciones sean consistentes.

1. Instala una versión de ComfyUI con Z-Image-Turbo y coloca los pesos en sus directorios de modelos.
   `diffusion_models/z_image_turbo_bf16.safetensors`, `text_encoders/qwen_3_4b.safetensors`
   y `vae/ae.safetensors` son los nombres predeterminados. Los LoRA de los perfiles deben estar
   en el directorio `loras` del servidor ComfyUI con los nombres del catálogo de
   `app/generative_media/infrastructure/model_assets.py`. Verifica sus SHA-256 contra ese catálogo.
   Si un perfil local usa `lora_path`, instala ese archivo en ComfyUI con el mismo nombre de archivo.
2. Inicia ComfyUI en GPU con acceso privado y, para evitar guardar prompts en archivos temporales,
   con `--disable-metadata`. El grafo usa nodos nativos. En Windows portable, desde la raíz
   `ComfyUI_windows_portable`, puedes usar este comando:

   ```powershell
   .\python_embeded\python.exe -s .\ComfyUI\main.py --windows-standalone-build --listen 127.0.0.1 --port 8188 --disable-all-custom-nodes --disable-metadata
   ```

3. Usa `COMFYUI_URL=http://127.0.0.1:8188` si el worker es nativo. Docker Desktop usa
   `http://host.docker.internal:8188` por defecto en `compose.yaml`. Configura el acceso
   desde el contenedor en la red privada que utilice tu instalación. Reinicia el worker
   después de cambiar los valores.

El grafo conserva latent SD3, AuraFlow con shift 1, Euler/simple, CFG 1, denoise 1 y VAE decode.
`.env.example` y Compose usan 512 × 512, 8 pasos y reescalado Lanczos ×2 para conservar
la salida anterior de 1024 × 1024. Este perfil se midió en 20,63 s en el adaptador real,
con semilla nueva 2026112812 y los modelos ya cargados; incluye preparación y PNG, sin
cola HTTP. Para el perfil de referencia BUMBI configura `COMFYUI_WIDTH=720`,
`COMFYUI_HEIGHT=720`, `COMFYUI_INFERENCE_STEPS=12`, `COMFYUI_UPSCALE_FACTOR=1`.
Esos son también los defaults internos del adaptador cuando no se proporciona un perfil.
Las escalas de LoRA se toman del
perfil elegido. Un perfil Flat Color con `zimage_lora_scale=1.0` reproduce la escala
que usa BUMBI. Las opciones restantes se documentan en `.env.example`.

En el perfil que conserva la salida de 1024 × 1024, otra prueba real del cliente frontend
midió 42,75 s tras reiniciar/cargar los modelos (41,26 s de worker), y 10,08 s al
regenerar con una semilla nueva y el mismo prompt (6,94 s de worker). En esta última
se reutilizó el condicionamiento de texto, pero KSampler volvió a ejecutarse; no se
reutilizó la imagen. Los resultados varían con el prompt, el estilo y la carga del equipo.
Con un prompt distinto en español y semilla 2026112815, la API entregó el PNG en
20,15 s: 0,75 s de cola, 18,43 s de procesamiento, 0,89 s preparando el prompt y
17,02 s en ComfyUI. KSampler se ejecutó de nuevo. Se conserva la misma resolución
nativa, los 8 pasos y el reescalado que usaba la configuración anterior de la aplicación.

`COMFYUI_TIMEOUT_SECONDS` limita la espera por una imagen. Si ComfyUI ya aceptó el trabajo
al vencer el plazo, termina de procesarlo en su propia cola. `COMFYUI_HANDOFF_TIMEOUT_SECONDS`
limita cuánto espera el worker para ceder la GPU antes de ejecutar música. Los fallos se
reflejan en el estado del trabajo. `IMAGE_GENERATOR=zimage` selecciona Diffusers.

### Medición de latencia

Para comparar ComfyUI directo con Tale Star, usa los mismos pesos, prompt ya preparado, LoRA,
dimensiones, pasos, sampler y semilla en ambos recorridos. Usa semillas distintas entre ensayos
para que ComfyUI vuelva a ejecutar KSampler. Separa el primer ensayo, que carga los modelos, de
los ensayos siguientes. El adaptador escribe `comfy_queue_seconds`, `comfy_execution_seconds`,
`cached_sampler` y los tiempos de preparación, descarga y codificación. El worker escribe
`queue_seconds` y `processing_seconds` para cada trabajo. Excluye los ensayos donde
`cached_sampler=True` al comparar la velocidad de inferencia.

#### Mediciones iniciales en el equipo local

Se midieron con el grafo BUMBI de 720 × 720 y 12 pasos. Las ejecuciones de ComfyUI
volvieron a ejecutar KSampler. Estas mediciones preceden al límite de hilos de Marian.

| Recorrido | Tiempo medido | Preparación del prompt |
| --- | ---: | ---: |
| ComfyUI directo, primera imagen | 34,13 s | — |
| ComfyUI directo, modelos cargados | 16,40 s | — |
| Worker, prompt en inglés | 27,86 s | 3,70 s |
| Worker, primera traducción al inglés | 174,69 s | 150,06 s |
| Frontend a PNG, traductor y ComfyUI cargados | 25,18 s | 0,84 s |

El último recorrido incluye la solicitud del frontend, la espera en la cola y la entrega del PNG.
El worker registró 24,72 s de procesamiento y ComfyUI registró 23,37 s de ejecución para ese
trabajo. La prueba de Diffusers se detuvo durante la carga de pesos después de unos 13 minutos
bajo presión de memoria.

#### Mediciones con el límite de dos hilos de Marian

| Recorrido | Tiempo total hasta el PNG | Procesamiento del worker | Preparación del prompt | Ejecución de ComfyUI |
| --- | ---: | ---: | ---: | ---: |
| API, primera imagen en español tras reiniciar el worker y liberar los modelos de memoria en ComfyUI | 50,14 s | 47,02 s | 13,39 s | 33,04 s |
| Frontend, imagen en español con los modelos cargados | 30,18 s | 29,19 s | 0,73 s | 27,91 s |
| ComfyUI directo, referencia BUMBI con LoRA Flat Color a 1,0 | 29,97 s | — | — | — |
| Frontend, otra imagen tras cambiar de nuevo al estilo de la aplicación | 32,73 s | 31,80 s | 0,72 s | 30,56 s |

En la primera solicitud, Marian ocupó 13,39 s. La importación de PyTorch y Transformers
tomó 2,15 s y 2,45 s, respectivamente. Cargar el tokenizador tomó 2,62 s, cargar los pesos
tomó 5,43 s y la inferencia tomó 0,74 s. La espera en la cola de Tale Star fue de 0,88 s.
El arranque en frío se refiere al worker y a los modelos de ComfyUI. La caché de archivos
del sistema operativo seguía disponible de los ensayos anteriores.

Las tres pruebas ejecutaron KSampler. El frontend envió una sola solicitud ante tres
llamadas concurrentes y generó el PNG con semilla `2026112809`. El perfil Flat Color de
Tale Star conservó su escala de 0,75. La referencia BUMBI usó escala 1,0, semilla `2026112810`
y los ajustes de 720 × 720, 12 pasos, CFG 1 y Euler/simple.

Se generaron cuatro canciones con ACE-Step. La última produjo 30 s de audio y tomó
240,34 s con el modelo frío.

## Configuración de Diffusers y ACE-Step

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

En Diffusers, Z-Image-Turbo se ejecuta por defecto con `ZIMAGE_GUIDANCE_SCALE=0.0`, conforme al
[modelo oficial](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo). En ese modo el
negative prompt no modifica la inferencia. El adaptador lo envía explícitamente y
añade una orientación positiva apropiada para niños. Configurar CFG mayor que cero
habilita condicionamiento negativo en Diffusers, a costa de cálculo adicional y
posibles cambios de calidad en Turbo; requiere evaluación previa.
Con `COMFYUI_GUIDANCE_SCALE=1.0`, el muestreador de ComfyUI también usa el condicionamiento positivo.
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
