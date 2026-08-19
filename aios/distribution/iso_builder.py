"""Arch Linux ISO Builder — Build a bootable Arch Linux ISO with AIOS pre-installed.

This module provides tooling to create a custom Arch Linux-based distribution
with AIOS as the default operating layer. It wraps `archiso` and provides
configuration for a pre-configured AIOS desktop experience.

Usage (on Arch Linux build machine):
    from aios.distribution.iso_builder import ISOBuilder, ISOConfig
    builder = ISOBuilder()
    builder.build_iso()  # Produces aios-linux-{version}.iso
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ISOConfig:
    """Configuration for building the AIOS Arch Linux ISO."""

    # Build settings
    output_dir: str = "./dist"
    iso_name: str = "aios-linux"
    version: str = "0.1.0"
    arch: str = "x86_64"
    build_id: str = field(default_factory=lambda: datetime.now(UTC).strftime("%Y%m%d-%H%M%S"))

    # System configuration
    hostname: str = "aios"
    locale: str = "en_US.UTF-8"
    timezone: str = "UTC"
    keyboard_layout: str = "us"

    # Kernel command-line parameters
    kernel_params: list[str] = field(
        default_factory=lambda: [
            "quiet",
            "splash",
            "acpi_osi=Linux",
            "i915.fastboot=1",
            "radeon.cik_support=0",
            "amdgpu.cik_support=1",
        ]
    )

    # Packages to include
    base_packages: list[str] = field(
        default_factory=lambda: [
            "base",
            "base-devel",
            "linux",
            "linux-firmware",
            "linux-headers",
            "systemd",
            "systemd-resolvconf",
        ]
    )
    aios_packages: list[str] = field(
        default_factory=lambda: [
            "python",
            "python-pip",
            "python-typer",
            "python-rich",
            "python-pydantic",
            "python-fastapi",
            "python-uvicorn",
            "python-websockets",
            "python-textual",
            "git",
            "curl",
            "wget",
            "openssh",
        ]
    )
    desktop_packages: list[str] = field(
        default_factory=lambda: [
            "alacritty",
            "tmux",
            "neovim",
            "htop",
            "networkmanager",
            "wpa_supplicant",
            # AIOS Desktop dependencies
            "rust",  # For building the desktop shell
            "cargo",
            "libglvnd",  # GL/Vulkan loader
            "vulkan-icd-loader",
            "libxkbcommon",  # Input handling
            "wayland",  # Wayland protocols
            "egl-wayland",  # EGL on Wayland
        ]
    )
    firmware_packages: list[str] = field(
        default_factory=lambda: [
            "intel-ucode",
            "amd-ucode",
            "mesa",
            "vulkan-intel",
            "vulkan-radeon",
            "libva-intel-driver",
            "pipewire",
            "pipewire-pulse",
            "wireplumber",
        ]
    )

    # AIOS-specific
    aios_source: str = "https://github.com/aios/aios.git"
    aios_branch: str = "main"
    enable_aios_service: bool = True
    auto_start_aios: bool = True
    # Desktop shell configuration
    enable_desktop_shell: bool = True
    desktop_shell_service: bool = True
    target_frame_rate: int = 120

    # Pre-installed AIOS plugins (installed from source or wheel)
    preinstalled_plugins: list[str] = field(
        default_factory=lambda: [
            "aios.plugins.monitor",
            "aios.plugins.sandbox",
            "aios.desktop",
        ]
    )

    # Custom rootfs hooks (shell scripts run inside chroot before bootstrapping)
    custom_rootfs_hooks: list[str] = field(default_factory=list)

    # ISO customization
    boot_splash: str = ""
    wallpaper: str = ""
    default_shell: str = "/bin/bash"
    custom_repo_url: str = ""

    # Kernel boot device
    root_device: str = "/dev/sda2"

    # Release metadata
    release_notes: str = ""
    maintainer: str = "AIOS Contributors"
    home_url: str = "https://aios.org"


class ISOBuilder:
    """Builds a bootable Arch Linux ISO with AIOS pre-installed.

    Requires `archiso` to be installed on the build machine.
    Designed to run on an Arch Linux system dedicated to ISO generation.
    """

    REQUIRED_TOOLS = ["mkarchiso", "pacman", "archiso"]

    def __init__(self, config: ISOConfig | None = None) -> None:
        self._config = config or ISOConfig()
        self._work_dir: str | None = None

    # ─── Public API ───────────────────────────────────────

    def check_prerequisites(self) -> dict[str, bool]:
        """Check if all required tools are available on the build system."""
        checks: dict[str, bool] = {}
        for tool in self.REQUIRED_TOOLS:
            checks[tool] = shutil.which(tool) is not None
        return checks

    def build_iso(self) -> dict[str, Any]:
        """Build the AIOS Arch Linux ISO.

        Returns:
            Dict with build result, ISO path, and any errors.
        """
        logger.info(
            "Starting AIOS ISO build v%s (build %s)", self._config.version, self._config.build_id
        )

        # Check prerequisites
        prereqs = self.check_prerequisites()
        missing = [tool for tool, available in prereqs.items() if not available]
        if missing:
            logger.error("Missing required tools: %s", ", ".join(missing))
            return {
                "success": False,
                "error": f"Missing required tools: {', '.join(missing)}",
                "missing_tools": missing,
            }

        try:
            # Create output directory
            output_dir = Path(self._config.output_dir).resolve()
            output_dir.mkdir(parents=True, exist_ok=True)

            # Create temporary work directory
            self._work_dir = tempfile.mkdtemp(prefix="aios-iso-")
            work_path = Path(self._work_dir)

            # Build the releng profile
            profile_dir = work_path / "aios-profile"
            self._create_iso_profile(profile_dir)

            # Run mkarchiso
            iso_path = output_dir / f"{self._config.iso_name}-{self._config.version}.iso"
            result = self._run_mkarchiso(profile_dir, iso_path)

            if result["success"]:
                # Generate release manifest
                manifest = self._generate_release_manifest(iso_path)
                result["manifest"] = manifest

                # Save manifest to output directory
                iso_ver = f"{self._config.iso_name}-{self._config.version}"
                manifest_path = output_dir / f"{iso_ver}.manifest.json"
                manifest_path.write_text(json.dumps(manifest, indent=2))

                logger.info(
                    "ISO built successfully: %s (%.1f MB)", iso_path, result.get("size_mb", 0)
                )
            return result

        except Exception as e:
            logger.exception("ISO build failed: %s", e)
            return {"success": False, "error": str(e)}

        finally:
            self._cleanup()

    def generate_build_script(self) -> str:
        """Generate a standalone shell script to build the ISO.

        This allows building without Python — useful for CI/CD pipelines.
        """
        return f"""#!/bin/bash
