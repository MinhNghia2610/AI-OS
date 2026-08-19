"""Tests for the AIOS Guided OS Installer."""

from __future__ import annotations

from aios.installer import (
    InstallConfig,
    InstallerEngine,
    InstallPhase,
    PartitionConfig,
    run_installer,
)
from aios.installer.engine import FilesystemType, PartitionScheme

# ──────────────────────────────────────────────
# Configuration Tests
# ──────────────────────────────────────────────


class TestInstallConfig:
    """Test the InstallConfig dataclass."""

    def test_default_config(self) -> None:
        """Default config should have sensible defaults."""
        config = InstallConfig()
        assert config.keyboard_layout == "us"
        assert config.locale == "en_US.UTF-8"
        assert config.timezone == "UTC"
        assert config.hostname == "aios"
        assert config.username == "aios"
        assert config.partition_scheme == PartitionScheme.GPT
        assert len(config.partitions) == 3  # EFI, swap, root
        assert config.bootloader == "grub"
        assert config.dry_run is False
        assert config.encrypt_disk is False
        assert config.auto_login is True
        assert config.sudo_nopasswd is True

    def test_default_partitions(self) -> None:
        """Default partitions should include EFI, swap, and root."""
        config = InstallConfig()
        assert config.partitions[0].is_efi is True
        assert config.partitions[0].mount_point == "/boot"
        assert config.partitions[1].is_swap is True
        assert config.partitions[1].mount_point == "swap"
        assert config.partitions[2].is_efi is False
        assert config.partitions[2].is_swap is False
        assert config.partitions[2].mount_point == "/"

    def test_custom_config(self) -> None:
        """Custom config values should be preserved."""
        config = InstallConfig(
            hostname="my-aios",
            username="admin",
            locale="de_DE.UTF-8",
            partition_scheme=PartitionScheme.MBR,
            encrypt_disk=True,
            encryption_password="test-pw-12345",
        )
        assert config.hostname == "my-aios"
        assert config.username == "admin"
        assert config.locale == "de_DE.UTF-8"
        assert config.partition_scheme == PartitionScheme.MBR
        assert config.encrypt_disk is True
        assert config.encryption_password == "test-pw-12345"

    def test_custom_partitions(self) -> None:
        """Custom partition list should be used."""
        partitions = [
            PartitionConfig(
                mount_point="/boot", size="1G", filesystem=FilesystemType.EXT4, is_efi=True
            ),
            PartitionConfig(mount_point="/", size="+", filesystem=FilesystemType.BTRFS),
        ]
        config = InstallConfig(partitions=partitions)
        assert len(config.partitions) == 2
        assert config.partitions[0].filesystem == FilesystemType.EXT4
        assert config.partitions[1].filesystem == FilesystemType.BTRFS
        assert config.partitions[1].size == "+"


# ──────────────────────────────────────────────
# Installer Engine Tests
# ──────────────────────────────────────────────


