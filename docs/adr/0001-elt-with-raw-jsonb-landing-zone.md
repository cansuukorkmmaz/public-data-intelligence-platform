# ADR 0001: ELT with a raw JSONB landing zone

**Status:** accepted

## Context
Source APIs change their payloads over time, and our own modelling will evolve. If records
are reshaped before they are stored, any mistake in that code destroys information.

## Decision
Python loads each record **as received** into `raw.<table>.payload` (JSONB), keyed by its
natural key with a SHA-256 hash of the payload. All typing, renaming and business logic
lives in dbt. Python only flattens the response *envelope* (e.g. one record per city/day
from Open-Meteo's columnar arrays) and validates records.

## Consequences
* Models can be fixed and rebuilt from `raw` without re-calling the APIs.
* The hash makes re-ingestion idempotent and turns upstream revisions into updates.
* JSONB parsing in staging views costs some performance; acceptable at this data volume,
  and marts are materialised as tables.
