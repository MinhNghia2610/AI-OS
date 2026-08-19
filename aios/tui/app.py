"""AIOS Terminal Dashboard — Native full-screen desktop environment.

Provides the main entry point for the AIOS Desktop TUI.
The desktop environment includes:
- Window management with floating, resizable windows
- File browser, process manager, network monitor widgets
- Taskbar with start menu and system tray
- Alt+Tab window switcher
- Desktop quick-launch icons
"""

from __future__ import annotations

import logging
from typing import Any

from textual.app import App
from textual.widgets import Static

from aios.ceo.orchestrator import AICEO

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# Terminal Content Widget (for desktop windows)
# ──────────────────────────────────────────────


class CommandTerminalContent(Static):
    """Terminal content widget that can be embedded in a desktop window.

    Provides the AI CEO command interface for use inside the desktop
    environment's terminal window.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._state = _TerminalState()

    def on_mount(self) -> None:
        self._on_render()

    def _on_render(self) -> None:
        """Render the terminal interface."""
        html = """<pre style="font-family: monospace;">
╔══ AIOS Terminal ══╗
║  Type a command    ║
║  for AI agents...  ║
╚════════════════════╝

    [dim]Enter: Execute   Esc: Cancel[/dim]
</pre>"""
        self.update(html)


class _TerminalState:
    """Internal state for the terminal content widget."""

    def __init__(self) -> None:
        self.ceo: AICEO | None = AICEO()
        self.command_history: list[str] = []
        self.result_history: list[dict[str, Any]] = []


# ──────────────────────────────────────────────
# Main Application
# ──────────────────────────────────────────────


class AIOSTUI(App[Any]):
    """AIOS Desktop Environment — Full-screen terminal desktop.

    Launches the AIOS Desktop with window manager, taskbar,
    start menu, and built-in applications.
    """

    TITLE = "AIOS Desktop Environment"
    SUB_TITLE = "Arch Linux Distribution"

    CSS = """
    Screen {
        background: $surface;
    }
    """

    SCREENS = {}

    def __init__(self) -> None:
        super().__init__()
        self._desktop_screen = None

    def on_mount(self) -> None:
        """Launch the desktop environment."""
        # Lazy import to avoid circular dependency
        from aios.tui.desktop import DESKTOP_CSS, DesktopScreen

        self.install_screen(DesktopScreen(), "desktop")
        # Apply desktop CSS by adding source to the stylesheet
        self.stylesheet.add_source(DESKTOP_CSS)
        self.stylesheet.reparse()
        self.push_screen("desktop")


def run_tui() -> None:
    """Run the AIOS Desktop Environment.

    This is the main entry point, launched from:
        aios desktop
    """
    app = AIOSTUI()
    app.run()


if __name__ == "__main__":
    run_tui()
