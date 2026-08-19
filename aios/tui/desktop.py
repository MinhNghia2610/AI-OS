"""AIOS Desktop — Full-screen desktop environment for the AIOS TUI.

Features a window manager with floating windows, taskbar with
start menu, desktop icons, system tray, and Alt+Tab switching.

Inspired by classic desktop environments (Windows, KDE, GNOME)
but designed for a terminal-first experience.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
from datetime import datetime
from typing import Any, ClassVar

from rich.panel import Panel
from rich.table import Table
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Input,
    Label,
    Static,
)

from aios.ceo.orchestrator import AICEO
from aios.tui.widgets import (
    CodeReviewDashboard,
    FileBrowser,
    NetworkMonitor,
    ProcessManager,
    SystemMonitorGrid,
)
from aios.tui.window_manager import WindowManager

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# Taskbar Widget
# ──────────────────────────────────────────────


class Taskbar(Static):
    """Desktop taskbar showing start menu button, open windows, system tray, and clock."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._window_buttons: dict[str, Button] = {}

    def on_mount(self) -> None:
        self._on_render()

    def _on_render(self, windows: list[dict[str, Any]] | None = None) -> None:
        """Render the taskbar with current window buttons and system info."""
        now = datetime.now().strftime("%H:%M  %b %d")
        cpu = self._get_cpu_quick()
        mem = self._get_mem_quick()

        # Start button + window buttons
        parts = []
        parts.append("[bold cyan]⬛ AIOS[/bold cyan]")
        parts.append("│")

        if windows:
            for win in windows:
                icon = win.get("icon", "📄")
                title = win.get("title", "Untitled")[:15]
                if win.get("focused"):
                    parts.append(f"[reverse]{icon} {title}[/reverse]")
                else:
                    parts.append(f"{icon} {title}")

        # Right side: system tray
        parts.append("│")
        parts.append(f"[dim]CPU: {cpu}% | MEM: {mem}%[/dim]")
        parts.append("│")
        parts.append(f"[bold]{now}[/bold]")

        self.update("  ".join(parts))

    @staticmethod
    def _get_cpu_quick() -> str:
        try:
            if platform.system() == "Linux":
                with open("/proc/loadavg") as f:
                    load = f.read().split()[0]
                    return f"{float(load) * 100:.0f}"
            return "?"
        except (FileNotFoundError, ValueError):
            return "?"

    @staticmethod
    def _get_mem_quick() -> str:
        try:
            if platform.system() == "Linux":
                with open("/proc/meminfo") as f:
                    lines = f.readlines()
                total = int(lines[0].split()[1])
                free = int(lines[1].split()[1]) if len(lines) > 1 else total
                return f"{100 - (free / total * 100):.0f}"
            return "?"
        except (FileNotFoundError, IndexError, ValueError):
            return "?"


# ──────────────────────────────────────────────
# Start Menu (Modal)
# ──────────────────────────────────────────────


class StartMenu(ModalScreen[str | None]):
    """Desktop start menu with application launcher items."""

    BINDINGS: ClassVar = [
        Binding("escape", "cancel", "Close"),
        Binding("enter", "launch", "Launch"),
        Binding("up", "up", "Up"),
        Binding("down", "down", "Down"),
        Binding("f1", "launch_index(0)"),
        Binding("f2", "launch_index(1)"),
        Binding("f3", "launch_index(2)"),
        Binding("f4", "launch_index(3)"),
        Binding("f5", "launch_index(4)"),
    ]

    ITEMS: ClassVar[list[dict[str, str]]] = [
        {"id": "terminal", "icon": "💻", "label": "Terminal", "desc": "Open command terminal"},
        {"id": "files", "icon": "📁", "label": "File Browser", "desc": "Browse filesystem"},
        {
            "id": "processes",
            "icon": "⚙",
            "label": "Process Manager",
            "desc": "View running processes",
        },
        {
            "id": "network",
            "icon": "🌐",
            "label": "Network Monitor",
            "desc": "Network interfaces & traffic",
        },
        {
            "id": "monitor",
            "icon": "📊",
            "label": "System Monitor",
            "desc": "CPU, memory, disk overview",
        },
        {
            "id": "agent",
            "icon": "🤖",
            "label": "Agent Dashboard",
            "desc": "AI agent status & stats",
        },
        {
            "id": "reviews",
            "icon": "🔍",
            "label": "Code Review Dashboard",
            "desc": "Live code review results from event bus",
        },
        {"id": "settings", "icon": "⚙", "label": "Settings", "desc": "AIOS configuration"},
        {"id": "quit", "icon": "⏻", "label": "Shutdown", "desc": "Exit AIOS Desktop"},
    ]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._selected = 0

    def compose(self) -> ComposeResult:
        with Container(id="start-menu-container"):
            yield Label("[bold]AIOS Desktop[/bold]", id="start-header")
            yield Label("Type to search or select an app:", id="start-subtitle")
            yield Input(placeholder="Search...", id="start-search")
            with ScrollableContainer(id="start-list"):
                for item in self.ITEMS:
                    prefix = "►" if self.ITEMS.index(item) == self._selected else " "
                    yield Label(
                        f"  {prefix}  {item['icon']}  {item['label']}",
                        id=f"start-item-{item['id']}",
                    )

    def on_mount(self) -> None:
        self._highlight_selected()

    def _highlight_selected(self) -> None:
        for i, item in enumerate(self.ITEMS):
            label = self.query_one(f"#start-item-{item['id']}", Label)
            label.styles.background = "$primary" if i == self._selected else "none"

    async def action_down(self) -> None:
        self._selected = min(self._selected + 1, len(self.ITEMS) - 1)
        self._highlight_selected()

    async def action_up(self) -> None:
        self._selected = max(self._selected - 1, 0)
        self._highlight_selected()

    async def action_launch(self) -> None:
        self.dismiss(self.ITEMS[self._selected]["id"])

    async def action_launch_index(self, index: int) -> None:
        if 0 <= index < len(self.ITEMS):
            self.dismiss(self.ITEMS[index]["id"])

    async def action_cancel(self) -> None:
        self.dismiss(None)


