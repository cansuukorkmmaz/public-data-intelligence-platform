"""Dagster definitions: assets, jobs, schedules and resources.

Asset graph::

    raw/earthquakes ──► stg_usgs__earthquakes ──► fct_earthquakes ──► agg / city marts
    raw/weather_daily ─► stg_open_meteo__weather_daily ──► fct_weather_daily ──┘
    raw/fx_rates ─────► stg_frankfurter__fx_rates ──► fct_fx_daily ────────────┘

Python ingestion assets write to the ``raw`` schema; every dbt model and seed is an asset
too (dagster-dbt), and dbt tests surface as asset checks. dbt sources ``raw.<table>`` are
mapped by key to the ingestion assets, which wires the two halves of the graph together.
"""

import inspect
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from dagster import (
    AssetExecutionContext,
    AssetKey,
    AssetsDefinition,
    AssetSelection,
    Backoff,
    DefaultScheduleStatus,
    Definitions,
    MaterializeResult,
    MetadataValue,
    RetryPolicy,
    ScheduleDefinition,
    asset,
    define_asset_job,
)
from dagster_dbt import DbtCliResource, DbtProject, dbt_assets

from pdip.config import get_settings
from pdip.db import make_engine
from pdip.logs import configure_logging
from pdip.pipeline import run_source
from pdip.sources import SOURCE_CLASSES, get_source

configure_logging()

# When a job builds only part of the dbt graph, run a test only if *all* of the models it
# touches are selected. dbt's default ("eager") would also run e.g. a relationships test
# between a selected and an unselected model, failing on a table that may not exist yet.
os.environ.setdefault("DBT_INDIRECT_SELECTION", "cautious")

TIMEZONE = "Europe/Istanbul"
#: All jobs share this tag; dagster.yaml limits it to one concurrent run so that two
#: dbt builds never write to the same tables at the same time.
SERIAL_TAGS = {"pdip/warehouse-writer": "true"}

DBT_PROJECT_DIR = Path(
    os.getenv("PDIP_DBT_PROJECT_DIR", Path(__file__).resolve().parents[3] / "dbt")
)
dbt_project = DbtProject(project_dir=DBT_PROJECT_DIR, profiles_dir=DBT_PROJECT_DIR)
dbt_project.prepare_if_dev()


# ----------------------------------------------------------------------------- ingestion


def _ingestion_asset(source_name: str) -> AssetsDefinition:
    cls = SOURCE_CLASSES[source_name]
    module_doc = inspect.getdoc(inspect.getmodule(cls)) or source_name

    @asset(
        name=cls.raw_table,
        key_prefix=["raw"],
        group_name="ingestion",
        kinds={"python", "postgres"},
        description=module_doc.splitlines()[0],
        retry_policy=RetryPolicy(max_retries=2, delay=60, backoff=Backoff.EXPONENTIAL),
        tags={"source": source_name},
    )
    def _ingest(context: AssetExecutionContext) -> MaterializeResult[Any]:
        settings = get_settings()
        engine = make_engine(settings)
        try:
            result = run_source(get_source(source_name, settings), engine, settings)
        finally:
            engine.dispose()
        context.log.info(
            f"{source_name}: fetched={result.fetched} inserted={result.inserted} "
            f"updated={result.updated} quarantined={result.quarantined}"
        )
        return MaterializeResult(
            metadata={
                "run_id": str(result.run_id),
                "window_start": result.window.start.isoformat(),
                "window_end": result.window.end.isoformat(),
                "records_fetched": result.fetched,
                "records_inserted": result.inserted,
                "records_updated": result.updated,
                "records_unchanged": result.unchanged,
                "records_quarantined": result.quarantined,
                "watermark": MetadataValue.text(
                    result.new_watermark.isoformat() if result.new_watermark else "unchanged"
                ),
            }
        )

    return _ingest


ingestion_assets = [_ingestion_asset(name) for name in sorted(SOURCE_CLASSES)]


# ----------------------------------------------------------------------------- dbt


@dbt_assets(manifest=dbt_project.manifest_path, project=dbt_project)
def dbt_models(context: AssetExecutionContext, dbt: DbtCliResource) -> Iterator[Any]:
    """Every dbt seed/model, built (and tested) with ``dbt build``."""
    yield from dbt.cli(["build"], context=context).stream()


# ----------------------------------------------------------------------------- jobs


def _source_job(source_name: str) -> Any:
    raw_key = AssetKey(["raw", SOURCE_CLASSES[source_name].raw_table])
    return define_asset_job(
        name=f"{source_name}_job",
        selection=AssetSelection.assets(raw_key).downstream(),
        description=f"Ingest '{source_name}' and rebuild every dbt model that depends on it.",
        tags=SERIAL_TAGS,
    )


earthquakes_job = _source_job("earthquakes")
weather_job = _source_job("weather")
fx_job = _source_job("fx")
full_refresh_job = define_asset_job(
    name="full_platform_job",
    selection=AssetSelection.all(),
    description="Ingest every source, then seed and build the whole dbt project.",
    tags=SERIAL_TAGS,
)

schedules = [
    ScheduleDefinition(
        job=earthquakes_job,
        cron_schedule="5 * * * *",
        execution_timezone=TIMEZONE,
        default_status=DefaultScheduleStatus.RUNNING,
    ),
    ScheduleDefinition(
        job=weather_job,
        cron_schedule="15 6 * * *",
        execution_timezone=TIMEZONE,
        default_status=DefaultScheduleStatus.RUNNING,
    ),
    # The ECB publishes reference rates around 16:00 CET on TARGET business days.
    ScheduleDefinition(
        job=fx_job,
        cron_schedule="30 18 * * 1-5",
        execution_timezone=TIMEZONE,
        default_status=DefaultScheduleStatus.RUNNING,
    ),
    ScheduleDefinition(
        job=full_refresh_job,
        cron_schedule="0 3 * * *",
        execution_timezone=TIMEZONE,
        default_status=DefaultScheduleStatus.RUNNING,
    ),
]

defs = Definitions(
    assets=[*ingestion_assets, dbt_models],
    jobs=[earthquakes_job, weather_job, fx_job, full_refresh_job],
    schedules=schedules,
    resources={"dbt": DbtCliResource(project_dir=dbt_project)},
)
