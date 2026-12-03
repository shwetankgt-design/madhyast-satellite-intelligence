# Madhyast Satellite Intelligence: backend

Satellite crop monitoring for any region and any crop: imagery pipeline, configurable rule engine and alert
workflow. The first programme is arecanut in Shivamogga.

- [Architecture](docs/ARCHITECTURE.md)
- [Onboarding any region and crop](docs/ONBOARDING_A_REGION_AND_CROP.md)
- [Data sources and accounts](docs/DATA_SOURCES_AND_ACCOUNTS.md): no login needed for imagery
- [Rule engine guide](docs/RULE_ENGINE.md)
- [UAT guide](docs/UAT_GUIDE.md)
- [Alignment with the Satellite Intelligence v2 design](docs/V2_ALIGNMENT.md)

## Stack

Python 3.12 · FastAPI · SQLAlchemy 2 + GeoAlchemy2 · PostgreSQL 16 + PostGIS 3 · Alembic · rasterio (GDAL) ·
pystac-client · Cloud Run + Cloud SQL + Cloud Scheduler (Terraform).

## Run locally (UAT)

```bash
scripts/run-local.sh            # web console http://localhost:8080 · field app http://localhost:8080/field
scripts/run-local.sh --https    # reachable from a phone on the same Wi-Fi (GPS boundary walk)
scripts/stop-local.sh
```

Loads the UAT snapshot (real survey, processed Sentinel images, alerts) and creates test users. See
[UAT guide](docs/UAT_GUIDE.md).

With Docker:

```bash
cp .env.example .env
docker compose up --build -d
docker compose run --rm api seed --survey /data/farmers.json   # generic library + arecanut programme + survey
docker compose run --rm api create-user admin-1 --name Admin --roles admin
docker compose run --rm api dev-token admin-1
```

The API is at http://localhost:8080/docs.

Without Docker (Postgres with PostGIS already running):

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
export MSAT_DATABASE_URL=postgresql+psycopg://madhyast@localhost:5432/madhyast
.venv/bin/alembic upgrade head
.venv/bin/madhyast-sat seed                                    # indices, crop library, schedules
.venv/bin/madhyast-sat seed --survey ../satellite-v2/farmers.json   # + Shivamogga arecanut programme and survey
.venv/bin/madhyast-sat import-farms my_farms.geojson           # any other region / crop
.venv/bin/madhyast-sat ingest --collection sentinel-2-l2a --start 2026-10-01
.venv/bin/madhyast-sat worker --drain
.venv/bin/madhyast-sat evaluate
.venv/bin/madhyast-sat api --port 8080
```

## Tests

```bash
.venv/bin/ruff check src tests migrations
MSAT_TEST_DATABASE_URL=postgresql+psycopg://madhyast@localhost:5432/madhyast_test .venv/bin/pytest
```

Without `MSAT_TEST_DATABASE_URL`, only the pure unit tests run.

## Deploy to GCP

1. Build and push the image:

   ```bash
   gcloud builds submit --tag asia-south1-docker.pkg.dev/<project>/madhyast-sat/app:<sha>
   ```

2. Apply the infrastructure:

   ```bash
   cd infra/terraform && terraform init -backend-config="bucket=<state-bucket>" -backend-config="prefix=madhyast-sat"
   terraform apply -var-file=prod.tfvars
   ```

3. Run migrations:

   ```bash
   gcloud run jobs execute madhyast-sat-migrate --region asia-south1 --wait
   ```

4. Fill the operator secrets (CDSE password, WhatsApp token, webhook secret) in Secret Manager.
5. Seed once and create the first admin. Run `seed` and `create-user` via a one-off job execution with those args.

## Layout

```
src/madhyast_sat/
  rules/        dsl, metrics, evaluator, loader, lifecycle, governance, runner (simulate), templates, defaults
  ingest/       collection profiles, STAC providers with failover, scene catalogue
  processing/   COG window reads, cloud masks, safe band-maths, per-farm statistics
  weather/      NASA POWER client
  jobs/         Postgres queue, handlers, worker, scheduler tick
  notify/       outbox dispatcher: log, webhook (HMAC), WhatsApp Cloud API
  api/          FastAPI app, routers, schemas
  web/          web console (index.html) and LRP field app (field.html): plain JS, Leaflet, Chart.js
  field.py      field registration: farmer + farm + GPS + walked perimeter
  insights.py   farm health, risk, clusters, coverage, data readiness, command centre, pipeline, calibration
  plot.py       plot intelligence: 10 m grid, zones, patterns, trend, radar estimates, task card, farmer view
  i18n.py       farmer-language text (Kannada draft)
  registry.py   regions, crops, calendars, programmes, admin areas, GeoJSON farm import
  calendar.py   crop-stage calendars (wrap year end, any hemisphere)
  workflow.py   alert transitions, field validations, scouting, boundary updates
  analytics.py  baselines, calibration
  seed.py       survey import with data-quality checks
infra/terraform  Cloud SQL, Cloud Run service + jobs, Scheduler, Secret Manager, IAM, Monitoring
migrations/      Alembic
tests/           unit + PostGIS integration tests
```
