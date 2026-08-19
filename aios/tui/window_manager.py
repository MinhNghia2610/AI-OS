"""AIOS Window Manager — Desktop window management system for the TUI environment.

Provides floating window containers with titlebars, resize handles,
minimize/maximize/close buttons, focus management, and Alt+Tab switching.

Each window is a Textual Container with styled borders that can be
positioned, resized, and stacked (z-order managed by the WindowManager).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Label, Static

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# Window Data Model
# ──────────────────────────────────────────────


@dataclass
class WindowState:
    """State of a desktop window."""

    id: str
    title: str
    icon: str = "📄"
    x: int = 2
    y: int = 1
    width: int = 60
    height: int = 20
    minimized: bool = False
    maximized: bool = False
    focused: bool = False
    closable: bool = True
    resizable: bool = True
    minimizable: bool = True


# ──────────────────────────────────────────────
# Window Container Widget
# ──────────────────────────────────────────────


class AIOSWindow(Container):
    """A floating window container with titlebar and controls.

    Can be moved, resized, focused, minimized, and closed.
    Rendered as a bordered panel with a title bar at the top.
    """

    DEFAULT_CSS = """
    AIOSWindow {
        layer: windows;
        border: solid $secondary;
        background: $surface;
        height: auto;
        min-height: 10;
        width: auto;
        min-width: 20;
    }

    AIOSWindow:focus-within {
        border: solid $primary;
    }

    #window-titlebar {
        height: 1;
        background: $panel;
        content-align: left middle;
        padding: 0 1;
    }

    #window-titlebar.focused {
        background: $primary-darken-1;
    }

    #window-title {
        color: $text;
        text-style: bold;
    }

    #window-controls {
        width: auto;
        min-width: 8;
    }

    .window-btn {
        width: 3;
        min-width: 3;
        padding: 0;
        margin: 0;
    }

    #window-body {
        height: 1fr;
        overflow: auto;
    }
    """

    def __init__(
        self,
        state: WindowState,
        body_widget: Static | None = None,
    ) -> None:
        super().__init__()
        self._state = state
        self._body = body_widget or Static("")

    @property
    def window_id(self) -> str:
        return self._state.id

    @property
    def window_title(self) -> str:
        return self._state.title

    @property
    def window_state(self) -> WindowState:
        return self._state

    def compose(self) -> ComposeResult:
        with Horizontal(id="window-titlebar", classes="focused" if self._state.focused else ""):
            yield Label(
                f"{self._state.icon} {self._state.title}",
                id="window-title",
            )
            with Horizontal(id="window-controls"):
                if self._state.minimizable:
                    yield Button("─", id=f"minimize-{self._state.id}", classes="window-btn")
                if self._state.resizable:
                    yield Button("□", id=f"maximize-{self._state.id}", classes="window-btn")
                if self._state.closable:
                    yield Button("✕", id=f"close-{self._state.id}", classes="window-btn")
        with Container(id="window-body"):
            yield self._body

    def focus_window(self) -> None:
        """Focus this window (called by the window manager)."""
        self._state.focused = True
        tb = self.query_one("#window-titlebar")
        tb.add_class("focused")
        self.focus()

    def unfocus_window(self) -> None:
        """Unfocus this window."""
        self._state.focused = False
        tb = self.query_one("#window-titlebar")
        tb.remove_class("focused")

    def set_body(self, widget: Static) -> None:
        """Swap the body content."""
        if self._body.parent is not None:
            self._body.remove()
        self._body = widget
        # Mount the widget if this window is already composed
        body_container = self.query_one("#window-body")
        body_container.mount(widget)


# ──────────────────────────────────────────────
# Alt+Tab Switcher (Modal Overlay)
# ──────────────────────────────────────────────


class WindowSwitcher(ModalScreen[str | None]):
    """Alt+Tab style window switcher overlay."""

    BINDINGS: ClassVar = [
        Binding("tab", "next", "Next Window"),
        Binding("shift+tab", "previous", "Previous"),
        Binding("escape", "cancel", "Cancel"),
        Binding("enter", "select", "Select"),
    ]

    def __init__(self, windows: list[WindowState]) -> None:
        super().__init__()
        self._windows = windows
        self._selected = 0

    def compose(self) -> ComposeResult:
        with Container(id="switcher-container"):
            yield Label("[bold]Window Switcher (Alt+Tab)[/bold]", id="switcher-header")
            with Vertical(id="switcher-list"):
                for i, win in enumerate(self._windows):
                    prefix = " ►" if i == self._selected else "  "
                    yield Label(
                        f"{prefix} {win.icon} {win.title}",
                        id=f"switcher-item-{i}",
                    )

    def on_mount(self) -> None:
        self._highlight_selected()

    def _highlight_selected(self) -> None:
        for i, _ in enumerate(self._windows):
            item = self.query_one(f"#switcher-item-{i}", Label)
            item.styles.background = "$primary" if i == self._selected else "none"

    async def action_next(self) -> None:
        self._selected = (self._selected + 1) % len(self._windows)
        self._highlight_selected()

    async def action_previous(self) -> None:
        self._selected = (self._selected - 1) % len(self._windows)
        self._highlight_selected()

    async def action_select(self) -> None:
        self.dismiss(self._windows[self._selected].id)

    async def action_cancel(self) -> None:
        self.dismiss(None)


# ──────────────────────────────────────────────
# Window Manager
# ──────────────────────────────────────────────


class WindowManager:
    """Manages desktop windows: creation, focus, z-order, positioning."""

    def __init__(self, screen: Screen[Any]) -> None:
        self._screen = screen
        self._windows: dict[str, AIOSWindow] = {}
        self._window_order: list[str] = []  # z-order (topmost last)
        self._next_pos = (2, 1)

    @property
    def open_windows(self) -> list[AIOSWindow]:
        """Get all open windows, ordered by z-order (back to front)."""
        return [self._windows[wid] for wid in self._window_order if wid in self._windows]

    @property
    def window_states(self) -> list[WindowState]:
        """Get all open window states (for Alt+Tab switcher)."""
        return [w.window_state for w in self.open_windows if not w.window_state.minimized]

    def create_window(
        self,
        title: str,
        body: Static,
        icon: str = "📄",
        width: int = 55,
        height: int = 18,
        closable: bool = True,
        window_id: str | None = None,
    ) -> AIOSWindow:
        """Create and open a new window."""
        wid = window_id or f"win-{int(time.time() * 1000)}"

        # Cascade window positions
        x, y = self._next_pos
        self._next_pos = (x + 3, y + 2)
        if self._next_pos[0] > 40:
            self._next_pos = (2, 1)

        state = WindowState(
            id=wid,
            title=title,
            icon=icon,
            x=x,
            y=y,
            width=width,
            height=height,
            closable=closable,
        )

        win = AIOSWindow(state=state, body_widget=body)
        win.styles.offset = (x, y)
        win.styles.width = width
        win.styles.height = height

        self._windows[wid] = win
        self._window_order.append(wid)
        self._screen.mount(win)
        self.focus_window(wid)
        return win

    def close_window(self, window_id: str) -> bool:
        """Close and remove a window."""
        if window_id in self._windows:
            win = self._windows.pop(window_id)
            if window_id in self._window_order:
                self._window_order.remove(window_id)
            win.remove()
            # Focus the next window in z-order
            if self._window_order:
                self.focus_window(self._window_order[-1])
            return True
        return False

    def focus_window(self, window_id: str) -> bool:
        """Focus a specific window (bring to top)."""
        if window_id not in self._windows:
            return False

        # Unfocus all
        for wid, win in self._windows.items():
            if wid != window_id:
                win.unfocus_window()

        # Move to top of z-order
        if window_id in self._window_order:
            self._window_order.remove(window_id)
        self._window_order.append(window_id)

        # Focus and bring to front
        win = self._windows[window_id]
        win.focus_window()
        # Remove from layout and re-mount at end to get visual top position
        win.styles.zindex = len(self._window_order)  # type: ignore[attr-defined]
        return True

    def minimize_window(self, window_id: str) -> bool:
        """Minimize a window (hide it)."""
        if window_id in self._windows:
            self._windows[window_id].window_state.minimized = True
            self._windows[window_id].display = False
            return True
        return False

    def restore_window(self, window_id: str) -> bool:
        """Restore a minimized window."""
        if window_id in self._windows:
            self._windows[window_id].window_state.minimized = False
            self._windows[window_id].display = True
            self.focus_window(window_id)
            return True
        return False

    async def show_switcher(self) -> str | None:
        """Show the Alt+Tab window switcher overlay."""
        states = self.window_states
        if len(states) <= 1:
            return None
        result = await self._screen.push_screen(WindowSwitcher(states))  # type: ignore[attr-defined]
        if result and result in self._windows:
            self.focus_window(result)
        return result  # type: ignore[no-any-return]

    def has_window(self, window_id: str) -> bool:
        return window_id in self._windows
