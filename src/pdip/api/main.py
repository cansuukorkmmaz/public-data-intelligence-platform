"""Read-only REST API over the analytics marts and pipeline metadata.

Run locally with ``uvicorn pdip.api.main:app --reload``; interactive docs at ``/docs``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from pdip import __version__
from pdip.api import schemas
from pdip.db import make_engine
from pdip.sources import SOURCE_CLASSES

DEFAULT_DAYS = 30
MAX_LIMIT = 500
CURRENCIES = ("EUR", "USD", "GBP", "CHF", "JPY")
LOCAL_TZ = ZoneInfo("Europe/Istanbul")

app = FastAPI(
    title="Public Data Intelligence Platform API",
    version=__version__,
    description=(
        "Analytics-ready open data for Türkiye: earthquakes (USGS), daily weather "
        "(Open-Meteo) and TRY exchange rates (ECB via Frankfurter)."
    ),
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])


@lru_cache(maxsize=1)
def _engine() -> Engine:
    return make_engine()


def get_engine() -> Engine:
    return _engine()


def get_conn(engine: Annotated[Engine, Depends(get_engine)]) -> Iterator[Connection]:
    with engine.connect() as conn:
        yield conn


Conn = Annotated[Connection, Depends(get_conn)]


def _rows[M: BaseModel](conn: Connection, model: type[M], sql: str, **params: Any) -> list[M]:
    return [model.model_validate(row) for row in conn.execute(text(sql), params).mappings()]


def _date_range(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    end = end_date or datetime.now(tz=LOCAL_TZ).date()
    start = start_date or end - timedelta(days=DEFAULT_DAYS)
    if start > end:
        raise HTTPException(status_code=422, detail="start_date must not be after end_date")
    return start, end


StartDate = Annotated[date | None, Query(description="Inclusive. Default: end_date - 30 days")]
EndDate = Annotated[date | None, Query(description="Inclusive. Default: today")]


# ----------------------------------------------------------------------------- system


@app.get("/health", response_model=schemas.Health, tags=["system"])
def health(engine: Annotated[Engine, Depends(get_engine)]) -> schemas.Health:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return schemas.Health(status="ok", database="ok")


@app.get("/v1/pipeline/runs", response_model=list[schemas.PipelineRun], tags=["pipeline"])
def pipeline_runs(
    conn: Conn,
    source: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50,
) -> list[schemas.PipelineRun]:
    return _rows(
        conn,
        schemas.PipelineRun,
        """
        SELECT * FROM ops.pipeline_runs
        WHERE (CAST(:source AS text) IS NULL OR source = :source)
        ORDER BY started_at DESC
        LIMIT :limit
        """,
        source=source,
        limit=limit,
    )


@app.get("/v1/pipeline/sources", response_model=list[schemas.SourceStatus], tags=["pipeline"])
def pipeline_sources(conn: Conn) -> list[schemas.SourceStatus]:
    statuses = []
    for name, cls in sorted(SOURCE_CLASSES.items()):
        row = (
            conn.execute(
                text(
                    f"""
                SELECT
                    (SELECT status FROM ops.pipeline_runs WHERE source = :s
                     ORDER BY started_at DESC LIMIT 1)                        AS last_status,
                    (SELECT max(started_at) FROM ops.pipeline_runs WHERE source = :s)
                                                                              AS last_run_at,
                    (SELECT max(finished_at) FROM ops.pipeline_runs
                     WHERE source = :s AND status = 'success')                AS last_success_at,
                    (SELECT value FROM ops.watermarks WHERE source = :s)      AS watermark,
                    (SELECT count(*) FROM raw.{cls.raw_table})                AS raw_rows
                """
                ),
                {"s": name},
            )
            .mappings()
            .one()
        )
        statuses.append(schemas.SourceStatus(source=name, **row))
    return statuses


# ----------------------------------------------------------------------------- cities


@app.get("/v1/cities", response_model=list[schemas.City], tags=["reference"])
def cities(conn: Conn) -> list[schemas.City]:
    return _rows(conn, schemas.City, "SELECT * FROM marts.dim_city ORDER BY plate_code")


@app.get(
    "/v1/cities/{city_slug}/overview", response_model=list[schemas.CityDay], tags=["reference"]
)
def city_overview(
    conn: Conn, city_slug: str, start_date: StartDate = None, end_date: EndDate = None
) -> list[schemas.CityDay]:
    start, end = _date_range(start_date, end_date)
    exists = conn.execute(
        text("SELECT 1 FROM marts.dim_city WHERE city_slug = :c"), {"c": city_slug}
    ).first()
    if not exists:
        raise HTTPException(status_code=404, detail=f"Unknown city {city_slug!r}")
    return _rows(
        conn,
        schemas.CityDay,
        """
        SELECT * FROM marts.mart_city_daily_overview
        WHERE city_slug = :c AND date_day BETWEEN :start AND :end
        ORDER BY date_day
        """,
        c=city_slug,
        start=start,
        end=end,
    )


# ----------------------------------------------------------------------------- earthquakes


@app.get("/v1/earthquakes", response_model=schemas.EarthquakePage, tags=["earthquakes"])
def earthquakes(
    conn: Conn,
    start_date: StartDate = None,
    end_date: EndDate = None,
    min_magnitude: Annotated[float | None, Query(ge=-2, le=10)] = None,
    region: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> schemas.EarthquakePage:
    start, end = _date_range(start_date, end_date)
    where = """
        WHERE occurred_date BETWEEN :start AND :end
          AND (CAST(:min_mag AS numeric) IS NULL OR magnitude >= :min_mag)
          AND (CAST(:region AS text) IS NULL OR nearest_region = :region)
    """
    params: dict[str, Any] = {
        "start": start,
        "end": end,
        "min_mag": min_magnitude,
        "region": region,
    }
    total = conn.execute(
        text(f"SELECT count(*) FROM marts.fct_earthquakes {where}"), params
    ).scalar_one()
    items = _rows(
        conn,
        schemas.Earthquake,
        f"""
        SELECT * FROM marts.fct_earthquakes {where}
        ORDER BY occurred_at DESC, event_id
        LIMIT :limit OFFSET :offset
        """,
        **params,
        limit=limit,
        offset=offset,
    )
    return schemas.EarthquakePage(total=total, limit=limit, offset=offset, items=items)


@app.get(
    "/v1/earthquakes/daily", response_model=list[schemas.EarthquakeDaily], tags=["earthquakes"]
)
def earthquakes_daily(
    conn: Conn, start_date: StartDate = None, end_date: EndDate = None
) -> list[schemas.EarthquakeDaily]:
    start, end = _date_range(start_date, end_date)
    return _rows(
        conn,
        schemas.EarthquakeDaily,
        """
        SELECT * FROM marts.agg_earthquakes_daily
        WHERE occurred_date BETWEEN :start AND :end
        ORDER BY occurred_date, region
        """,
        start=start,
        end=end,
    )


@app.get("/v1/earthquakes/{event_id}", response_model=schemas.Earthquake, tags=["earthquakes"])
def earthquake(conn: Conn, event_id: str) -> schemas.Earthquake:
    rows = _rows(
        conn,
        schemas.Earthquake,
        "SELECT * FROM marts.fct_earthquakes WHERE event_id = :id",
        id=event_id,
    )
    if not rows:
        raise HTTPException(status_code=404, detail=f"Unknown event {event_id!r}")
    return rows[0]


# ----------------------------------------------------------------------------- weather


@app.get("/v1/weather/{city_slug}", response_model=list[schemas.WeatherDay], tags=["weather"])
def weather(
    conn: Conn, city_slug: str, start_date: StartDate = None, end_date: EndDate = None
) -> list[schemas.WeatherDay]:
    start, end = _date_range(start_date, end_date)
    return _rows(
        conn,
        schemas.WeatherDay,
        """
        SELECT * FROM marts.fct_weather_daily
        WHERE city_slug = :c AND weather_date BETWEEN :start AND :end
        ORDER BY weather_date
        """,
        c=city_slug,
        start=start,
        end=end,
    )


# ----------------------------------------------------------------------------- fx


def _currency(code: str) -> str:
    code = code.upper()
    if code not in CURRENCIES:
        raise HTTPException(status_code=422, detail=f"currency must be one of {CURRENCIES}")
    return code


@app.get("/v1/fx/latest", response_model=list[schemas.FxRate], tags=["fx"])
def fx_latest(conn: Conn) -> list[schemas.FxRate]:
    return _rows(
        conn,
        schemas.FxRate,
        """
        SELECT * FROM marts.fct_fx_daily
        WHERE rate_date = (SELECT max(rate_date) FROM marts.fct_fx_daily)
        ORDER BY currency_code
        """,
    )


@app.get("/v1/fx/{currency}", response_model=list[schemas.FxRate], tags=["fx"])
def fx_history(
    conn: Conn, currency: str, start_date: StartDate = None, end_date: EndDate = None
) -> list[schemas.FxRate]:
    start, end = _date_range(start_date, end_date)
    return _rows(
        conn,
        schemas.FxRate,
        """
        SELECT * FROM marts.fct_fx_daily
        WHERE currency_code = :c AND rate_date BETWEEN :start AND :end
        ORDER BY rate_date
        """,
        c=_currency(currency),
        start=start,
        end=end,
    )
