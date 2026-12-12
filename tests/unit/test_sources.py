from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
from pydantic import ValidationError

from factories import frankfurter_response, open_meteo_response, usgs_features, usgs_response
from pdip.config import Settings
from pdip.reference import CITIES
from pdip.sources import SOURCE_CLASSES, fx, get_source, weather
from pdip.sources import earthquakes as eq
from pdip.sources.base import HttpClient, Window

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- Window


def test_window_rejects_naive_and_empty() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        Window(datetime(2026, 1, 1), datetime(2026, 1, 2))  # noqa: DTZ001
    with pytest.raises(ValueError, match="Empty window"):
        Window(NOW, NOW)


def test_registry_and_unknown_source(settings: Settings) -> None:
    assert set(SOURCE_CLASSES) == {"earthquakes", "weather", "fx"}
    with pytest.raises(ValueError, match="Unknown source"):
        get_source("nope", settings)


# --------------------------------------------------------------------------- USGS


def test_earthquake_window_initial_and_incremental(settings: Settings) -> None:
    source = eq.EarthquakeSource(settings)
    first = source.window(None, NOW)
    assert first.start == NOW - timedelta(days=settings.earthquake_initial_lookback_days)
    assert first.end == NOW

    wm = NOW - timedelta(hours=2)
    nxt = source.window(wm, NOW)
    assert nxt.start == wm - eq.WATERMARK_OVERLAP

    # A watermark in the future (clock skew) must still produce a valid window.
    assert source.window(NOW + timedelta(hours=1), NOW).start < NOW


@respx.mock
def test_earthquake_fetch_paginates(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eq, "PAGE_SIZE", 2)
    features = usgs_features()
    route = respx.get(eq.BASE_URL).mock(
        side_effect=[
            httpx.Response(200, json=usgs_response(features[:2])),
            httpx.Response(200, json=usgs_response(features[2:])),
            httpx.Response(200, json=usgs_response([])),
        ]
    )
    source = eq.EarthquakeSource(settings)
    window = source.window(None, NOW)
    with HttpClient(settings) as http:
        got = list(source.fetch(http, window))

    assert [f["id"] for f in got] == [f["id"] for f in features]
    assert route.call_count == 3
    offsets = [int(call.request.url.params["offset"]) for call in route.calls]
    assert offsets == [1, 3, 5]
    params = route.calls[0].request.url.params
    assert params["format"] == "geojson"
    assert params["updatedafter"] == window.start.strftime("%Y-%m-%dT%H:%M:%S")
    assert float(params["minmagnitude"]) == settings.earthquake_min_magnitude


def test_earthquake_validation_and_keys(settings: Settings) -> None:
    source = eq.EarthquakeSource(settings)
    model = source.validate(usgs_features()[0])
    assert source.record_key(model) == "us6000jllz"
    assert source.watermark_of(model) == datetime.fromtimestamp(1700000000, tz=UTC)

    bad = usgs_features()[0]
    bad["geometry"]["coordinates"] = [37.0, 137.0, 10.0]  # latitude out of range
    with pytest.raises(ValidationError):
        source.validate(bad)

    missing_time = usgs_features()[1]
    del missing_time["properties"]["time"]
    with pytest.raises(ValidationError):
        source.validate(missing_time)

    no_magnitude = usgs_features()[2]
    no_magnitude["properties"]["mag"] = None  # USGS does publish events without magnitude
    assert source.validate(no_magnitude).properties.mag is None


# --------------------------------------------------------------------------- Open-Meteo


def test_weather_window_bounds(settings: Settings) -> None:
    source = weather.WeatherSource(settings)
    today = date(2026, 12, 12)
    first = source.window(None, NOW)
    assert first.end.date() == today
    assert first.start.date() == today - timedelta(days=settings.weather_initial_lookback_days)

    # Re-reads REVISION_DAYS around the watermark.
    wm = datetime(2026, 12, 10, tzinfo=UTC)
    assert source.window(wm, NOW).start.date() == date(2026, 12, 8)

    # Never asks for more history than the API allows.
    ancient = datetime(2020, 1, 1, tzinfo=UTC)
    assert source.window(ancient, NOW).start.date() == today - timedelta(days=weather.MAX_PAST_DAYS)


@respx.mock
def test_weather_fetch_flattens_and_drops_today(settings: Settings) -> None:
    source = weather.WeatherSource(settings)
    window = source.window(datetime(2026, 12, 10, tzinfo=UTC), NOW)  # 2026-12-08 .. 12-12
    first_day = window.start.date()
    route = respx.get(weather.BASE_URL).mock(
        return_value=httpx.Response(200, json=open_meteo_response(first_day, days=4))
    )
    with HttpClient(settings) as http:
        records = list(source.fetch(http, window))

    params = route.calls[0].request.url.params
    assert params["past_days"] == "4"
    assert len(params["latitude"].split(",")) == len(CITIES)

    assert len(records) == len(CITIES) * 4  # today's partial row is excluded
    assert {r["date"] for r in records} == {"2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"}
    first = source.validate(records[0])
    assert source.record_key(first) == "istanbul|2026-12-08"
    assert records[0]["units"]["precipitation_sum"] == "mm"


@respx.mock
def test_weather_fetch_rejects_location_count_mismatch(settings: Settings) -> None:
    source = weather.WeatherSource(settings)
    window = source.window(None, NOW)
    payload = open_meteo_response(window.start.date(), days=2)[:3]
    respx.get(weather.BASE_URL).mock(return_value=httpx.Response(200, json=payload))
    with HttpClient(settings) as http, pytest.raises(ValueError, match="Expected"):
        list(source.fetch(http, window))


def test_weather_validation_rules(settings: Settings) -> None:
    source = weather.WeatherSource(settings)
    base = {"city": "ankara", "date": "2026-12-01", "latitude": 39.9, "longitude": 32.8}
    with pytest.raises(ValidationError, match="temperature_2m_min"):
        source.validate({**base, "temperature_2m_min": 10, "temperature_2m_max": 2})
    with pytest.raises(ValidationError):
        source.validate({**base, "precipitation_sum": -1})
    assert source.validate({**base, "temperature_2m_max": None}).temperature_2m_max is None


# --------------------------------------------------------------------------- Frankfurter


@respx.mock
def test_fx_fetch_explodes_rates(settings: Settings) -> None:
    source = fx.FxSource(settings)
    window = source.window(datetime(2026, 12, 10, tzinfo=UTC), NOW)
    assert window.start.date() == date(2026, 12, 3)
    days = [date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 7)]
    route = respx.get(url__startswith=fx.BASE_URL).mock(
        return_value=httpx.Response(200, json=frankfurter_response(days))
    )
    with HttpClient(settings) as http:
        records = list(source.fetch(http, window))

    request = route.calls[0].request
    assert request.url.path.endswith("/2026-12-03..2026-12-12")
    assert request.url.params["base"] == "EUR"
    assert request.url.params["symbols"] == "TRY,USD,GBP,CHF,JPY"
    assert len(records) == 3 * 5
    model = source.validate(records[0])
    assert source.record_key(model) == "2026-12-03|EUR|CHF"


def test_fx_validation(settings: Settings) -> None:
    source = fx.FxSource(settings)
    with pytest.raises(ValidationError):
        source.validate({"date": "2026-12-01", "base": "EUR", "quote": "TRY", "rate": 0})
    with pytest.raises(ValidationError):
        source.validate({"date": "2026-12-01", "base": "eur", "quote": "TRY", "rate": 1})
