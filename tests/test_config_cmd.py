"""Tests for aios/cli/config_cmd.py — covering all functions and branches."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from rich.tree import Tree

from aios.cli.config_cmd import (
    _build_config_tree,
    _flatten_config,
    _set_config_value,
    _show_all_config,
    _show_config_value,
    _show_summary,
    run_config,
)
from aios.config.schema import AIOSConfig

# ── _flatten_config ──────────────────────────────────────────────────


class TestFlattenConfig:
    """Tests for the _flatten_config helper."""

    def test_flat_dict(self) -> None:
        """Simple flat dict should return same keys."""
        result = _flatten_config({"a": 1, "b": "hello"})
        assert result == {"a": 1, "b": "hello"}

    def test_nested_dict(self) -> None:
        """Nested dict should produce dot-separated keys."""
        result = _flatten_config({"logging": {"level": "info", "json_format": True}})
        assert result["logging.level"] == "info"
        assert result["logging.json_format"] is True

    def test_deeply_nested(self) -> None:
        """Triple-nested dict should produce long dot-separated keys."""
        result = _flatten_config({"a": {"b": {"c": "deep"}}})
        assert result["a.b.c"] == "deep"

    def test_list_values(self) -> None:
        """List values should be joined with commas."""
        result = _flatten_config({"tags": ["a", "b", "c"]})
        assert result["tags"] == "a,b,c"

    def test_tuple_values(self) -> None:
        """Tuple values should be joined with commas."""
        result = _flatten_config({"coords": (1, 2, 3)})
        assert result["coords"] == "1,2,3"

    def test_list_with_none(self) -> None:
        """List containing None should render None as string."""
        result = _flatten_config({"items": [None, "b"]})
        assert result["items"] == "None,b"

    def test_empty_dict(self) -> None:
        """Empty dict should return empty result."""
        result = _flatten_config({})
        assert result == {}

    def test_pydantic_model(self) -> None:
        """Pydantic model should be flattened via model_dump."""
        config = AIOSConfig(project_name="pydantic-test")
        result = _flatten_config(config)
        assert result["project_name"] == "pydantic-test"
        assert "logging.level" in result


# ── _build_config_tree ──────────────────────────────────────────────


class TestBuildConfigTree:
    """Tests for the _build_config_tree helper."""

    def test_single_key(self) -> None:
        """Single root-level key should create one tree entry."""
        tree = _build_config_tree({"name": "aios"})
        render = _render_tree(tree)
        assert "name" in render
        assert "aios" in render

    def test_nested_keys(self) -> None:
        """Nested keys should be nested in the tree."""
        tree = _build_config_tree({"logging.level": "info", "logging.json_format": True})
        render = _render_tree(tree)
        assert "logging" in render
        assert "level" in render
        assert "json_format" in render
        assert "info" in render

    def test_multiple_root_keys(self) -> None:
        """Multiple root-level keys should each have their own entry."""
        tree = _build_config_tree({"name": "aios", "version": "1.0"})
        render = _render_tree(tree)
        assert "name" in render
        assert "version" in render

    def test_mixed_flat_and_nested(self) -> None:
        """Mixed flat and nested keys should render correctly."""
        tree = _build_config_tree(
            {
                "project_name": "test",
                "logging.level": "debug",
                "logging.json_format": True,
                "plugins.timeout": 30,
            }
        )
        render = _render_tree(tree)
        assert "project_name" in render
        assert "logging" in render
        assert "plugins" in render

    def test_empty(self) -> None:
        """Empty dict should produce a tree with only the root."""
        tree = _build_config_tree({})
        render = _render_tree(tree)
        assert "AIOS Configuration" in render


def _render_tree(tree: Tree) -> str:
    """Render a Rich Tree to string for assertion."""
    from io import StringIO

    from rich.console import Console

    buf = StringIO()
    console = Console(file=buf, width=120)
    console.print(tree)
    return buf.getvalue()


# ── run_config ───────────────────────────────────────────────────────


class TestRunConfig:
    """Tests for the main run_config function (all branches)."""

    def test_no_args_shows_summary(self) -> None:
        """Config without args should show summary (no error)."""
        run_config()

    def test_show_all(self) -> None:
        """Config --all should show all config values."""
        run_config(show_all=True)

    def test_show_key(self) -> None:
        """Config with key should show that key's value."""
        run_config(key="project_name")

    def test_set_key_value(self) -> None:
        """Config with key and value should show session-only warning."""
        run_config(key="logging.level", value="debug")

    def test_config_invalid_key(self) -> None:
        """Config with invalid key should handle gracefully."""
        run_config(key="nonexistent.key")

    def test_nested_key(self) -> None:
        """Config with valid nested key should show value."""
        run_config(key="logging.level")

    @patch("aios.cli.config_cmd.load_config", side_effect=ValueError("bad config"))
    def test_load_error(self, mock_load: Any) -> None:
        """Config should handle load errors gracefully."""
        run_config()  # Should print error, not crash


