from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import Engine, text

from factories import frankfurter_response
from pdip.cli import main
from pdip.config import Settings, get_settings
from pdip.sources import fx

pytestmark = pytest.mark.integration


@pytest.fixture
def cli_env(db_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("PDIP_DB_HOST", db_settings.db_host)
    monkeypatch.setenv("PDIP_DB_PORT", str(db_settings.db_port))
    monkeypatch.setenv("PDIP_DB_NAME", db_settings.db_name)
    monkeypatch.setenv("PDIP_DB_USER", db_settings.db_user)
    monkeypatch.setenv("PDIP_DB_PASSWORD", db_settings.db_password.get_secret_value())
    monkeypatch.setenv("PDIP_HTTP_MAX_ATTEMPTS", "1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_sources_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["sources"]) == 0
    assert "earthquakes" in capsys.readouterr().out


@pytest.mark.usefixtures("cli_env")
def test_migrate_command(engine: Engine) -> None:
    assert main(["migrate"]) == 0


@respx.mock
@pytest.mark.usefixtures("cli_env")
def test_ingest_with_backfill_and_failure_exit_code(clean_db: Engine) -> None:
    today = datetime.now(tz=UTC).date()
    route = respx.get(url__startswith=fx.BASE_URL).mock(
        return_value=httpx.Response(200, json=frankfurter_response([today - timedelta(days=1)]))
    )
    assert main(["ingest", "fx", "--since", "2026-01-15"]) == 0
    # --since overrides the watermark: window starts 7 days (overlap) before it.
    assert "/2026-01-08.." in str(route.calls[0].request.url)

    route.mock(return_value=httpx.Response(500))
    assert main(["ingest", "fx"]) == 1
    with clean_db.connect() as conn:
        statuses = conn.execute(
            text("SELECT status FROM ops.pipeline_runs ORDER BY started_at")
        ).scalars()
        assert list(statuses) == ["success", "failed"]
