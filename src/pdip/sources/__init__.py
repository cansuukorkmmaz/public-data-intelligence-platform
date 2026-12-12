"""Source connectors and their registry."""

from __future__ import annotations

from typing import Any

from pdip.config import Settings
from pdip.sources.base import Source
from pdip.sources.earthquakes import EarthquakeSource
from pdip.sources.fx import FxSource
from pdip.sources.weather import WeatherSource

SOURCE_CLASSES: dict[str, type[Source[Any]]] = {
    cls.name: cls for cls in (EarthquakeSource, WeatherSource, FxSource)
}


def get_source(name: str, settings: Settings) -> Source[Any]:
    try:
        return SOURCE_CLASSES[name](settings)
    except KeyError:
        known = ", ".join(sorted(SOURCE_CLASSES))
        raise ValueError(f"Unknown source {name!r}. Known sources: {known}") from None


__all__ = ["SOURCE_CLASSES", "Source", "get_source"]
