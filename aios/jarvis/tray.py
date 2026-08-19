"""JARVIS System Tray — Background daemon with native tray icon and notifications.

Provides a system tray icon for macOS (using rumps) with fallback to
pystray on Linux/Windows. Supports:

- System tray icon with context menu (Open, Restart, Quit)
- Native macOS notifications via rumps/plyer
- Graceful shutdown and restart
- Status indicator (idle, processing, error)
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

HERE = Path(__file__).parent

# ─── Icon paths ──────────────────────────────────────────────────
# We generate SVG icons on-the-fly so no external files are needed.
# On macOS, rumps can use an icon from a file path or NSImage.

_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
  <defs>
    <radialGradient id="g" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#00f0ff" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="#0088ff" stop-opacity="0.3"/>
    </radialGradient>
  </defs>
  <circle cx="16" cy="16" r="14" fill="url(#g)" stroke="#00f0ff" stroke-width="1.5"/>
  <circle cx="16" cy="16" r="4" fill="#00f0ff" opacity="0.8"/>
  <line x1="16" y1="2" x2="16" y2="6" stroke="#00f0ff" stroke-width="1" opacity="0.5"/>
  <line x1="16" y1="26" x2="16" y2="30" stroke="#00f0ff" stroke-width="1" opacity="0.5"/>
  <line x1="2" y1="16" x2="6" y2="16" stroke="#00f0ff" stroke-width="1" opacity="0.5"/>
  <line x1="26" y1="16" x2="30" y2="16" stroke="#00f0ff" stroke-width="1" opacity="0.5"/>
</svg>"""


def _get_icon_path() -> str:
    """Get or create the tray icon file and return its path.

    Returns an empty string if the icon cannot be created (fallback).
    """
    try:
        icon_dir = Path.home() / ".aios" / "icons"
        icon_dir.mkdir(parents=True, exist_ok=True)
        icon_path = icon_dir / "jarvis-tray.png"

        # Cache: only regenerate if older than 7 days
        if icon_path.exists():
            age = os.path.getmtime(icon_path)
            import time as _time

            if _time.time() - age < 604800:  # 7 days
                return str(icon_path)

        # Convert SVG to PNG using cairosvg or PIL, or just copy a stock icon
        _generate_png_icon(icon_path)
        return str(icon_path) if icon_path.exists() else ""
    except Exception as e:
        logger.warning("Could not create tray icon: %s", e)
        return ""


def _generate_png_icon(output_path: Path) -> None:
    """Generate a simple PNG icon programmatically using PIL/Pillow if available."""
    try:
        from PIL import (  # type: ignore[import-untyped,unused-ignore]  # noqa: PLC0415
            Image,
            ImageDraw,
        )

        size = (32, 32)
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Draw outer ring
        draw.ellipse([1, 1, 30, 30], outline="#00f0ff", width=2)
        # Draw inner glow
        draw.ellipse([4, 4, 27, 27], fill=(0, 240, 255, 30))
        # Draw center dot
        draw.ellipse([12, 12, 19, 19], fill=(0, 240, 255, 200))
        # Draw crosshair lines
        draw.line([16, 2, 16, 6], fill=(0, 240, 255, 100), width=1)
        draw.line([16, 25, 16, 29], fill=(0, 240, 255, 100), width=1)
        draw.line([2, 16, 6, 16], fill=(0, 240, 255, 100), width=1)
        draw.line([25, 16, 29, 16], fill=(0, 240, 255, 100), width=1)

        img.save(str(output_path), "PNG")
        logger.info("Generated tray icon at %s", output_path)
    except ImportError:
        logger.debug("Pillow not available — creating simple PNG header")
        _create_minimal_png(output_path)


