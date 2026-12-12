# Public Data Intelligence Platform

[![CI](https://github.com/YOUR_GITHUB_USERNAME/public-data-intelligence-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/YOUR_GITHUB_USERNAME/public-data-intelligence-platform/actions/workflows/ci.yml)
[![Live data smoke test](https://github.com/YOUR_GITHUB_USERNAME/public-data-intelligence-platform/actions/workflows/live-smoke.yml/badge.svg)](https://github.com/YOUR_GITHUB_USERNAME/public-data-intelligence-platform/actions/workflows/live-smoke.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)

An end-to-end data platform that **ingests** open data from public APIs, **validates** it,
lands it in **PostgreSQL**, **transforms** it with **dbt** into an analytics-ready star
schema, **orchestrates** everything with **Dagster**, and **serves** the results through a
**REST API** and a **dashboard**. The whole stack starts with a single command.

The data focuses on Türkiye and combines three independent sources:

| Source | What | Update pattern | Licence |
|---|---|---|---|
| [USGS Earthquake API](https://earthquake.usgs.gov/fdsnws/event/1/) | Earthquakes (M2.5+) inside a Türkiye bounding box | Near real-time; events are **revised** after publication | Public domain |
| [Open-Meteo](https://open-meteo.com/) | Daily weather for 20 cities | Daily; recent days revised as observations arrive | CC BY 4.0 |
| [Frankfurter](https://frankfurter.dev/) (ECB reference rates) | EUR-based FX rates → TRY cross rates | ECB business days only | ECB data, reuse with attribution |

None of them needs an API key, so anyone can clone the repository and run the full platform.

---

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Public APIs"]
        USGS[USGS<br/>earthquakes]
        OM[Open-Meteo<br/>weather]
        FX[Frankfurter<br/>ECB FX rates]
    end

    subgraph Ingestion["Python ingestion (pdip)"]
        EX[Extract<br/>httpx + retries]
        VAL[Validate<br/>Pydantic]
        LOAD[Idempotent upsert<br/>+ watermark]
    end

    subgraph Postgres["PostgreSQL 16"]
        RAW[(raw.*<br/>JSONB as received)]
        OPS[(ops.*<br/>runs · watermarks · quarantine)]
        STG[(staging.*<br/>typed views)]
        INT[(intermediate.*)]
        MART[(marts.*<br/>facts · dims · aggregates)]
    end

    subgraph Serving
        API[FastAPI<br/>REST API]
        DASH[Streamlit<br/>dashboard]
    end

    USGS & OM & FX --> EX --> VAL
    VAL -- valid --> LOAD --> RAW
    VAL -- invalid --> OPS
    LOAD --> OPS
    RAW -- dbt --> STG -- dbt --> INT -- dbt --> MART
    MART --> API --> DASH
    OPS --> API

    DAG{{Dagster<br/>schedules · lineage · asset checks}} -.orchestrates.-> Ingestion
    DAG -.orchestrates.-> STG
```

More detail: [docs/architecture.md](docs/architecture.md) and the
[architecture decision records](docs/adr/).

## Tech stack

| Concern | Tool | Why |
|---|---|---|
| Language & packaging | Python 3.12, [uv](https://docs.astral.sh/uv/) | Fast, reproducible installs from a lockfile |
| API integration | `httpx` + `tenacity` | Timeouts, retries with exponential backoff and jitter on 429/5xx/network errors |
| Validation | Pydantic v2 | Every record is checked against a schema; failures are quarantined, not dropped silently |
| Storage | PostgreSQL 16 | Layered schemas (`raw` → `staging` → `intermediate` → `marts`) |
| Transformation (ELT) | dbt-core + dbt-postgres | Version-controlled SQL, incremental models, ~70 data tests, docs |
| Orchestration | Dagster | Asset-based lineage across Python *and* dbt, schedules, retries, run queue |
| Serving | FastAPI, Streamlit | Typed, documented REST API; dashboard consumes the API only |
| Quality | pytest, ruff, mypy (strict), pre-commit, gitleaks | 40 tests, 99% coverage, type-checked, secret scanning |
| Delivery | Docker (multi-stage, non-root), Docker Compose, GitHub Actions | One command to run; CI builds and smoke-tests the stack |

## Quick start

Requirements: Docker (with Compose v2) and `make`.

```bash
git clone https://github.com/YOUR_GITHUB_USERNAME/public-data-intelligence-platform.git
cd public-data-intelligence-platform

make up             # creates .env with a random DB password, builds and starts everything
make run-pipeline   # queues the first full run: ingest all sources + dbt build
```

Then open:

| Service | URL |
|---|---|
| Dagster UI (lineage, runs, schedules) | http://localhost:3000 |
| REST API (interactive docs) | http://localhost:8000/docs |
| Dashboard | http://localhost:8501 |

After the first run, schedules keep the data fresh automatically (see
[Orchestration](#orchestration)). `make help` lists every command; `make down` stops the
stack and keeps the data, `make destroy` also deletes it.

## How the data flows

### 1. Ingestion (`src/pdip`)

Each source is a small connector class (`src/pdip/sources/`) that only knows how to compute
its time window, call its API and describe its records. A generic pipeline
(`src/pdip/pipeline.py`) does the rest. Every run:

1. opens a row in `ops.pipeline_runs`;
2. computes the **incremental window** from the source's watermark (`ops.watermarks`);
3. fetches and **validates** every record with Pydantic; invalid ones go to
   `ops.quarantine` with the exact validation errors;
4. applies a **data-quality gate**: if more than 20% of a batch is invalid (configurable),
   the run fails and nothing is loaded, so a broken upstream schema cannot pollute the warehouse;
5. **upserts** valid records into `raw.<table>` keyed by natural key, storing the payload
   *exactly as received* (JSONB) with a SHA-256 hash. Unchanged records are skipped, revised
   ones are updated, so **re-running is idempotent**;
6. advances the watermark and closes the run **in the same transaction** as the load.

Source-specific details worth noting:

* **USGS** revises events (magnitude, location, review status). Querying by `updatedafter`
  instead of origin time, with the watermark set to the latest `updated` timestamp, makes
  revisions flow through as updates. Results are paginated.
* **Open-Meteo** is called once for all 20 cities. Today's partial values are never loaded,
  and the last three days are re-read on every run because they get revised.
* **ECB rates** are stored as published (base EUR). TRY cross rates are derived in dbt.

### 2. Transformation (`dbt/`)

| Layer | Models | Materialisation |
|---|---|---|
| `staging` | `stg_usgs__earthquakes`, `stg_open_meteo__weather_daily`, `stg_frankfurter__fx_rates` | views: typing, renaming, flattening JSONB |
| `intermediate` | `int_earthquakes__nearest_city` (haversine distance), `int_fx__try_cross_rates` | views |
| `marts` | `dim_city`, `dim_date`, `fct_earthquakes` (**incremental**), `fct_weather_daily`, `fct_fx_daily` (change %, 7/30-day moving averages), `agg_earthquakes_daily`, `mart_city_daily_overview` (joins all three sources, with an as-of join for FX rates on weekends) | tables |

**Data tests** (run on every build): uniqueness, not-null, referential integrity,
accepted values, custom generic tests (`accepted_range`, `not_in_future`,
`unique_combination`), source freshness, and singular tests that reconcile aggregates with
facts and check derived FX rates against the source.

### 3. Orchestration (`src/pdip/orchestration/`)

Every ingestion step and every dbt model is a **Dagster asset**, so the UI shows lineage
from the API call down to the final mart, and dbt tests appear as asset checks.

| Job | Schedule (Europe/Istanbul) | What it does |
|---|---|---|
| `earthquakes_job` | every hour at :05 | ingest USGS and rebuild every downstream model |
| `weather_job` | daily 06:15 | ingest Open-Meteo and rebuild downstream models |
| `fx_job` | weekdays 18:30 (after ECB publication) | ingest ECB rates and rebuild downstream models |
| `full_platform_job` | daily 03:00 | everything, including dbt seeds |

Ingestion assets retry with exponential backoff. All jobs share a concurrency tag limited
to one run at a time, so overlapping schedules never run two dbt builds on the same tables.

### 4. Serving

REST API (`src/pdip/api/`), fully documented at `/docs`:

| Endpoint | Description |
|---|---|
| `GET /health` | Liveness + database check |
| `GET /v1/earthquakes` | Filter by date range, minimum magnitude, region; paginated |
| `GET /v1/earthquakes/{event_id}` | Single event |
| `GET /v1/earthquakes/daily` | Daily counts per region |
| `GET /v1/weather/{city}` | Daily weather for a city |
| `GET /v1/fx/latest`, `GET /v1/fx/{currency}` | Latest TRY rates; history with moving averages |
| `GET /v1/cities`, `GET /v1/cities/{city}/overview` | Reference data; cross-source daily city view |
| `GET /v1/pipeline/runs`, `GET /v1/pipeline/sources` | Operational metadata: run history, watermarks, row counts |

The Streamlit dashboard (`dashboard/app.py`) talks only to this API, never to the database.

## Testing

```bash
make install     # uv sync + pre-commit hooks
make lint        # ruff + mypy --strict
make test-unit   # no database needed
make test-db     # throwaway PostgreSQL container on port 5433
make test        # full suite with coverage
```

| Level | What is tested |
|---|---|
| Unit | Window logic, pagination, response flattening, validation rules, retry behaviour, settings, the city list ↔ dbt seed contract |
| Integration | Migrations (idempotent, tamper detection), idempotent loads, revision tracking, quarantine, quality gate, failure bookkeeping, CLI |
| End to end | Real Dagster asset graph (ingestion + `dbt build` with all tests) on mocked APIs, then every API endpoint and a headless render of the dashboard |
| CI | All of the above on every push, plus Docker image build, `docker compose up --wait` smoke test and gitleaks secret scan |
| Live | A separate weekly workflow runs the real pipeline against the live APIs |

HTTP calls in tests are mocked with `respx` using payloads that mirror the real formats, so
the suite is deterministic and runs offline.

## Operations

```bash
make ingest                                         # all sources, outside Dagster
docker compose exec api pdip ingest earthquakes --since 2023-01-01   # backfill
make dbt-build                                      # rebuild + test the warehouse
```

Useful queries:

```sql
-- Latest runs and their outcome
SELECT source, status, started_at, records_inserted, records_updated, records_quarantined
FROM ops.pipeline_runs ORDER BY started_at DESC LIMIT 20;

-- Why were records rejected?
SELECT source, errors, record FROM ops.quarantine ORDER BY quarantined_at DESC LIMIT 10;
```

## Project structure

```
├── src/pdip/
│   ├── sources/          # connectors: earthquakes (USGS), weather (Open-Meteo), fx (ECB)
│   ├── pipeline.py       # generic extract → validate → load with run bookkeeping
│   ├── db.py             # engine + versioned SQL migrations
│   ├── migrations/       # V###__*.sql
│   ├── orchestration/    # Dagster assets, jobs, schedules
│   ├── api/              # FastAPI app and response schemas
│   ├── config.py         # typed settings from environment variables
│   └── cli.py            # `pdip migrate | ingest | sources`
├── dbt/                  # dbt project: staging → intermediate → marts, tests, macros, seeds
├── dashboard/            # Streamlit app (API client)
├── docker/               # Dagster instance/workspace config, Postgres init script
├── tests/                # unit, integration and end-to-end tests
├── docs/                 # architecture and ADRs
├── Dockerfile            # multi-stage, non-root image used by every service
├── docker-compose.yml
└── Makefile
```

## Security and configuration

* No credentials in the repository: every secret comes from `.env` (git-ignored).
  `make env` generates it with a random password from `.env.example`.
* The application **refuses to start** without `PDIP_DB_PASSWORD`; there is no default.
* Containers run as a non-root user; all ports are bound to `127.0.0.1`.
* The API is read-only and uses parameterised SQL only.
* `gitleaks` runs in pre-commit and in CI; Dependabot keeps dependencies up to date.

## Roadmap

- [ ] Read-only database role for the API
- [ ] AFAD (Türkiye's disaster agency) as a second earthquake source, reconciled against USGS
- [ ] Alerting (Slack/e-mail) on failed runs or freshness violations
- [ ] Partitioned historical backfill through Dagster partitions
- [ ] Deployment manifests (Kubernetes / Helm)

## About this project and AI use

This project was written by **Claude (Anthropic's AI model)**: architecture, code, tests,
dbt models, CI and documentation. The repository owner defined the goals and scope, runs
and maintains the platform, and uses it to study data engineering in practice.
The design decisions are explained in [docs/adr/](docs/adr/) so that every choice can be
followed and questioned.

### Türkçe özet

Bu proje; açık kamu veri kaynaklarından (USGS deprem verisi, Open-Meteo hava durumu, ECB
döviz kurları) veri çeken, Pydantic ile doğrulayan, PostgreSQL'e katmanlı olarak yükleyen,
dbt ile analize hazır hale getiren, Dagster ile zamanlayan ve FastAPI + Streamlit ile sunan
uçtan uca bir veri mühendisliği platformudur. Kodun tamamı, proje sahibinin belirlediği
hedefler doğrultusunda Claude (Anthropic) tarafından yazılmıştır. Kurulum için
`make up` ve ardından `make run-pipeline` yeterlidir.

## Licence

Code: [MIT](LICENSE). Data belongs to its providers: USGS (public domain), Open-Meteo
([CC BY 4.0](https://open-meteo.com/en/license)) and the European Central Bank (reference
rates, reusable with attribution).
