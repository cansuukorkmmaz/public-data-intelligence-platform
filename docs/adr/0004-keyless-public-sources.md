# ADR 0004: Keyless, well-documented public sources

**Status:** accepted

## Context
A portfolio project must run for anyone who clones it. Sources that need registration or
API keys make that harder and introduce secrets.

## Decision
Use three keyless sources with different integration patterns:

| Source | Pattern it demonstrates |
|---|---|
| USGS FDSN Event API | Pagination, update-time incremental loading, revisions |
| Open-Meteo | Batched multi-location requests, columnar → row flattening, partial-day handling |
| Frankfurter (ECB) | Time-series ranges, business-day gaps, derived cross rates |

## Consequences
* No secrets besides the local database password.
* Turkish institutional sources (e.g. AFAD, TCMB EVDS) are natural extensions; adding one
  means adding one connector class and one staging model.
* Open-Meteo data is CC BY 4.0 and free for non-commercial use; attribution is in the README.
