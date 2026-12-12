"""Command-line entry point: ``pdip migrate``, ``pdip ingest <source>``, ``pdip sources``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, time

from pdip.config import get_settings
from pdip.db import make_engine, migrate
from pdip.logs import configure_logging, get_logger
from pdip.pipeline import run_source
from pdip.sources import SOURCE_CLASSES, get_source

log = get_logger(__name__)


def _parse_date(value: str) -> datetime:
    return datetime.combine(date.fromisoformat(value), time.min, tzinfo=UTC)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdip", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("migrate", help="Apply pending database migrations")
    sub.add_parser("sources", help="List available sources")

    ingest = sub.add_parser("ingest", help="Run ingestion for one or all sources")
    ingest.add_argument("source", choices=[*sorted(SOURCE_CLASSES), "all"])
    ingest.add_argument(
        "--since",
        type=_parse_date,
        metavar="YYYY-MM-DD",
        help="Backfill: ignore the stored watermark and start from this date",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging()
    args = _build_parser().parse_args(argv)

    if args.command == "sources":
        for name, cls in sorted(SOURCE_CLASSES.items()):
            print(f"{name:12s} -> raw.{cls.raw_table}")
        return 0

    settings = get_settings()
    engine = make_engine(settings)

    if args.command == "migrate":
        applied = migrate(engine)
        log.info("migrations_done", applied=applied)
        return 0

    names = sorted(SOURCE_CLASSES) if args.source == "all" else [args.source]
    failures = 0
    for name in names:
        try:
            run_source(get_source(name, settings), engine, settings, watermark_override=args.since)
        except Exception:  # already logged and recorded in ops.pipeline_runs
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
