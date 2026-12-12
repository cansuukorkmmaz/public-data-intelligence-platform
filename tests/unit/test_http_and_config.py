from __future__ import annotations

import httpx
import pytest
import respx
from pydantic import ValidationError

from pdip.config import Settings
from pdip.sources.base import MAX_RETRY_AFTER_SECONDS, HttpClient

URL = "https://example.test/data"


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record retry delays instead of actually sleeping."""
    recorded: list[float] = []
    monkeypatch.setattr("time.sleep", recorded.append)
    return recorded


@respx.mock
def test_retries_transient_errors_then_succeeds(settings: Settings) -> None:
    route = respx.get(URL).mock(
        side_effect=[
            httpx.Response(503),
            httpx.ConnectError("boom"),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    with HttpClient(settings) as http:
        assert http.get_json(URL) == {"ok": True}
    assert route.call_count == 3


@respx.mock
def test_honours_retry_after_header(settings: Settings, sleeps: list[float]) -> None:
    respx.get(URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(503, headers={"Retry-After": "9999"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    with HttpClient(settings) as http:
        assert http.get_json(URL) == {"ok": True}
    assert sleeps == [7.0, MAX_RETRY_AFTER_SECONDS]


@respx.mock
def test_gives_up_after_max_attempts(settings: Settings) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(429))
    with HttpClient(settings) as http, pytest.raises(httpx.HTTPStatusError):
        http.get_json(URL)
    assert route.call_count == settings.http_max_attempts


@respx.mock
def test_does_not_retry_client_errors(settings: Settings) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(404))
    with HttpClient(settings) as http, pytest.raises(httpx.HTTPStatusError):
        http.get_json(URL)
    assert route.call_count == 1


def test_password_is_required(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    monkeypatch.delenv("PDIP_DB_PASSWORD", raising=False)
    monkeypatch.chdir(tmp_path)  # make sure no local .env is picked up
    with pytest.raises(ValidationError):
        Settings()  # type: ignore[call-arg]


def test_password_is_not_leaked_in_repr(settings: Settings) -> None:
    assert "unused" not in repr(settings)
    assert settings.sqlalchemy_url().render_as_string(hide_password=True).count("***") == 1


def test_fx_quotes_parsing() -> None:
    s = Settings(db_password="x", fx_quote_currencies=" try, usd ,,gbp")  # type: ignore[arg-type]
    assert s.fx_quotes == ["TRY", "USD", "GBP"]
