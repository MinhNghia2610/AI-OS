"""JARVIS Desktop Setup — macOS .app launcher, Dock integration, and auto-start.

Provides utilities to:

1. Create a macOS .app bundle for JARVIS
2. Register the `x-aios-jarvis://` URL scheme
3. Configure auto-start on login
4. Manage Dock presence and behavior
"""

from __future__ import annotations

import logging
import platform
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

HERE = Path(__file__).parent

# ─── App Bundle Metadata ─────────────────────────────────────────

APP_NAME = "JARVIS"
APP_BUNDLE_ID = "com.aios.jarvis"
APP_VERSION = "1.0.0"
APP_AUTHOR = "AIOS"

_APP_BUNDLE_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>{app_name}</string>
    <key>CFBundleExecutable</key>
    <string>{app_name}</string>
    <key>CFBundleIdentifier</key>
    <string>{bundle_id}</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>{app_name}</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>{version}</string>
    <key>CFBundleVersion</key>
    <string>{version}</string>
    <key>LSMinimumSystemVersion</key>
    <string>11.0</string>
    <key>LSUIElement</key>
    {lsui_element}
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSHumanReadableCopyright</key>
    <string>© {author}</string>
</dict>
</plist>"""

_URL_SCHEME_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleURLTypes</key>
    <array>
        <dict>
            <key>CFBundleURLName</key>
            <string>{bundle_id}</string>
            <key>CFBundleURLSchemes</key>
            <array>
                <string>{url_scheme}</string>
            </array>
        </dict>
    </array>
</dict>
</plist>"""


# ─── macOS .app Bundle Creation ──────────────────────────────────


def create_app_bundle(
    target_dir: str | Path | None = None,
    as_agent: bool = True,
    force: bool = False,
) -> Path | None:
    """Create a macOS .app bundle for JARVIS.

    The bundle wraps `aios-jarvis` CLI command so users can launch
    JARVIS from Spotlight, Dock, or Applications folder.

    Args:
        target_dir: Directory to create the .app in. Defaults to
            ~/Applications. Falls back to current dir.
        as_agent: If True, the app runs as an agent (LSUIElement=true)
            meaning it has no Dock icon or menu bar. Set False for a
            normal app with Dock presence.
        force: Overwrite existing .app bundle.

    Returns:
        Path to the created .app bundle, or None if creation failed.
    """
    if platform.system() != "Darwin":
        logger.warning("App bundle creation is only supported on macOS")
        return None

    if target_dir is None:
        home_apps = Path.home() / "Applications"
        target_dir = home_apps if home_apps.exists() else Path.cwd()

    target = Path(target_dir)
    app_path = target / f"{APP_NAME}.app"

    if app_path.exists():
        if force:
            shutil.rmtree(str(app_path))
            logger.info("Removed existing .app bundle at %s", app_path)
        else:
            logger.info("App bundle already exists at %s", app_path)
            return app_path

    try:
        _create_bundle_structure(app_path, as_agent)
        logger.info("Created JARVIS .app bundle at %s", app_path)
        return app_path
    except Exception as e:
        logger.error("Failed to create app bundle: %s", e)
        return None


def _create_bundle_structure(app_path: Path, as_agent: bool) -> None:
    """Create the .app bundle directory structure."""
    # macOS .app structure:
    # JARVIS.app/
    #   Contents/
    #     Info.plist
    #     MacOS/
    #       JARVIS (executable launcher script)
    #     Resources/
    #       icon.icns (optional)

    contents = app_path / "Contents"
    macos_dir = contents / "MacOS"
    resources = contents / "Resources"

    macos_dir.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)

    # ── Create Info.plist ──────────────────────────────────────
    lsui = "<true/>" if as_agent else "<false/>"
    info_plist = _APP_BUNDLE_TEMPLATE.format(
        app_name=APP_NAME,
        bundle_id=APP_BUNDLE_ID,
        version=APP_VERSION,
        author=APP_AUTHOR,
        lsui_element=lsui,
    )
    (contents / "Info.plist").write_text(info_plist)

    # ── Create launcher script ────────────────────────────────
    launcher = macos_dir / APP_NAME
    launcher_content = _get_launcher_script(as_agent)
    launcher.write_text(launcher_content)
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # ── Create icon ───────────────────────────────────────────
    _create_app_icon(resources)


