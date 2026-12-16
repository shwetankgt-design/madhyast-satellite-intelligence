# GCP UAT deployment (project `arecanutgt`, asia-south1)

Deployed 8 Dec 2026 with gcloud (no Terraform). This is a **UAT** setup: test-user sign-in protected by a shared
access code, small database. Production should use `infra/terraform` with OIDC sign-in.

## What runs

| Piece | Name | Notes |
|---|---|---|
| Web console + API | Cloud Run service `madhyast-sat` | https://madhyast-sat-277675871567.asia-south1.run.app (field app at `/field`) |
| Database | Cloud SQL `madhyast-sat-db`, PostgreSQL 17 + PostGIS, `db-g1-small`, zonal, daily backup | No public network access; the app connects through the Cloud SQL connector |
| Worker | Cloud Run job `msat-worker` (`worker --drain`) | Run by Cloud Scheduler `msat-worker-trigger` every 5 minutes |
| Scheduler | Cloud Run job `msat-scheduler` (`scheduler-tick`) | Run by `msat-scheduler-trigger` every 5 minutes; enqueues the app's own schedules |
| Photos | Bucket `arecanutgt-msat-media`, mounted at `/media` | Private |
| Images | Artifact Registry `madhyast-sat` | |
| Secrets | `msat-db-url`, `msat-db-password`, `msat-jwt-secret`, `msat-media-key`, `msat-uat-code` | Secret Manager |
| Service accounts | `msat-run` (app and jobs), `msat-scheduler` (starts jobs) | |

Data was loaded from the local UAT database: 1,246 farmers, 342 scenes, 3,075 farm observations, users and rules.

## Sign-in

Open the URL, enter the access code (Secret Manager `msat-uat-code`; a copy is in `.localdb/gcp/uat_access_code`,
which is not in git), then pick a test user.

```bash
gcloud secrets versions access latest --secret msat-uat-code --project arecanutgt
```

Anyone with the code can sign in as any test user, including Admin. Share it only with the UAT team, and change it
with `gcloud secrets versions add msat-uat-code --data-file=-` followed by a new revision of the service.

## Update the app

```bash
TAG=asia-south1-docker.pkg.dev/arecanutgt/madhyast-sat/app:$(git rev-parse --short HEAD)
gcloud builds submit --project arecanutgt --region asia-south1 --tag $TAG .
# database migrations (one-off job running `alembic upgrade head`; database must be running)
gcloud run jobs deploy msat-migrate --project arecanutgt --region asia-south1 --image $TAG --execute-now --wait
gcloud run services update madhyast-sat --project arecanutgt --region asia-south1 --image $TAG
gcloud run jobs update msat-worker --project arecanutgt --region asia-south1 --image $TAG
gcloud run jobs update msat-scheduler --project arecanutgt --region asia-south1 --image $TAG
```

Schema changes: run `alembic upgrade head` as a one-off job with the same settings before updating the service.

## Opening hours: 9:00 AM to 6:00 PM IST, Monday to Friday

Start, open and background jobs run Monday to Friday only. The 18:00 close and 18:05 stop run every day, so a site opened by hand at the weekend still closes in the evening.

| Time (IST) | Scheduler job | Action |
|---|---|---|
| 09:00 | `msat-db-start` | Database on (`activationPolicy ALWAYS`) |
| 09:05 | `msat-site-open` | Site open to everyone (ingress all) |
| 09:00 to 17:55 | `msat-scheduler-trigger`, `msat-worker-trigger` | Background work every 5 minutes |
| 18:00 | `msat-site-close` | Site closed (ingress internal only; visitors get a Google 404 page) |
| 18:05 | `msat-db-stop` | Database off (`activationPolicy NEVER`) |

Work due outside hours (for example the 6-hourly image search) runs at the first tick after 9:00. To open outside
hours, run `gcloud scheduler jobs run msat-db-start --location asia-south1 --project arecanutgt`, then the same for
`msat-site-open`.

## Cost (approximate, asia-south1)

Cloud SQL `db-g1-small` with 20 GB is the main fixed cost, roughly USD 30 to 40 a month. Cloud Run scales to zero;
the worker runs for a few minutes every 5 minutes. To pause everything:

```bash
gcloud scheduler jobs pause msat-worker-trigger msat-scheduler-trigger --location asia-south1 --project arecanutgt
gcloud sql instances patch madhyast-sat-db --activation-policy NEVER --project arecanutgt
```

## Boundary master (once, or when the files change)

Upload the three geoBoundaries India files (simplified ADM1, ADM2, ADM5) to `gs://arecanutgt-msat-media/boundaries/`,
then run the loader after `msat-migrate`:

```bash
gcloud run jobs deploy msat-boundaries --project arecanutgt --region asia-south1 --image $TAG \
  --service-account msat-run@arecanutgt.iam.gserviceaccount.com \
  --set-cloudsql-instances arecanutgt:asia-south1:madhyast-sat-db \
  --set-env-vars MSAT_ENV=local,MSAT_AUTH_MODE=local \
  --set-secrets MSAT_DATABASE_URL=msat-db-url:latest,MSAT_LOCAL_JWT_SECRET=msat-jwt-secret:latest \
  --add-volume name=geo,type=cloud-storage,bucket=arecanutgt-msat-media \
  --add-volume-mount volume=geo,mount-path=/geo --memory 1Gi --task-timeout 3600 --max-retries 0 \
  --command sh --args="^;^-c;cd /geo/boundaries && madhyast-sat load-boundaries IN 1 ADM1.geojson && madhyast-sat load-boundaries IN 2 ADM2.geojson && madhyast-sat load-boundaries IN 3 ADM5.geojson" \
  --execute-now --wait
```
