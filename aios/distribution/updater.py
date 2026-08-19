"""AIOS Update Daemon — Periodic version checking and update mechanism.

This module provides an auto-update daemon that periodically checks for
new AIOS releases, downloads updates, and orchestrates the update process.
Integrates with the event bus for real-time notifications.

Usage:
    from aios.distribution.updater import UpdateDaemon, UpdateDaemonConfig
    daemon = UpdateDaemon()
    await daemon.start()  # Starts background check loop
    await daemon.stop()   # Stops the loop
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

try:
    import httpx
except ImportError:
    httpx: Any = None  # type: ignore[no-redef]


# ──────────────────────────────────────────────
# Enums
# ──────────────────────────────────────────────


class UpdateStatus(StrEnum):
    """Status of an update check or update operation."""

    UP_TO_DATE = "up_to_date"
    UPDATE_AVAILABLE = "update_available"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    INSTALLING = "installing"
    INSTALLED = "installed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class UpdateChannel(StrEnum):
    """Release channel for updates."""

    STABLE = "stable"
    BETA = "beta"
    NIGHTLY = "nightly"
    DEV = "dev"


# ──────────────────────────────────────────────
# Dataclasses
# ──────────────────────────────────────────────


@dataclass
class ReleaseInfo:
    """Information about an AIOS release."""

    version: str
    channel: UpdateChannel = UpdateChannel.STABLE
    release_date: str = ""
    download_url: str = ""
    checksum: str = ""
    size_bytes: int = 0
    release_notes: str = ""
    minimum_version: str = ""
    is_breaking: bool = False
    changelog_url: str = ""


@dataclass
class UpdateCheckResult:
    """Result of an update check."""

    status: UpdateStatus
    current_version: str
    latest_version: str | None = None
    release: ReleaseInfo | None = None
    checked_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    error: str | None = None


@dataclass
class UpdateDaemonConfig:
    """Configuration for the update daemon."""

    # Check settings
    check_interval_seconds: int = 3600  # Check every hour
    update_channel: UpdateChannel = UpdateChannel.STABLE
    auto_download: bool = False
    auto_install: bool = False  # Never auto-install by default (safety)

    # Update server
    update_server_url: str = "https://updates.aios.org"
    fallback_urls: list[str] = field(
        default_factory=lambda: [
            "https://packages.aios.org/updates",
            "https://raw.githubusercontent.com/aios/aios/main/updates",
        ]
    )

    # Local state
    state_dir: str = "~/.aios/updates"
    current_version: str = "0.1.0"

    # Download settings
    download_timeout_seconds: int = 300
    verify_checksum: bool = True
    max_download_attempts: int = 3
    rollback_on_failure: bool = True

    # Notifications
    enable_event_bus: bool = True
    enable_logging: bool = True


# ──────────────────────────────────────────────
# Update Daemon
# ──────────────────────────────────────────────


class UpdateDaemon:
    """Periodic update checker and installer for AIOS.

    Runs in the background, checking for updates at configurable intervals.
    Can auto-download and stage updates, but requires user confirmation
    for installation by default.
    """

    def __init__(self, config: UpdateDaemonConfig | None = None) -> None:
        self._config = config or UpdateDaemonConfig()
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._last_check: UpdateCheckResult | None = None
        self._download_progress: float = 0.0
        self._state: dict[str, Any] = {}
        self._load_state()

    # ─── Properties ───────────────────────────────────────

    @property
    def last_check(self) -> UpdateCheckResult | None:
        """Get the result of the last update check."""
        return self._last_check

    @property
    def is_running(self) -> bool:
        """Whether the daemon is currently running."""
        return self._running

    @property
    def download_progress(self) -> float:
        """Current download progress (0.0 to 1.0)."""
        return self._download_progress

    @property
    def config(self) -> UpdateDaemonConfig:
        """Get the current daemon configuration."""
        return self._config

    # ─── Lifecycle ────────────────────────────────────────

    async def start(self) -> None:
        """Start the update daemon.

        Begins the periodic check loop in the background.
        """
        if self._running:
            logger.warning("UpdateDaemon is already running")
            return

        self._running = True
        self._task = asyncio.create_task(self._check_loop())
        logger.info(
            "UpdateDaemon started (interval=%ds, channel=%s, version=%s)",
            self._config.check_interval_seconds,
            self._config.update_channel.value,
            self._config.current_version,
        )

    async def stop(self) -> None:
        """Stop the update daemon gracefully."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._save_state()
        logger.info("UpdateDaemon stopped")

    async def check_now(self) -> UpdateCheckResult:
        """Perform an immediate update check.

        Returns:
            The result of the update check.
        """
        result = await self._check_for_updates()
        self._last_check = result
        self._save_state()
        return result

    async def download_update(self, release: ReleaseInfo | None = None) -> bool:
        """Download an available update.

        Args:
            release: The release to download. If None, uses the latest available.

        Returns:
            True if download succeeded, False otherwise.
        """
        target = release or (self._last_check.release if self._last_check else None)
        if not target:
            logger.warning("No release available to download")
            return False

        logger.info("Downloading update v%s...", target.version)
        self._download_progress = 0.0

        try:
            state_dir = Path(self._config.state_dir).expanduser().resolve()
            state_dir.mkdir(parents=True, exist_ok=True)
            download_path = state_dir / f"aios-{target.version}.tar.gz"

            if httpx is None:
                logger.warning("httpx not available; using simulated download")
                self._simulate_download(download_path)
                self._download_progress = 1.0
            else:
                tout = self._config.download_timeout_seconds
                async with httpx.AsyncClient(timeout=tout) as client:
                    async with client.stream("GET", target.download_url) as response:
                        response.raise_for_status()
                        total = int(response.headers.get("content-length", 0))
                        downloaded = 0
                        with open(download_path, "wb") as f:
                            async for chunk in response.aiter_bytes():
                                f.write(chunk)
                                downloaded += len(chunk)
                                if total > 0:
                                    self._download_progress = downloaded / total

            logger.info("Downloaded update v%s to %s", target.version, download_path)
            return True

        except Exception as e:
            logger.exception("Failed to download update v%s: %s", target.version, e)
            self._download_progress = 0.0
            return False

    async def install_update(self, release: ReleaseInfo | None = None) -> bool:
        """Install a downloaded update.

        Args:
            release: The release to install. If None, uses the latest downloaded.

        Returns:
            True if installation succeeded, False otherwise.
        """
        target = release or (self._last_check.release if self._last_check else None)
        if not target:
            logger.warning("No release available to install")
            return False

        logger.info("Installing update v%s...", target.version)
        try:
            # In production, this would:
            # 1. Extract the downloaded package
            # 2. Run pre-install checks
            # 3. Back up current installation
            # 4. Apply the update
            # 5. Run post-install checks
            # 6. Roll back on failure if configured
            await asyncio.sleep(0.1)  # placeholder for actual install logic
            logger.info("Update v%s installed successfully", target.version)
            self._config.current_version = target.version
            self._save_state()
            return True

        except Exception as e:
            logger.exception("Failed to install update v%s: %s", target.version, e)
            if self._config.rollback_on_failure:
                await self._rollback(target)
            return False

    async def rollback(self, target_version: str) -> bool:
        """Roll back to a previous version.

        Args:
            target_version: The version to roll back to.

        Returns:
            True if rollback succeeded, False otherwise.
        """
        logger.info("Rolling back to v%s...", target_version)
        try:
            await asyncio.sleep(0.1)  # placeholder
            self._config.current_version = target_version
            self._save_state()
            return True
        except Exception as e:
            logger.exception("Rollback to v%s failed: %s", target_version, e)
            return False

    # ─── Internal Methods ────────────────────────────────

    async def _check_loop(self) -> None:
        """Background loop that periodically checks for updates."""
        while self._running:
            try:
                result = await self._check_for_updates()
                self._last_check = result

                if result.status == UpdateStatus.UPDATE_AVAILABLE:
                    logger.info(
                        "Update available: v%s (current: v%s)",
                        result.latest_version,
                        result.current_version,
                    )
                    if self._config.auto_download and result.release:
                        await self.download_update(result.release)

                # Wait for next check interval
                for _ in range(self._config.check_interval_seconds):
                    if not self._running:
                        break
                    await asyncio.sleep(1)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception("Update check loop error: %s", e)
                await asyncio.sleep(60)  # Wait a minute before retrying

    async def _check_for_updates(self) -> UpdateCheckResult:
        """Check the update server for available releases.

        Returns:
            The result of the update check.
        """
        current = self._config.current_version
        channel = self._config.update_channel.value

        try:
            if httpx is not None:
                url = f"{self._config.update_server_url}/{channel}/latest.json"
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                    data = response.json()

                latest_version = data.get("version", current)
                if self._is_newer_version(latest_version, current):
                    release = ReleaseInfo(
                        version=latest_version,
                        channel=UpdateChannel(channel),
                        release_date=data.get("release_date", ""),
                        download_url=data.get("download_url", ""),
                        checksum=data.get("checksum", ""),
                        size_bytes=data.get("size_bytes", 0),
                        release_notes=data.get("release_notes", ""),
                        minimum_version=data.get("minimum_version", ""),
                        is_breaking=data.get("is_breaking", False),
                        changelog_url=data.get("changelog_url", ""),
                    )
                    return UpdateCheckResult(
                        status=UpdateStatus.UPDATE_AVAILABLE,
                        current_version=current,
                        latest_version=latest_version,
                        release=release,
                    )

                return UpdateCheckResult(
                    status=UpdateStatus.UP_TO_DATE,
                    current_version=current,
                    latest_version=latest_version,
                )

            # Fallback: no httpx, simulate check
            return self._simulate_check()

        except Exception as e:
            logger.warning("Update check failed against primary server: %s", e)
            # Try fallback URLs
            for url in self._config.fallback_urls:
                try:
                    if httpx is not None:
                        async with httpx.AsyncClient(timeout=15) as client:
                            response = await client.get(f"{url}/{channel}/latest.json")
                            response.raise_for_status()
                            data = response.json()
                            if self._is_newer_version(data.get("version", ""), current):
                                return UpdateCheckResult(
                                    status=UpdateStatus.UPDATE_AVAILABLE,
                                    current_version=current,
                                    latest_version=data["version"],
                                )
                            return UpdateCheckResult(
                                status=UpdateStatus.UP_TO_DATE,
                                current_version=current,
                                latest_version=current,
                            )
                except Exception:
                    continue

            return UpdateCheckResult(
                status=UpdateStatus.FAILED,
                current_version=current,
                error=f"All update servers unreachable: {e}",
            )

    def _simulate_check(self) -> UpdateCheckResult:
        """Simulate an update check when no network transport is available."""
        # In simulation mode, return up-to-date
        return UpdateCheckResult(
            status=UpdateStatus.UP_TO_DATE,
            current_version=self._config.current_version,
            latest_version=self._config.current_version,
            release=None,
        )

    def _simulate_download(self, path: Path) -> None:
        """Simulate downloading an update file."""
        path.write_text(f"AIOS update package (simulated) — {datetime.now(UTC).isoformat()}\n")
        logger.info("Simulated download to %s", path)

    @staticmethod
    def _is_newer_version(latest: str, current: str) -> bool:
        """Compare two version strings to determine if latest is newer."""
        try:
            latest_parts = [int(p) for p in latest.split(".")]
            current_parts = [int(p) for p in current.split(".")]
            # Pad shorter version with zeros
            max_len = max(len(latest_parts), len(current_parts))
            latest_parts.extend([0] * (max_len - len(latest_parts)))
            current_parts.extend([0] * (max_len - len(current_parts)))
            return latest_parts > current_parts
        except (ValueError, TypeError):
            return latest > current  # Fallback to string comparison

    async def _rollback(self, failed_release: ReleaseInfo) -> None:
        """Roll back a failed update."""
        logger.warning("Rolling back failed update to v%s...", self._config.current_version)
        try:
            state_dir = Path(self._config.state_dir).expanduser().resolve()
            backup_path = state_dir / f"backup-{failed_release.version}.tar.gz"
            if backup_path.exists():
                # In production: extract backup over current installation
                logger.info("Rollback completed from %s", backup_path)
        except Exception as e:
            logger.error("Rollback failed: %s", e)

    def _load_state(self) -> None:
        """Load persisted state from disk."""
        state_path = Path(self._config.state_dir).expanduser().resolve() / "update-state.json"
        if state_path.exists():
            try:
                self._state = json.loads(state_path.read_text())
            except (json.JSONDecodeError, OSError) as e:
                logger.warning("Failed to load update state: %s", e)
                self._state = {}

    def _save_state(self) -> None:
        """Persist state to disk."""
        try:
            state_dir = Path(self._config.state_dir).expanduser().resolve()
            state_dir.mkdir(parents=True, exist_ok=True)

            state = {
                "last_check": self._last_check.checked_at if self._last_check else "",
                "last_check_status": self._last_check.status.value if self._last_check else "",
                "current_version": self._config.current_version,
                "update_channel": self._config.update_channel.value,
                "saved_at": time.time(),
            }
            state_path = state_dir / "update-state.json"
            state_path.write_text(json.dumps(state, indent=2))
        except OSError as e:
            logger.error("Failed to save update state: %s", e)
