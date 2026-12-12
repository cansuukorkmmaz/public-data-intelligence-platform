# Architecture

## Goals

1. **Correctness over convenience.** Every record is validated; invalid data is kept for
   inspection, never silently dropped or loaded.
2. **Idempotency.** Any run can be repeated, interrupted or backfilled without creating
   duplicates or losing revisions.
3. **Traceability.** Every raw row points to the run that last changed it; every run records
   its window and counts; lineage is visible from API call to mart.
4. **Reproducibility.** One command starts the platform; CI proves it on every push.

## Components

| Component | Process | Responsibility |
|---|---|---|
| `postgres` | PostgreSQL 16 | Warehouse database `pdip` + Dagster metadata database `dagster` |
| `migrate` | `pdip migrate` (one-shot) | Applies versioned SQL migrations before anything else starts |
| `dagster-webserver` | Dagster UI / GraphQL | Lineage, run history, manual launches |
| `dagster-daemon` | Dagster daemon | Schedules, run queue (concurrency limits), run monitoring |
| `api` | Uvicorn + FastAPI | Read-only REST API over `marts` and `ops` |
| `dashboard` | Streamlit | Visual exploration; consumes the API only |

All application services share one Docker image and differ only in their command.

## Database layout

```
pdip (database)
├── raw            landing zone, written by Python only
│   ├── earthquakes      record_key = USGS event id
│   ├── weather_daily    record_key = "<city>|<date>"
│   └── fx_rates         record_key = "<date>|<base>|<quote>"
│       columns: record_key PK · payload jsonb · payload_hash · first_seen_at ·
│                last_changed_at · run_id → ops.pipeline_runs
├── ops            operational metadata
│   ├── pipeline_runs    one row per run: window, counts, status, error
│   ├── watermarks       incremental position per source
│   ├── quarantine       rejected records + validation errors
│   └── schema_migrations
├── seeds          dbt seeds (cities)
├── staging        dbt views: typed and renamed
├── intermediate   dbt views: enrichment (nearest city, cross rates)
└── marts          dbt tables: facts, dimensions, aggregates
```

`raw` stores payloads exactly as the API returned them. Parsing and typing happen in dbt,
so a modelling mistake can always be fixed by rebuilding from `raw` without re-calling the
APIs (ELT rather than ETL).

## Incremental loading

| Source | Watermark | Window on next run | Why |
|---|---|---|---|
| earthquakes | max `properties.updated` | `updatedafter = watermark − 10 min`, origin time ≥ window − 30 days | USGS revises events; overlap tolerates late indexing |
| weather | latest completed date | last 3 days re-read | Provider revises recent days |
| fx | latest rate date | last 7 days re-read | Late publication / corrections |

The watermark only moves forward (`GREATEST`) and is written in the same transaction as the
data, so a crash can never advance it past data that was not committed. `pdip ingest
<source> --since YYYY-MM-DD` overrides it for backfills.

## Failure handling

| Failure | Behaviour |
|---|---|
| Network error, 408/425/429/5xx | Retried with exponential backoff and jitter (`tenacity`) |
| Other HTTP errors (4xx) | Not retried; run fails immediately |
| Some records invalid | Quarantined; valid ones loaded |
| Too many records invalid (> `PDIP_MAX_QUARANTINE_RATIO`) | Whole batch rejected, run fails, watermark unchanged |
| Any failure | Run marked `failed` with the error message; Dagster retries the asset |
| dbt test failure | `dbt build` stops downstream models; failure visible as a failed asset check |
| Concurrent schedules | Run queue allows one warehouse-writing run at a time |

## Configuration

All settings are environment variables with the `PDIP_` prefix (see `.env.example` and
`src/pdip/config.py`). Python and dbt read the same variables, so there is a single source
of connection settings. The database password has no default.
