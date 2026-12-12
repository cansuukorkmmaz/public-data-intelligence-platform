"""Response models of the public REST API."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Health(BaseModel):
    status: str
    database: str


class City(_Row):
    city_slug: str
    city_name: str
    plate_code: str
    region: str
    latitude: float
    longitude: float


class Earthquake(_Row):
    event_id: str
    occurred_at: datetime
    occurred_date: date
    magnitude: float | None
    magnitude_type: str | None
    magnitude_class: str
    depth_km: float | None
    depth_class: str
    latitude: float
    longitude: float
    place: str | None
    nearest_city_slug: str
    nearest_region: str
    distance_to_city_km: float
    review_status: str | None
    event_url: str | None


class EarthquakePage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[Earthquake]


class EarthquakeDaily(_Row):
    occurred_date: date
    region: str
    earthquake_count: int
    m4_plus_count: int
    max_magnitude: float | None
    avg_depth_km: float | None


class WeatherDay(_Row):
    city_slug: str
    weather_date: date
    temperature_min_c: float | None
    temperature_mean_c: float | None
    temperature_max_c: float | None
    precipitation_mm: float | None
    is_wet_day: bool
    wind_speed_max_kmh: float | None


class FxRate(_Row):
    rate_date: date
    currency_code: str
    try_per_unit: float
    change_pct_1d: float | None
    moving_avg_7d: float | None
    moving_avg_30d: float | None


class CityDay(_Row):
    city_slug: str
    city_name: str
    region: str
    date_day: date
    temperature_min_c: float | None
    temperature_max_c: float | None
    precipitation_mm: float | None
    wind_speed_max_kmh: float | None
    earthquakes_within_radius: int
    max_magnitude_within_radius: float | None
    radius_km: int
    usd_try: float | None
    usd_try_rate_date: date | None


class PipelineRun(_Row):
    run_id: UUID
    source: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    records_fetched: int
    records_valid: int
    records_quarantined: int
    records_inserted: int
    records_updated: int
    error_message: str | None


class SourceStatus(_Row):
    source: str
    last_status: str | None
    last_run_at: datetime | None
    last_success_at: datetime | None
    watermark: datetime | None
    raw_rows: int
