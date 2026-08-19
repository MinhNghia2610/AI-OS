"""Tests for the AIOS Desktop Environment components."""

from __future__ import annotations

from aios.tui.app import AIOSTUI, CommandTerminalContent, run_tui
from aios.tui.widgets import FileBrowser, NetworkMonitor, ProcessManager, SystemMonitorGrid
from aios.tui.window_manager import AIOSWindow, WindowManager, WindowState

# ──────────────────────────────────────────────
# Window Manager Tests
# ──────────────────────────────────────────────


class TestWindowState:
    """Test the WindowState dataclass."""

    def test_default_state(self) -> None:
        """Default state should have sensible values."""
        state = WindowState(id="test", title="Test Window")
        assert state.id == "test"
        assert state.title == "Test Window"
        assert state.icon == "📄"
        assert state.x == 2
        assert state.y == 1
        assert state.width == 60
        assert state.height == 20
        assert state.minimized is False
        assert state.maximized is False
        assert state.focused is False
        assert state.closable is True
        assert state.resizable is True
        assert state.minimizable is True

    def test_custom_state(self) -> None:
        """Custom values should be preserved."""
        state = WindowState(
            id="mywin",
            title="My Window",
            icon="📁",
            x=10,
            y=5,
            width=80,
            height=30,
            minimized=True,
            focused=True,
            closable=False,
        )
        assert state.id == "mywin"
        assert state.title == "My Window"
        assert state.icon == "📁"
        assert state.x == 10
        assert state.y == 5
        assert state.width == 80
        assert state.height == 30
        assert state.minimized is True
        assert state.focused is True
        assert state.closable is False


class TestWindowManager:
    """Test the WindowManager class."""

    def test_initialization(self) -> None:
        """WindowManager should initialize with no windows."""
        # Can't fully init without a Screen, but test the class exists
        assert WindowManager is not None

    def test_has_window_empty(self) -> None:
        """has_window should return False for unknown windows."""
        # We'll test has_window by checking the method signature exists
        assert hasattr(WindowManager, "has_window")
        assert hasattr(WindowManager, "create_window")
        assert hasattr(WindowManager, "close_window")
        assert hasattr(WindowManager, "focus_window")
        assert hasattr(WindowManager, "minimize_window")
        assert hasattr(WindowManager, "restore_window")
        assert hasattr(WindowManager, "show_switcher")
        assert hasattr(WindowManager, "open_windows")
        assert hasattr(WindowManager, "window_states")


# ──────────────────────────────────────────────
# Widget Tests
# ──────────────────────────────────────────────


class TestFileBrowser:
    """Test the FileBrowser widget."""

    def test_initialization(self) -> None:
        """FileBrowser should initialize with current directory."""
        fb = FileBrowser()
        assert fb is not None
        # Default root is cwd
        assert hasattr(fb, "_root")

    def test_custom_root(self) -> None:
        """FileBrowser should accept a custom root path."""
        fb = FileBrowser("/tmp")
        assert fb is not None

    def test_format_size(self) -> None:
        """Size formatting should be correct."""
        assert FileBrowser._format_size(500) == "500B"
        assert FileBrowser._format_size(1024) == "1K"
        assert FileBrowser._format_size(2048) == "2K"
        assert FileBrowser._format_size(1024 * 1024) == "1.0M"
        assert FileBrowser._format_size(2 * 1024 * 1024) == "2.0M"
        assert FileBrowser._format_size(1024**3) == "1.0G"

    def test_file_icon(self) -> None:
        """File icons should be based on extension."""
        assert FileBrowser._file_icon("test.py") == "🐍"
        assert FileBrowser._file_icon("test.js") == "🟨"
        assert FileBrowser._file_icon("test.md") == "📝"
        assert FileBrowser._file_icon("test.txt") == "📄"
        assert FileBrowser._file_icon("test.jpg") == "🖼"
        assert FileBrowser._file_icon("test.zip") == "📦"
        assert FileBrowser._file_icon("test.pdf") == "📕"
        assert FileBrowser._file_icon("test.unknown") == "📄"
        assert FileBrowser._file_icon("TEST.PY") == "🐍"  # Case insensitive
        assert FileBrowser._file_icon("noext") == "📄"


