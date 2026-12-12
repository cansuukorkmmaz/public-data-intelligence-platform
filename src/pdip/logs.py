"""Structured logging. JSON in containers (``PDIP_LOG_FORMAT=json``), readable output locally."""

from __future__ import annotations

import logging
import os

import structlog


def configure_logging() -> None:
    level = os.getenv("PDIP_LOG_LEVEL", "INFO").upper()
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if os.getenv("PDIP_LOG_FORMAT", "console") == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    logging.basicConfig(level=level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
