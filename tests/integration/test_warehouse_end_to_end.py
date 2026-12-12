"""End to end: ingest (mocked HTTP) -> Dagster materialises ingestion + dbt -> REST API."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from dagster import AssetKey, materialize
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from factories import frankfurter_response, open_meteo_response, usgs_response
from pdip.api.main import app, get_engine
from pdip.config import Settings, get_settings
from pdip.reference import CITIES
from pdip.sources import earthquakes as eq
from pdip.sources import fx, weather

pytestmark = pytest.mark.integration


DBT_DIR = Path(__file__).resolve().parents[2] / "dbt"


@pytest.fixture(scope="module", autouse=True)
def dbt_env(db_settings: Settings) -> Iterator[None]:
    """Point dbt/Dagster at the test database and compile the dbt manifest."""
    from dbt.cli.main import dbtRunner

    env = {
        "PDIP_DB_HOST": db_settings.db_host,
        "PDIP_DB_PORT": str(db_settings.db_port),
        "PDIP_DB_NAME": db_settings.db_name,
        "PDIP_DB_USER": db_settings.db_user,
        "PDIP_DB_PASSWORD": db_settings.db_password.get_secret_value(),
    }
    previous = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    get_settings.cache_clear()

    parsed = dbtRunner().invoke(
        ["parse", "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR), "--quiet"]
    )
    assert parsed.success, parsed.exception

    yield

    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def warehouse(engine: Engine) -> Engine:
    """Run the real Dagster asset graph against mocked source APIs."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE raw.earthquakes, raw.weather_daily, raw.fx_rates, "
                "ops.quarantine, ops.watermarks, ops.pipeline_runs"
            )
        )
        for schema in ("staging", "intermediate", "marts", "seeds"):
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))

    from pdip.orchestration.definitions import dbt_models, defs, ingestion_assets

    today = datetime.now(tz=UTC).date()
    w_window = weather.WeatherSource(get_settings()).window(None, datetime.now(tz=UTC))
    w_days = (w_window.end.date() - w_window.start.date()).days
    fx_days = [today - timedelta(days=i) for i in range(10, 0, -1)]
    # Recent copies of the fixture events so they fall inside the default API date range.
    recent = usgs_response()
    for i, feature in enumerate(recent["features"]):
        ts = int((datetime.now(tz=UTC) - timedelta(days=2, hours=i)).timestamp() * 1000)
        feature["properties"]["time"] = ts
        feature["properties"]["updated"] = ts + 60_000

    with respx.mock:
        respx.get(eq.BASE_URL).mock(return_value=httpx.Response(200, json=recent))
        respx.get(weather.BASE_URL).mock(
            return_value=httpx.Response(
                200, json=open_meteo_response(w_window.start.date(), w_days)
            )
        )
        respx.get(url__startswith=fx.BASE_URL).mock(
            return_value=httpx.Response(200, json=frankfurter_response(fx_days))
        )
        result = materialize(
            [*ingestion_assets, dbt_models],
            resources=defs.resources,
            raise_on_error=False,
        )
    assert result.success, [e.message for e in result.all_events if e.is_failure]
    return engine


@pytest.fixture(scope="module")
def client(warehouse: Engine) -> Iterator[TestClient]:
    app.dependency_overrides[get_engine] = lambda: warehouse
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# ----------------------------------------------------------------------------- Dagster


def test_definitions_are_loadable() -> None:
    from pdip.orchestration.definitions import defs

    repo = defs.get_repository_def()
    keys = repo.asset_graph.get_all_asset_keys()
    assert AssetKey(["raw", "earthquakes"]) in keys
    assert AssetKey(["marts", "mart_city_daily_overview"]) in keys
    # dbt sources are wired to the ingestion assets.
    parents = repo.asset_graph.get(AssetKey(["staging", "stg_usgs__earthquakes"])).parent_keys
    assert AssetKey(["raw", "earthquakes"]) in parents
    assert {s.job_name for s in repo.schedule_defs} == {
        "earthquakes_job",
        "weather_job",
        "fx_job",
        "full_platform_job",
    }


