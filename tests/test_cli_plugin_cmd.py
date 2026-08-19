"""Tests for `aios plugin` — plugin management."""

from __future__ import annotations

from unittest.mock import patch

from aios.cli.plugin_cmd import run_plugin


class TestPluginCmd:
    """Unit tests for the plugin command."""

    def test_run_plugin_list(self) -> None:
        with patch("aios.cli.plugin_cmd.get_registry") as mock_reg:
            mock_reg.return_value.list_plugins.return_value = []
            run_plugin(action="list")
            mock_reg.return_value.list_plugins.assert_called_once()

    def test_run_plugin_unknown_action(self) -> None:
        run_plugin(action="bad_action")
        # Should not raise

    def test_run_plugin_install_no_id(self) -> None:
        run_plugin(action="install")
        # Should not raise

    def test_run_plugin_enable_not_found(self) -> None:
        with patch("aios.cli.plugin_cmd.get_registry") as mock_reg:
            mock_reg.return_value.get.return_value = None
            run_plugin(action="enable", plugin_id="nonexistent")
            mock_reg.return_value.get.assert_called_once_with("nonexistent")

    def test_run_plugin_disable_not_found(self) -> None:
        with patch("aios.cli.plugin_cmd.get_registry") as mock_reg:
            mock_reg.return_value.get.return_value = None
            run_plugin(action="disable", plugin_id="nonexistent")
            mock_reg.return_value.get.assert_called_once_with("nonexistent")

    def test_run_plugin_remove(self) -> None:
        run_plugin(action="remove", plugin_id="test-plugin")
        # Should not raise
