"""Unit tests for aios.distribution.iso_builder — ISOBuilder and ISOConfig.

Uses mocked subprocess calls and filesystem fixtures.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from aios.distribution.iso_builder import ISOBuilder, ISOConfig

# ──────────────────────────────────────────────
# ISOConfig Tests
# ──────────────────────────────────────────────


class TestISOConfig:
    """Test the ISOConfig dataclass."""

    def test_default_config(self) -> None:
        """Default config should have sensible build settings."""
        config = ISOConfig()
        assert config.output_dir == "./dist"
        assert config.iso_name == "aios-linux"
        assert config.version == "0.1.0"
        assert config.arch == "x86_64"
        assert config.hostname == "aios"
        assert config.locale == "en_US.UTF-8"
        assert config.enable_aios_service is True
        assert config.default_shell == "/bin/bash"

    def test_default_packages(self) -> None:
        """Default package lists should be populated."""
        config = ISOConfig()
        assert "base" in config.base_packages
        assert "python" in config.aios_packages
        assert "alacritty" in config.desktop_packages
        assert "tmux" in config.desktop_packages

    def test_custom_config(self) -> None:
        """Custom values should be preserved."""
        config = ISOConfig(
            output_dir="/tmp/aios-build",
            iso_name="custom-aios",
            version="0.2.0",
            arch="aarch64",
            hostname="custom-box",
            locale="de_DE.UTF-8",
            enable_aios_service=False,
        )
        assert config.output_dir == "/tmp/aios-build"
        assert config.iso_name == "custom-aios"
        assert config.version == "0.2.0"
        assert config.arch == "aarch64"
        assert config.enable_aios_service is False

    def test_custom_packages(self) -> None:
        """Custom package lists should replace defaults."""
        config = ISOConfig(
            base_packages=["base", "linux"],
            aios_packages=["python-aios"],
            desktop_packages=["i3"],
        )
        assert config.base_packages == ["base", "linux"]
        assert config.aios_packages == ["python-aios"]
        assert config.desktop_packages == ["i3"]


# ──────────────────────────────────────────────
# ISOBuilder Tests
# ──────────────────────────────────────────────


class TestISOBuilderInit:
    """Test ISOBuilder initialization."""

    def test_default_init(self) -> None:
        """Builder should initialize with default config."""
        builder = ISOBuilder()
        assert builder._config.iso_name == "aios-linux"
        assert builder._config.version == "0.1.0"
        assert builder._work_dir is None

    def test_custom_init(self) -> None:
        """Builder should accept custom config."""
        config = ISOConfig(iso_name="test-iso", version="1.0.0")
        builder = ISOBuilder(config)
        assert builder._config.iso_name == "test-iso"
        assert builder._config.version == "1.0.0"


class TestCheckPrerequisites:
    """Test prerequisite checking."""

    @patch("aios.distribution.iso_builder.shutil.which")
    def test_all_tools_found(self, mock_which: MagicMock) -> None:
        """When all tools exist, checks should all be True."""
        mock_which.return_value = "/usr/bin/mkarchiso"
        builder = ISOBuilder()
        checks = builder.check_prerequisites()
        assert all(checks.values())
        assert checks["mkarchiso"] is True
        assert checks["pacman"] is True
        assert checks["archiso"] is True

    @patch("aios.distribution.iso_builder.shutil.which")
    def test_missing_tools(self, mock_which: MagicMock) -> None:
        """When mkarchiso is missing, its check should be False."""

        def which_side_effect(cmd: str) -> str | None:
            if cmd == "mkarchiso":
                return None
            return f"/usr/bin/{cmd}"

        mock_which.side_effect = which_side_effect
        builder = ISOBuilder()
        checks = builder.check_prerequisites()
        assert checks["mkarchiso"] is False
        assert checks["pacman"] is True
        assert checks["archiso"] is True


class TestBuildISOFailures:
    """Test build_iso error paths."""

    @patch("aios.distribution.iso_builder.shutil.which")
    def test_build_fails_missing_prerequisites(self, mock_which: MagicMock) -> None:
        """Build should fail immediately if tools are missing."""
        mock_which.return_value = None
        builder = ISOBuilder()
        result = builder.build_iso()
        assert result["success"] is False
        assert "Missing required tools" in result["error"]
        assert "mkarchiso" in result["missing_tools"]

    @patch("aios.distribution.iso_builder.ISOBuilder.check_prerequisites")
    @patch("aios.distribution.iso_builder.subprocess.run")
    def test_build_mkarchiso_fails(self, mock_run: MagicMock, mock_check: MagicMock) -> None:
        """Build should report mkarchiso failure."""
        mock_check.return_value = {"mkarchiso": True, "pacman": True, "archiso": True}
        mock_run.return_value = subprocess.CompletedProcess(
            args=["sudo", "mkarchiso"],
            returncode=1,
            stdout="",
            stderr="some error",
        )

        builder = ISOBuilder()
        result = builder.build_iso()
        assert result["success"] is False
        assert "mkarchiso failed" in result["error"]

    @patch("aios.distribution.iso_builder.ISOBuilder.check_prerequisites")
    @patch("aios.distribution.iso_builder.subprocess.run")
    def test_build_mkarchiso_timeout(self, mock_run: MagicMock, mock_check: MagicMock) -> None:
        """Build should catch subprocess timeout."""
        mock_check.return_value = {"mkarchiso": True, "pacman": True, "archiso": True}
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="mkarchiso", timeout=3600)

        builder = ISOBuilder()
        result = builder.build_iso()
        assert result["success"] is False
        assert "timed out" in result["error"]

    @patch("aios.distribution.iso_builder.ISOBuilder.check_prerequisites")
    @patch("aios.distribution.iso_builder.subprocess.run")
    def test_build_mkarchiso_not_found(self, mock_run: MagicMock, mock_check: MagicMock) -> None:
        """Build should catch mkarchiso not found."""
        mock_check.return_value = {"mkarchiso": True, "pacman": True, "archiso": True}
        mock_run.side_effect = FileNotFoundError()

        builder = ISOBuilder()
        result = builder.build_iso()
        assert result["success"] is False
        assert "mkarchiso not found" in result["error"]


class TestBuildISOSuccess:
    """Test successful ISO build paths."""

    @patch("aios.distribution.iso_builder.ISOBuilder.check_prerequisites")
    @patch("aios.distribution.iso_builder.ISOBuilder._run_mkarchiso")
    def test_build_iso_success(
        self,
        mock_run_mkarchiso: MagicMock,
        mock_check: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Successful build should return ISO path and size."""
        mock_check.return_value = {"mkarchiso": True, "pacman": True, "archiso": True}
        iso_path = str(tmp_path / "dist" / "aios-linux-0.1.0.iso")
        mock_run_mkarchiso.return_value = {
            "success": True,
            "iso_path": iso_path,
            "size_mb": 500.0,
            "output": "ISO build complete",
        }

        config = ISOConfig(output_dir=str(tmp_path / "dist"))
        builder = ISOBuilder(config)
        result = builder.build_iso()

        assert result["success"] is True
        assert iso_path in result.get("iso_path", "")
        assert result.get("size_mb", 0) == 500.0
        assert "ISO build complete" in result.get("output", "")


