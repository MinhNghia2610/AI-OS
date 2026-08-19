"""Unit tests for aios.distribution.iso_builder — enhanced ISOBuilder features.

Tests the new: kernel params, plugin support, version metadata, release manifest,
firmware packages, custom rootfs hooks.
"""

from __future__ import annotations

import json
from pathlib import Path

from aios.distribution.iso_builder import ISOBuilder, ISOConfig

# ──────────────────────────────────────────────
# Enhanced ISOConfig Tests
# ──────────────────────────────────────────────


class TestEnhancedISOConfig:
    """Test new ISOConfig fields."""

    def test_kernel_params_default(self) -> None:
        config = ISOConfig()
        assert "quiet" in config.kernel_params
        assert "splash" in config.kernel_params
        assert "acpi_osi=Linux" in config.kernel_params
        assert "i915.fastboot=1" in config.kernel_params

    def test_kernel_params_custom(self) -> None:
        config = ISOConfig(kernel_params=["quiet", "nomodeset"])
        assert config.kernel_params == ["quiet", "nomodeset"]

    def test_firmware_packages_default(self) -> None:
        config = ISOConfig()
        assert "intel-ucode" in config.firmware_packages
        assert "amd-ucode" in config.firmware_packages
        assert "mesa" in config.firmware_packages

    def test_preinstalled_plugins_default(self) -> None:
        config = ISOConfig()
        assert "aios.plugins.monitor" in config.preinstalled_plugins
        assert "aios.plugins.sandbox" in config.preinstalled_plugins

    def test_preinstalled_plugins_custom(self) -> None:
        config = ISOConfig(preinstalled_plugins=["aios.plugins.custom"])
        assert config.preinstalled_plugins == ["aios.plugins.custom"]

    def test_build_id_generated(self) -> None:
        config = ISOConfig()
        assert config.build_id is not None
        assert len(config.build_id) > 0

    def test_release_notes(self) -> None:
        config = ISOConfig(release_notes="Initial release with AIOS v0.1.0")
        assert "Initial release" in config.release_notes

    def test_custom_rootfs_hooks(self) -> None:
        config = ISOConfig(custom_rootfs_hooks=["echo 'custom hook'"])
        assert len(config.custom_rootfs_hooks) == 1

    def test_home_url(self) -> None:
        config = ISOConfig(home_url="https://custom.aios.org")
        assert config.home_url == "https://custom.aios.org"

    def test_root_device_default(self) -> None:
        config = ISOConfig()
        assert config.root_device == "/dev/sda2"

    def test_root_device_custom(self) -> None:
        config = ISOConfig(root_device="/dev/nvme0n1p2")
        assert config.root_device == "/dev/nvme0n1p2"


# ──────────────────────────────────────────────
# Enhanced ISOBuilder Tests
# ──────────────────────────────────────────────


class TestKernelCmdline:
    """Test kernel command-line generation."""

    def test_kernel_cmdline_written(self, tmp_path: Path) -> None:
        config = ISOConfig(kernel_params=["quiet", "nomodeset"])
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        efiboot_conf = tmp_path / "efiboot" / "loader" / "entries" / "aios.conf"
        assert efiboot_conf.exists()
        content = efiboot_conf.read_text()
        assert "quiet" in content
        assert "nomodeset" in content
        assert "root=/dev/sda2 rw" in content

    def test_syslinux_cfg_written(self, tmp_path: Path) -> None:
        config = ISOConfig(kernel_params=["quiet"])
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        syslinux_cfg = tmp_path / "syslinux" / "syslinux.cfg"
        assert syslinux_cfg.exists()
        content = syslinux_cfg.read_text()
        assert "quiet" in content
        assert "APPEND" in content


class TestPluginManifests:
    """Test pre-installed plugin manifest generation."""

    def test_plugin_manifest_written(self, tmp_path: Path) -> None:
        config = ISOConfig(preinstalled_plugins=["aios.plugins.monitor"])
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        manifest_path = (
            tmp_path
            / "airootfs"
            / "usr"
            / "share"
            / "aios"
            / "plugins"
            / "aios.plugins.monitor.json"
        )
        assert manifest_path.exists()
        manifest = json.loads(manifest_path.read_text())
        assert manifest["name"] == "aios.plugins.monitor"
        assert manifest["version"] == "0.1.0"
        assert manifest["enabled"] is True
        assert manifest["auto_load"] is True

    def test_multiple_plugin_manifests(self, tmp_path: Path) -> None:
        config = ISOConfig(preinstalled_plugins=["p1", "p2"])
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        plugins_dir = tmp_path / "airootfs" / "usr" / "share" / "aios" / "plugins"
        files = list(plugins_dir.glob("*.json"))
        assert len(files) == 2


class TestVersionMetadata:
    """Test release metadata generation."""

    def test_version_metadata_written(self, tmp_path: Path) -> None:
        config = ISOConfig(version="1.5.0", iso_name="custom-aios")
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        metadata_path = tmp_path / "airootfs" / "usr" / "share" / "aios" / "release.json"
        assert metadata_path.exists()
        metadata = json.loads(metadata_path.read_text())
        assert metadata["version"] == "1.5.0"
        assert metadata["distro_name"] == "custom-aios"
        assert metadata["arch"] == "x86_64"
        assert "build_date" in metadata
        assert "kernel_params" in metadata
        assert "preinstalled_plugins" in metadata

    def test_metadata_contains_kernel_params(self, tmp_path: Path) -> None:
        config = ISOConfig(kernel_params=["quiet", "nomodeset"])
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        metadata = json.loads(
            (tmp_path / "airootfs" / "usr" / "share" / "aios" / "release.json").read_text()
        )
        assert "quiet" in metadata["kernel_params"]
        assert "nomodeset" in metadata["kernel_params"]