# AIOS Build Script — Generated on {datetime.now(UTC).isoformat()}
set -euo pipefail

VERSION="{self._config.version}"
BUILD_ID="{self._config.build_id}"
ISO_NAME="{self._config.iso_name}"
OUTPUT_DIR="{self._config.output_dir}"

echo "==> AIOS Build v$VERSION (build $BUILD_ID)"
echo "==> Checking prerequisites..."

for cmd in mkarchiso pacman archiso; do
    if ! command -v $cmd &> /dev/null; then
        echo "ERROR: $cmd not found. Install archiso package."
        exit 1
    fi
done

echo "==> Creating ISO profile..."
PROFILE_DIR=$(mktemp -d)
# Profile creation logic in Python:
# python -c "from aios.distribution.iso_builder
# import ISOBuilder, ISOConfig; ISOBuilder().build_iso()"

echo "==> Building ISO..."
sudo mkarchiso -v -w /tmp/aios-work -o "$OUTPUT_DIR" "$PROFILE_DIR"

echo "==> Done! ISO: ${{OUTPUT_DIR}}/${{ISO_NAME}}-${{VERSION}}.iso"
"""

    def generate_release_manifest(self) -> dict[str, Any]:
        """Generate a release manifest for the current configuration.

        Useful for CI/CD to produce version metadata before building.
        """
        return self._generate_release_manifest(None)

    # ─── Internal Methods ────────────────────────────────

    def _create_iso_profile(self, profile_dir: Path) -> None:
        """Create the archiso profile directory structure."""
        # Create required directories
        dirs = [
            "airootfs/etc/systemd/system",
            "airootfs/usr/local/bin",
            "airootfs/usr/share/aios",
            "airootfs/usr/share/aios/plugins",
            "airootfs/etc/default",
            "efiboot/loader/entries",
            "syslinux",
        ]
        for d in dirs:
            (profile_dir / d).mkdir(parents=True, exist_ok=True)

        # Generate pacman.conf
        self._write_pacman_conf(profile_dir)

        # Generate packages list
        self._write_packages(profile_dir)

        # Generate systemd services
        if self._config.enable_aios_service:
            self._write_aios_service(profile_dir)

        # Generate profiledef.sh
        self._write_profiledef(profile_dir)

        # Generate kernel cmdline
        self._write_kernel_cmdline(profile_dir)

        # Generate custom scripts
        self._write_aios_bootstrap(profile_dir)

        # Write plugin manifests
        self._write_plugin_manifests(profile_dir)

        # Write version metadata
        self._write_version_metadata(profile_dir)

    def _write_pacman_conf(self, profile_dir: Path) -> None:
        """Generate pacman configuration for the ISO."""
        aios_repo = ""
        if self._config.custom_repo_url:
            aios_repo = f"""
