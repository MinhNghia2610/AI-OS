"""Structured logging setup for AIOS.

Uses structlog for JSON-formatted, correlation-ID-aware logging.
Integrates with OpenTelemetry for distributed tracing and
prometheus_client for metrics. Supports optional log file rotation
for production deployments.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import structlog

_LOG_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}


def configure_logging(
    level: str = "info",
    json_format: bool = True,
    service_name: str = "aios",
    log_file: str | None = None,
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> None:
    """Configure AIOS structured logging.

    Sets up structlog with:
    - JSON or console output to stderr
    - Optional file handler with rotation
    - Correlation ID support via bound context
    - ISO-formatted timestamps
    - Log level filtering

    Args:
        level: One of debug, info, warning, error, critical.
        json_format: If True, output JSON (for production). If False,
            use coloured console output (for development).
        service_name: The service name for OpenTelemetry.
        log_file: Optional path to a log file. When set, log output
            is written to this file in addition to stderr.
        max_bytes: Maximum size of a single log file before rotation
            (default: 10 MB). Only used when log_file is set.
        backup_count: Number of rotated log files to retain
            (default: 5). Only used when log_file is set.
    """
    log_level = _LOG_LEVELS.get(level, logging.INFO)

    # Configure the root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Remove any existing handlers to avoid duplicates
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    # Create a stream handler for stderr
    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(log_level)
    stream_handler.setFormatter(logging.Formatter("%(message)s"))
    root_logger.addHandler(stream_handler)

    # Add a rotating file handler if log_file is specified
    if log_file:
        _add_file_handler(
            Path(log_file).expanduser().resolve(),
            log_level,
            max_bytes,
            backup_count,
        )

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if json_format:
        processors = shared_processors + [
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(serializer=_orjson_dumps),
        ]
    else:
        processors = shared_processors + [
            structlog.dev.ConsoleRenderer(),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def _add_file_handler(
    path: Path,
    level: int,
    max_bytes: int,
    backup_count: int,
) -> None:
    """Add a rotating file handler to the root logger.

    Args:
        path: Path to the log file.
        level: Logging level for the handler.
        max_bytes: Maximum size of a single log file before rotation.
        backup_count: Number of rotated files to retain.
    """
    try:
        from logging.handlers import RotatingFileHandler  # noqa: PLC0415

        path.parent.mkdir(parents=True, exist_ok=True)

        file_handler = RotatingFileHandler(
            str(path),
            maxBytes=max_bytes,
            backupCount=backup_count,
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(logging.Formatter("%(message)s"))
        logging.getLogger().addHandler(file_handler)

    except OSError as e:
        # Log file path may not be writable — log to stderr instead
        logging.getLogger("aios.logging").warning(
            "Failed to set up log file rotation at %s: %s", path, e
        )


def _orjson_dumps(value: Any, *, default: Any) -> str:
    """Serialize to JSON using orjson for performance."""
    import orjson  # noqa: PLC0415

    return orjson.dumps(value, default=default).decode()


def get_logger(name: str | None = None, **context: Any) -> structlog.stdlib.BoundLogger:
    """Get a structured logger with optional bound context.

    Args:
        name: Logger name (usually __name__).
        **context: Key-value pairs to bind to the logger context
            (e.g., trace_id=\"abc123\", service=\"aiosd\").

    Returns:
        A structlog BoundLogger.
    """
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name or __name__)
    if context:
        logger = logger.bind(**context)
    return logger
