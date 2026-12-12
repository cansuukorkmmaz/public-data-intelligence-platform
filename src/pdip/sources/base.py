"""Common building blocks for source connectors.

A connector is responsible for three things only:

1. deciding which time window to request, given the last watermark;
2. fetching records from the remote API and flattening the response envelope into
   one dict per natural record (the dict keeps the source's own field names);
3. describing each record: its natural key, a Pydantic model used to validate it and
   the timestamp that advances the watermark.

Everything else (validation, quarantine, idempotent loading, run bookkeeping) is
handled generically by :mod:`pdip.pipeline`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, cast

import httpx
from pydantic import BaseModel
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from pdip.config import Settings

RawRecord = dict[str, Any]

_RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
#: Upper bound for a server-requested ``Retry-After`` delay, in seconds.
MAX_RETRY_AFTER_SECONDS = 120.0
_backoff = wait_exponential_jitter(multiplier=2, max=60)


@dataclass(frozen=True)
class Window:
    """Half-open time interval ``[start, end)`` requested from a source."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("Window bounds must be timezone-aware")
        if self.start >= self.end:
            raise ValueError(f"Empty window: {self.start} >= {self.end}")


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRYABLE_STATUS
    return isinstance(exc, httpx.TransportError)


def _retry_after_seconds(exc: BaseException | None) -> float | None:
    """Delay requested by the server through a numeric ``Retry-After`` header, if any."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    value = exc.response.headers.get("Retry-After", "").strip()
    try:
        seconds = float(value)
    except ValueError:
        return None
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def _wait(retry_state: RetryCallState) -> float:
    """Honour ``Retry-After`` (rate limits), otherwise exponential backoff with jitter."""
    outcome = retry_state.outcome
    requested = _retry_after_seconds(outcome.exception() if outcome else None)
    return requested if requested is not None else _backoff(retry_state)


class HttpClient:
    """Thin wrapper around :class:`httpx.Client` adding retries.

    Transient failures (network errors, 408/425/429/5xx) are retried. When the server sends
    ``Retry-After`` (typical for rate limits) that delay is used; otherwise the delay grows
    exponentially with jitter.
    """

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(
            timeout=settings.http_timeout_seconds,
            headers={"User-Agent": settings.http_user_agent, "Accept": "application/json"},
            follow_redirects=True,
        )
        self._get_json = retry(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(settings.http_max_attempts),
            wait=_wait,
            reraise=True,
        )(self._get_json_once)

    def _get_json_once(self, url: str, params: Mapping[str, Any]) -> Any:
        response = self._client.get(url, params=dict(params))
        response.raise_for_status()
        return response.json()

    def get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        return self._get_json(url, params or {})

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class Source[M: BaseModel](ABC):
    """Base class for every connector, generic over its validated record model."""

    #: Identifier used in ops tables, the CLI and orchestration.
    name: ClassVar[str]
    #: Target table inside the ``raw`` schema.
    raw_table: ClassVar[str]
    #: Pydantic model each raw record must satisfy.
    record_model: ClassVar[type[BaseModel]]

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @abstractmethod
    def window(self, watermark: datetime | None, now: datetime) -> Window:
        """Time window to request on this run."""

    @abstractmethod
    def fetch(self, http: HttpClient, window: Window) -> Iterator[RawRecord]:
        """Yield raw records for ``window``."""

    def validate(self, raw: RawRecord) -> M:
        """Validate a raw record; raises :class:`pydantic.ValidationError` if invalid."""
        return cast(M, self.record_model.model_validate(raw))

    @abstractmethod
    def record_key(self, record: M) -> str:
        """Stable natural key of a validated record."""

    @abstractmethod
    def watermark_of(self, record: M) -> datetime:
        """Timestamp of a validated record used to advance the watermark."""
