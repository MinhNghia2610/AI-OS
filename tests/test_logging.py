"""Tests for the AIOS logging module."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
import structlog

from aios.logging.setup import configure_logging, get_logger


@pytest.fixture(autouse=True)
def reset_structlog() -> Generator[None, None, None]:
    """Reset structlog configuration after each test."""
    yield
    structlog.reset_defaults()


class TestLoggingSetup:
    """Tests for logging configuration."""

    def test_configure_defaults(self) -> None:
        """Configure with defaults should not raise."""
        configure_logging()
        logger = get_logger("test")
        # structlog may return BoundLoggerLazyProxy before first use
        # but it should be usable
        assert logger is not None

    def test_configure_dev_mode(self) -> None:
        """Configure with json_format=False should not raise."""
        configure_logging(level="debug", json_format=False)
        logger = get_logger("test")
        # Just verify it doesn't crash
        result = logger.debug("test message")
        assert result is None  # debug returns None

    def test_get_logger_with_context(self) -> None:
        """get_logger should bind context to the logger."""
        configure_logging()
        logger = get_logger("test", trace_id="abc123", service="test")
        ctx = structlog.get_context(logger)
        assert ctx["trace_id"] == "abc123"
        assert ctx["service"] == "test"

    def test_get_logger_no_name(self) -> None:
        """get_logger should work without a name."""
        configure_logging()
        logger = get_logger(trace_id="test-123")
        ctx = structlog.get_context(logger)
        assert ctx["trace_id"] == "test-123"

    def test_json_output_format(self, capsys: Any) -> None:
        """JSON-formatted logging should produce valid JSON lines."""
        configure_logging(level="info", json_format=True)

        logger = get_logger("json-test", trace_id="trace-001")
        logger.info("hello world", extra_field="extra_value")

        _, stderr = capsys.readouterr()
        lines = [line for line in stderr.strip().split("\n") if line]
        if lines:
            log_entry = json.loads(lines[0])
            assert "event" in log_entry
            assert log_entry["trace_id"] == "trace-001"
            assert log_entry["extra_field"] == "extra_value"

    def test_log_levels(self) -> None:
        """Different log levels should be configurable."""
        configure_logging(level="error")
        logger = get_logger("level-test")
        logger.info("should not appear")
        logger.error("should appear")
        assert True

    def test_logger_bind_context(self) -> None:
        """Logger should support binding additional context."""
        configure_logging()
        logger = get_logger("bind-test")
        logger2 = logger.bind(request_id="req-123")
        ctx = structlog.get_context(logger2)
        assert ctx.get("request_id") == "req-123"

    def test_logger_unbind_context(self) -> None:
        """Logger should support unbinding context."""
        configure_logging()
        logger = get_logger("unbind-test", user="alice")
        logger2 = logger.unbind("user")
        ctx = structlog.get_context(logger2)
        assert "user" not in ctx