def test_marts_are_built(warehouse: Engine) -> None:
    with warehouse.connect() as conn:
        quakes = conn.execute(text("SELECT count(*) FROM marts.fct_earthquakes")).scalar_one()
        city_days = conn.execute(
            text("SELECT count(*) FROM marts.mart_city_daily_overview")
        ).scalar_one()
        usd = conn.execute(
            text("SELECT count(*) FROM marts.fct_fx_daily WHERE currency_code = 'USD'")
        ).scalar_one()
    assert quakes == 4
    assert city_days == len(CITIES) * 30
    assert usd == 10


# ----------------------------------------------------------------------------- API


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}


def test_cities(client: TestClient) -> None:
    body = client.get("/v1/cities").json()
    assert len(body) == len(CITIES)
    assert body[0]["plate_code"] == "01"


def test_earthquakes_filters_and_pagination(client: TestClient) -> None:
    page = client.get("/v1/earthquakes", params={"limit": 2}).json()
    assert page["total"] == 4
    assert len(page["items"]) == 2

    strong = client.get("/v1/earthquakes", params={"min_magnitude": 7}).json()
    assert {i["event_id"] for i in strong["items"]} == {"us6000jllz", "us6000jlqa"}
    assert all(i["magnitude_class"] == "major" for i in strong["items"])

    one = client.get("/v1/earthquakes/us6000jlqa").json()
    assert one["nearest_city_slug"] == "kahramanmaras"
    assert client.get("/v1/earthquakes/missing").status_code == 404


def test_earthquakes_daily(client: TestClient) -> None:
    rows = client.get("/v1/earthquakes/daily").json()
    assert sum(r["earthquake_count"] for r in rows) == 4


def test_weather_and_city_overview(client: TestClient) -> None:
    days = client.get("/v1/weather/ankara").json()
    assert len(days) >= 29
    assert all(d["city_slug"] == "ankara" for d in days)

    overview = client.get("/v1/cities/kahramanmaras/overview").json()
    assert sum(d["earthquakes_within_radius"] for d in overview) >= 2
    assert overview[-1]["usd_try"] is not None
    assert client.get("/v1/cities/atlantis/overview").status_code == 404


def test_fx(client: TestClient) -> None:
    latest = client.get("/v1/fx/latest").json()
    assert {r["currency_code"] for r in latest} == {"EUR", "USD", "GBP", "CHF", "JPY"}
    usd = client.get("/v1/fx/usd").json()
    assert len(usd) == 10
    assert usd[-1]["try_per_unit"] > 0
    assert client.get("/v1/fx/xyz").status_code == 422


def test_bad_date_range(client: TestClient) -> None:
    resp = client.get(
        "/v1/earthquakes",
        params={"start_date": date(2026, 2, 1).isoformat(), "end_date": "2026-01-01"},
    )
    assert resp.status_code == 422


def test_pipeline_endpoints(client: TestClient) -> None:
    runs = client.get("/v1/pipeline/runs").json()
    assert {r["source"] for r in runs} == {"earthquakes", "weather", "fx"}
    assert all(r["status"] == "success" for r in runs)
    sources = {s["source"]: s for s in client.get("/v1/pipeline/sources").json()}
    assert sources["fx"]["raw_rows"] == 50
    assert sources["earthquakes"]["last_status"] == "success"


# ----------------------------------------------------------------------------- dashboard


def test_dashboard_renders_against_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the Streamlit script headlessly, routing its HTTP calls to the real API app."""
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("PDIP_API_URL", "http://api.test")
    script = Path(__file__).resolve().parents[2] / "dashboard" / "app.py"

    def forward(request: httpx.Request) -> httpx.Response:
        resp = client.get(request.url.path, params=dict(request.url.params))
        return httpx.Response(resp.status_code, content=resp.content, headers=resp.headers)

    with respx.mock:
        respx.get(url__startswith="http://api.test").mock(side_effect=forward)
        at = AppTest.from_file(str(script), default_timeout=60).run()

    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    assert at.title[0].value == "Public Data Intelligence Platform"
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Earthquakes"] == "4"
    assert "USD/TRY" in metrics