# AIOS Package Repository
[aios]
Server = {self._config.custom_repo_url}/$arch
SigLevel = Optional TrustAll
"""
        conf = f"""# AIOS Pacman Configuration — generated for {self._config.iso_name}"
            "v{self._config.version}
[options]
Architecture = {self._config.arch}
SigLevel = Required DatabaseOptional
LocalFileSigLevel = Optional

[core]
Include = /etc/pacman.d/mirrorlist

[extra]
Include = /etc/pacman.d/mirrorlist

[community]
Include = /etc/pacman.d/mirrorlist

[multilib]
Include = /etc/pacman.d/mirrorlist
{aios_repo}
"""
        (profile_dir / "pacman.conf").write_text(conf)

    def _write_packages(self, profile_dir: Path) -> None:
        """Generate the package list for the ISO."""
        all_packages = (
            self._config.base_packages
            + self._config.aios_packages
            + self._config.desktop_packages
            + self._config.firmware_packages
        )
        # Deduplicate while preserving order
        seen: set[str] = set()
        unique_packages: list[str] = []
        for pkg in all_packages:
            if pkg not in seen:
                seen.add(pkg)
                unique_packages.append(pkg)

        (profile_dir / "packages.x86_64").write_text("\n".join(unique_packages) + "\n")

    def _write_aios_service(self, profile_dir: Path) -> None:
        """Generate systemd service file for AIOS auto-start."""
        service = """[Unit]
Description=AIOS — Artificial Intelligence Operating System
Documentation=https://aios.org
After=network.target multi-user.target
Wants=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/aios-tui
Restart=on-failure
RestartSec=5
User=aios
Environment=AIOS_AUTO_START=1
Environment=AIOS_LOG_LEVEL=info

[Install]
WantedBy=multi-user.target
"""
        service_path = profile_dir / "airootfs" / "etc" / "systemd" / "system" / "aios.service"
        service_path.write_text(service)

    def _write_profiledef(self, profile_dir: Path) -> None:
        """Generate profiledef.sh for archiso."""
        profiledef = f"""#!/bin/bash
# AIOS Profile Definition — generated for {self._config.iso_name} v{self._config.version}
iso_name="{self._config.iso_name}"
iso_label="AIOS_{self._config.version}"
iso_publisher="{self._config.maintainer}"
iso_application="AIOS — Artificial Intelligence Operating System"
iso_version="{self._config.version}"
install_dir="arch"
buildmodes=('iso')
bootmodes=('bios.syslinux.mbr' 'bios.syslinux.eltorito'
           'uefi-ia32.systemd-boot.esp' 'uefi-x64.systemd-boot.esp'
           'uefi-ia32.systemd-boot.eltorito' 'uefi-x64.systemd-boot.eltorito')