class TestReleaseManifest:
    """Test release manifest generation."""

    def test_manifest_without_iso(self) -> None:
        """Manifest should be generated even without a built ISO."""
        config = ISOConfig(version="2.0.0", iso_name="test-iso")
        builder = ISOBuilder(config)
        manifest = builder.generate_release_manifest()

        assert manifest["version"] == "2.0.0"
        assert manifest["distro_name"] == "test-iso"
        assert manifest["sha256"] == ""
        assert manifest["size_bytes"] == 0
        assert manifest["size_mb"] == 0
        assert "build_id" in manifest
        assert "build_date" in manifest
        assert "packages" in manifest
        assert manifest["packages"]["total"] > 0

    def test_manifest_with_iso(self, tmp_path: Path) -> None:
        """Manifest should include SHA256 and size for a built ISO."""
        iso_path = tmp_path / "test.iso"
        # Create a file large enough to register >0 MB
        iso_path.write_bytes(b"x" * 1024 * 1024)  # 1 MB

        config = ISOConfig(version="1.0.0")
        builder = ISOBuilder(config)
        manifest = builder._generate_release_manifest(iso_path)

        assert manifest["sha256"] != ""
        assert manifest["size_bytes"] == 1024 * 1024
        assert manifest["size_mb"] >= 1.0

    def test_manifest_package_counts(self) -> None:
        config = ISOConfig(
            base_packages=["base", "linux"],
            aios_packages=["python"],
            desktop_packages=["tmux"],
            firmware_packages=["intel-ucode"],
        )
        builder = ISOBuilder(config)
        manifest = builder.generate_release_manifest()

        assert manifest["packages"]["base"] == 2
        assert manifest["packages"]["aios"] == 1
        assert manifest["packages"]["desktop"] == 1
        assert manifest["packages"]["firmware"] == 1
        assert manifest["packages"]["total"] == 5

    def test_manifest_config_and_build_consistency(self) -> None:
        """The release manifest should be consistent with the ISOConfig."""
        config = ISOConfig(version="3.0.0", iso_name="test-iso", arch="aarch64")
        builder = ISOBuilder(config)
        manifest = builder.generate_release_manifest()

        assert manifest["distro_name"] == config.iso_name
        assert manifest["version"] == config.version
        assert manifest["arch"] == config.arch
        assert manifest["kernel_params"] == config.kernel_params
        assert manifest["root_device"] == config.root_device
        assert manifest["preinstalled_plugins"] == config.preinstalled_plugins


class TestFirmwarePackages:
    """Test firmware package handling."""

    def test_firmware_included_in_packages(self, tmp_path: Path) -> None:
        """Firmware packages should appear in packages.x86_64."""
        config = ISOConfig(
            firmware_packages=["intel-ucode", "amd-ucode"],
        )
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        pkg_list = (tmp_path / "packages.x86_64").read_text()
        assert "intel-ucode" in pkg_list
        assert "amd-ucode" in pkg_list

    def test_no_duplicate_packages(self, tmp_path: Path) -> None:
        """Overlapping packages across categories should be deduplicated."""
        config = ISOConfig(
            base_packages=["base", "linux"],
            aios_packages=["linux"],  # duplicate
            desktop_packages=["base"],  # duplicate
        )
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        pkg_list = (tmp_path / "packages.x86_64").read_text()
        lines = [line for line in pkg_list.split("\n") if line.strip()]
        assert lines.count("base") == 1
        assert lines.count("linux") == 1


class TestCustomRepoURL:
    """Test custom repository URL in pacman.conf."""

    def test_custom_repo_in_pacman_conf(self, tmp_path: Path) -> None:
        """Custom repo URL should appear in pacman.conf."""
        config = ISOConfig(custom_repo_url="https://my-mirror.com/aios")
        builder = ISOBuilder(config)
        builder._create_iso_profile(tmp_path)

        conf = (tmp_path / "pacman.conf").read_text()
        assert "[aios]" in conf
        assert "my-mirror.com" in conf

    def test_no_custom_repo_by_default(self, tmp_path: Path) -> None:
        """By default, no AIOS repo section should be active."""
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)

        conf = (tmp_path / "pacman.conf").read_text()
        assert "#[aios]" in conf or "[aios]" not in conf


class TestEnhancedBuildScript:
    """Test enhanced build script generation."""

    def test_script_contains_build_id(self) -> None:
        config = ISOConfig(build_id="test-build-001")
        builder = ISOBuilder(config)
        script = builder.generate_build_script()
        assert "test-build-001" in script or "BUILD_ID" in script

    def test_script_mentions_python(self) -> None:
        """Build script should reference the Python ISO builder."""
        builder = ISOBuilder()
        script = builder.generate_build_script()
        assert "ISOBuilder" in script


class TestAirootfsDirs:
    """Test that enhanced directory structure is created."""

    def test_aios_plugins_dir_created(self, tmp_path: Path) -> None:
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)
        assert (tmp_path / "airootfs" / "usr" / "share" / "aios" / "plugins").exists()

    def test_syslinux_dir_created(self, tmp_path: Path) -> None:
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)
        assert (tmp_path / "syslinux").exists()

    def test_efi_boot_entries_dir_created(self, tmp_path: Path) -> None:
        builder = ISOBuilder()
        builder._create_iso_profile(tmp_path)
        assert (tmp_path / "efiboot" / "loader" / "entries").exists()
