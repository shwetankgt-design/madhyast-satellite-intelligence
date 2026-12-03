# Madhyast Satellite Intelligence: monitoring backend architecture

## 1. What it does

The platform works for any region on Earth and any crop. Regions, crops, crop calendars and monitoring
programmes are configuration, not code. Madhyast's first programme is arecanut in Shivamogga; see
[ONBOARDING_A_REGION_AND_CROP.md](ONBOARDING_A_REGION_AND_CROP.md) for adding others.

Every few hours the platform finds new Sentinel-2 (optical) and Sentinel-1 (radar) images over every
enabled region, searching only where monitored farms are. It reads only the pixels that cover monitored farms, computes vegetation, moisture and water indices
per farm, joins daily weather, and runs a **configurable rule engine** that raises explainable alerts. Alerts go
to Local Resource Persons (LRPs) for field checks, and their findings flow back to measure each rule's precision
and recall.

## 2. Components

```mermaid
flowchart LR
  subgraph Sources["Free data sources (no login needed)"]
    PC[Microsoft Planetary Computer<br/>Sentinel-2 L2A, Sentinel-1 RTC]
    ES[Earth Search on AWS<br/>Sentinel-2 L2A failover]
    CDSE[Copernicus Data Space<br/>optional, free account]
    NP[NASA POWER<br/>daily rain, humidity, temp]
  end

  subgraph GCP["Google Cloud, asia-south1"]
    SCH[Cloud Scheduler] -->|every 5 min| TICK[Job: scheduler-tick]
    SCH -->|every 5 min| WRK[Job: worker --drain]
    TICK --> Q[(Postgres job queue)]
    WRK --> Q
    WRK -->|STAC search| PC & ES & CDSE
    WRK -->|HTTP range reads of COGs| PC & ES
    WRK --> NP
    API[Cloud Run: REST API<br/>OIDC + RBAC] --> DB
    WRK --> DB[(Cloud SQL PostgreSQL 16<br/>+ PostGIS 3)]
    SM[Secret Manager] -.-> API & WRK
    MON[Cloud Monitoring<br/>dead-job + uptime alerts] -.-> WRK & API
  end

  WRK -->|outbox| N[LRP app webhook<br/>WhatsApp Cloud API]
  UI[Satellite Intelligence screens<br/>LRP mobile app] --> API
```

| Component | Runs as | Responsibility |
|---|---|---|
| API | Cloud Run service | Farms, alerts, rule sets, simulation, indices, schedules, users, audit |
| Worker | Cloud Run job, `worker --drain` | Executes queued jobs, then exits |
| Scheduler tick | Cloud Run job | Turns due cron schedules (stored in DB, editable via API) into jobs |
| Migrate | Cloud Run job | `alembic upgrade head` before each release |
| Database | Cloud SQL, HA, PITR | Single source of truth; PostGIS for geometry |

One container image serves all four roles.

## 3. Pipeline

```mermaid
sequenceDiagram
  participant S as scheduler-tick
  participant Q as job queue
  participant W as worker
  participant P as Planetary Computer
  participant DB as PostGIS
  S->>Q: ingest_scenes (every 6 h)
  W->>P: STAC search (AOI bbox, cloud < 80%)
  W->>DB: register new scenes
  W->>Q: process_scene per scene
  W->>P: range-read only farm windows (B03 B04 B05 B08 B11 SCL)
  W->>DB: per-farm stats for 6 indices
  W->>Q: evaluate_rules (debounced 15 min per image date)
  W->>DB: load contexts, evaluate live rule set, write alerts + outbox
  S->>Q: dispatch_notifications (every 5 min)
```

**Processing details (from `processing/pipeline.py`):**

- Farms inside a scene are grouped into ~2.5 km clusters. One small window per cluster is read per band,
  so a whole 1 GB scene is never downloaded.
- Read windows are snapped to a 60 m grid so 10 m and 20 m bands line up pixel for pixel.
- DN to reflectance uses each asset's own scale and offset, including ESA's −1000 offset from processing
  baseline 04.00.
- Cloud mask: SCL classes 0, 1, 3, 8, 9, 10, 11, dilated by 2 px.
- Farm mask: the boundary shrunk by 5 m so neighbouring land does not leak in. Small farms fall back to the
  full outline.
- One observation per farm, date and collection. Where tiles overlap, the tile with the most clear pixels wins
  (unique constraint plus advisory lock).

## 4. Data model (main tables)

```mermaid
erDiagram
  PROGRAMME }o--o{ REGION : "covers (array)"
  PROGRAMME }o--o{ CROP : "covers (array)"
  PROGRAMME ||--o{ RULE_SET : "one live at a time"
  CROP ||--o{ CROP_CALENDAR : "stages, per region or default"
  REGION ||--o{ FARM : contains
  CROP ||--o{ FARM : grows
  ADMIN_AREA ||--o{ ADMIN_AREA : parent
  ADMIN_AREA ||--o{ FARM : "lowest level"
  FARM ||--o{ ALERT : "per programme + rule"
```

