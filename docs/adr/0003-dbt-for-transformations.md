# ADR 0003: dbt for transformations and data tests

**Status:** accepted

## Context
Transformations should be version-controlled, reviewable, testable and documented, and
analysts should be able to read them.

## Decision
Use **dbt-core** with the Postgres adapter and a layered structure:
`staging` (1:1 with sources, typing only) → `intermediate` (enrichment) → `marts`
(facts, dimensions, aggregates). No external dbt packages: the generic tests we need
(`accepted_range`, `not_in_future`, `unique_combination`) are written in the project, which
keeps builds offline and dependencies minimal.

## Consequences
* `dbt build` runs models and tests in dependency order and stops downstream models when a
  test fails.
* `fct_earthquakes` is incremental (`delete+insert` on `event_id`, filtered by
  `source_updated_at`), so revised events are reprocessed without full rebuilds.
* Custom schema names are used as-is (`generate_schema_name` override), giving consumers
  stable schema names.
