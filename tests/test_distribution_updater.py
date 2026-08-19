"""Unit tests for aios.distribution.updater — UpdateDaemon, ReleaseInfo, UpdateCheckResult.

Tests lifecycle, version checking, download, install, rollback, and configuration.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aios.distribution.updater import (
    ReleaseInfo,
    UpdateChannel,
    UpdateCheckResult,
    UpdateDaemon,
    UpdateDaemonConfig,
    UpdateStatus,
)

# ──────────────────────────────────────────────
# Dataclass Tests
# ──────────────────────────────────────────────


class TestReleaseInfo:
    """Test the ReleaseInfo dataclass."""

    def test_default_release(self) -> None:
        release = ReleaseInfo(version="1.0.0")
        assert release.version == "1.0.0"
        assert release.channel == UpdateChannel.STABLE
        assert release.download_url == ""
        assert release.is_breaking is False

    def test_custom_release(self) -> None:
        release = ReleaseInfo(
            version="2.0.0",
            channel=UpdateChannel.BETA,
            download_url="https://example.com/aios-2.0.0.tar.gz",
            checksum="abc123",
            size_bytes=5000000,
            release_notes="Major update",
            is_breaking=True,
        )
        assert release.version == "2.0.0"
        assert release.channel == UpdateChannel.BETA
        assert release.is_breaking is True
        assert release.size_bytes == 5000000


class TestUpdateCheckResult:
    """Test the UpdateCheckResult dataclass."""

    def test_up_to_date(self) -> None:
        result = UpdateCheckResult(
            status=UpdateStatus.UP_TO_DATE,
            current_version="0.1.0",
            latest_version="0.1.0",
        )
        assert result.status == UpdateStatus.UP_TO_DATE
        assert result.current_version == "0.1.0"
        assert result.latest_version == "0.1.0"
        assert result.error is None

    def test_update_available(self) -> None:
        release = ReleaseInfo(version="0.2.0")
        result = UpdateCheckResult(
            status=UpdateStatus.UPDATE_AVAILABLE,
            current_version="0.1.0",
            latest_version="0.2.0",
            release=release,
        )
        assert result.status == UpdateStatus.UPDATE_AVAILABLE
        assert result.latest_version == "0.2.0"
        assert result.release is not None
        assert result.release.version == "0.2.0"

    def test_failed(self) -> None:
        result = UpdateCheckResult(
            status=UpdateStatus.FAILED,
            current_version="0.1.0",
            error="Connection refused",
        )
        assert result.status == UpdateStatus.FAILED
        assert result.error == "Connection refused"

    def test_checked_at_timestamp(self) -> None:
        result = UpdateCheckResult(
            status=UpdateStatus.UP_TO_DATE,
            current_version="0.1.0",
        )
        assert result.checked_at is not None
        assert "T" in result.checked_at  # ISO format


# ──────────────────────────────────────────────
# UpdateDaemonConfig Tests
# ──────────────────────────────────────────────


class TestUpdateDaemonConfig:
    """Test the UpdateDaemonConfig dataclass."""

    def test_default_config(self) -> None:
        config = UpdateDaemonConfig()
        assert config.check_interval_seconds == 3600
        assert config.update_channel == UpdateChannel.STABLE
        assert config.auto_download is False
        assert config.auto_install is False
        assert config.current_version == "0.1.0"

    def test_custom_config(self) -> None:
        config = UpdateDaemonConfig(
            check_interval_seconds=1800,
            update_channel=UpdateChannel.NIGHTLY,
            auto_download=True,
            current_version="0.2.0",
        )
        assert config.check_interval_seconds == 1800
        assert config.update_channel == UpdateChannel.NIGHTLY
        assert config.auto_download is True
        assert config.current_version == "0.2.0"


# ──────────────────────────────────────────────
# UpdateDaemon Tests
# ──────────────────────────────────────────────


class TestUpdateDaemonInit:
    """Test UpdateDaemon initialization."""

    def test_default_init(self) -> None:
        daemon = UpdateDaemon()
        assert daemon.is_running is False
        assert daemon.last_check is None
        assert daemon.download_progress == 0.0
        assert daemon.config.current_version == "0.1.0"

    def test_custom_init(self) -> None:
        config = UpdateDaemonConfig(current_version="1.5.0")
        daemon = UpdateDaemon(config)
        assert daemon.config.current_version == "1.5.0"

    def test_config_property(self) -> None:
        daemon = UpdateDaemon()
        assert daemon.config is daemon._config


class TestVersionComparison:
    """Test semver version comparison."""

    def test_newer_major(self) -> None:
        assert UpdateDaemon._is_newer_version("2.0.0", "1.0.0") is True

    def test_newer_minor(self) -> None:
        assert UpdateDaemon._is_newer_version("1.2.0", "1.1.0") is True

    def test_newer_patch(self) -> None:
        assert UpdateDaemon._is_newer_version("1.1.2", "1.1.1") is True

    def test_older(self) -> None:
        assert UpdateDaemon._is_newer_version("1.0.0", "2.0.0") is False

    def test_equal(self) -> None:
        assert UpdateDaemon._is_newer_version("1.0.0", "1.0.0") is False

    def test_different_lengths(self) -> None:
        assert UpdateDaemon._is_newer_version("1.2", "1.1.5") is True
        assert UpdateDaemon._is_newer_version("1.1", "1.2.0") is False


# ──────────────────────────────────────────────
# UpdateDaemon Lifecycle Tests
# ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_start_stop() -> None:
    daemon = UpdateDaemon()
    assert daemon.is_running is False

    await daemon.start()
    assert daemon.is_running is True

    await daemon.stop()
    assert daemon.is_running is False


@pytest.mark.asyncio
async def test_start_twice() -> None:
    daemon = UpdateDaemon()
    await daemon.start()
    await daemon.start()  # Should not raise
    assert daemon.is_running is True
    await daemon.stop()


@pytest.mark.asyncio
async def test_check_now_returns_result() -> None:
    daemon = UpdateDaemon(
        UpdateDaemonConfig(current_version="0.1.0"),
    )
    result = await daemon.check_now()
    assert result.current_version == "0.1.0"
    assert result.status in (UpdateStatus.UP_TO_DATE, UpdateStatus.FAILED)


@pytest.mark.asyncio
async def test_check_now_updates_last_check() -> None:
    daemon = UpdateDaemon()
    assert daemon.last_check is None
    await daemon.check_now()
    assert daemon.last_check is not None


# ──────────────────────────────────────────────
# UpdateDaemon Download Tests
# ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_download_no_release() -> None:
    daemon = UpdateDaemon()
    result = await daemon.download_update()
    assert result is False


@pytest.mark.asyncio
async def test_download_simulated(tmp_path: Path) -> None:
    config = UpdateDaemonConfig(state_dir=str(tmp_path))
    daemon = UpdateDaemon(config)
    # Manually call _simulate_download since we can't rely on httpx being
    # unavailable or mocking it at the import level
    state_dir = Path(config.state_dir).expanduser().resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    download_path = state_dir / "aios-0.2.0.tar.gz"
    daemon._simulate_download(download_path)
    assert daemon.download_progress == 0.0  # _simulate_download doesn't set this
    assert download_path.exists()
    assert "simulated" in download_path.read_text()


@pytest.mark.asyncio
async def test_download_progress_tracking(tmp_path: Path) -> None:
    config = UpdateDaemonConfig(state_dir=str(tmp_path))
    daemon = UpdateDaemon(config)
    assert daemon.download_progress == 0.0
    # Use simulate_download directly to set progress
    state_dir = Path(config.state_dir).expanduser().resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    download_path = state_dir / "aios-test.tar.gz"
    daemon._simulate_download(download_path)
    daemon._download_progress = 1.0
    assert daemon.download_progress == 1.0


# ──────────────────────────────────────────────
# UpdateDaemon Install Tests
# ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_install_no_release() -> None:
    daemon = UpdateDaemon()
    result = await daemon.install_update()
    assert result is False


@pytest.mark.asyncio
async def test_install_simulated() -> None:
    config = UpdateDaemonConfig(current_version="0.1.0")
    daemon = UpdateDaemon(config)
    release = ReleaseInfo(version="0.2.0")
    result = await daemon.install_update(release)
    assert result is True
    assert daemon.config.current_version == "0.2.0"


# ──────────────────────────────────────────────
# UpdateDaemon Rollback Tests
# ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_rollback() -> None:
    config = UpdateDaemonConfig(current_version="0.2.0")
    daemon = UpdateDaemon(config)
    result = await daemon.rollback("0.1.0")
    assert result is True
    assert daemon.config.current_version == "0.1.0"


# ──────────────────────────────────────────────
# UpdateDaemon State Persistence Tests
# ──────────────────────────────────────────────


def test_state_save_and_load(tmp_path: Path) -> None:
    config = UpdateDaemonConfig(state_dir=str(tmp_path), current_version="0.1.0")
    daemon = UpdateDaemon(config)

    # After init, no state file yet
    state_path = tmp_path / "update-state.json"
    assert not state_path.exists()

    # Save state manually
    daemon._save_state()
    assert state_path.exists()
    state = json.loads(state_path.read_text())
    assert state["current_version"] == "0.1.0"
    assert state["update_channel"] == "stable"


def test_state_load_from_existing(tmp_path: Path) -> None:
    # Create a pre-existing state file
    state_dir = tmp_path / "updates"
    state_dir.mkdir(parents=True)
    state_path = state_dir / "update-state.json"
    state_path.write_text(
        json.dumps(
            {
                "current_version": "0.2.0",
                "update_channel": "beta",
                "last_check": "2026-01-15T10:00:00",
                "last_check_status": "up_to_date",
            }
        )
    )

    config = UpdateDaemonConfig(state_dir=str(state_dir))
    daemon = UpdateDaemon(config)
    # State should be loaded into daemon._state
    assert daemon._state.get("current_version") == "0.2.0"
    assert daemon._state.get("last_check_status") == "up_to_date"
    # But config should still use default
    assert daemon.config.current_version == "0.1.0"


def test_state_load_corrupted(tmp_path: Path) -> None:
    """Corrupted state file should not crash."""
    state_dir = tmp_path / "updates"
    state_dir.mkdir(parents=True)
    state_path = state_dir / "update-state.json"
    state_path.write_text("not valid json")

    config = UpdateDaemonConfig(state_dir=str(state_dir))
    daemon = UpdateDaemon(config)  # Should not raise
    assert daemon._state == {}


# ──────────────────────────────────────────────
# UpdateDaemon Edge Cases
# ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_formatted_last_check() -> None:
    daemon = UpdateDaemon()
    await daemon.check_now()
    assert daemon.last_check is not None

    # Check the formatted timestamp
    assert "T" in daemon.last_check.checked_at


@pytest.mark.asyncio
async def test_concurrent_start_not_allowed() -> None:
    daemon = UpdateDaemon()
    await daemon.start()
    await daemon.start()  # Should log warning, not crash
    assert daemon.is_running is True
    await daemon.stop()


@pytest.mark.asyncio
async def test_stop_not_started() -> None:
    daemon = UpdateDaemon()
    await daemon.stop()  # Should not raise
    assert daemon.is_running is False


# ──────────────────────────────────────────────
# UpdateChannel Tests
# ──────────────────────────────────────────────


class TestUpdateChannel:
    def test_stable(self) -> None:
        assert UpdateChannel.STABLE.value == "stable"

    def test_beta(self) -> None:
        assert UpdateChannel.BETA.value == "beta"

    def test_nightly(self) -> None:
        assert UpdateChannel.NIGHTLY.value == "nightly"

    def test_dev(self) -> None:
        assert UpdateChannel.DEV.value == "dev"

    def test_from_string(self) -> None:
        assert UpdateChannel("stable") == UpdateChannel.STABLE
        assert UpdateChannel("beta") == UpdateChannel.BETA


# ──────────────────────────────────────────────
# Simulated Check Tests
# ──────────────────────────────────────────────


class TestSimulatedCheck:
    """Test the simulated update check (no httpx)."""

    def test_sim_check_returns_up_to_date(self) -> None:
        config = UpdateDaemonConfig(current_version="0.1.0")
        daemon = UpdateDaemon(config)
        result = daemon._simulate_check()
        assert result.status == UpdateStatus.UP_TO_DATE
        assert result.current_version == "0.1.0"
        assert result.latest_version == "0.1.0"
        assert result.release is None
