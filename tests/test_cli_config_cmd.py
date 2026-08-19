"""Tests for `aios config` — configuration view/modify."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from aios.cli.config_cmd import (
    _build_config_tree,
    _flatten_config,
    run_config,
)
from aios.config.schema import AIOSConfig


class TestConfigCmd:
    """Unit tests for the config command."""

    def test_flatten_config_simple(self) -> None:
        cfg = {"key": "value", "nested": {"inner": 42}}
        flat = _flatten_config(cfg)
        assert flat["key"] == "value"
        assert flat["nested.inner"] == 42

    def test_flatten_config_handles_lists(self) -> None:
        cfg = {"items": ["a", "b", "c"]}
        flat = _flatten_config(cfg)
        assert flat["items"] == "a,b,c"

    def test_flatten_config_empty(self) -> None:
        flat = _flatten_config({})
        assert flat == {}

    def test_build_config_tree(self) -> None:
        flat = {"key": "value", "section.sub": 42}
        tree = _build_config_tree(flat)
        assert tree.label is not None

    def test_run_config_missing_key_handled(self) -> None:
        """Should not crash when getting a non-existent key."""
        with patch("aios.cli.config_cmd.load_config") as mock_load:
            mock_load.return_value = MagicMock(spec=AIOSConfig)
            run_config(key="nonexistent.key")

    def test_run_config_set_value(self) -> None:
        """Should handle set-value path without exception."""
        with patch("aios.cli.config_cmd.load_config") as mock_load:
            mock_load.return_value = MagicMock(spec=AIOSConfig)
            run_config(key="test.key", value="test_val")
