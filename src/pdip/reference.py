"""Static reference data shared by ingestion and the dbt ``cities`` seed.

``tests/unit/test_reference_contract.py`` checks that this list and
``dbt/seeds/cities.csv`` stay in sync.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class City:
    slug: str
    name: str
    latitude: float
    longitude: float


CITIES: tuple[City, ...] = (
    City("istanbul", "İstanbul", 41.0082, 28.9784),
    City("ankara", "Ankara", 39.9334, 32.8597),
    City("izmir", "İzmir", 38.4237, 27.1428),
    City("bursa", "Bursa", 40.1885, 29.0610),
    City("kocaeli", "Kocaeli", 40.7654, 29.9408),
    City("antalya", "Antalya", 36.8969, 30.7133),
    City("adana", "Adana", 37.0000, 35.3213),
    City("konya", "Konya", 37.8746, 32.4932),
    City("denizli", "Denizli", 37.7765, 29.0864),
    City("duzce", "Düzce", 40.8438, 31.1565),
    City("samsun", "Samsun", 41.2867, 36.3300),
    City("trabzon", "Trabzon", 41.0027, 39.7168),
    City("gaziantep", "Gaziantep", 37.0662, 37.3833),
    City("kahramanmaras", "Kahramanmaraş", 37.5858, 36.9371),
    City("hatay", "Hatay", 36.2021, 36.1600),
    City("malatya", "Malatya", 38.3552, 38.3095),
    City("elazig", "Elazığ", 38.6810, 39.2264),
    City("diyarbakir", "Diyarbakır", 37.9144, 40.2306),
    City("erzurum", "Erzurum", 39.9043, 41.2679),
    City("van", "Van", 38.5012, 43.3730),
)