| Table | Purpose |
|---|---|
| `region` | Any polygon on Earth: country, timezone, imagery collections, cloud limit, weather provider, local admin level names |
| `crop` | Crop library: type (annual/perennial), canopy threshold for location checks |
| `crop_calendar` | Named stages per crop, per region or default; wrap the year end; any hemisphere |
| `programme` | Regions × crops; owns rule sets; exactly one live set each |
| `admin_area` | Admin hierarchy in local vocabulary (district/taluk/village, state/county, province/municipio) |
| `farm` | Region, crop, admin path, area (ha), custom attributes (`attrs`), GPS + quality, walked boundary + FR-GIS-04 result, `monitor_geom`, tier (polygon / pin / none) |
| `scene` | Image metadata, footprint, canonical band hrefs + scaling, processing status |
| `farm_observation`, `farm_index_stat` | Per farm per image: valid pixel share; mean/median/sd/p10/p90/min/max per index |
| `farm_baseline` | Farm's own normal per index per 16-day season period (from past years) |
| `weather_cell`, `weather_daily` | 0.5° cells; one API call per cell, not per farm |
| `index_definition` | **Configurable** band-maths (e.g. `(B08 - B05) / (B08 + B05)`) |
| `rule_set`, `rule_set_rule`, `rule_set_approval` | **Configurable** rules, versioned and approved, per programme |
| `alert`, `alert_event` | Alert (per programme) with evidence trace; full event history |
| `field_validation`, `scouting_report` | LRP ground truth for precision and recall |
| `notification` | Transactional outbox |
| `job`, `schedule` | Work queue and cron schedules |
| `app_user`, `audit_log` | Roles and territory; append-only audit of every change |

Rasters are not stored in the database. Only scene metadata and per-farm statistics are kept.

## 5. Rule engine

See [RULE_ENGINE.md](RULE_ENGINE.md). In short:

- **Rules are data.** Each rule is JSON validated against a schema. Conditions combine `all` / `any` / `not`
  over 13 metrics: index value, change, z-score vs own normal, z-score vs similar farms, trend; weather sum,
  mean, day count, dry spell; farm attribute; data age; and more.
- **Three-valued logic.** Every leaf returns true, false or *unknown* (not enough data). Unknown never fires
  an alert and never clears one.
- **Explainable.** Every alert stores a trace: each condition's value, threshold and result, in plain words.
- **Governed.** draft → in review → approved by two people (never the author) → live. Activation is atomic and
  rollback is one call. Every change is audited.
- **Testable before go-live.** A draft can be simulated over any past window against the live set, scored
  against LRP field checks. Any single rule can be tried on one farm and one date.

## 5a. Global by design

| Concern | How it is handled |
|---|---|
| Projection | Areas and distances use the UTM zone of each shape (north or south); processing uses each scene's own CRS |
| Seasons | Crop calendars per crop and region, not hard-coded months; stages may wrap the year end |
| Admin units | `admin_area` hierarchy with local level names; rules and filters use those names |
| Units | Hectares stored; acres derived |
| Imagery search | Per region, only 1° cells that hold monitored farms; global Sentinel-1/2 coverage |
| Weather | NASA POWER (global, daily); provider is a per-region setting |
| Rules | Scoped by crops, regions, areas, stages; custom farm attributes as `custom.<key>` |
| Governance | One live rule set per programme; separate approvals, alerts and dedupe per programme |
| Similar farms | Cohort fields configurable per rule set (default region + crop + irrigation) |

## 6. Security

| Concern | Control |
|---|---|
| Identity | OIDC JWT, verified against the IdP's JWKS (Google Identity Platform, Azure AD or Keycloak). Local HS256 tokens are refused outside local/test |
| Authorisation | Roles stored in `app_user` (admin, rule_author, rule_approver, analyst, field_officer, viewer, service); permission check on every route |
| Field data | Field officers see and act only on alerts assigned to them |
| Rule changes | Two-person approval; author and submitter cannot approve |
| Secrets | Secret Manager only; never in images or logs |
| Database | Cloud SQL connector (IAM), TLS only, no authorised networks, HA, 30-day backups, point-in-time recovery |
| Index formulas | Parsed by a safe AST evaluator: arithmetic and an allow-list of functions only |
| Personal data (DPDP Act 2023 in India, GDPR/LGPD elsewhere) | No message to a farmer without recorded consent; audit log of every access-changing action |
| Edge | Put an HTTPS load balancer + Cloud Armor in front of the API for WAF and rate limits |

## 7. Reliability

- **Queue:** `FOR UPDATE SKIP LOCKED`, so any number of workers can run. Retries use exponential backoff and
  end in `dead` after 5 attempts. Stale jobs are reclaimed after a visibility timeout. Dedupe keys stop
  double ingestion.
- **Providers:** tried in order with automatic failover (Planetary Computer, then Earth Search, then CDSE).
- **Idempotency:** reprocessing a scene replaces its observations. One open alert per farm and rule is
  enforced by a partial unique index.
- **Alert hygiene:** dedupe, cooldown after close, hysteresis (N clear evaluations before auto-clear), expiry,
  and escalation after repeated sightings.
- **Monitoring:** log-based alert on dead jobs, uptime check on `/ready`, structured JSON logs with request IDs.

## 8. What the first real run found (Oct–Nov 2026, actual Sentinel-2)

| Fact | Number |
|---|---|
| Surveyed farms | 1,246 |
| GPS points shared by many farms (survey office locations, not farms) | 854 |
| Walked boundaries passing FR-GIS-04 | 10 of 21 |
| Monitorable farms (10 polygons + 85 trusted pins) | 95 |
| Scenes registered / with monitored farms | 141 / 61 |
| Farm observations (Sentinel-2) / cloud-free | 1,491 / 1,093 |
| Pins whose mapped spot shows no areca canopy (water, bare ground) | 13 |

Rule set v2026.3 (approved and activated through the API) pauses crop rules on those 13 locations. A
simulation showed that every nitrogen-stress and yellow-leaf alert under v2026.2 came from them.

Rule set v2026.4 then moved the arecanut seasons from fixed months into the arecanut crop calendar. A
simulation confirmed identical firings, and it went live through the same two-person approval.

**Biggest blocker to scale:** boundary walks. The engine is ready for all 1,246 farms. The data is ready for 95.
