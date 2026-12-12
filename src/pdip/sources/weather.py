"""Open-Meteo forecast API — daily weather aggregates for a fixed list of cities.

API docs: https://open-meteo.com/en/docs

All cities are requested in a single call (comma-separated coordinates). The API returns
columnar arrays per location; we flatten them into one record per (city, date) while
keeping Open-Meteo's own variable names. Only *completed* days are kept: today's partial
values would otherwise be loaded as if final. Recent days are re-read on every run
because the provider revises them as observations arrive.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, ClassVar, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pdip.reference import CITIES
from pdip.sources.base import HttpClient, RawRecord, Source, Window

BASE_URL = "https://api.open-meteo.com/v1/forecast"
TIMEZONE = "Europe/Istanbul"
MAX_PAST_DAYS = 92
#: Days re-read on every run so provider revisions are picked up.
REVISION_DAYS = 3
DAILY_VARIABLES = (
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "precipitation_sum",
    "wind_speed_10m_max",
)


class WeatherDay(BaseModel):
    model_config = ConfigDict(extra="allow")

    city: str = Field(min_length=1)
    date: date
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    weather_code: int | None = Field(default=None, ge=0, le=99)
    temperature_2m_max: float | None = Field(default=None, ge=-60, le=60)
    temperature_2m_min: float | None = Field(default=None, ge=-60, le=60)
    temperature_2m_mean: float | None = Field(default=None, ge=-60, le=60)
    precipitation_sum: float | None = Field(default=None, ge=0, le=1000)
    wind_speed_10m_max: float | None = Field(default=None, ge=0, le=400)

    @model_validator(mode="after")
    def _min_not_above_max(self) -> Self:
        lo, hi = self.temperature_2m_min, self.temperature_2m_max
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"temperature_2m_min ({lo}) > temperature_2m_max ({hi})")
        return self


class WeatherSource(Source[WeatherDay]):
    name: ClassVar[str] = "weather"
    raw_table: ClassVar[str] = "weather_daily"
    record_model: ClassVar[type[BaseModel]] = WeatherDay

    def window(self, watermark: datetime | None, now: datetime) -> Window:
        today = now.astimezone(ZoneInfo(TIMEZONE)).date()
        if watermark is None:
            first_day = today - timedelta(days=self.settings.weather_initial_lookback_days)
        else:
            first_day = watermark.date() - timedelta(days=REVISION_DAYS - 1)
        first_day = max(first_day, today - timedelta(days=MAX_PAST_DAYS))
        first_day = min(first_day, today - timedelta(days=1))
        tz = ZoneInfo(TIMEZONE)
        return Window(
            start=datetime.combine(first_day, time.min, tzinfo=tz),
            end=datetime.combine(today, time.min, tzinfo=tz),
        )

    def fetch(self, http: HttpClient, window: Window) -> Iterator[RawRecord]:
        first_day, today = window.start.date(), window.end.date()
        params = {
            "latitude": ",".join(f"{c.latitude}" for c in CITIES),
            "longitude": ",".join(f"{c.longitude}" for c in CITIES),
            "daily": ",".join(DAILY_VARIABLES),
            "timezone": TIMEZONE,
            "past_days": (today - first_day).days,
            "forecast_days": 1,
        }
        body = http.get_json(BASE_URL, params)
        locations: list[dict[str, Any]] = body if isinstance(body, list) else [body]
        if len(locations) != len(CITIES):
            raise ValueError(f"Expected {len(CITIES)} locations, got {len(locations)}")

        for city, location in zip(CITIES, locations, strict=True):
            daily: dict[str, list[Any]] = location.get("daily", {})
            for i, day in enumerate(daily.get("time", [])):
                if not first_day.isoformat() <= day < today.isoformat():
                    continue  # skip today's partial values
                record: RawRecord = {
                    "city": city.slug,
                    "date": day,
                    "latitude": location.get("latitude"),
                    "longitude": location.get("longitude"),
                }
                for variable in DAILY_VARIABLES:
                    values = daily.get(variable)
                    record[variable] = values[i] if values is not None else None
                record["units"] = location.get("daily_units", {})
                yield record

    def record_key(self, record: WeatherDay) -> str:
        return f"{record.city}|{record.date.isoformat()}"

    def watermark_of(self, record: WeatherDay) -> datetime:
        return datetime.combine(record.date, time.min, tzinfo=UTC)
