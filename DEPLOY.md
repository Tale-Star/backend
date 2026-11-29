# CPU demonstration branch

This branch keeps accounts, password hashing, JWT sessions, parental PINs, authoring,
favorites, library entries and owned media access backed by the real persistent database.
Only image/music inference is replaced with pre-generated Tale Star media. No GPU,
ComfyUI, ACE-Step, model downloads, personal database or demo credentials are included.

## Start on the VM with Supabase PostgreSQL

Use the standalone `deploy` checkout. In the Supabase Connect panel, copy the
**Session pooler** PostgreSQL URI on port **5432** for the database that will hold
Tale Star's tables. Use the same table-owner database login for migration, API and
worker. URL-encode special characters in its password. Download the project CA from
the Supabase database settings and put it in a directory outside the checkout,
readable by container UID 10001. Compose mounts the directory read-only.

In a private, untracked environment file, set the following values. The sample
values are placeholders. Generate a private random signing key of at least 32 bytes,
and set the exact deployed web origin for CORS.

```dotenv
DATABASE_URL='postgresql+psycopg://postgres.PROJECT_REF:URL_ENCODED_PASSWORD@aws-0-REGION.pooler.supabase.com:5432/postgres?sslmode=verify-full&sslrootcert=/run/talestar-db-ca/supabase-ca.crt'
SUPABASE_CA_DIRECTORY=/absolute/path/to/database-ca
JWT_SECRET_KEY=REPLACE_ME
CORS_ORIGINS=["https://your-web.example"]
```

A plain `postgresql://` URI is also accepted. Supabase pooler hosts require
`verify-full`, which verifies the certificate and hostname. If `sslrootcert` is
omitted, the driver uses the system trust store.
See [Supabase session pooler connections](https://supabase.com/docs/guides/database/connecting-to-postgres)
and [Supabase SSL configuration](https://supabase.com/docs/guides/platform/ssl-enforcement).

For the Azure gateway deployment, set `TALESTAR_DOMAIN` and, if the web build is
outside `./web-dist`, set `TALESTAR_WEB_DIST` to its directory. Use both Compose
files from the checkout. `compose.azure.yaml` loads `deploy/Caddyfile`, waits for
the API's health check and configures Uvicorn to trust the Caddy container address.
`deploy/bootstrap-ubuntu.sh` installs the VM's Docker and Compose prerequisites.

```sh
docker compose --env-file /path/to/private.env -f compose.yaml -f compose.azure.yaml up -d --build --wait
docker compose --env-file /path/to/private.env -f compose.yaml -f compose.azure.yaml ps
docker compose --env-file /path/to/private.env -f compose.yaml -f compose.azure.yaml exec api alembic current
```

The CPU worker starts after the API finishes migrations and becomes healthy.
The expected revision is `20261129_0004`. PostgreSQL stores the account, authoring,
library and job records. The `demo-data` volume persists generated and imported
media and holds the worker lock. Keep both the database and the volume when restoring
the service. Changing `DATABASE_URL` selects the target database. Copying data from
an existing SQLite demo requires a separate migration.

The PostgreSQL migration enables RLS without client policies on the nine application
tables and `alembic_version`. It revokes table privileges from `PUBLIC` and from
`anon`, `authenticated` and `service_role` when present. FastAPI and the worker
use the database owner login, with account ownership enforced by FastAPI.
For managed deploy verification, check all ten tables for RLS and confirm that
`anon` and `authenticated` have no table grants.

For local Compose use, run with `compose.yaml` and leave `DATABASE_URL` empty to
store SQLite in `demo-data`.
Use a single API process and one worker that share the volume. Login and registration
are limited per client IP to 10 and 5 attempts per five minutes, respectively. PIN
updates and validation each allow five attempts per account per five minutes. The API
returns HTTP `429` with `Retry-After` when a limit is reached. Counts reset when the
API process restarts. If deployed behind a proxy, set `FORWARDED_ALLOW_IPS` to the
trusted immediate proxy peer address as seen by Uvicorn. Use the peer IP or a narrowly
scoped CIDR and ensure the proxy supplies the actual client address.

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

Local checks use the CPU deployment image and disposable PostgreSQL 17. Run the
development suite with `uv sync --locked --extra dev` and
`uv run --no-sync pytest -m 'not model_integration'`. The real-model suite is opt-in.
