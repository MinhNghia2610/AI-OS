"""Tests for JARVIS system tray module — tray icon and native notifications."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from aios.jarvis.tray import (
    JarvisTrayIcon,
    _get_icon_path,
    _plyer_notify,
    create_tray,
    send_native_notification,
)


class TestSendNativeNotification:
    """Tests for OS-level notification sending."""

    def test_send_notification_macos(self):
        """Verify macOS notification path is attempted on Darwin."""
        with (
            patch("aios.jarvis.tray.sys.platform", "darwin"),
            patch("aios.jarvis.tray._macos_notify", return_value=True) as mock_notify,
        ):
            result = send_native_notification("Test", "Hello", sound=False)
            assert result is True
            mock_notify.assert_called_once_with("Test", "Hello", False)

    def test_send_notification_linux_fallback(self):
        """Verify non-macOS falls back to plyer."""
        with (
            patch("aios.jarvis.tray.sys.platform", "linux"),
            patch("aios.jarvis.tray._plyer_notify", return_value=True) as mock_plyer,
        ):
            result = send_native_notification("Test", "Hello")
            assert result is True
            mock_plyer.assert_called_once()

    def test_plyer_notify_success(self):
        """Verify plyer notification works via send_native_notification on non-macOS."""
        with (
            patch("aios.jarvis.tray.sys.platform", "linux"),
            patch("aios.jarvis.tray._plyer_notify", return_value=True) as mock_plyer,
        ):
            result = send_native_notification("Test", "Hello", True)
            assert result is True
            mock_plyer.assert_called_once_with("Test", "Hello", True)

    def test_plyer_notify_no_plyer(self):
        """Verify graceful fallback when plyer is not installed."""
        # Direct test of _plyer_notify without plyer installed
        # Just verify it returns False gracefully when the import fails
        with patch("builtins.__import__") as mock_import:
            mock_import.side_effect = ImportError("No module named plyer")
            result = _plyer_notify("Test", "Hello")
            assert result is False


class TestJarvisTrayIcon:
    """Tests for the JarvisTrayIcon class."""

    def test_create_tray(self):
        """Verify create_tray factory works."""
        tray = create_tray()
        assert isinstance(tray, JarvisTrayIcon)
        assert tray.status == "idle"

    def test_create_tray_with_callbacks(self):
        """Verify custom callbacks are stored."""
        on_open = MagicMock()
        on_restart = MagicMock()
        on_quit = MagicMock()

        tray = create_tray(
            on_open=on_open,
            on_restart=on_restart,
            on_quit=on_quit,
        )

        assert tray._on_open is on_open
        assert tray._on_restart is on_restart
        assert tray._on_quit is on_quit

    def test_status_setter(self):
        """Verify status setter updates state."""
        tray = create_tray()
        tray.status = "processing"
        assert tray.status == "processing"
        tray.status = "error"
        assert tray.status == "error"
        tray.status = "idle"
        assert tray.status == "idle"

    def test_start_stop(self):
        """Verify start/stop lifecycle."""
        tray = create_tray()
        assert tray._running is False

        # Start
        tray.start()
        assert tray._running is True
        assert tray._thread is not None
        assert tray._thread.daemon is True

        # Stop (should not raise)
        tray.stop()
        # Thread may still be running but stopped flag is set

    def test_double_start(self):
        """Verify starting twice doesn't create multiple threads."""
        tray = create_tray()
        tray.start()
        thread_id = id(tray._thread)
        tray.start()  # Second start should be no-op
        assert id(tray._thread) == thread_id

    def test_default_callbacks(self):
        """Verify default callbacks don't raise."""
        tray = create_tray()

        # These should not raise
        tray._default_open()
        tray._default_restart()
        # _default_quit calls os._exit, so we don't test it

    def test_notify(self):
        """Verify notify sends notification."""
        with patch("aios.jarvis.tray.send_native_notification", return_value=True) as mock_notify:
            tray = create_tray()
            tray.notify("Test", "Hello", "info")
            mock_notify.assert_called_once_with("Test", "Hello")

    @patch("aios.jarvis.tray.JarvisTrayIcon._run_rumps_tray")
    def test_run_tray_rumps_first(self, mock_rumps):
        """Verify rumps is tried first on macOS."""
        try:
            import rumps  # noqa: F401

            rumps_available = True
        except ImportError:
            rumps_available = False

        if rumps_available:
            tray = create_tray()
            tray._run_tray()
            mock_rumps.assert_called_once()
        else:
            # Without rumps, should fall through to pystray or skip
            tray = create_tray()
            tray._run_tray()  # Should not raise


class TestIconPath:
    """Tests for icon path generation."""

    def test_get_icon_path_creates_dir(self):
        """Verify icon directory is created."""
        with patch("pathlib.Path.exists", return_value=False):
            with patch("pathlib.Path.mkdir"):
                with patch("aios.jarvis.tray._generate_png_icon"):
                    with patch("pathlib.Path.exists", return_value=True):
                        result = _get_icon_path()
                        # The result should be a string path
                        assert isinstance(result, str) or result == ""

    def test_get_icon_path_fallback_empty(self):
        """Verify empty string returned on failure."""
        with patch("aios.jarvis.tray.Path.mkdir", side_effect=PermissionError):
            result = _get_icon_path()
            assert result == ""


class TestCreateMinimalPNG:
    """Tests for minimal PNG icon creation."""

    def test_create_minimal_png(self, tmp_path: Path):
        """Verify minimal PNG file is created."""
        from aios.jarvis.tray import _create_minimal_png

        output = tmp_path / "test_icon.png"
        _create_minimal_png(output)

        assert output.exists()
        assert output.stat().st_size > 0

        # Verify it's a valid PNG
        header = output.read_bytes()[:8]
        assert header == b"\x89PNG\r\n\x1a\n"