arch="{self._config.arch}"
pacman_conf="pacman.conf"
airootfs_image_type="erofs"
airootfs_image_tool_options=('-zlzo' '-CH' 'erofs')
file_permissions=(
  ["/etc/shadow"]="0:0:400"
  ["/usr/local/bin/aios-bootstrap.sh"]="0:0:755"
)
"""
        (profile_dir / "profiledef.sh").write_text(profiledef)

    def _write_kernel_cmdline(self, profile_dir: Path) -> None:
        """Generate kernel command-line parameters for the ISO."""
        params = " ".join(self._config.kernel_params)
        cmdline = f"root={self._config.root_device} rw {params}"
        (profile_dir / "efiboot" / "loader" / "entries" / "aios.conf").write_text(
            f"title   AIOS v{self._config.version}\n"
            f"linux   /vmlinuz-linux\n"
            f"initrd  /intel-ucode.img\n"
            f"initrd  /initramfs-linux.img\n"
            f"options {cmdline}\n"
        )
        # Also write syslinux config
        (profile_dir / "syslinux" / "syslinux.cfg").write_text(
            f"DEFAULT aios\n"
            f"LABEL aios\n"
            f"  LINUX ../vmlinuz-linux\n"
            f"  INITRD ../intel-ucode.img,../initramfs-linux.img\n"
            f"  APPEND {cmdline}\n"
        )

    def _write_aios_bootstrap(self, profile_dir: Path) -> None:
        """Generate bootstrap script that runs on first boot."""
        plugins_install = ""
        for plugin in self._config.preinstalled_plugins:
            plugins_install += f"pip install {plugin.replace('.', '-')}\\n"
        custom_hooks = ""
        for hook in self._config.custom_rootfs_hooks:
            custom_hooks += f"# Custom hook\\n{hook}\\n"

        bootstrap = f"""#!/bin/bash
# AIOS First-Boot Bootstrap — generated for {self._config.iso_name} v{self._config.version}
set -euo pipefail

echo "=========================================="
echo "  Welcome to AIOS v{self._config.version}  "
echo "  First Boot Setup                        "
echo "=========================================="

# Set system configuration
echo "==> Configuring system..."
hostnamectl hostname "{self._config.hostname}"
localectl set-locale LANG={self._config.locale}
timedatectl set-timezone {self._config.timezone}
loadkeys {self._config.keyboard_layout}

# Install AIOS from source
echo "==> Installing AIOS..."
if command -v pacman &> /dev/null && pacman -Qi aios &> /dev/null; then
    echo "AIOS package found, skipping source install."
else
    git clone --branch {self._config.aios_branch} {self._config.aios_source} /opt/aios
    cd /opt/aios
    pip install -e .
fi

# Install pre-configured plugins
echo "==> Installing AIOS plugins..."
{plugins_install}

# Create AIOS user
AIOS_USER="${{AIOS_USER:-aios}}"
echo "==> Creating user '$AIOS_USER'..."
useradd -m -G wheel -s {self._config.default_shell} "$AIOS_USER"
if [ "${{AIOS_SUDO_NOPASSWD:-true}}" = "true" ]; then
    echo "$AIOS_USER ALL=(ALL:ALL) NOPASSWD: ALL" >> /etc/sudoers.d/aios
else
    echo "$AIOS_USER ALL=(ALL:ALL) ALL" >> /etc/sudoers.d/aios
fi

# Run custom rootfs hooks
echo "==> Running custom setup hooks..."
{custom_hooks}

# Configure networking
echo "==> Configuring networking..."
systemctl enable NetworkManager
systemctl enable systemd-resolved

# Enable AIOS service
echo "==> Enabling AIOS service..."
systemctl enable aios
if [ "${{AIOS_AUTO_START:-true}}" = "true" ]; then
    systemctl start aios
fi

# Create default configuration
echo "==> Creating default AIOS configuration..."
mkdir -p /home/$AIOS_USER/.aios
cat > /home/$AIOS_USER/.aios/config.yaml << 'CONFIG_EOF'
project_name: "aios-default"
logging:
  level: info
  json_format: true
memory:
  enabled: true
  session:
    capacity: 500
workflow:
  enabled: true
  max_concurrent_tasks: 5
events:
  enabled: true
  max_history: 10000
cloud:
  enabled: false
CONFIG_EOF

chown -R $AIOS_USER:aios /home/$AIOS_USER/.aios

