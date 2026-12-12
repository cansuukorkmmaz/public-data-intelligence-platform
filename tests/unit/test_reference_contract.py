"""The Python city list (used for ingestion) and the dbt seed must describe the same cities."""

from __future__ import annotations

import csv
from pathlib import Path

from pdip.db import discover_migrations
from pdip.reference import CITIES

SEED = Path(__file__).resolve().parents[2] / "dbt" / "seeds" / "cities.csv"


def test_cities_match_dbt_seed() -> None:
    with SEED.open(encoding="utf-8") as fh:
        rows = {row["city_slug"]: row for row in csv.DictReader(fh)}
    assert set(rows) == {c.slug for c in CITIES}
    for city in CITIES:
        row = rows[city.slug]
        assert row["city_name"] == city.name
        assert float(row["latitude"]) == city.latitude
        assert float(row["longitude"]) == city.longitude


def test_migrations_are_ordered_and_unique() -> None:
    versions = [m.version for m in discover_migrations()]
    assert versions == sorted(set(versions))
    assert versions[0] == 1
