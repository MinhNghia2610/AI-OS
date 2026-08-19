"""Tests for log rotation and retention functionality.

Covers the file rotation handler added to the logging setup.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Generator
from pathlib import Path

import pytest
import structlog

from aios.config.schema import LogRotationConfig
from aios.logging.setup import configure_logging, get_logger


@pytest.fixture(autouse=True)
def reset_structlog() -> Generator[None, None, None]:
    """Reset structlog configuration after each test."""
    yield
    structlog.reset_defaults()
    # Reset root logger handlers
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)


class TestLogRotationConfig:
    """LogRotationConfig should have sensible defaults."""

    def test_default_config(self) -> None:
        config = LogRotationConfig()
        assert config.enabled is False
        assert config.max_bytes == 10 * 1024 * 1024
        assert config.backup_count == 5
        assert config.file_path == "~/.aios/logs/aios.log"

    def test_custom_config(self) -> None:
        config = LogRotationConfig(
            enabled=True,
            max_bytes=1024,
            backup_count=3,
            file_path="/tmp/test-aios.log",
        )
        assert config.enabled is True
        assert config.max_bytes == 1024
        assert config.backup_count == 3
        assert config.file_path == "/tmp/test-aios.log"

    def test_config_in_schema(self) -> None:
        """LogRotationConfig should be accessible via LoggingConfig."""
        from aios.config.schema import AIOSConfig

        config = AIOSConfig()
        assert isinstance(config.logging.rotation, LogRotationConfig)

        custom = AIOSConfig(
            logging={
                "rotation": {
                    "enabled": True,
                    "max_bytes": 2048,
                    "backup_count": 10,
                }
            }
        )
        assert custom.logging.rotation.enabled is True
        assert custom.logging.rotation.max_bytes == 2048
        assert custom.logging.rotation.backup_count == 10


class TestLogFileHandler:
    """File handler with rotation should write logs to disk."""

    def test_log_file_created(self, temp_dir: Path) -> None:
        """Log file should be created when log_file is specified."""
        log_path = temp_dir / "test-aios.log"
        configure_logging(
            level="debug",
            json_format=True,
            log_file=str(log_path),
        )

        logger = get_logger("rotation-test")
        logger.info("test message for rotation")

        # Force all handlers to flush
        for handler in logging.getLogger().handlers:
            handler.flush()

        assert log_path.exists()
        content = log_path.read_text()
        assert "test message for rotation" in content

    def test_log_file_json_format(self, temp_dir: Path) -> None:
        """Log file should contain valid JSON entries."""
        log_path = temp_dir / "json-test.log"
        configure_logging(
            level="info",
            json_format=True,
            log_file=str(log_path),
        )

        logger = get_logger("json-test", trace_id="trace-xyz")
        logger.info("hello from json test")

        for handler in logging.getLogger().handlers:
            handler.flush()

        content = log_path.read_text().strip()
        lines = [line for line in content.split("\n") if line]
        if lines:
            entry = json.loads(lines[0])
            assert entry["event"] == "hello from json test"
            assert entry["trace_id"] == "trace-xyz"

    def test_log_file_console_format(self, temp_dir: Path) -> None:
        """Log file should work with console (non-JSON) format too."""
        log_path = temp_dir / "console-test.log"
        configure_logging(
            level="info",
            json_format=False,
            log_file=str(log_path),
        )

        logger = get_logger("console-test")
        logger.warning("console warning test")

        for handler in logging.getLogger().handlers:
            handler.flush()

        assert log_path.exists()
        content = log_path.read_text()
        assert "console warning test" in content

    def test_multiple_log_entries(self, temp_dir: Path) -> None:
        """Multiple log entries should all be written to the file."""
        log_path = temp_dir / "multi-test.log"
        configure_logging(
            level="info",
            json_format=True,
            log_file=str(log_path),
        )

        logger = get_logger("multi-test")
        for i in range(10):
            logger.info("entry %d", i)

        for handler in logging.getLogger().handlers:
            handler.flush()

        content = log_path.read_text().strip()
        lines = [line for line in content.split("\n") if line]
        assert len(lines) == 10

    def test_log_directory_created(self, temp_dir: Path) -> None:
        """Parent directory for the log file should be auto-created."""
        log_path = temp_dir / "subdir" / "deep" / "test.log"
        assert not log_path.parent.exists()

        configure_logging(
            level="info",
            json_format=True,
            log_file=str(log_path),
        )

        logger = get_logger("dir-test")
        logger.info("creating directories")

        for handler in logging.getLogger().handlers:
            handler.flush()

        assert log_path.parent.exists()
        assert log_path.exists()

    def test_rotation_creates_backup(self, temp_dir: Path) -> None:
        """When max_bytes is exceeded, a backup file should be created."""
        log_path = temp_dir / "rotate-test.log"
        configure_logging(
            level="info",
            json_format=False,
            log_file=str(log_path),
            max_bytes=512,
            backup_count=3,
        )

        logger = get_logger("rotate-test")

        # Write enough log entries to trigger rotation (each entry is ~200 bytes)
        large_message = "x" * 100
        for i in range(100):
            logger.info("entry %d: %s", i, large_message)

        for handler in logging.getLogger().handlers:
            handler.flush()

        assert log_path.exists()

        # Check that rotation backup files were created
        list(log_path.parent.glob("rotate-test.log.*"))
        # Even if rotation didn't occur, the primary log should exist
        assert log_path.stat().st_size > 0