class TestInstallerEngine:
    """Test the InstallerEngine class."""

    def test_engine_initialization(self) -> None:
        """Engine should initialize with default config."""
        engine = InstallerEngine()
        assert engine.config.hostname == "aios"
        assert engine.phase == InstallPhase.WELCOME
        assert engine.cancelled is False
        assert engine.install_log == []
        assert engine.hardware_profile is None

    def test_engine_custom_config(self) -> None:
        """Engine should accept custom config."""
        config = InstallConfig(hostname="test-box")
        engine = InstallerEngine(config)
        assert engine.config.hostname == "test-box"

    def test_phase_property(self) -> None:
        """Phase should be settable."""
        engine = InstallerEngine()
        assert engine.phase == InstallPhase.WELCOME
        engine.phase = InstallPhase.LOCALE
        assert engine.phase == InstallPhase.LOCALE
        engine.phase = InstallPhase.INSTALLING
        assert engine.phase == InstallPhase.INSTALLING

    def test_cancel(self) -> None:
        """Cancel should set cancelled flag and add log entry."""
        engine = InstallerEngine()
        assert engine.cancelled is False
        engine.cancel()
        assert engine.cancelled is True
        assert any("cancelled" in msg.lower() for _, msg in engine.install_log)

    def test_set_progress_callback(self) -> None:
        """Progress callback should be stored and callable."""
        engine = InstallerEngine()
        captured: list[str] = []

        def callback(msg: str, current: int, total: int) -> None:
            captured.append(f"{current}/{total}: {msg}")

        engine.set_progress_callback(callback)
        engine._report_progress("testing", 1, 5)
        assert len(captured) == 1
        assert captured[0] == "1/5: testing"

    def test_detect_hardware(self) -> None:
        """Hardware detection should return a HardwareProfile."""
        engine = InstallerEngine()
        profile = engine.detect_hardware()
        assert profile is not None
        assert profile.cpu_cores > 0
        assert profile.cpu_threads > 0
        assert isinstance(profile.memory_total_gb, (int, float))
        assert profile.cpu_arch in ("x86_64", "arm64", "aarch64")
        assert profile.os_name in ("Linux", "Darwin")

    def test_list_available_disks(self) -> None:
        """Should list disks after detection."""
        engine = InstallerEngine()
        disks = engine.list_available_disks()
        assert isinstance(disks, list)
        # On CI/macOS, disks may be empty (not running as root on Linux)
        # But at minimum it shouldn't crash

    def test_validate_config_valid(self) -> None:
        """Valid config should produce no errors."""
        config = InstallConfig(
            hostname="aios-pc",
            username="jane",
            password="secure123",
            root_password="root123",
            target_disk="/dev/null",  # Exists on both macOS and Linux
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert len(errors) == 0, f"Expected no errors, got: {errors}"

    def test_validate_config_empty_hostname(self) -> None:
        """Empty hostname should produce an error."""
        config = InstallConfig(
            hostname="", username="jane", password="secure123", root_password="root123"
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("hostname" in e.lower() for e in errors)

    def test_validate_config_empty_username(self) -> None:
        """Empty username should produce an error."""
        config = InstallConfig(
            hostname="pc", username="", password="secure123", root_password="root123"
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("username" in e.lower() for e in errors)

    def test_validate_config_short_password(self) -> None:
        """Short password should produce an error."""
        config = InstallConfig(
            hostname="pc", username="jane", password="ab", root_password="root123"
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("password" in e.lower() for e in errors)

    def test_validate_config_empty_root_password(self) -> None:
        """Empty root password should produce an error."""
        config = InstallConfig(
            hostname="pc", username="jane", password="secure123", root_password=""
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("root password" in e.lower() for e in errors)

    def test_validate_config_invalid_hostname_chars(self) -> None:
        """Hostname with invalid characters should produce an error."""
        config = InstallConfig(
            hostname="my pc!", username="jane", password="secure123", root_password="root123"
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("hostname" in e.lower() for e in errors)

    def test_validate_config_invalid_username_chars(self) -> None:
        """Username with invalid characters should produce an error."""
        config = InstallConfig(
            hostname="pc", username="Jane Doe", password="secure123", root_password="root123"
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("username" in e.lower() for e in errors)

    def test_validate_config_disk_not_found(self) -> None:
        """Non-existent disk should produce an error."""
        config = InstallConfig(
            hostname="pc",
            username="jane",
            password="secure123",
            root_password="root123",
            target_disk="/dev/nonexistent",
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("disk" in e.lower() for e in errors)

    def test_validate_config_encryption_no_password(self) -> None:
        """Encryption without password should produce an error."""
        config = InstallConfig(
            hostname="pc",
            username="jane",
            password="secure123",
            root_password="root123",
            encrypt_disk=True,
            encryption_password="",
        )
        engine = InstallerEngine(config)
        errors = engine.validate_config()
        assert any("encryption password" in e.lower() for e in errors)

    def test_check_prerequisites(self) -> None:
        """Prerequisite check should not crash."""
        engine = InstallerEngine()
        checks = engine.check_prerequisites()
        assert isinstance(checks, dict)
        for tool in engine.REQUIRED_TOOLS:
            assert tool in checks

    def test_check_is_live_env(self) -> None:
        """Live env check should work on any platform."""
        engine = InstallerEngine()
        # On non-Linux or non-Arch, this should be False
        result = engine.check_is_live_env()
        assert isinstance(result, bool)


# ──────────────────────────────────────────────
# Installation Simulation Tests
# ──────────────────────────────────────────────


class TestInstallationSimulation:
    """Test the simulated installation (dry-run mode)."""

    def test_simulated_installation_defaults(self) -> None:
        """Default simulated installation should succeed."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        result = engine.run_installation()
        assert result["success"] is True
        assert result["mode"] == "simulated"
        assert len(engine.install_log) > 0

    def test_simulated_installation_phases(self) -> None:
        """Phase should update during simulated installation."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        assert engine.phase == InstallPhase.WELCOME
        engine.run_installation()
        assert engine.phase == InstallPhase.FINISH

    def test_simulated_installation_custom_config(self) -> None:
        """Custom config should be reflected in results."""
        config = InstallConfig(
            hostname="test-machine",
            username="testuser",
            target_disk="/dev/sdb",
            dry_run=True,
        )
        engine = InstallerEngine(config)
        result = engine.run_installation()
        assert result["success"] is True
        assert result["config"]["hostname"] == "test-machine"
        assert result["config"]["username"] == "testuser"
        assert result["config"]["target_disk"] == "/dev/sdb"

    def test_simulated_installation_log(self) -> None:
        """Installation log should contain step messages."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        engine.run_installation()
        log = engine.install_log
        assert len(log) >= 12  # Should have at least 12 log entries
        # Check some expected log messages
        all_msgs = [msg.lower() for _, msg in log]
        assert any("partitioning" in m for m in all_msgs)
        assert any("formatting" in m for m in all_msgs)
        assert any("bootstrapping" in m for m in all_msgs)
        assert any("timezone" in m for m in all_msgs)
        assert any("hostname" in m for m in all_msgs)
        assert any("bootloader" in m for m in all_msgs)

    def test_simulated_installation_progress(self) -> None:
        """Progress callback should fire during simulation."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        progress_steps: list[int] = []

        def callback(msg: str, current: int, total: int) -> None:
            progress_steps.append(current)

        engine.set_progress_callback(callback)
        engine.run_installation()
        assert len(progress_steps) > 0
        # Progress should increase
        assert progress_steps[-1] > progress_steps[0]
        # Should reach the final step
        assert max(progress_steps) >= 12

    def test_cancelled_installation(self) -> None:
        """Cancelled installation should return error."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)

        # Cancel immediately
        engine.cancel()
        result = engine.run_installation()
        assert result["success"] is False
        assert "cancelled" in result.get("error", "").lower()

    def test_cancelled_mid_installation(self) -> None:
        """Cancellation mid-flight should stop installation."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)

        # Cancel after a short delay via callback
        def cancel_after(msg: str, current: int, total: int) -> None:
            if current >= 5:
                engine.cancel()

        engine.set_progress_callback(cancel_after)
        result = engine.run_installation()
        assert result["success"] is False
        # Log should show cancellation
        assert any("cancelled" in msg.lower() for _, msg in engine.install_log)


# ──────────────────────────────────────────────
# Install Report Tests
# ──────────────────────────────────────────────


class TestInstallReport:
    """Test the installation report generation."""

    def test_generate_report(self) -> None:
        """Report should contain installation summary."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        engine.detect_hardware()
        engine.run_installation()

        report = engine.generate_install_report()
        assert "AIOS Installation Report" in report
        assert "Hostname:" in report
        assert "Thank you" in report
        assert config.hostname in report

    def test_report_contains_hardware(self) -> None:
        """Report should include hardware info after probing."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        engine.detect_hardware()
        engine.run_installation()

        report = engine.generate_install_report()
        assert "CPU:" in report
        assert "RAM:" in report

    def test_report_contains_log(self) -> None:
        """Report should include installation log entries."""
        config = InstallConfig(dry_run=True)
        engine = InstallerEngine(config)
        engine.run_installation()

        report = engine.generate_install_report()
        # Should have log entries in the report
        assert "Installation Log" in report


# ──────────────────────────────────────────────
# App Integration Tests
# ──────────────────────────────────────────────


class TestInstallerApp:
    """Test the installer application integration."""

    def test_run_installer_with_config(self) -> None:
        """run_installer should accept a config (doesn't crash at import)."""
        from aios.installer import InstallConfig

        assert callable(run_installer)
        config = InstallConfig()
        assert config.dry_run is False

    def test_installer_engine_imports(self) -> None:
        """All installer modules should import cleanly."""
        from aios.installer.engine import (
            INSTALL_PHASE_ORDER,
            InstallPhase,
        )

        assert len(INSTALL_PHASE_ORDER) == 9
        assert InstallPhase.WELCOME in INSTALL_PHASE_ORDER
        assert InstallPhase.FINISH in INSTALL_PHASE_ORDER

    def test_partition_scheme_enum(self) -> None:
        """Partition scheme enum should have both values."""
        assert PartitionScheme.GPT.value == "gpt"
        assert PartitionScheme.MBR.value == "mbr"

    def test_filesystem_type_enum(self) -> None:
        """Filesystem type enum should have all values."""
        assert FilesystemType.EXT4.value == "ext4"
        assert FilesystemType.BTRFS.value == "btrfs"
        assert FilesystemType.XFS.value == "xfs"
        assert FilesystemType.F2FS.value == "f2fs"

    def test_install_phase_order(self) -> None:
        """Install phases should be in the correct order."""
        from aios.installer import INSTALL_PHASE_ORDER

        phases = INSTALL_PHASE_ORDER
        assert phases.index(InstallPhase.WELCOME) < phases.index(InstallPhase.LOCALE)
        assert phases.index(InstallPhase.LOCALE) < phases.index(InstallPhase.DISK)
        assert phases.index(InstallPhase.DISK) < phases.index(InstallPhase.FILESYSTEM)
        assert phases.index(InstallPhase.USER) < phases.index(InstallPhase.SOFTWARE)
        assert phases.index(InstallPhase.SOFTWARE) < phases.index(InstallPhase.INSTALLING)
        assert phases.index(InstallPhase.INSTALLING) < phases.index(InstallPhase.FINISH)


# ──────────────────────────────────────────────
# CLI Command Tests
# ──────────────────────────────────────────────


class TestInstallCLI:
    """Test the CLI integration for the install command."""

    def test_install_command_exists(self) -> None:
        """The CLI should have an install command."""
        from aios.cli.app import app

        registered = app.registered_commands
        # CommandInfo objects have .callback (the function) and .name (optional override)
        names = [c.callback.__name__ for c in registered]
        assert "install" in names

    def test_install_command_options(self) -> None:
        """Install command should have the right options."""
        from aios.cli.app import app

        # Get the install command by its callback function
        install_cmd = next(
            (c for c in app.registered_commands if c.callback.__name__ == "install"),
            None,
        )
        assert install_cmd is not None, "install command not found"
        # Check parameters via callback annotations
        import inspect

        sig = inspect.signature(install_cmd.callback)
        param_names = list(sig.parameters.keys())
        assert "dry_run" in param_names
        assert "disk" in param_names
        assert "hostname" in param_names
        assert "username" in param_names
