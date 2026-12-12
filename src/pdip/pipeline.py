"""Generic extract -> validate -> load pipeline shared by every source.

One call to :func:`run_source` is one *run*:

1. a row is opened in ``ops.pipeline_runs`` (status ``running``);
2. the time window is derived from the source's watermark in ``ops.watermarks``;
3. raw records are fetched and validated against the source's Pydantic model;
   invalid records go to ``ops.quarantine`` with their validation errors;
4. if too many records were rejected the run fails (data-quality gate) and nothing is
   loaded, so a broken upstream schema cannot pollute the warehouse;
5. valid records are upserted into ``raw.<table>`` keyed by natural key. Unchanged
   records (same payload hash) are skipped, so re-running is idempotent;
6. the watermark advances and the run is closed — all in one transaction, so a crash
   never leaves a half-loaded batch with an advanced watermark.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, Engine, text

from pdip.config import Settings
from pdip.logs import get_logger
from pdip.sources import Source
from pdip.sources.base import HttpClient, RawRecord, Window

log = get_logger(__name__)

_UPSERT_BATCH_SIZE = 1000


class DataQualityError(RuntimeError):
    """Raised when the share of invalid records exceeds the configured threshold."""


@dataclass
class RunResult:
    run_id: uuid.UUID
    source: str
    window: Window
    fetched: int = 0
    valid: int = 0
    quarantined: int = 0
    inserted: int = 0
    updated: int = 0
    new_watermark: datetime | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def unchanged(self) -> int:
        return self.valid - self.inserted - self.updated


def payload_hash(record: RawRecord) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _read_watermark(conn: Connection, source: str) -> datetime | None:
    return conn.execute(
        text("SELECT value FROM ops.watermarks WHERE source = :s"), {"s": source}
    ).scalar_one_or_none()


def _start_run(engine: Engine, run_id: uuid.UUID, source: str, window: Window) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ops.pipeline_runs (run_id, source, status, window_start, window_end) "
                "VALUES (:id, :source, 'running', :ws, :we)"
            ),
            {"id": run_id, "source": source, "ws": window.start, "we": window.end},
        )


def _fail_run(engine: Engine, result: RunResult, error: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE ops.pipeline_runs SET status = 'failed', finished_at = now(), "
                "records_fetched = :f, records_valid = :v, records_quarantined = :q, "
                "error_message = :err WHERE run_id = :id"
            ),
            {
                "id": result.run_id,
                "f": result.fetched,
                "v": result.valid,
                "q": result.quarantined,
                "err": error[:4000],
            },
        )


def _quarantine(
    conn: Connection, run_id: uuid.UUID, source: str, rejected: list[tuple[RawRecord, str]]
) -> None:
    if not rejected:
        return
    conn.execute(
        text(
            "INSERT INTO ops.quarantine (run_id, source, record, errors) "
            "VALUES (:run_id, :source, CAST(:record AS jsonb), CAST(:errors AS jsonb))"
        ),
        [
            {
                "run_id": run_id,
                "source": source,
                "record": json.dumps(record, default=str),
                "errors": errors,
            }
            for record, errors in rejected
        ],
    )


def _upsert(
    conn: Connection, table: str, run_id: uuid.UUID, rows: list[tuple[str, RawRecord]]
) -> tuple[int, int]:
    """Upsert rows; returns (inserted, updated). Unchanged rows are not touched."""
    inserted = updated = 0
    # ``table`` comes from a ClassVar on a registered Source, never from user input.
    statement = text(
        f"""
        INSERT INTO raw.{table} AS t (record_key, payload, payload_hash, run_id)
        SELECT r.record_key, CAST(r.payload AS jsonb), r.payload_hash, CAST(:run_id AS uuid)
        FROM jsonb_to_recordset(CAST(:rows AS jsonb))
             AS r(record_key text, payload text, payload_hash text)
        ON CONFLICT (record_key) DO UPDATE
            SET payload = EXCLUDED.payload,
                payload_hash = EXCLUDED.payload_hash,
                last_changed_at = now(),
                run_id = EXCLUDED.run_id
            WHERE t.payload_hash <> EXCLUDED.payload_hash
        RETURNING (xmax = 0) AS was_inserted
        """
    )
    for i in range(0, len(rows), _UPSERT_BATCH_SIZE):
        batch = [
            {
                "record_key": key,
                "payload": json.dumps(record, default=str),
                "payload_hash": payload_hash(record),
            }
            for key, record in rows[i : i + _UPSERT_BATCH_SIZE]
        ]
        for (was_inserted,) in conn.execute(
            statement, {"rows": json.dumps(batch), "run_id": str(run_id)}
        ):
            if was_inserted:
                inserted += 1
            else:
                updated += 1
    return inserted, updated


def run_source(
    source: Source[Any],
    engine: Engine,
    settings: Settings,
    http: HttpClient | None = None,
    now: datetime | None = None,
    watermark_override: datetime | None = None,
) -> RunResult:
    """Execute one ingestion run for ``source``. Raises on failure after recording it."""
    now = now or datetime.now(tz=UTC)
    with engine.connect() as conn:
        watermark = watermark_override or _read_watermark(conn, source.name)
    window = source.window(watermark, now)
    result = RunResult(run_id=uuid.uuid4(), source=source.name, window=window)
    bound = log.bind(source=source.name, run_id=str(result.run_id))
    bound.info(
        "run_started", window_start=window.start.isoformat(), window_end=window.end.isoformat()
    )
    _start_run(engine, result.run_id, source.name, window)

    owns_http = http is None
    client = http or HttpClient(settings)
    try:
        valid: dict[str, tuple[RawRecord, BaseModel]] = {}
        rejected: list[tuple[RawRecord, str]] = []
        for raw in source.fetch(client, window):
            result.fetched += 1
            try:
                model = source.validate(raw)
            except ValidationError as exc:
                rejected.append((raw, exc.json(include_url=False)))
                continue
            # Last occurrence wins if the API returns the same key twice in one batch.
            valid[source.record_key(model)] = (raw, model)

        result.valid = len(valid)
        result.quarantined = len(rejected)
        if valid:
            result.new_watermark = max(source.watermark_of(m) for _, m in valid.values())

        with engine.begin() as conn:
            _quarantine(conn, result.run_id, source.name, rejected)

        if result.fetched and result.quarantined / result.fetched > settings.max_quarantine_ratio:
            raise DataQualityError(
                f"{result.quarantined}/{result.fetched} records failed validation "
                f"(threshold {settings.max_quarantine_ratio:.0%}); batch not loaded"
            )

        with engine.begin() as conn:
            result.inserted, result.updated = _upsert(
                conn,
                source.raw_table,
                result.run_id,
                [(key, raw) for key, (raw, _) in valid.items()],
            )
            if result.new_watermark is not None:
                conn.execute(
                    text(
                        "INSERT INTO ops.watermarks (source, value) VALUES (:s, :v) "
                        "ON CONFLICT (source) DO UPDATE "
                        "SET value = GREATEST(ops.watermarks.value, EXCLUDED.value), "
                        "updated_at = now()"
                    ),
                    {"s": source.name, "v": result.new_watermark},
                )
            conn.execute(
                text(
                    "UPDATE ops.pipeline_runs SET status = 'success', finished_at = now(), "
                    "records_fetched = :f, records_valid = :v, records_quarantined = :q, "
                    "records_inserted = :i, records_updated = :u WHERE run_id = :id"
                ),
                {
                    "id": result.run_id,
                    "f": result.fetched,
                    "v": result.valid,
                    "q": result.quarantined,
                    "i": result.inserted,
                    "u": result.updated,
                },
            )
    except Exception as exc:
        bound.error("run_failed", error=str(exc))
        _fail_run(engine, result, f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if owns_http:
            client.close()

    bound.info(
        "run_succeeded",
        fetched=result.fetched,
        quarantined=result.quarantined,
        inserted=result.inserted,
        updated=result.updated,
        unchanged=result.unchanged,
    )
    return result
