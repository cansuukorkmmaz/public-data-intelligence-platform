"""Application settings, loaded from environment variables (prefix ``PDIP_``).

Secrets have no defaults on purpose: the application refuses to start without them,
so credentials can never silently fall back to a value committed to the repository.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PDIP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database -----------------------------------------------------------------
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "pdip"
    db_user: str = "pdip"
    db_password: SecretStr

    # --- HTTP -----------------------------------------------------------------------
    http_timeout_seconds: float = 30.0
    http_max_attempts: int = Field(default=5, ge=1, le=10)
    http_user_agent: str = "pdip/0.1 (public-data-intelligence-platform)"

    # --- Data quality ---------------------------------------------------------------
    # A run fails if more than this share of fetched records is rejected by validation.
    max_quarantine_ratio: float = Field(default=0.2, ge=0.0, le=1.0)

    # --- Source: USGS earthquakes (bounding box roughly covering Türkiye) -----------
    earthquake_min_latitude: float = 35.8
    earthquake_max_latitude: float = 42.1
    earthquake_min_longitude: float = 25.6
    earthquake_max_longitude: float = 44.8
    earthquake_min_magnitude: float = 2.5
    earthquake_initial_lookback_days: int = Field(default=30, ge=1)

    # --- Source: Open-Meteo daily weather -------------------------------------------
    weather_initial_lookback_days: int = Field(default=30, ge=1, le=92)

    # --- Source: Frankfurter (ECB reference rates) -----------------------------------
    fx_base_currency: str = "EUR"
    fx_quote_currencies: str = "TRY,USD,GBP,CHF,JPY"
    fx_initial_lookback_days: int = Field(default=365, ge=1)

    def sqlalchemy_url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    @property
    def fx_quotes(self) -> list[str]:
        return [c.strip().upper() for c in self.fx_quote_currencies.split(",") if c.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # values come from the environment