def _get_launcher_script(as_agent: bool) -> str:
    """Generate the bash launcher script for the .app bundle."""
    scheme_registration = ""
    if not as_agent:
        # Ensure URL scheme is registered on launch
        scheme_registration = (
            "  # Register URL scheme\n"
            "  if ! defaults read com.aios.jarvis CFBundleURLTypes &>/dev/null 2>&1; then\n"
            f'    open "{APP_NAME}.app" --hide 2>/dev/null || true\n'
            "  fi\n"
        )

    return f"""#!/bin/bash
# JARVIS — AI-OS Desktop Interface Launcher
# Auto-generated by aios.jarvis.desktop

# ── Resolve project directory ────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
APP_DIR="$SCRIPT_DIR/../.."
PROJECT_DIR="{_find_project_dir()}"

# ── Launch JARVIS ────────────────────────────────────────────────
cd "$PROJECT_DIR" || {{
  echo "Error: Could not find AI-OS project directory"
  exit 1
}}

{scheme_registration}
# Check if already running
if lsof -i :8765 -P -n 2>/dev/null | grep LISTEN >/dev/null 2>&1; then
  echo "JARVIS already running on port 8765 — opening browser"
  open http://127.0.0.1:8765
  exit 0
fi

# Start JARVIS server
echo "Starting JARVIS — AI-OS Desktop Interface..."
exec python -m aios.jarvis.server
"""


def _find_project_dir() -> str:
    """Find the AI-OS project root directory."""
    # Walk upward from this file's location
    here = HERE.resolve()
    for parent in [here] + list(here.parents):
        if (parent / "pyproject.toml").exists():
            return str(parent)
    return str(here)


def _create_app_icon(resources_dir: Path) -> None:
    """Create a simple .icns file or PNG icon for the app bundle.

    Creates a basic icon using available tools.
    """
    icon_path = resources_dir / "icon.icns"

    try:
        # Try to generate with iconutil if we have a PNG
        png_path = resources_dir / "icon.png"
        _create_icon_png(png_path)

        if shutil.which("iconutil"):
            iconset_dir = resources_dir / "icon.iconset"
            iconset_dir.mkdir(exist_ok=True)

            # Create multiple sizes
            sizes = {
                "icon_16x16.png": 16,
                "icon_16x16@2x.png": 32,
                "icon_32x32.png": 32,
                "icon_32x32@2x.png": 64,
                "icon_128x128.png": 128,
                "icon_128x128@2x.png": 256,
                "icon_256x256.png": 256,
                "icon_256x256@2x.png": 512,
                "icon_512x512.png": 512,
                "icon_512x512@2x.png": 1024,
            }

            for name, size in sizes.items():
                out = iconset_dir / name
                subprocess.run(
                    ["sips", "-z", str(size), str(size), str(png_path), "--out", str(out)],
                    capture_output=True,
                    timeout=30,
                )

            # Convert iconset to icns
            subprocess.run(
                ["iconutil", "-c", "icns", str(iconset_dir), "-o", str(icon_path)],
                capture_output=True,
                timeout=30,
            )

            # Clean up iconset
            shutil.rmtree(str(iconset_dir), ignore_errors=True)

            if icon_path.exists():
                logger.info("Created app icon at %s", icon_path)
                return

        # Fallback: just copy the PNG (macOS can use PNG in some contexts)
        shutil.copy2(str(png_path), str(resources_dir / "icon.png"))
        logger.info("Created PNG icon (iconutil not available)")

    except Exception as e:
        logger.warning("Could not create app icon: %s", e)


def _create_icon_png(output_path: Path) -> None:
    """Create a simple JARVIS-style PNG icon (1024×1024)."""
    try:
        from PIL import Image, ImageDraw  # noqa: PLC0415

        size = 1024
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        mid = size // 2
        r = size // 2 - 40

        # Outer glow
        glow_radius = r + 20
        for i in range(20):
            alpha = int(8 * (1 - i / 20))
            draw.ellipse(
                [
                    mid - glow_radius + i,
                    mid - glow_radius + i,
                    mid + glow_radius - i,
                    mid + glow_radius - i,
                ],
                outline=(0, 240, 255, alpha),
                width=2,
            )

        # Outer ring
        draw.ellipse([mid - r, mid - r, mid + r, mid + r], outline="#00f0ff", width=12)

        # Middle ring
        draw.ellipse(
            [mid - r + 60, mid - r + 60, mid + r - 60, mid + r - 60], outline="#00c8ff", width=8
        )

        # Inner ring
        draw.ellipse(
            [mid - r + 120, mid - r + 120, mid + r - 120, mid + r - 120], outline="#0088ff", width=4
        )

        # Center dot
        draw.ellipse(
            [mid - 60, mid - 60, mid + 60, mid + 60],
            fill=(0, 240, 255, 200),
        )
        draw.ellipse(
            [mid - 30, mid - 30, mid + 30, mid + 30],
            fill=(0, 240, 255, 255),
        )

        img.save(str(output_path), "PNG")
        logger.info("Created icon PNG at %s", output_path)

    except ImportError:
        logger.debug("Pillow not available for icon creation")


# ─── Auto-Start / Login Item ─────────────────────────────────────