def _create_minimal_png(output_path: Path) -> None:
    """Create a minimal valid 32×32 blue PNG without Pillow.

    This is a 32x32 blue circle PNG encoded as raw bytes.
    """
    import struct  # noqa: PLC0415
    import zlib  # noqa: PLC0415

    width, height = 32, 32
    # RGBA raw data: all transparent with a blue circle in the center
    raw_data = bytearray()
    center = (width // 2, height // 2)
    radius = 14
    center_x, center_y = center

    for y in range(height):
        raw_data.append(0)  # filter byte
        for x in range(width):
            dx = x - center_x
            dy = y - center_y
            dist = (dx * dx + dy * dy) ** 0.5
            if dist <= radius:
                # Blue pixel with alpha based on distance
                alpha = int(200 * (1 - dist / radius * 0.5))
                raw_data.extend([0, 208, 255, alpha])
                if dist <= 4:
                    # Brighter center
                    raw_data[-4:-1] = [0, 240, 255]
            else:
                raw_data.extend([0, 0, 0, 0])

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        chunk_data = chunk_type + data
        crc = struct.pack(">I", zlib.crc32(chunk_data) & 0xFFFFFFFF)
        return struct.pack(">I", len(data)) + chunk_data + crc

    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    compressed = zlib.compress(bytes(raw_data))

    png_data = b"\x89PNG\r\n\x1a\n"
    png_data += _chunk(b"IHDR", ihdr_data)
    png_data += _chunk(b"IDAT", compressed)
    png_data += _chunk(b"IEND", b"")

    output_path.write_bytes(png_data)
    logger.info("Created minimal PNG icon at %s", output_path)


# ─── Native Notifications ────────────────────────────────────────


def send_native_notification(
    title: str,
    message: str,
    sound: bool = True,
) -> bool:
    """Send a native OS notification.

    Uses macOS `osascript` for native macOS notifications.
    Falls back to plyer if available on other platforms.

    Args:
        title: Notification title.
        message: Notification body text.
        sound: Whether to play the default notification sound.

    Returns:
        True if the notification was sent, False otherwise.
    """
    if sys.platform == "darwin":
        return _macos_notify(title, message, sound)
    return _plyer_notify(title, message, sound)


def _macos_notify(title: str, message: str, sound: bool = True) -> bool:
    """Send a native macOS notification via osascript."""
    try:
        sound_clause = 'sound name "default"' if sound else ""
        script = f'display notification "{message}" with title "{title}" {sound_clause}'
        subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            timeout=5,
        )
        return True
    except Exception as e:
        logger.warning("macOS notification failed: %s", e)
        return _plyer_notify(title, message, sound)


def _plyer_notify(title: str, message: str, sound: bool = True) -> bool:
    """Send notification via plyer (cross-platform)."""
    try:
        from plyer import (
            notification,  # type: ignore[import-untyped,unused-ignore]  # noqa: PLC0415
        )

        notification.notify(
            title=title,
            message=message,
            app_name="JARVIS",
            timeout=5,
        )
        return True
    except ImportError:
        logger.debug("plyer not available — notification skipped")
        return False
    except Exception as e:
        logger.debug("plyer notification failed: %s", e)
        return False


# ─── System Tray ─────────────────────────────────────────────────