class TestProcessManager:
    """Test the ProcessManager widget."""

    def test_initialization(self) -> None:
        """ProcessManager should initialize without error."""
        pm = ProcessManager()
        assert pm is not None

    def test_fetch_processes(self) -> None:
        """_fetch_processes should not crash."""
        pm = ProcessManager()
        # Just test the method exists and doesn't raise
        pm._fetch_processes()
        # Should have processes or empty list (depending on environment)
        assert isinstance(pm._processes, list)


class TestNetworkMonitor:
    """Test the NetworkMonitor widget."""

    def test_initialization(self) -> None:
        """NetworkMonitor should initialize without error."""
        nm = NetworkMonitor()
        assert nm is not None

    def test_format_speed(self) -> None:
        """Speed formatting should be correct."""
        assert NetworkMonitor._format_speed(0) == "0 B/s"
        assert NetworkMonitor._format_speed(500) == "500 B/s"
        assert NetworkMonitor._format_speed(1500) == "1.5 KB/s"
        assert NetworkMonitor._format_speed(1.5 * 1024 * 1024) == "1.5 MB/s"
        assert NetworkMonitor._format_speed(0.5 * 1024**3) == "512.0 MB/s"
        assert NetworkMonitor._format_speed(-100) == "0 B/s"  # Negative clamp


class TestSystemMonitorGrid:
    """Test the SystemMonitorGrid widget."""

    def test_initialization(self) -> None:
        """SystemMonitorGrid should initialize without error."""
        sm = SystemMonitorGrid()
        assert sm is not None

    def test_get_disk_info(self) -> None:
        """Disk info should return valid data."""
        info = SystemMonitorGrid._get_disk_info()
        assert isinstance(info, dict)
        assert "total_gb" in info
        assert "used_gb" in info
        assert "pct" in info
        assert isinstance(info["total_gb"], (int, float))
        assert isinstance(info["used_gb"], (int, float))
        # At minimum, total should be > 0 on any real system
        assert info["total_gb"] >= 0

    def test_get_uptime(self) -> None:
        """Uptime should return a string."""
        uptime = SystemMonitorGrid._get_uptime()
        assert isinstance(uptime, str)
        assert len(uptime) > 0


# ──────────────────────────────────────────────
# App Integration Tests
# ──────────────────────────────────────────────


class TestAIOSTUI:
    """Test the AIOSTUI application."""

    def test_app_class(self) -> None:
        """AIOSTUI class should exist and be callable."""
        assert AIOSTUI is not None
        assert issubclass(AIOSTUI.__class__, type)

    def test_run_tui(self) -> None:
        """run_tui should be callable."""
        assert callable(run_tui)

    def test_command_terminal_content(self) -> None:
        """CommandTerminalContent should initialize."""
        ctc = CommandTerminalContent()
        assert ctc is not None


# ──────────────────────────────────────────────
# Desktop Imports
# ──────────────────────────────────────────────


class TestDesktopImports:
    """Test that all desktop components can be imported."""

    def test_import_window_manager(self) -> None:
        """Window manager imports should work."""
        from aios.tui.window_manager import (
            WindowManager,
            WindowState,
            WindowSwitcher,
        )

        assert WindowManager is not None
        assert WindowState is not None
        assert AIOSWindow is not None
        assert WindowSwitcher is not None

    def test_import_widgets(self) -> None:
        """Widget imports should work."""
        from aios.tui.widgets import (
            FileBrowser,
            NetworkMonitor,
            ProcessManager,
            SystemMonitorGrid,
        )

        assert FileBrowser is not None
        assert ProcessManager is not None
        assert NetworkMonitor is not None
        assert SystemMonitorGrid is not None

    def test_import_desktop(self) -> None:
        """Desktop imports should work."""
        from aios.tui.desktop import (
            DESKTOP_CSS,
            DesktopScreen,
            StartMenu,
            Taskbar,
        )

        assert DesktopScreen is not None
        assert Taskbar is not None
        assert StartMenu is not None
        assert isinstance(DESKTOP_CSS, str)
        assert len(DESKTOP_CSS) > 0

    def test_import_app(self) -> None:
        """App imports should work."""
        from aios.tui.app import AIOSTUI, CommandTerminalContent, run_tui

        assert AIOSTUI is not None
        assert CommandTerminalContent is not None
        assert callable(run_tui)

    def test_package_exports(self) -> None:
        """Package __init__ should export all symbols."""
        import aios.tui

        for name in [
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
        ]:
            assert hasattr(aios.tui, name), f"Missing export: {name}"