class TestGenerateBuildScript:
    """Test the build script generator."""

    def test_script_contains_version(self) -> None:
        """Build script should reference the config version."""
        config = ISOConfig(version="2.0.0")
        builder = ISOBuilder(config)
        script = builder.generate_build_script()
        assert 'VERSION="2.0.0"' in script
        assert "mkarchiso" in script
        assert "#!/bin/bash" in script

    def test_script_contains_iso_name(self) -> None:
        """Build script should reference the ISO name."""
        config = ISOConfig(iso_name="my-aios")
        builder = ISOBuilder(config)
        script = builder.generate_build_script()
        assert 'ISO_NAME="my-aios"' in script


class TestCreateISOProfile:
    """Test ISO profile generation (filesystem operations)."""

    def test_profile_creates_directories(self, tmp_path: Path) -> None:
        """Profile creation should create all required directories."""
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)

        expected_dirs = [
            "airootfs/etc/systemd/system",
            "airootfs/usr/local/bin",
            "airootfs/usr/share/aios",
            "efiboot/loader/entries",
            "syslinux",
        ]
        for d in expected_dirs:
            assert (tmp_path / d).exists(), f"Missing directory: {d}"

    def test_profile_writes_pacman_conf(self, tmp_path: Path) -> None:
        """Profile should include pacman.conf with correct arch."""
        config = ISOConfig(arch="aarch64")
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        conf_path = tmp_path / "pacman.conf"
        assert conf_path.exists()
        content = conf_path.read_text()
        assert "Architecture = aarch64" in content
        assert "[core]" in content
        assert "[extra]" in content

    def test_profile_writes_packages(self, tmp_path: Path) -> None:
        """Profile should include packages.x86_64 with all packages."""
        config = ISOConfig(
            base_packages=["base", "linux"],
            aios_packages=["python-aios"],
            desktop_packages=["tmux"],
        )
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        pkg_path = tmp_path / "packages.x86_64"
        assert pkg_path.exists()
        content = pkg_path.read_text()
        assert "base" in content
        assert "linux" in content
        assert "python-aios" in content
        assert "tmux" in content

    def test_profile_writes_aios_service(self, tmp_path: Path) -> None:
        """When enabled, profile should include systemd service file."""
        config = ISOConfig(enable_aios_service=True)
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        service_path = tmp_path / "airootfs" / "etc" / "systemd" / "system" / "aios.service"
        assert service_path.exists()
        content = service_path.read_text()
        assert "AIOS" in content
        assert "ExecStart=/usr/local/bin/aios-tui" in content
        assert "WantedBy=multi-user.target" in content

    def test_profile_skips_service_when_disabled(self, tmp_path: Path) -> None:
        """When disabled, profile should NOT include systemd service."""
        config = ISOConfig(enable_aios_service=False)
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        service_path = tmp_path / "airootfs" / "etc" / "systemd" / "system" / "aios.service"
        assert not service_path.exists()

    def test_profile_writes_profiledef(self, tmp_path: Path) -> None:
        """Profile should include profiledef.sh with correct values."""
        config = ISOConfig(iso_name="custom-iso", version="1.5.0")
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        profiledef_path = tmp_path / "profiledef.sh"
        assert profiledef_path.exists()
        content = profiledef_path.read_text()
        assert 'iso_name="custom-iso"' in content
        assert 'iso_version="1.5.0"' in content
        assert "bios.syslinux.mbr" in content
        assert "uefi-x64.systemd-boot.esp" in content

    def test_profile_writes_bootstrap(self, tmp_path: Path) -> None:
        """Profile should include bootstrap script with executable permissions."""
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)

        script_path = tmp_path / "airootfs" / "usr" / "local" / "bin" / "aios-bootstrap.sh"
        assert script_path.exists()
        content = script_path.read_text()
        assert "First Boot" in content
        assert "pip install" in content
        assert "systemctl enable" in content

        # Check permissions
        assert os.access(script_path, os.X_OK), "Bootstrap script should be executable"

    def test_profile_all_files_generated(self, tmp_path: Path) -> None:
        """Verify all expected profile files are created."""
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)

        expected_files = [
            "pacman.conf",
            "packages.x86_64",
            "profiledef.sh",
            "airootfs/usr/local/bin/aios-bootstrap.sh",
            "airootfs/etc/systemd/system/aios.service",
        ]
        for f in expected_files:
            assert (tmp_path / f).exists(), f"Missing file: {f}"
