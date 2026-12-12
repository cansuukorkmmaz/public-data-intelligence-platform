"""USGS FDSN Event Web Service — earthquakes inside a configurable bounding box.

API docs: https://earthquake.usgs.gov/fdsnws/event/1/

Incremental strategy: USGS revises events after publication (magnitude, location,
review status). We therefore query by *update time* (``updatedafter``) rather than by
origin time, and the watermark is the maximum ``properties.updated`` seen so far.
Revised events arrive again with a new payload hash and are updated in place.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pdip.sources.base import HttpClient, RawRecord, Source, Window

BASE_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
PAGE_SIZE = 5000
#: Events can be revised long after they happen; look back this far in origin time.
REVISION_HORIZON = timedelta(days=30)
#: Re-read a small overlap to tolerate clock skew and late-indexed updates.
WATERMARK_OVERLAP = timedelta(minutes=10)


class _Properties(BaseModel):
    model_config = ConfigDict(extra="allow")

    mag: float | None = Field(default=None, ge=-2, le=10)
    place: str | None = None
    time: int = Field(gt=0, description="Origin time, epoch milliseconds")
    updated: int = Field(gt=0, description="Last update, epoch milliseconds")
    type: str
    status: str | None = None
    magType: str | None = None  # noqa: N815 - source field name


class _Geometry(BaseModel):
    type: str
    coordinates: list[float] = Field(min_length=3, max_length=3)

    @field_validator("coordinates")
    @classmethod
    def _valid_position(cls, value: list[float]) -> list[float]:
        lon, lat, _depth = value
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError(f"Invalid position lon={lon} lat={lat}")
        return value


class EarthquakeFeature(BaseModel):
    """A GeoJSON feature as returned by USGS."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1)
    type: str
    properties: _Properties
    geometry: _Geometry


def _ms_to_datetime(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


class EarthquakeSource(Source[EarthquakeFeature]):
    name: ClassVar[str] = "earthquakes"
    raw_table: ClassVar[str] = "earthquakes"
    record_model: ClassVar[type[BaseModel]] = EarthquakeFeature

    def window(self, watermark: datetime | None, now: datetime) -> Window:
        if watermark is None:
            start = now - timedelta(days=self.settings.earthquake_initial_lookback_days)
        else:
            start = min(watermark - WATERMARK_OVERLAP, now - timedelta(minutes=1))
        return Window(start=start, end=now)

    def _params(self, window: Window, offset: int) -> dict[str, str | int | float]:
        s = self.settings
        return {
            "format": "geojson",
            "starttime": _iso(window.start - REVISION_HORIZON),
            "endtime": _iso(window.end),
            "updatedafter": _iso(window.start),
            "minlatitude": s.earthquake_min_latitude,
            "maxlatitude": s.earthquake_max_latitude,
            "minlongitude": s.earthquake_min_longitude,
            "maxlongitude": s.earthquake_max_longitude,
            "minmagnitude": s.earthquake_min_magnitude,
            "orderby": "time-asc",
            "limit": PAGE_SIZE,
            "offset": offset,
        }

    def fetch(self, http: HttpClient, window: Window) -> Iterator[RawRecord]:
        offset = 1  # FDSN offsets are 1-based
        while True:
            body = http.get_json(BASE_URL, self._params(window, offset))
            features = body.get("features", [])
            yield from features
            if len(features) < PAGE_SIZE:
                return
            offset += PAGE_SIZE

    def record_key(self, record: EarthquakeFeature) -> str:
        return record.id

    def watermark_of(self, record: EarthquakeFeature) -> datetime:
        return _ms_to_datetime(record.properties.updated)
