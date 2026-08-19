"""AIOS Terminal Dashboard — Native full-screen TUI desktop environment.

A complete desktop environment for the AIOS Arch Linux distribution.
Features window management, file browser, process manager, network monitor,
taskbar, start menu, and AI agent integration.
"""

from aios.tui.app import AIOSTUI, CommandTerminalContent, run_tui
from aios.tui.desktop import DesktopScreen, StartMenu, Taskbar
from aios.tui.widgets import FileBrowser, NetworkMonitor, ProcessManager, SystemMonitorGrid
from aios.tui.window_manager import AIOSWindow, WindowManager, WindowState, WindowSwitcher

__all__ = [
    "AIOSWindow",
    "AIOSTUI",
    "CommandTerminalContent",
    "DesktopScreen",
    "FileBrowser",
    "NetworkMonitor",
    "ProcessManager",
    "StartMenu",
    "SystemMonitorGrid",
    "Taskbar",
    "WindowManager",
    "WindowState",
    "WindowSwitcher",
    "run_tui",
]