# ──────────────────────────────────────────────
# Desktop Screen
# ──────────────────────────────────────────────


class DesktopScreen(Screen[None]):
    """Main AIOS Desktop screen with windows, taskbar, and icons."""

    BINDINGS: ClassVar = [
        Binding("alt+tab", "switcher", "Window Switcher"),
        Binding("super+m", "start_menu", "Start Menu"),
        Binding("f1", "start_menu", "Start Menu"),
        Binding("escape", "focus_desktop", "Focus Desktop"),
        Binding("ctrl+alt+t", "open_terminal", "Terminal"),
        Binding("ctrl+alt+f", "open_files", "File Browser"),
        Binding("ctrl+alt+p", "open_processes", "Process Manager"),
        Binding("ctrl+alt+n", "open_network", "Network Monitor"),
        Binding("ctrl+alt+m", "open_monitor", "System Monitor"),
        Binding("ctrl+alt+a", "open_agent", "Agent Dashboard"),
        Binding("ctrl+alt+r", "open_reviews", "Code Review Dashboard"),
        Binding("ctrl+q", "quit", "Quit Desktop"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.window_manager = WindowManager(self)
        self.state = AIOSDesktopState()
        self._refresh_task: asyncio.Task[Any] | None = None

    def compose(self) -> ComposeResult:
        with Container(id="desktop-root"):
            # Desktop background (z-index 0)
            yield Static(id="desktop-background")

            # Windows go into this layer (z-index 10+)
            # Managed by WindowManager

            # System monitor pinned to top-right corner
            yield SystemMonitorGrid(id="desktop-monitor")

            # Taskbar at the bottom (z-index 100)
            yield Taskbar(id="taskbar")

    def on_mount(self) -> None:
        self._refresh_task = asyncio.create_task(self._refresh_loop())
        # Show desktop icons hint
        self._update_background()

    def on_unmount(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()

    def _update_background(self) -> None:
        """Update the desktop background with icon shortcuts."""
        bg = self.query_one("#desktop-background", Static)
        bg.update(
            "[dim]AIOS Desktop[/dim]\n\n"
            "[bold cyan]   ⬛ AIOS[/bold cyan]\n"
            "  [dim]Press F1 for Start Menu[/dim]\n\n"
            "  [bold]Quick Launch:[/bold]\n"
            "  [dim]  Ctrl+Alt+T[/dim]  Terminal\n"
            "  [dim]  Ctrl+Alt+F[/dim]  File Browser\n"
            "  [dim]  Ctrl+Alt+P[/dim]  Process Manager\n"
            "  [dim]  Ctrl+Alt+N[/dim]  Network Monitor\n"
            "  [dim]  Ctrl+Alt+M[/dim]  System Monitor\n"
            "  [dim]  Ctrl+Alt+A[/dim]  Agent Dashboard\n"
            "  [dim]  Ctrl+Alt+R[/dim]  Code Review Dashboard\n"
            "  [dim]  Alt+Tab[/dim]     Window Switcher\n"
            "  [dim]  Ctrl+Q[/dim]      Quit Desktop"
        )

    async def _refresh_loop(self) -> None:
        """Periodically refresh the taskbar and background state."""
        try:
            while True:
                self._refresh_taskbar()
                await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            pass

    def _refresh_taskbar(self) -> None:
        """Update the taskbar with current window list."""
        try:
            taskbar = self.query_one("#taskbar", Taskbar)
            windows = [
                {
                    "id": w.window_id,
                    "icon": w.window_state.icon,
                    "title": w.window_title,
                    "focused": w.window_state.focused,
                    "minimized": w.window_state.minimized,
                }
                for w in self.window_manager.open_windows
            ]
            taskbar._on_render(windows)
        except Exception as e:
            logger.debug("Taskbar refresh error: %s", e)

    # ─── Window Management Actions ────────────────

    async def action_start_menu(self) -> None:
        """Open the start menu."""
        result = await self.push_screen(StartMenu())  # type: ignore[attr-defined]
        if result:
            await self._handle_start_menu_action(result)

    async def _handle_start_menu_action(self, action: str) -> None:
        """Handle a start menu item selection."""
        actions = {
            "terminal": self.action_open_terminal,
            "files": self.action_open_files,
            "processes": self.action_open_processes,
            "network": self.action_open_network,
            "monitor": self.action_open_monitor,
            "agent": self.action_open_agent,
            "reviews": self.action_open_reviews,
            "settings": self.action_open_settings,
            "quit": self.action_quit,
        }
        handler = actions.get(action)
        if handler:
            await handler()

    async def action_switcher(self) -> None:
        """Open Alt+Tab window switcher."""
        await self.window_manager.show_switcher()

    async def action_focus_desktop(self) -> None:
        """Focus desktop background (unfocus all windows)."""
        for win in self.window_manager.open_windows:
            win.unfocus_window()

    # ─── Window Button Handlers ───────────────────

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button clicks on window titlebar controls (close/minimize/maximize)."""
        btn_id = event.button.id or ""
        if btn_id.startswith("close-"):
            self.window_manager.close_window(btn_id[6:])
        elif btn_id.startswith("minimize-"):
            self.window_manager.minimize_window(btn_id[9:])
        elif btn_id.startswith("maximize-"):
            wid = btn_id[9:]
            if self.window_manager.has_window(wid):
                win = self.window_manager._windows[wid]
                win.window_state.maximized = not win.window_state.maximized
                if win.window_state.maximized:
                    win.styles.width = "100%"
                    win.styles.height = "100%"
                    win.styles.offset = (0, 0)
                else:
                    win.styles.width = win.window_state.width
                    win.styles.height = win.window_state.height
                    win.styles.offset = (win.window_state.x, win.window_state.y)

    # ─── Desktop Application Launchers ───────────

    async def action_open_terminal(self) -> None:
        """Open a command terminal window."""

        # Terminal that sends commands to AI CEO
        from aios.tui.app import CommandTerminalContent

        terminal = CommandTerminalContent()
        self.window_manager.create_window(
            title="Terminal",
            body=terminal,
            icon="💻",
            width=65,
            height=20,
            window_id="win-terminal",
        )

    async def action_open_files(self) -> None:
        """Open file browser window."""
        if self.window_manager.has_window("win-files"):
            self.window_manager.restore_window("win-files")
            return

        fb = FileBrowser()
        self.window_manager.create_window(
            title="File Browser",
            body=fb,
            icon="📁",
            width=55,
            height=22,
            window_id="win-files",
        )

    async def action_open_processes(self) -> None:
        """Open process manager window."""
        if self.window_manager.has_window("win-processes"):
            self.window_manager.restore_window("win-processes")
            return

        pm = ProcessManager()
        self.window_manager.create_window(
            title="Process Manager",
            body=pm,
            icon="⚙",
            width=65,
            height=20,
            window_id="win-processes",
        )

    async def action_open_network(self) -> None:
        """Open network monitor window."""
        if self.window_manager.has_window("win-network"):
            self.window_manager.restore_window("win-network")
            return

        nm = NetworkMonitor()
        self.window_manager.create_window(
            title="Network Monitor",
            body=nm,
            icon="🌐",
            width=60,
            height=18,
            window_id="win-network",
        )

    async def action_open_monitor(self) -> None:
        """Open system monitor window."""
        if self.window_manager.has_window("win-monitor"):
            self.window_manager.restore_window("win-monitor")
            return

        sm = SystemMonitorGrid()
        self.window_manager.create_window(
            title="System Monitor",
            body=sm,
            icon="📊",
            width=50,
            height=16,
            window_id="win-monitor",
        )

    async def action_open_agent(self) -> None:
        """Open AI agent dashboard window."""
        if self.window_manager.has_window("win-agent"):
            self.window_manager.restore_window("win-agent")
            return

        # Agent dashboard using existing AI CEO
        agent_info = _build_agent_dashboard(self.state)
        body = Static(agent_info)
        self.window_manager.create_window(
            title="Agent Dashboard",
            body=body,
            icon="🤖",
            width=55,
            height=18,
            window_id="win-agent",
        )

    async def action_open_reviews(self) -> None:
        """Open the Code Review Dashboard window."""
        if self.window_manager.has_window("win-reviews"):
            self.window_manager.restore_window("win-reviews")
            return

        dashboard = CodeReviewDashboard(event_bus=self.state.ceo._event_bus)
        self.window_manager.create_window(
            title="Code Review Dashboard",
            body=dashboard,
            icon="🔍",
            width=65,
            height=28,
            window_id="win-reviews",
        )

    async def action_open_settings(self) -> None:
        """Open settings window."""
        if self.window_manager.has_window("win-settings"):
            self.window_manager.restore_window("win-settings")
            return

        settings_info = _build_settings_panel()
        body = Static(settings_info)
        self.window_manager.create_window(
            title="AIOS Settings",
            body=body,
            icon="⚙",
            width=50,
            height=16,
            window_id="win-settings",
        )

    async def action_quit(self) -> None:
        """Quit the desktop environment."""
        if self._refresh_task:
            self._refresh_task.cancel()
        self.app.exit()


# ──────────────────────────────────────────────
# Desktop State
# ──────────────────────────────────────────────


class AIOSDesktopState:
    """Shared state for the AIOS desktop environment."""

    def __init__(self) -> None:
        self.ceo = AICEO()
        self.agent_stats: dict[str, Any] = {}
        self.ceo_status: dict[str, Any] = {}
        self.last_update: float = 0.0
        self.is_processing: bool = False


# ──────────────────────────────────────────────
# Helper Functions
# ──────────────────────────────────────────────


def _build_agent_dashboard(state: AIOSDesktopState) -> Panel:
    """Build the agent dashboard panel content."""
    try:
        agent_stats = state.ceo.get_agent_stats()
        status = state.ceo.get_status()
    except Exception as e:
        logger.debug("Agent dashboard unavailable: %s", e)
        return Panel(
            "[yellow]AI CEO not available[/yellow]",
            title="🤖 Agent Status",
            border_style="yellow",
        )

    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_column("Metric", style="cyan", no_wrap=True)
    table.add_column("Value", style="white")

    table.add_row("Status", "[green]● Running[/green]")
    table.add_row("Phase", status.current_phase)
    table.add_row("Agents Available", str(agent_stats.get("available_agents", 0)))
    table.add_row("Agents Busy", str(agent_stats.get("busy_agents", 0)))
    table.add_row("Total Tasks", str(status.total_task_count))
    table.add_row("Completed", str(status.completed_task_count))

    return Panel(table, title="🤖 AI Agent Dashboard", border_style="cyan")


def _build_settings_panel() -> Panel:
    """Build a simple settings panel."""
    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_column("Setting", style="cyan", no_wrap=True)
    table.add_column("Value", style="white")

    table.add_row("OS", f"{platform.system()} {platform.release()}")
    table.add_row("Hostname", platform.node())
    table.add_row("Processor", platform.processor() or "Unknown")
    table.add_row("Terminal", os.environ.get("TERM", "Unknown"))
    table.add_row("Desktop", "AIOS Desktop v0.1.0")
    table.add_row("Theme", "Dark (default)")

    return Panel(table, title="⚙ AIOS Settings", border_style="cyan")


# ──────────────────────────────────────────────
# Desktop CSS
# ──────────────────────────────────────────────

DESKTOP_CSS = """
Screen {
    background: $surface;
    layers: background windows overlay;
}

AIOSWindow {
    layer: windows;
    position: absolute;
    border: solid $secondary;
    background: $surface;
}

AIOSWindow:focus-within {
    border: solid $primary;
}

#desktop-root {
    width: 100%;
    height: 100%;
}

#desktop-background {
    width: 100%;
    height: 100%;
    content-align: center middle;
    background: $surface;
    layer: background;
}

#desktop-monitor {
    width: 38;
    height: auto;
    layer: overlay;
    dock: right;
    margin: 1 1 0 0;
    border: solid $primary;
    background: $panel;
}

#taskbar {
    width: 100%;
    height: 1;
    layer: overlay;
    dock: bottom;
    background: $panel;
    color: $text;
    content-align: left middle;
    border-top: solid $primary;
}

StartMenu {
    align: center middle;
}

#start-menu-container {
    width: 40;
    height: 60%;
    background: $panel;
    border: solid $primary;
    padding: 1;
}

#start-header {
    text-style: bold;
    content-align: center middle;
    height: 1;
    margin: 0 0 1 0;
}

#start-subtitle {
    height: 1;
    color: $text-muted;
    margin: 0 0 1 0;
}

#start-search {
    margin: 0 0 1 0;
}

#start-list {
    height: 1fr;
    overflow: auto;
}

WindowSwitcher {
    align: center middle;
}

#switcher-container {
    width: 40;
    height: 50%;
    background: $panel;
    border: solid $primary;
    padding: 1;
}

#switcher-header {
    text-style: bold;
    margin: 0 0 1 0;
}
"""