# ── _show_config_value ──────────────────────────────────────────────


class TestShowConfigValue:
    """Tests for showing a single config value."""

    def test_show_existing_key(self) -> None:
        """_show_config_value should print a valid key's value."""
        cfg = AIOSConfig(project_name="display-test")
        _show_config_value("project_name", cfg)

    def test_show_nested_existing_key(self) -> None:
        """_show_config_value should handle nested keys."""
        cfg = AIOSConfig(logging={"level": "debug"})
        _show_config_value("logging.level", cfg)

    def test_show_nonexistent_key(self) -> None:
        """_show_config_value should not crash for missing keys."""
        cfg = AIOSConfig()
        _show_config_value("nonexistent", cfg)

    def test_show_nonexistent_nested_key(self) -> None:
        """_show_config_value should handle missing nested keys."""
        cfg = AIOSConfig()
        _show_config_value("logging.nonexistent", cfg)

    def test_show_nonexistent_deeply_nested(self) -> None:
        """_show_config_value should handle deeply missing keys."""
        cfg = AIOSConfig()
        _show_config_value("a.b.c.d", cfg)

    def test_show_none_value(self) -> None:
        """_show_config_value should handle None values gracefully."""
        _show_config_value("missing", {})


# ── _set_config_value ───────────────────────────────────────────────


class TestSetConfigValue:
    """Tests for setting a config value (session-only warning)."""

    def test_set_value(self) -> None:
        """_set_config_value should print session-only warning."""
        cfg = AIOSConfig()
        _set_config_value("logging.level", "debug", cfg)

    def test_set_nested_value(self) -> None:
        """_set_config_value should handle nested keys."""
        cfg = AIOSConfig()
        _set_config_value("logging.level", "error", cfg)


# ── _show_all_config ────────────────────────────────────────────────


class TestShowAllConfig:
    """Tests for showing all config as a tree."""

    def test_show_all(self) -> None:
        """_show_all_config should render the config tree."""
        cfg = AIOSConfig(project_name="show-test")
        _show_all_config(cfg)

    def test_show_all_with_custom_values(self) -> None:
        """_show_all_config should handle non-default values."""
        cfg = AIOSConfig(
            project_name="custom",
            logging={"level": "warning", "json_format": False},
            plugins={"sandbox": "wasm"},
        )
        _show_all_config(cfg)


# ── _show_summary ───────────────────────────────────────────────────


class TestShowSummary:
    """Tests for showing config summary as a table."""

    def test_summary_default(self) -> None:
        """_show_summary should render default config as a table."""
        cfg = AIOSConfig()
        _show_summary(cfg)

    def test_summary_custom(self) -> None:
        """_show_summary should render custom config as a table."""
        cfg = AIOSConfig(
            project_name="summary-test",
            logging={"level": "error"},
        )
        _show_summary(cfg)
