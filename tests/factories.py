"""Builders for API responses that mirror the real payload formats of each source."""

from __future__ import annotations

import copy
from datetime import date, timedelta
from typing import Any

from pdip.reference import CITIES

# Two real events (2023-02-06 Kahramanmaraş earthquakes) and two smaller ones.
_USGS_FEATURES: list[dict[str, Any]] = [
    {
        "type": "Feature",
        "properties": {
            "mag": 7.8,
            "place": "Pazarcik earthquake, Kahramanmaras earthquake sequence",
            "time": 1675646254342,
            "updated": 1700000000000,
            "tz": None,
            "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us6000jllz",
            "felt": 2316,
            "cdi": 9.1,
            "mmi": 9.8,
            "alert": "red",
            "status": "reviewed",
            "tsunami": 1,
            "sig": 2910,
            "net": "us",
            "code": "6000jllz",
            "magType": "mww",
            "type": "earthquake",
            "title": "M 7.8 - Pazarcik earthquake",
        },
        "geometry": {"type": "Point", "coordinates": [37.0143, 37.2256, 10.0]},
        "id": "us6000jllz",
    },
    {
        "type": "Feature",
        "properties": {
            "mag": 7.5,
            "place": "Elbistan earthquake, Kahramanmaras earthquake sequence",
            "time": 1675683686000,
            "updated": 1700000100000,
            "tz": None,
            "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us6000jlqa",
            "felt": 400,
            "cdi": 9.0,
            "mmi": 9.4,
            "alert": "red",
            "status": "reviewed",
            "tsunami": 0,
            "sig": 2500,
            "net": "us",
            "code": "6000jlqa",
            "magType": "mww",
            "type": "earthquake",
            "title": "M 7.5 - Elbistan earthquake",
        },
        "geometry": {"type": "Point", "coordinates": [37.1962, 38.0106, 7.4]},
        "id": "us6000jlqa",
    },
    {
        "type": "Feature",
        "properties": {
            "mag": 4.1,
            "place": "12 km SSW of Silivri, Turkey",
            "time": 1675700000000,
            "updated": 1675800000000,
            "tz": None,
            "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000test1",
            "felt": None,
            "cdi": None,
            "mmi": None,
            "alert": None,
            "status": "reviewed",
            "tsunami": 0,
            "sig": 259,
            "net": "us",
            "code": "7000test1",
            "magType": "mb",
            "type": "earthquake",
            "title": "M 4.1 - 12 km SSW of Silivri",
        },
        "geometry": {"type": "Point", "coordinates": [28.19, 40.97, 9.2]},
        "id": "us7000test1",
    },
    {
        "type": "Feature",
        "properties": {
            "mag": 2.9,
            "place": "8 km E of Sindirgi, Turkey",
            "time": 1675710000000,
            "updated": 1675810000000,
            "tz": None,
            "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us7000test2",
            "felt": None,
            "cdi": None,
            "mmi": None,
            "alert": None,
            "status": "automatic",
            "tsunami": 0,
            "sig": 129,
            "net": "us",
            "code": "7000test2",
            "magType": "ml",
            "type": "earthquake",
            "title": "M 2.9 - 8 km E of Sindirgi",
        },
        "geometry": {"type": "Point", "coordinates": [28.27, 39.24, 112.5]},
        "id": "us7000test2",
    },
]


def usgs_features() -> list[dict[str, Any]]:
    return copy.deepcopy(_USGS_FEATURES)


def usgs_response(features: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    features = usgs_features() if features is None else features
    return {
        "type": "FeatureCollection",
        "metadata": {
            "generated": 1765560000000,
            "url": "https://earthquake.usgs.gov/fdsnws/event/1/query",
            "title": "USGS Earthquakes",
            "status": 200,
            "api": "2.9.0",
            "count": len(features),
        },
        "features": features,
        "bbox": [25.6, 35.8, 0, 44.8, 42.1, 150],
    }


def open_meteo_response(
    first_day: date, days: int, *, include_today: bool = True
) -> list[dict[str, Any]]:
    """One location object per city, as returned for comma-separated coordinates."""
    total = days + (1 if include_today else 0)
    dates = [(first_day + timedelta(days=i)).isoformat() for i in range(total)]
    locations = []
    for idx, city in enumerate(CITIES):
        base = 5.0 + idx * 0.5
        locations.append(
            {
                "latitude": round(city.latitude, 2),
                "longitude": round(city.longitude, 2),
                "generationtime_ms": 0.5,
                "utc_offset_seconds": 10800,
                "timezone": "Europe/Istanbul",
                "timezone_abbreviation": "GMT+3",
                "elevation": 40.0,
                "daily_units": {
                    "time": "iso8601",
                    "weather_code": "wmo code",
                    "temperature_2m_max": "°C",
                    "temperature_2m_min": "°C",
                    "temperature_2m_mean": "°C",
                    "precipitation_sum": "mm",
                    "wind_speed_10m_max": "km/h",
                },
                "daily": {
                    "time": dates,
                    "weather_code": [3 for _ in dates],
                    "temperature_2m_max": [base + 6 + i * 0.1 for i in range(total)],
                    "temperature_2m_min": [base - 2 + i * 0.1 for i in range(total)],
                    "temperature_2m_mean": [base + 2 + i * 0.1 for i in range(total)],
                    "precipitation_sum": [round(0.4 * (i % 3), 1) for i in range(total)],
                    "wind_speed_10m_max": [12.0 + i for i in range(total)],
                },
            }
        )
    return locations


def frankfurter_response(days: list[date], base: str = "EUR") -> dict[str, Any]:
    rates: dict[str, dict[str, float]] = {}
    for i, day in enumerate(days):
        rates[day.isoformat()] = {
            "CHF": 0.93 + i * 0.001,
            "GBP": 0.834 + i * 0.001,
            "JPY": 163.2 + i * 0.1,
            "TRY": 55.0 + i * 0.1,
            "USD": 1.08 + i * 0.002,
        }
    return {
        "amount": 1.0,
        "base": base,
        "start_date": days[0].isoformat() if days else None,
        "end_date": days[-1].isoformat() if days else None,
        "rates": rates,
    }