echo "=========================================="
echo "  AIOS v{self._config.version} Setup Complete!  "
echo "  Login as '$AIOS_USER' to get started.    "
echo "=========================================="
"""
        script_path = profile_dir / "airootfs" / "usr" / "local" / "bin" / "aios-bootstrap.sh"
        script_path.write_text(bootstrap)
        script_path.chmod(0o755)

    def _write_plugin_manifests(self, profile_dir: Path) -> None:
        """Write plugin manifest files to the ISO profile."""
        plugins_dir = profile_dir / "airootfs" / "usr" / "share" / "aios" / "plugins"
        for plugin in self._config.preinstalled_plugins:
            manifest = {
                "name": plugin,
                "version": self._config.version,
                "enabled": True,
                "auto_load": True,
            }
            manifest_path = plugins_dir / f"{plugin}.json"
            manifest_path.write_text(json.dumps(manifest, indent=2))

    def _write_version_metadata(self, profile_dir: Path) -> None:
        """Write AIOS version metadata to the ISO profile."""
        metadata = {
            "distro_name": self._config.iso_name,
            "version": self._config.version,
            "build_id": self._config.build_id,
            "build_date": datetime.now(UTC).isoformat(),
            "arch": self._config.arch,
            "maintainer": self._config.maintainer,
            "home_url": self._config.home_url,
            "kernel_params": self._config.kernel_params,
            "root_device": self._config.root_device,
            "preinstalled_plugins": self._config.preinstalled_plugins,
        }
        metadata_path = profile_dir / "airootfs" / "usr" / "share" / "aios" / "release.json"
        metadata_path.write_text(json.dumps(metadata, indent=2))

    def _run_mkarchiso(self, profile_dir: Path, iso_path: Path) -> dict[str, Any]:
        """Execute the mkarchiso command to build the ISO."""
        try:
            work_dir = Path(self._work_dir) / "build" if self._work_dir else "/tmp/aios-work"
            result = subprocess.run(
                [
                    "sudo",
                    "mkarchiso",
                    "-v",
                    "-w",
                    str(work_dir),
                    "-o",
                    str(iso_path.parent),
                    str(profile_dir),
                ],
                capture_output=True,
                text=True,
                timeout=3600,  # 1 hour max
            )

            if result.returncode == 0 and iso_path.exists():
                return {
                    "success": True,
                    "iso_path": str(iso_path),
                    "size_mb": round(iso_path.stat().st_size / (1024 * 1024), 1),
                    "output": result.stdout,
                    "build_id": self._config.build_id,
                }

            return {
                "success": False,
                "error": f"mkarchiso failed (rc={result.returncode})",
                "output": result.stdout[-2000:],
                "stderr": result.stderr[-2000:],
            }

        except subprocess.TimeoutExpired:
            logger.error("ISO build timed out after 1 hour")
            return {"success": False, "error": "ISO build timed out after 1 hour"}
        except FileNotFoundError:
            logger.error("mkarchiso not found. Install archiso: sudo pacman -S archiso")
            return {
                "success": False,
                "error": "mkarchiso not found. Install archiso: sudo pacman -S archiso",
            }

    def _generate_release_manifest(self, iso_path: Path | None) -> dict[str, Any]:
        """Generate a release manifest with build metadata."""
        sha256_hash = ""
        size_bytes = 0
        if iso_path and iso_path.exists():
            size_bytes = iso_path.stat().st_size
            sha256_hash = hashlib.sha256(iso_path.read_bytes()).hexdigest()

        return {
            "distro_name": self._config.iso_name,
            "version": self._config.version,
            "build_id": self._config.build_id,
            "build_date": datetime.now(UTC).isoformat(),
            "arch": self._config.arch,
            "maintainer": self._config.maintainer,
            "home_url": self._config.home_url,
            "release_notes": self._config.release_notes,
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024 * 1024), 1) if size_bytes else 0,
            "sha256": sha256_hash,
            "packages": {
                "base": len(self._config.base_packages),
                "aios": len(self._config.aios_packages),
                "desktop": len(self._config.desktop_packages),
                "firmware": len(self._config.firmware_packages),
                "total": len(self._config.base_packages)
                + len(self._config.aios_packages)
                + len(self._config.desktop_packages)
                + len(self._config.firmware_packages),
            },
            "kernel_params": self._config.kernel_params,
            "root_device": self._config.root_device,
            "preinstalled_plugins": self._config.preinstalled_plugins,
        }

    def _cleanup(self) -> None:
        """Clean up temporary build files."""
        if self._work_dir and Path(self._work_dir).exists():
            try:
                shutil.rmtree(self._work_dir)
            except OSError as e:
                logger.warning("Failed to clean up build directory %s: %s", self._work_dir, e)
