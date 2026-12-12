from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, make_url, text

from pdip.config import Settings
from pdip.db import make_engine, migrate

TEST_DB_ENV = "PDIP_TEST_DATABASE_URL"


@pytest.fixture
def settings() -> Settings:
    """Settings for unit tests: fast retries, no real credentials needed."""
    return Settings(
        db_password="unused",  # type: ignore[arg-type]
        http_max_attempts=3,
        http_timeout_seconds=5,
    )


def _settings_from_url(url: str) -> Settings:
    parsed = make_url(url)
    return Settings(
        db_host=parsed.host or "localhost",
        db_port=parsed.port or 5432,
        db_name=parsed.database or "pdip_test",
        db_user=parsed.username or "pdip",
        db_password=parsed.password or "",  # type: ignore[arg-type]
        http_max_attempts=2,
        http_timeout_seconds=5,
    )


@pytest.fixture(scope="session")
def db_settings() -> Settings:
    url = os.getenv(TEST_DB_ENV)
    if not url:
        pytest.skip(f"{TEST_DB_ENV} is not set; skipping integration tests")
    return _settings_from_url(url)


@pytest.fixture(scope="session")
def engine(db_settings: Settings) -> Iterator[Engine]:
    eng = make_engine(db_settings)
    with eng.begin() as conn:
        for schema in ("raw", "ops", "staging", "intermediate", "marts", "seeds"):
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    migrate(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def clean_db(engine: Engine) -> Engine:
    """Empty every raw/ops table before a test, keeping the schema."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE raw.earthquakes, raw.weather_daily, raw.fx_rates, "
                "ops.quarantine, ops.watermarks, ops.pipeline_runs"
            )
        )
    return engine