def install_login_item(app_bundle_path: str | Path | None = None) -> bool:
    """Register JARVIS as a login item (auto-start on login).

    Args:
        app_bundle_path: Path to the .app bundle. If None, looks
            for JARVIS.app in ~/Applications or /Applications.

    Returns:
        True if registration succeeded, False otherwise.
    """
    if platform.system() != "Darwin":
        logger.warning("Login items only supported on macOS")
        return False

    app_path = _find_app_bundle(app_bundle_path)
    if not app_path:
        logger.warning("JARVIS.app not found — create it first with create_app_bundle()")
        return False

    try:
        # Use AppleScript to add login item
        script = (
            f'tell application "System Events" to make login item\n'
            f'  with properties {{path:"{app_path}", hidden:false}}\n'
            f"end tell"
        )
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=10,
        )

        if result.returncode == 0:
            logger.info("JARVIS added to login items")
            return True

        # Fallback: use CFUserNotification
        logger.warning("Could not add login item: %s", result.stderr)
        return False

    except Exception as e:
        logger.warning("Failed to add login item: %s", e)
        return False


def remove_login_item() -> bool:
    """Remove JARVIS from login items."""
    if platform.system() != "Darwin":
        return False

    try:
        script = (
            'tell application "System Events"\n'
            "  set loginItems to every login item\n"
            "  repeat with itemRef in loginItems\n"
            f'    if name of itemRef is "{APP_NAME}" then\n'
            "      delete itemRef\n"
            "    end if\n"
            "  end repeat\n"
            "end tell"
        )
        subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            timeout=10,
        )
        return True
    except Exception as e:
        logger.warning("Failed to remove login item: %s", e)
        return False


def _find_app_bundle(hint: str | Path | None = None) -> str | None:
    """Find the JARVIS.app bundle in standard locations."""
    if hint:
        path = Path(hint)
        if path.exists() and path.suffix == ".app":
            return str(path)

    candidates = [
        Path.home() / "Applications" / f"{APP_NAME}.app",
        Path("/Applications") / f"{APP_NAME}.app",
        Path("/Applications/AIOS") / f"{APP_NAME}.app",
    ]

    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    return None


# ─── URL Scheme Registration ─────────────────────────────────────


def register_url_scheme() -> bool:
    """Register the x-aios-jarvis:// URL scheme.

    Allows other apps to open JARVIS via URLs like:
        x-aios-jarvis://command/run?q=hello

    Returns:
        True if registration succeeded.
    """
    if platform.system() != "Darwin":
        return False

    try:
        # Register the URL scheme via default domains
        bundle_id = APP_BUNDLE_ID
        scheme = "x-aios-jarvis"

        # Write the URL scheme handler plist
        plist_dir = Path.home() / "Library" / "Preferences"
        plist_dir.mkdir(parents=True, exist_ok=True)
        plist_path = plist_dir / f"{bundle_id}.plist"

        # Merge with existing plist if any
        import plistlib  # noqa: PLC0415

        existing = {}
        if plist_path.exists():
            try:
                existing = plistlib.loads(plist_path.read_bytes())
            except Exception as e:
                logger.debug("Failed to load existing plist: %s", e)

        existing["CFBundleURLTypes"] = [
            {
                "CFBundleURLName": bundle_id,
                "CFBundleURLSchemes": [scheme],
            }
        ]

        plist_path.write_bytes(plistlib.dumps(existing))

        # Notify the system
        subprocess.run(
            ["defaults", "read", bundle_id, "CFBundleURLTypes"],
            capture_output=True,
            timeout=5,
        )

        logger.info("Registered URL scheme: %s://", scheme)
        return True

    except Exception as e:
        logger.warning("Failed to register URL scheme: %s", e)
        return False


# ─── Dock Utilities ──────────────────────────────────────────────


def bounce_dock_icon() -> bool:
    """Bounce the Dock icon to get the user's attention.

    This is macOS-only and requires the app to have Dock presence.
    """
    if platform.system() != "Darwin":
        return False
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to set visible of every process to true',
            ],
            capture_output=True,
            timeout=5,
        )
        return True
    except Exception as e:
        logger.debug("Dock bounce failed: %s", e)
        return False


# ─── Convenience ─────────────────────────────────────────────────


def setup_desktop_integration(
    create_bundle: bool = True,
    register_scheme: bool = True,
    install_login: bool = False,
    as_agent: bool = True,
) -> dict[str, Any]:
    """Set up all desktop integration features at once.

    Args:
        create_bundle: Create the .app bundle.
        register_scheme: Register the URL scheme.
        install_login: Add to login items.
        as_agent: App runs as LSUIElement (no Dock icon).

    Returns:
        Dict with results for each operation.
    """
    results: dict[str, Any] = {
        "app_bundle": None,
        "url_scheme": False,
        "login_item": False,
    }

    if create_bundle:
        bundle_path = create_app_bundle(as_agent=as_agent)
        results["app_bundle"] = str(bundle_path) if bundle_path else ""

    if register_scheme:
        results["url_scheme"] = register_url_scheme()

    if install_login and results["app_bundle"]:
        results["login_item"] = install_login_item(results["app_bundle"])

    return results
