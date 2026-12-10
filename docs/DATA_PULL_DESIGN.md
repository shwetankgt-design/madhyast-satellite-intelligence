# Data pull design

How satellite imagery is requested, fetched, tracked and traced. Applies from migration `0005`.

## Why it changed

Before, a pull was a single `ingest_scenes` job. That caused five problems:

| Problem | Effect |
|---|---|
| One job per pull | A year-long backfill ran as one long job. One archive timeout restarted the whole window. |
| No pull record | Nobody could see who asked for a pull, why, or what it produced. |
| No lineage | A scene or farm value could not be traced back to the pull that brought it in. |
| Fixed look-back | The scheduler always searched the last 10 days. After an outage longer than 10 days, images were silently missed. |
| No guard rails | There was no preview, cancel or retry for part of a pull, and two overlapping pulls could run at once. |

## Model

```mermaid
flowchart LR
  A[Person / scheduler / API] -->|plan, then start| P[data_pull]
  P -->|1 per region x 15-day window| C[pull_chunk jobs]
  C -->|STAC search, failover| S[scene, pull_id]
  S -->|if auto_process| J[process_scene jobs, pull_id]
  J --> O[farm values, 10 m grids]
  C --> W[ingest_watermark]
  P -->|when all jobs finish, recent window| E[evaluate_rules]
```

- **`data_pull`**: sensor, region (or all), window, mode (`range` | `incremental`), trigger (`manual` | `schedule` |
  `api`), reason, options (`max_cloud`, `auto_process`, `evaluate_after`), status and summary.
- **`job.pull_id`, `scene.pull_id`**: lineage. Progress is always recomputed from the jobs, so the counts cannot drift.
- **`ingest_watermark`**: per sensor and region, the date up to which the archive was searched with no gaps. It
  moves forward only when a finished window joins on to what is already covered.

## Behaviour

| Rule | Value | Where |
|---|---|---|
| Chunk size | 15 days per region | `pulls.CHUNK_DAYS` |
| Longest pull | 400 days, end not in the future | `pulls.MAX_DAYS` |
| Catch-up overlap | 3 days before the watermark (late-published scenes) | `pulls.LATE_ARRIVAL_DAYS` |
| Freshness | fresh ≤ 7 days, aging ≤ 14, then stale | `pulls.FRESH_DAYS`, `AGING_DAYS` |
| Concurrency | one active pull per sensor for overlapping windows and regions (409 otherwise) | `create_pull` |
| Reason | required for pulls from the console (≥ 5 characters), audited | `POST /v1/pulls` |
| Rules after pull | only if new images were found and the window ends within 30 days | `pulls.refresh` |
| Retries | each chunk retries with backoff; **Retry failed** re-queues only dead chunks | `queue.fail`, `retry_failed` |
| Cancel | queued chunks and process jobs become `cancelled`; running ones finish | `pulls.cancel` |

Status: `queued → searching → processing → completed`, or `partial` (some jobs dead), `failed` (no chunk succeeded)
or `cancelled`. The worker refreshes a pull after each of its jobs, and refreshes every active pull after reclaiming
stale jobs.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/pulls/preview` | Plan without starting: regions, farms, chunks, images already held, warnings |
| POST | `/v1/pulls` | Start a pull (`reason` required) |
| GET | `/v1/pulls` | List; filter `status`, `trigger` |
| GET | `/v1/pulls/{id}` | Detail: chunks, scenes brought in, progress |
| POST | `/v1/pulls/{id}/cancel` | Cancel an active pull |
| POST | `/v1/pulls/{id}/retry` | Re-queue failed chunks of a partial or failed pull |
| GET | `/v1/pulls/freshness` | Watermark and SLA state per region and sensor |
| POST | `/v1/pipeline/ingest` | Still works: opens a pull (`trigger=api`) |

All need `pipeline:run` and the `datapull` or `pipeline` screen. CLI: `madhyast-sat ingest [--start --end] --reason`.

## Not done yet

- No email or chat alert when freshness becomes stale. It shows on the screen only.
- No per-tenant quota on pull size, beyond the 400-day limit.
- Pulls do not need a second person to approve them.
