from __future__ import annotations

from datetime import UTC, date, datetime

import httpx
import pytest
import respx
from sqlalchemy import Engine, text

from factories import frankfurter_response, open_meteo_response, usgs_features, usgs_response
from pdip.config import Settings
from pdip.db import MigrationError, discover_migrations, migrate
from pdip.pipeline import DataQualityError, run_source
from pdip.reference import CITIES
from pdip.sources import earthquakes as eq
from pdip.sources import fx, weather

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


def _count(engine: Engine, sql: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql)).scalar_one())


def test_migrations_are_idempotent(engine: Engine) -> None:
    assert migrate(engine) == []
    assert _count(engine, "SELECT count(*) FROM ops.schema_migrations") == len(
        discover_migrations()
    )


def test_modified_migration_is_detected(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE ops.schema_migrations SET checksum = 'tampered' WHERE version = 1")
        )
    try:
        with pytest.raises(MigrationError, match="modified"):
            migrate(engine)
    finally:
        real = discover_migrations()[0].checksum
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE ops.schema_migrations SET checksum = :c WHERE version = 1"),
                {"c": real},
            )


@respx.mock
def test_earthquake_run_is_idempotent_and_tracks_revisions(
    clean_db: Engine, db_settings: Settings
) -> None:
    source = eq.EarthquakeSource(db_settings)
    respx.get(eq.BASE_URL).mock(return_value=httpx.Response(200, json=usgs_response()))

    first = run_source(source, clean_db, db_settings, now=NOW)
    assert (first.fetched, first.inserted, first.updated) == (4, 4, 0)
    assert first.new_watermark == datetime.fromtimestamp(1700000100, tz=UTC)

    # Same data again: nothing changes.
    second = run_source(source, clean_db, db_settings, now=NOW)
    assert (second.inserted, second.updated, second.unchanged) == (0, 0, 4)

    # USGS revises one event's magnitude: exactly one update.
    revised = usgs_features()
    revised[2]["properties"]["mag"] = 4.3
    revised[2]["properties"]["updated"] = 1700000200000
    respx.get(eq.BASE_URL).mock(return_value=httpx.Response(200, json=usgs_response(revised)))
    third = run_source(source, clean_db, db_settings, now=NOW)
    assert (third.inserted, third.updated) == (0, 1)

    with clean_db.connect() as conn:
        mag = conn.execute(
            text("SELECT payload->'properties'->>'mag' FROM raw.earthquakes WHERE record_key = :k"),
            {"k": "us7000test1"},
        ).scalar_one()
        watermark = conn.execute(
            text("SELECT value FROM ops.watermarks WHERE source = 'earthquakes'")
        ).scalar_one()
        statuses = (
            conn.execute(text("SELECT status FROM ops.pipeline_runs WHERE source = 'earthquakes'"))
            .scalars()
            .all()
        )
    assert mag == "4.3"
    assert watermark == datetime.fromtimestamp(1700000200, tz=UTC)
    assert statuses == ["success"] * 3


@respx.mock
def test_invalid_records_are_quarantined(clean_db: Engine, db_settings: Settings) -> None:
    features = usgs_features()
    features[3]["geometry"]["coordinates"] = [28.0, 999.0, 5.0]
    respx.get(eq.BASE_URL).mock(return_value=httpx.Response(200, json=usgs_response(features)))
    settings = db_settings.model_copy(update={"max_quarantine_ratio": 0.5})

    result = run_source(eq.EarthquakeSource(settings), clean_db, settings, now=NOW)

    assert (result.valid, result.quarantined, result.inserted) == (3, 1, 3)
    with clean_db.connect() as conn:
        row = conn.execute(text("SELECT record->>'id', errors FROM ops.quarantine")).one()
    assert row[0] == "us7000test2"
    assert "Invalid position" in str(row[1])


@respx.mock
def test_quality_gate_blocks_bad_batches(clean_db: Engine, db_settings: Settings) -> None:
    features = usgs_features()
    for f in features[:2]:
        del f["properties"]["time"]
    respx.get(eq.BASE_URL).mock(return_value=httpx.Response(200, json=usgs_response(features)))
    settings = db_settings.model_copy(update={"max_quarantine_ratio": 0.25})

    with pytest.raises(DataQualityError):
        run_source(eq.EarthquakeSource(settings), clean_db, settings, now=NOW)

    assert _count(clean_db, "SELECT count(*) FROM raw.earthquakes") == 0
    assert _count(clean_db, "SELECT count(*) FROM ops.watermarks") == 0
    assert _count(clean_db, "SELECT count(*) FROM ops.quarantine") == 2
    assert _count(clean_db, "SELECT count(*) FROM ops.pipeline_runs WHERE status = 'failed'") == 1


@respx.mock
def test_upstream_failure_is_recorded_and_watermark_kept(
    clean_db: Engine, db_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    respx.get(url__startswith=fx.BASE_URL).mock(return_value=httpx.Response(503))

    with pytest.raises(httpx.HTTPStatusError):
        run_source(fx.FxSource(db_settings), clean_db, db_settings, now=NOW)

    with clean_db.connect() as conn:
        status, error = conn.execute(
            text("SELECT status, error_message FROM ops.pipeline_runs")
        ).one()
    assert status == "failed"
    assert "503" in error
    assert _count(clean_db, "SELECT count(*) FROM ops.watermarks") == 0


@respx.mock
def test_weather_and_fx_runs(clean_db: Engine, db_settings: Settings) -> None:
    w_source = weather.WeatherSource(db_settings)
    window = w_source.window(None, NOW)
    days = (window.end.date() - window.start.date()).days
    respx.get(weather.BASE_URL).mock(
        return_value=httpx.Response(200, json=open_meteo_response(window.start.date(), days))
    )
    w = run_source(w_source, clean_db, db_settings, now=NOW)
    assert w.inserted == len(CITIES) * days
    assert w.new_watermark == datetime(2026, 12, 11, tzinfo=UTC)

    respx.get(url__startswith=fx.BASE_URL).mock(
        return_value=httpx.Response(
            200, json=frankfurter_response([date(2026, 12, 10), date(2026, 12, 11)])
        )
    )
    f = run_source(fx.FxSource(db_settings), clean_db, db_settings, now=NOW)
    assert f.inserted == 10
    assert _count(clean_db, "SELECT count(*) FROM ops.watermarks") == 2
