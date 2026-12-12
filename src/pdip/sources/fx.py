"""Frankfurter API — European Central Bank euro foreign-exchange reference rates.

API docs: https://frankfurter.dev/

The ECB publishes one set of reference rates per TARGET business day (no weekends or
holidays). Rates are stored exactly as published (base EUR); cross rates such as
USD/TRY are derived later in dbt.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from pdip.sources.base import HttpClient, RawRecord, Source, Window

BASE_URL = "https://api.frankfurter.dev/v1"
#: Re-read the last days on every run in case of late publication or corrections.
OVERLAP = timedelta(days=7)


class FxRate(BaseModel):
    model_config = ConfigDict(extra="allow")

    date: date
    base: str = Field(pattern=r"^[A-Z]{3}$")
    quote: str = Field(pattern=r"^[A-Z]{3}$")
    rate: float = Field(gt=0)


class FxSource(Source[FxRate]):
    name: ClassVar[str] = "fx"
    raw_table: ClassVar[str] = "fx_rates"
    record_model: ClassVar[type[BaseModel]] = FxRate

    def window(self, watermark: datetime | None, now: datetime) -> Window:
        today = now.astimezone(UTC).date()
        if watermark is None:
            first_day = today - timedelta(days=self.settings.fx_initial_lookback_days)
        else:
            first_day = watermark.date() - OVERLAP
        first_day = min(first_day, today)
        return Window(
            start=datetime.combine(first_day, time.min, tzinfo=UTC),
            end=datetime.combine(today + timedelta(days=1), time.min, tzinfo=UTC),
        )

    def fetch(self, http: HttpClient, window: Window) -> Iterator[RawRecord]:
        first_day = window.start.date()
        last_day = window.end.date() - timedelta(days=1)
        body = http.get_json(
            f"{BASE_URL}/{first_day.isoformat()}..{last_day.isoformat()}",
            {
                "base": self.settings.fx_base_currency,
                "symbols": ",".join(self.settings.fx_quotes),
            },
        )
        base = body.get("base", self.settings.fx_base_currency)
        rates: dict[str, dict[str, float]] = body.get("rates", {})
        for day in sorted(rates):
            for quote, rate in sorted(rates[day].items()):
                yield {"date": day, "base": base, "quote": quote, "rate": rate}

    def record_key(self, record: FxRate) -> str:
        return f"{record.date.isoformat()}|{record.base}|{record.quote}"

    def watermark_of(self, record: FxRate) -> datetime:
        return datetime.combine(record.date, time.min, tzinfo=UTC)
