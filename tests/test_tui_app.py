"""Unit tests for aios.tui.app — AIOSTUI, run_tui, CommandTerminalContent.

Uses mocked imports and widget verification where applicable.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from aios.tui.app import (
    AIOSTUI,
    CommandTerminalContent,
    _TerminalState,
    run_tui,
)

# ──────────────────────────────────────────────
# CommandTerminalContent Widget Tests
# ──────────────────────────────────────────────


class TestCommandTerminalContent:
    """Test the CommandTerminalContent widget."""

    def test_widget_initialization(self) -> None:
        """Widget should initialize without error."""
        ctc = CommandTerminalContent()
        assert ctc is not None
        assert ctc._state is not None
        assert isinstance(ctc._state, _TerminalState)

    def test_terminal_state_initialization(self) -> None:
        """Terminal state should initialize with CEO and empty history."""
        state = _TerminalState()
        assert state.ceo is not None
        assert state.command_history == []
        assert state.result_history == []


# ──────────────────────────────────────────────
# AIOSTUI App Tests
# ──────────────────────────────────────────────


class TestAIOSTUI:
    """Test the AIOSTUI application class."""

    def test_app_class_exists(self) -> None:
        """AIOSTUI should be a class."""
        assert AIOSTUI is not None

    def test_app_has_title(self) -> None:
        """AIOSTUI should have a TITLE class variable."""
        assert hasattr(AIOSTUI, "TITLE")
        assert "AIOS" in AIOSTUI.TITLE

    def test_app_has_subtitle(self) -> None:
        """AIOSTUI should have a SUB_TITLE class variable."""
        assert hasattr(AIOSTUI, "SUB_TITLE")
        assert AIOSTUI.SUB_TITLE == "Arch Linux Distribution"

    def test_app_has_css(self) -> None:
        """AIOSTUI should have CSS class variable."""
        assert hasattr(AIOSTUI, "CSS")
        assert "$surface" in AIOSTUI.CSS
        # Desktop-screen specific CSS is in DESKTOP_CSS (added at runtime)
        assert "Screen" in AIOSTUI.CSS

    def test_app_has_screens_dict(self) -> None:
        """AIOSTUI should have SCREENS dict."""
        assert hasattr(AIOSTUI, "SCREENS")
        assert AIOSTUI.SCREENS == {}

    def test_app_instantiation(self) -> None:
        """AIOSTUI should be instantiable."""
        app = AIOSTUI()
        assert app is not None
        assert app._desktop_screen is None


# ──────────────────────────────────────────────
# run_tui Tests
# ──────────────────────────────────────────────


class TestRunTui:
    """Test the run_tui entry point."""

    def test_run_tui_is_callable(self) -> None:
        """run_tui should be a callable function."""
        assert callable(run_tui)

    @patch("aios.tui.app.AIOSTUI")
    def test_run_tui_creates_app(self, mock_app_class: MagicMock) -> None:
        """run_tui should instantiate AIOSTUI and call run()."""
        mock_instance = MagicMock()
        mock_app_class.return_value = mock_instance

        run_tui()

        mock_app_class.assert_called_once()
        mock_instance.run.assert_called_once()


# ──────────────────────────────────────────────
# Package Exports Tests
# ──────────────────────────────────────────────


class TestPackageExports:
    """Test that all expected symbols are exported from the package."""

    def test_app_exports(self) -> None:
        """aios.tui.app should export all expected symbols."""
        from aios.tui.app import AIOSTUI, CommandTerminalContent, run_tui

        assert AIOSTUI is not None
        assert CommandTerminalContent is not None
        assert callable(run_tui)


# ──────────────────────────────────────────────
# Existing TUI Test Integration
# ──────────────────────────────────────────────


class TestExistingTUIIntegration:
    """Test that the existing TUI test suite still works."""

    def test_app_import_works(self) -> None:
        """Importing from aios.tui should work."""
        import aios.tui

        assert hasattr(aios.tui, "AIOSTUI")
        assert hasattr(aios.tui, "run_tui")
        assert hasattr(aios.tui, "CommandTerminalContent")
        assert hasattr(aios.tui, "DesktopScreen")
        assert hasattr(aios.tui, "Taskbar")
        assert hasattr(aios.tui, "WindowManager")
