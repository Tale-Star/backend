# CPU demonstration branch

This branch keeps accounts, password hashing, JWT sessions, parental PINs, authoring,
favorites, library entries and owned media access backed by the real persistent database.
Only image/music inference is replaced with pre-generated Tale Star media. No GPU,
ComfyUI, ACE-Step, model downloads, personal database or demo credentials are included.

## Start

Set a private random `JWT_SECRET_KEY` in the server environment (at least 32 characters).
Set `CORS_ORIGINS` to the deployed web origin. Store these values outside Git.

```sh
docker compose up -d --build
```

The API runs migrations before becoming healthy; the CPU worker then starts.
`demo-data` persists SQLite, account data and copied media across restarts.
Mount persistent storage at `/var/lib/talestar` when using another hosting provider.
Use one API/worker pair sharing that filesystem, with HTTPS at the hosting proxy.
No cloud deployment is performed by these files.

## Populate an account

Register through the normal web/mobile registration page with your own password and PIN.
Then import the included public catalog into that existing account:

```sh
docker compose exec api python -m worker.seed_demo --email your-demo-account@example.com
```

This imports four short four-page stories, four real pre-generated songs, the retained
test illustrations, three characters, three scenarios and the three existing styles.
It creates independent asset IDs, paths and database rows per account. Repeating the
command preserves edits, favorites and deletions. It reuses existing owned characters,
scenarios and styles with matching names. Login does not re-import deleted content.

## Simulated generation

The web and mobile apps use the same `/api/v1` endpoints as `main`: POST a job,
poll Pending/Processing/Succeeded/Failed, download its authenticated `asset_id`,
then save it to the library. Each result is a new owned asset. Requests do not run
an AI model. The prompt and seed select a fixture deterministically; fixture content
does not adapt characters, style, voice or genre to the request.

All music fixtures are Spanish songs. Their actual language and source BPM are
returned, including when a different language/tempo was requested. Requested audio
duration (30–210 seconds) is honored by trimming/looping and re-encoding locally with
FFmpeg; audio metadata describes the delivered file. `DEMO_GENERATION_DELAY_SECONDS`
sets the small processing delay and defaults to 2 seconds. Story text remains editable
using the existing authoring endpoints; the four included stories are initial templates.

## Connect clients

Web: set `VITE_API_BASE_URL=https://your-api.example/api/v1` at build time.
Mobile: configure its existing API base URL to that same server; `localhost` on a phone
refers to the phone. Generation endpoints and AR library asset contracts are unchanged.
The Android AR engine continues to run locally on supported devices.

`fixtures/catalog.json` contains only sanitized generated media metadata and story
templates. PNG prompts and FLAC comments have been removed; SHA-256 checksums are
verified when the worker starts. The fixtures come from retained local product tests.

## Validation

The branch passed 92 CPU tests (3 opt-in real-model integration tests excluded), Ruff
and Mypy. The built deployment image was also exercised over HTTP: registration,
login, correct/incorrect PIN validation, idempotent import, four stories with four
accessible images each, new image/music jobs, library saves, 401/404 ownership checks
and persistence after restarting both containers. A requested 61-second song decoded
to exactly 61 seconds. The image contains neither PyTorch nor ACE-Step and the worker
has no GPU device reservation. The sanitized catalog contains 17 PNGs and four FLACs.
