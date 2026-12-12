# ADR 0002: Dagster for orchestration

**Status:** accepted

## Context
We need schedules, retries, a run history and visibility of dependencies between Python
ingestion and dbt models. Apache Airflow and Dagster were the main candidates.

## Decision
Use **Dagster** with software-defined assets and `dagster-dbt`.

## Reasons
* **Asset lineage across tools.** Each dbt model becomes an asset and dbt sources map to the
  Python ingestion assets, giving one graph from API to mart. dbt tests appear as asset checks.
* **Testability.** Assets can be materialised in-process in pytest. Our end-to-end test runs
  the real graph, including `dbt build`, against mocked APIs.
* **Footprint.** Two processes (webserver, daemon) and a Postgres database, versus Airflow's
  scheduler, webserver, triggerer and metadata database.

## Consequences
* Airflow is more common in job postings. The concepts (DAGs, schedules, retries, backfills,
  idempotent tasks) carry over directly, and ingestion logic is framework-independent
  (`pdip.pipeline`), so it could be called from an Airflow `PythonOperator` unchanged.
* Selecting part of the dbt graph could trigger tests that touch unselected models; we set
  `DBT_INDIRECT_SELECTION=cautious` to avoid this.
