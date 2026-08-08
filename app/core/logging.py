from __future__ import annotations

import logging
import sys

import structlog

from app.core.config import settings


# Noisy third-party loggers suppressed in non-debug mode.
_SUPPRESSED_LOGGERS = (
    "uvicorn.access",   # per-request lines handled by our middleware
    "sqlalchemy.engine",
    "httpcore",
    "httpx",
)


def configure_logging() -> None:
    """Configure application-wide structured logging.

    Development  → human-readable ConsoleRenderer, DEBUG level.
    Production   → JSON output, INFO level, ready for log aggregators (Loki, Datadog, etc.).
    """
    log_level = logging.DEBUG if settings.debug else logging.INFO

    shared_processors: list = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", key="timestamp", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.EventRenamer("event"),
    ]

    renderer = (
        structlog.processors.JSONRenderer()
        if settings.environment == "production"
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    structlog.configure(
        processors=shared_processors + [
            structlog.processors.ExceptionRenderer(),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Bridge stdlib loggers (uvicorn, sqlalchemy, ...) into structlog.
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=log_level, force=True)

    for name in _SUPPRESSED_LOGGERS:
        suppress_level = logging.DEBUG if settings.debug else logging.WARNING
        logging.getLogger(name).setLevel(suppress_level)

    if not settings.debug:
        logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


# Module-level convenience logger — import from any module.
logger = structlog.get_logger(__name__)