class JarvisTrayIcon:
    """System tray icon for JARVIS.

    Provides a tray icon with context menu and background running.
    Designed to be run in a separate thread.

    Usage:
        tray = JarvisTrayIcon()
        tray.start()
        # ... main app runs ...
        tray.stop()
    """

    def __init__(
        self,
        on_open: Callable[[], Any] | None = None,
        on_restart: Callable[[], Any] | None = None,
        on_quit: Callable[[], Any] | None = None,
    ) -> None:
        self._on_open = on_open or self._default_open
        self._on_restart = on_restart or self._default_restart
        self._on_quit = on_quit or self._default_quit
        self._status = "idle"
        self._thread: threading.Thread | None = None
        self._running = False
        self._tray_instance: Any = None
        self._app_ref: Any = None

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str) -> None:
        self._status = value
        self._update_menu()

    def start(self) -> None:
        """Start the system tray icon in a background thread."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_tray, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the system tray icon."""
        self._running = False
        if self._tray_instance:
            try:
                self._tray_instance.quit()
            except Exception as e:
                logger.debug("Tray quit error: %s", e)

    def notify(self, title: str, message: str, level: str = "info") -> None:
        """Send a native notification."""
        send_native_notification(title, message)

    def _run_tray(self) -> None:
        """Run the tray icon (blocking, runs in thread)."""
        try:
            self._run_rumps_tray()
        except ImportError:
            try:
                self._run_pystray()
            except ImportError:
                logger.warning(
                    "No tray library available (rumps or pystray). "
                    "Install with: pip install rumps or pip install pystray"
                )

    def _run_rumps_tray(self) -> None:
        """Run tray using rumps (macOS native)."""
        import rumps  # noqa: PLC0415

        icon_path = _get_icon_path() or None

        app = rumps.App(
            "JARVIS",
            title="",
            icon=icon_path,
            quit_button=None,
        )

        self._tray_instance = app
        self._app_ref = app
        self._update_menu()

        try:
            app.run()
        except Exception as e:
            logger.error("rumps tray error: %s", e)

    def _run_pystray(self) -> None:
        """Run tray using pystray (cross-platform)."""
        import pystray  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415

        icon_path = _get_icon_path()
        if icon_path:
            image = Image.open(icon_path)
        else:
            # Create a minimal 16x16 image
            image = Image.new("RGBA", (16, 16), (0, 240, 255, 200))  # type: ignore[assignment]

        def on_open(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            self._on_open()

        def on_quit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            self._on_quit()
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem("Open JARVIS", on_open, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", on_quit),
        )

        icon = pystray.Icon("jarvis", image, "JARVIS", menu)
        self._tray_instance = icon
        icon.run()

    def _update_menu(self) -> None:
        """Update the tray menu (rumps version)."""
        if self._app_ref is None:
            return
        try:
            import rumps  # noqa: PLC0415

            status_emoji = {"idle": "○", "processing": "◉", "error": "●"}
            app = self._app_ref
            app.menu = [
                rumps.MenuItem(f"JARVIS {status_emoji.get(self._status, '○')}"),
                None,
                rumps.MenuItem("Open Interface", callback=lambda _: self._on_open()),
                rumps.MenuItem("Restart Server", callback=lambda _: self._on_restart()),
                None,
                rumps.MenuItem("Quit", callback=lambda _: self._on_quit()),
            ]
        except Exception as e:
            logger.debug("Menu update error: %s", e)

    # ── Default callbacks ──────────────────────────────────────────

    @staticmethod
    def _default_open() -> None:
        """Open the JARVIS web interface in the default browser."""
        import webbrowser  # noqa: PLC0415

        webbrowser.open("http://127.0.0.1:8765")

    @staticmethod
    def _default_restart() -> None:
        """Restart the JARVIS server."""
        logger.info("Restart requested from tray")

    @staticmethod
    def _default_quit() -> None:
        """Quit the JARVIS application."""
        logger.info("Quit requested from tray")
        os._exit(0)


# ─── Convenience ─────────────────────────────────────────────────


def main() -> None:
    """CLI entry point for the tray icon."""
    logging.basicConfig(level=logging.INFO)

    def _on_quit() -> None:
        os._exit(0)

    tray = JarvisTrayIcon(on_quit=_on_quit)
    tray.start()

    # Keep the process alive
    try:
        import signal as _signal

        _signal.pause()
    except KeyboardInterrupt:
        tray.stop()
        os._exit(0)


def create_tray(
    on_open: Callable[[], Any] | None = None,
    on_restart: Callable[[], Any] | None = None,
    on_quit: Callable[[], Any] | None = None,
) -> JarvisTrayIcon:
    """Create and return a JarvisTrayIcon instance.

    This is the recommended way to create a tray icon:
        tray = create_tray()
        tray.start()
    """
    return JarvisTrayIcon(
        on_open=on_open,
        on_restart=on_restart,
        on_quit=on_quit,
    )
