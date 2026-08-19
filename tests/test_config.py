"""Tests for the AIOS configuration module."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from aios.config.manager import _coerce_value, _deep_merge, _load_env_overrides, load_config
from aios.config.schema import AIOSConfig, LogLevel


class TestConfigSchema:
    """Tests for pydantic config models."""

    def test_default_config(self) -> None:
        """Default config should have sensible defaults."""
        config = AIOSConfig()
        assert config.project_name == "default"
        assert config.logging.level == LogLevel.INFO
        assert config.logging.json_format is True
        assert config.plugins.sandbox == "subprocess"

    def test_config_validation(self) -> None:
        """Config should validate required fields."""
        config = AIOSConfig(project_name="  test  ")
        assert config.project_name == "test"

    def test_invalid_project_name(self) -> None:
        """Empty project name should raise validation error."""
        with pytest.raises(Exception):
            AIOSConfig(project_name="   ")

    def test_logging_config(self) -> None:
        """Logging config should accept valid log levels."""
        config = AIOSConfig(logging={"level": "debug", "json_format": False})
        assert config.logging.level == LogLevel.DEBUG
        assert config.logging.json_format is False

    def test_plugin_config(self) -> None:
        """Plugin config should accept custom values."""
        config = AIOSConfig(
            plugins={
                "sandbox": "wasm",
                "timeout_seconds": 60,
                "allowed_capabilities": ["read", "write"],
            }
        )
        assert config.plugins.sandbox == "wasm"
        assert config.plugins.timeout_seconds == 60
        assert "write" in config.plugins.allowed_capabilities

    def test_full_config_from_dict(self) -> None:
        """Full config should parse from a dict."""
        data = {
            "project_name": "my-project",
            "logging": {"level": "error", "service_name": "test"},
            "plugins": {"directory": "/custom/path"},
            "daemon": {"max_plugins": 100},
        }
        config = AIOSConfig.model_validate(data)
        assert config.project_name == "my-project"
        assert config.logging.level == LogLevel.ERROR
        assert config.daemon.max_plugins == 100


class TestConfigHelpers:
    """Tests for internal config helpers."""

    def test_coerce_value_bool_true(self) -> None:
        assert _coerce_value("true") is True
        assert _coerce_value("1") is True
        assert _coerce_value("yes") is True

    def test_coerce_value_bool_false(self) -> None:
        assert _coerce_value("false") is False
        assert _coerce_value("0") is False
        assert _coerce_value("no") is False

    def test_coerce_value_int(self) -> None:
        assert _coerce_value("42") == 42
        assert _coerce_value("-1") == -1

    def test_coerce_value_float(self) -> None:
        assert _coerce_value("3.14") == 3.14

    def test_coerce_value_string(self) -> None:
        assert _coerce_value("hello") == "hello"
        assert _coerce_value("path/to/file") == "path/to/file"

    def test_deep_merge_simple(self) -> None:
        base = {"a": 1, "b": 2}
        override = {"b": 3, "c": 4}
        result = _deep_merge(base, override)
        assert result == {"a": 1, "b": 3, "c": 4}

    def test_deep_merge_nested(self) -> None:
        base = {"logging": {"level": "info", "json_format": True}}
        override = {"logging": {"level": "debug"}}
        result = _deep_merge(base, override)
        assert result["logging"]["level"] == "debug"
        assert result["logging"]["json_format"] is True

    def test_deep_merge_overwrite_nested(self) -> None:
        base = {"plugins": {"sandbox": "subprocess", "timeout": 30}}
        override = {"plugins": {"sandbox": "wasm"}}
        result = _deep_merge(base, override)
        assert result["plugins"]["sandbox"] == "wasm"
        assert result["plugins"]["timeout"] == 30

    def test_load_env_overrides(self, monkeypatch: Any) -> None:
        monkeypatch.setenv("AIOS_LOGGING__LEVEL", "debug")
        monkeypatch.setenv("AIOS_PROJECT_NAME", "env-project")

        overrides = _load_env_overrides()
        assert overrides["logging"]["level"] == "debug"
        assert overrides["project_name"] == "env-project"


class TestConfigLoading:
    """Tests for configuration loading."""

    def test_load_config_defaults(self) -> None:
        """Loading without any files should return defaults."""
        config = load_config()
        assert config.project_name == "default"
        assert config.logging.level == LogLevel.INFO

    def test_load_config_with_session_overrides(self) -> None:
        """Session overrides should take highest precedence."""
        config = load_config(session_overrides={"project_name": "session-project"})
        assert config.project_name == "session-project"

    def test_load_config_env_overrides(self, monkeypatch: Any) -> None:
        """Environment variable overrides should be applied."""
        monkeypatch.setenv("AIOS_PROJECT_NAME", "env-project")
        config = load_config()
        assert config.project_name == "env-project"

    def test_load_config_project_yaml(self, monkeypatch: Any, tmp_path: Any) -> None:
        """Project-level .aios.yaml should be loaded when in the project dir."""
        config_path = tmp_path / ".aios.yaml"
        config_data = {
            "project_name": "project-yaml",
            "logging": {"level": "warning"},
        }
        with config_path.open("w") as f:
            yaml.dump(config_data, f)

        # Monkeypatch Path.cwd to return the temp dir without os.chdir
        monkeypatch.setattr(Path, "cwd", lambda: tmp_path)

        config = load_config()
        assert config.project_name == "project-yaml"
        assert config.logging.level == LogLevel.WARNING

    def test_load_config_project_toml(self, monkeypatch: Any, tmp_path: Any) -> None:
        """Project-level .aios.toml should be loaded when in the project dir."""
        config_path = tmp_path / ".aios.toml"
        config_data = """\
project_name = "project-toml"
[logging]
level = "error"
"""
        config_path.write_text(config_data)

        monkeypatch.setattr(Path, "cwd", lambda: tmp_path)

        config = load_config()
        assert config.project_name == "project-toml"
        assert config.logging.level == LogLevel.ERROR
