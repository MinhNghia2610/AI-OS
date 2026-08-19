"""AIOS Installer Engine — Backend installation logic for the AIOS Arch Linux distribution.

Handles all low-level operations: partitioning, formatting, bootstrapping,
system configuration, bootloader setup, and package management.

Designed to be driven by the Textual-based installer TUI.
All methods report progress via callbacks for real-time UI updates.
"""

from __future__ import annotations

import enum
import logging
import os
import platform
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from aios.distribution.hardware import HardwareProber, HardwareProfile

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, int], None]
"""Callback signature for progress reporting: (message, current_step, total_steps)."""


# ──────────────────────────────────────────────
# Enums & Constants
# ──────────────────────────────────────────────


class InstallPhase(enum.StrEnum):
    """Phases of the installation process."""

    WELCOME = "welcome"
    LOCALE = "locale"
    HARDWARE = "hardware"
    DISK = "disk"
    FILESYSTEM = "filesystem"
    USER = "user"
    SOFTWARE = "software"
    INSTALLING = "installing"
    FINISH = "finish"


class PartitionScheme(enum.StrEnum):
    """Disk partitioning scheme."""

    GPT = "gpt"
    MBR = "mbr"  # DOS/MBR for BIOS legacy boot


class FilesystemType(enum.StrEnum):
    """Supported filesystem types."""

    EXT4 = "ext4"
    BTRFS = "btrfs"
    XFS = "xfs"
    F2FS = "f2fs"


INSTALL_PHASE_ORDER: list[InstallPhase] = [
    InstallPhase.WELCOME,
    InstallPhase.LOCALE,
    InstallPhase.HARDWARE,
    InstallPhase.DISK,
    InstallPhase.FILESYSTEM,
    InstallPhase.USER,
    InstallPhase.SOFTWARE,
    InstallPhase.INSTALLING,
    InstallPhase.FINISH,
]


# ──────────────────────────────────────────────
# Configuration Dataclasses
# ──────────────────────────────────────────────


@dataclass
class PartitionConfig:
    """Configuration for a single partition."""

    mount_point: str
    size: str  # e.g. "512M", "100G", "+" (rest of disk)
    filesystem: FilesystemType = FilesystemType.EXT4
    is_efi: bool = False
    is_swap: bool = False
    label: str = ""


@dataclass
class InstallConfig:
    """Complete configuration for an AIOS installation."""

    # Locale
    keyboard_layout: str = "us"
    locale: str = "en_US.UTF-8"
    timezone: str = "UTC"
    timezone_region: str = ""
    timezone_city: str = ""

    # Disk
    target_disk: str = ""  # e.g. "/dev/sda", "/dev/nvme0n1"
    partition_scheme: PartitionScheme = PartitionScheme.GPT
    partitions: list[PartitionConfig] = field(
        default_factory=lambda: [
            PartitionConfig(
                mount_point="/boot",
                size="512M",
                filesystem=FilesystemType.EXT4,
                is_efi=True,
                label="EFI",
            ),
            PartitionConfig(mount_point="swap", size="4G", is_swap=True, label="SWAP"),
            PartitionConfig(
                mount_point="/", size="+", filesystem=FilesystemType.EXT4, label="ROOT"
            ),
        ]
    )
    encrypt_disk: bool = False
    encryption_password: str = ""

    # User
    hostname: str = "aios"
    username: str = "aios"
    password: str = ""
    root_password: str = ""
    auto_login: bool = True
    sudo_nopasswd: bool = True

    # Software
    base_packages: list[str] = field(
        default_factory=lambda: [
            "base",
            "base-devel",
            "linux",
            "linux-firmware",
            "linux-headers",
            "systemd",
            "openssh",
            "networkmanager",
            "wpa_supplicant",
            "wireless-tools",
            "grub",
            "efibootmgr",
            "python",
            "python-pip",
            "python-setuptools",
            "git",
            "vim",
            "sudo",
            "bash-completion",
        ]
    )
    desktop_packages: list[str] = field(
        default_factory=lambda: [
            "alacritty",
            "tmux",
            "neovim",
            "htop",
            "intel-ucode",
            "amd-ucode",
            "mesa",
            "vulkan-intel",
            "vulkan-radeon",
            "pipewire",
            "pipewire-pulse",
            "wireplumber",
            "network-manager-applet",
        ]
    )
    aios_packages: list[str] = field(
        default_factory=lambda: [
            "python-textual",
            "python-rich",
            "python-typer",
            "python-pydantic",
            "python-httpx",
            "python-websockets",
            "python-fastapi",
            "python-uvicorn",
            "python-aiofiles",
        ]
    )
    install_aios_from_aur: bool = False
    install_aios_from_pip: bool = True

    # Bootloader
    bootloader: str = "grub"  # "grub" or "systemd-boot"
    grub_target: str = "x86_64-efi"

    # Advanced
    mount_path: str = "/mnt/aios"
    mirrorlist_country: str = "US"
    dry_run: bool = False  # If True, simulate without making changes


# ──────────────────────────────────────────────
# Installer Engine
# ──────────────────────────────────────────────


class InstallerEngine:
    """Core installation engine for the AIOS Arch Linux distribution.

    Handles the entire OS installation lifecycle:
    1. Hardware detection
    2. Disk partitioning & formatting
    3. Base system bootstrap (pacstrap)
    4. System configuration (locale, timezone, hostname, users, network)
    5. AIOS package installation
    6. Bootloader installation
    7. Post-install finalization

    Designed to be driven by the Textual-based installer TUI.
    """

    REQUIRED_TOOLS = [
        "parted",
        "mkfs.ext4",
        "pacstrap",
        "genfstab",
        "arch-chroot",
    ]
    """Tools that must be available on the installation medium."""

    def __init__(self, config: InstallConfig | None = None) -> None:
        self._config = config or InstallConfig()
        self._hardware_profile: HardwareProfile | None = None
        self._log: list[tuple[str, str]] = []  # (level, message)
        self._progress_callback: ProgressCallback | None = None
        self._phase: InstallPhase = InstallPhase.WELCOME
        self._cancelled: bool = False

    # ─── Properties ────────────────────────────────

    @property
    def config(self) -> InstallConfig:
        """The current installation configuration."""
        return self._config

    @config.setter
    def config(self, value: InstallConfig) -> None:
        self._config = value

    @property
    def hardware_profile(self) -> HardwareProfile | None:
        """Detected hardware profile, if probed."""
        return self._hardware_profile

    @property
    def phase(self) -> InstallPhase:
        """Current installation phase."""
        return self._phase

    @phase.setter
    def phase(self, value: InstallPhase) -> None:
        self._phase = value

    @property
    def install_log(self) -> list[tuple[str, str]]:
        """Full installation log as (level, message) tuples."""
        return self._log

    @property
    def cancelled(self) -> bool:
        """Whether the installation was cancelled."""
        return self._cancelled

    # ─── Progress Reporting ────────────────────────

    def set_progress_callback(self, callback: ProgressCallback) -> None:
        """Set a callback for real-time progress reporting."""
        self._progress_callback = callback

    def _report_progress(self, message: str, current: int, total: int) -> None:
        """Report installation progress to the UI."""
        self._log.append((datetime.now().isoformat(), message))
        if self._progress_callback:
            self._progress_callback(message, current, total)

    def _log_info(self, message: str) -> None:
        """Log an info message."""
        logger.info(message)
        self._log.append(("INFO", message))

    def _log_error(self, message: str) -> None:
        """Log an error message."""
        logger.error(message)
        self._log.append(("ERROR", message))

    def _log_warning(self, message: str) -> None:
        """Log a warning message."""
        logger.warning(message)
        self._log.append(("WARNING", message))

    def cancel(self) -> None:
        """Cancel a running installation."""
        self._cancelled = True
        self._log_info("Installation cancelled by user.")

    # ─── Hardware Detection ────────────────────────

    def detect_hardware(self) -> HardwareProfile:
        """Detect system hardware for the installation target.

        This should be run on the target machine (live Arch ISO).
        On this (macOS dev) system, it probes the dev machine as a fallback.

        Returns:
            HardwareProfile with all detected hardware information.
        """
        self._report_progress("Detecting CPU...", 1, 5)
        self._report_progress("Detecting memory...", 2, 5)
        self._report_progress("Detecting GPU...", 3, 5)
        self._report_progress("Detecting storage...", 4, 5)
        self._report_progress("Detecting network...", 5, 5)

        prober = HardwareProber()
        self._hardware_profile = prober.probe()
        self._log_info(
            f"Hardware detected: {self._hardware_profile.cpu_model} / "
            f"{self._hardware_profile.memory_total_gb:.1f}GB RAM"
        )
        return self._hardware_profile

    def list_available_disks(self) -> list[dict[str, Any]]:
        """List available disks on the system.

        Returns:
            List of disk info dicts from the hardware profile.
        """
        if not self._hardware_profile:
            self.detect_hardware()
        return self._hardware_profile.disks if self._hardware_profile else []

    # ─── Environment Checks ────────────────────────

    def check_prerequisites(self) -> dict[str, bool]:
        """Check that all required tools are available.

        Returns:
            Dict mapping tool name to whether it's available.
        """
        checks: dict[str, bool] = {}
        for tool in self.REQUIRED_TOOLS:
            # Check base command name (strip arguments like mkfs.ext4)
            checks[tool] = shutil.which(tool) is not None
        return checks

    def check_is_live_env(self) -> bool:
        """Check if we're running in a live Arch ISO environment.

        Returns:
            True if running on Arch Linux (live ISO).
        """
        if platform.system() != "Linux":
            return False
        try:
            with open("/etc/arch-release") as f:
                return "Arch Linux" in f.read()
        except FileNotFoundError:
            return False

    def check_has_internet(self) -> bool:
        """Check if internet connectivity is available.

        Returns:
            True if we can reach a known host.
        """
        try:
            result = subprocess.run(
                ["ping", "-c", "1", "-W", "3", "archlinux.org"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    # ─── Pre-Installation Validation ───────────────

    def validate_config(self) -> list[str]:
        """Validate the installation configuration before proceeding.

        Returns:
            List of validation error messages (empty if valid).
        """
        errors: list[str] = []

        if not self._config.target_disk:
            errors.append("No target disk selected.")
        elif not Path(self._config.target_disk).exists():
            errors.append(f"Target disk {self._config.target_disk} does not exist.")

        if not self._config.hostname.strip():
            errors.append("Hostname cannot be empty.")
        if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9\-]*$", self._config.hostname):
            errors.append(
                "Hostname must start with alphanumeric and "
                "contain only letters, numbers, and "
                "hyphens."
            )

        if not self._config.username.strip():
            errors.append("Username cannot be empty.")
        if not re.match(r"^[a-z_][a-z0-9_]*$", self._config.username):
            errors.append(
                "Username must start with a lowercase"
                "letter or underscore, followed by lowercase alphanumeric."
            )

        if not self._config.password:
            errors.append("Password cannot be empty.")
        elif len(self._config.password) < 6:
            errors.append("Password must be at least 6 characters.")

        if not self._config.root_password:
            errors.append("Root password cannot be empty.")

        if self._config.encrypt_disk and not self._config.encryption_password:
            errors.append("Encryption password cannot be empty when encryption is enabled.")
        elif self._config.encrypt_disk and len(self._config.encryption_password) < 6:
            errors.append("Encryption password must be at least 6 characters.")

        return errors

    # ─── Installation Engine ───────────────────────

    def run_installation(self) -> dict[str, Any]:
        """Run the full installation process.

        This is the main entry point for the actual system installation.
        On a live Arch ISO, this partitions, formats, bootstraps, and configures.

        On non-Linux systems (development), it simulates the installation.

        Returns:
            Dict with success status, log, and any errors.
        """
        self._log = []
        self._phase = InstallPhase.INSTALLING

        # Respect pre-existing cancelled state (e.g., cancelled before calling run)
        if self._cancelled:
            self._log_info("Installation cancelled before start.")
            return {"success": False, "error": "Cancelled", "log": self._log}

        if self._config.dry_run:
            result = self._simulate_installation()
            return result

        if platform.system() != "Linux":
            self._log_warning("Not on Linux — running simulated installation.")
            return self._simulate_installation()

        try:
            result = self._do_installation()
            self._phase = InstallPhase.FINISH
            return result
        except Exception as e:
            self._log_error(f"Installation failed: {e}")
            self._phase = InstallPhase.FINISH
            return {
                "success": False,
                "error": str(e),
                "log": self._log,
            }

    def _simulate_installation(self) -> dict[str, Any]:
        """Simulate installation for development/testing on non-Linux systems.

        Returns:
            Dict with success status and simulated log.
        """
        total_steps = 12
        simulated_steps = [
            ("Checking prerequisites...", 1),
            ("Partitioning disk /dev/sda...", 2),
            ("Formatting partitions (ext4, swap)...", 3),
            ("Mounting filesystems...", 4),
            ("Bootstrapping base system (pacstrap)...", 5),
            ("Generating fstab...", 6),
            ("Setting timezone (UTC)...", 7),
            ("Setting locale (en_US.UTF-8)...", 8),
            ("Setting hostname (aios)...", 9),
            ("Setting root password...", 10),
            ("Creating user 'aios'...", 11),
            ("Installing bootloader (GRUB)...", 12),
        ]

        for msg, step in simulated_steps:
            if self._cancelled:
                self._log_info("Installation cancelled.")
                return {"success": False, "error": "Cancelled", "log": self._log}
            self._report_progress(msg, step, total_steps)
            import time

            time.sleep(0.5)

        self._log_info("Installation simulated successfully!")
        self._phase = InstallPhase.FINISH
        return {
            "success": True,
            "mode": "simulated",
            "log": self._log,
            "config": {
                "target_disk": self._config.target_disk or "/dev/sda",
                "hostname": self._config.hostname,
                "username": self._config.username,
                "locale": self._config.locale,
            },
        }

    def _do_installation(self) -> dict[str, Any]:
        """Execute the actual installation on a live Arch ISO.

        All steps run with subprocess calls to system tools.
        """
        total_steps = 14
        mount = self._config.mount_path

        # Step 1: Check prerequisites
        self._report_progress("Checking installation prerequisites...", 1, total_steps)
        prereqs = self.check_prerequisites()
        missing = [t for t, a in prereqs.items() if not a]
        if missing:
            err = f"Missing required tools: {', '.join(missing)}"
            self._log_error(err)
            return {"success": False, "error": err}

        # Step 2: Check internet connectivity
        self._report_progress("Checking internet connectivity...", 2, total_steps)
        if not self.check_has_internet():
            self._log_warning("No internet detected — package installation may fail.")
        else:
            self._log_info("Internet connectivity confirmed.")

        # Step 3: Partition the target disk
        self._report_progress(f"Partitioning {self._config.target_disk}...", 3, total_steps)
        self._partition_disk()

        # Step 4: Format partitions
        self._report_progress("Formatting partitions...", 4, total_steps)
        self._format_partitions()

        # Step 5: Setup encryption (if enabled)
        if self._config.encrypt_disk:
            self._report_progress("Setting up LUKS encryption...", 5, total_steps)
            self._setup_encryption()

        # Step 6: Mount filesystems
        self._report_progress("Mounting filesystems...", 6, total_steps)
        self._mount_filesystems()

        # Step 7: Install base system with pacstrap
        self._report_progress("Installing base system (pacstrap)...", 7, total_steps)
        self._run_pacstrap()

        # Step 8: Generate fstab
        self._report_progress("Generating fstab...", 8, total_steps)
        self._generate_fstab()

        # Step 9: Chroot system configuration
        self._report_progress("Configuring timezone...", 9, total_steps)
        self._configure_timezone()

        self._report_progress("Setting locale...", 10, total_steps)
        self._configure_locale()

        self._report_progress("Setting hostname...", 11, total_steps)
        self._configure_hostname()

        self._report_progress("Setting passwords...", 12, total_steps)
        self._configure_users()

        # Step 10: Install AIOS
        self._report_progress("Installing AIOS packages...", 13, total_steps)
        self._install_aios()

        # Step 11: Install bootloader
        self._report_progress("Installing bootloader...", 14, total_steps)
        self._install_bootloader()

        self._log_info("AIOS installation complete!")
        return {
            "success": True,
            "mode": "live",
            "log": self._log,
            "config": {
                "target_disk": self._config.target_disk,
                "hostname": self._config.hostname,
                "username": self._config.username,
                "mount_path": mount,
            },
        }

    # ─── Disk Operations ───────────────────────────

    def _parse_size_mib(self, size_str: str) -> int | None:
        """Parse a size string to MiB.

        Args:
            size_str: Size string like "512M", "4G", "100G", "+" (rest of disk).

        Returns:
            Size in MiB, or None for "+" (rest of disk).
        """
        if size_str == "+" or size_str == "100%":
            return None
        match = re.match(r"^(\d+)([MGT]?)$", size_str.upper())
        if not match:
            return 512  # Default to 512MiB
        val = int(match.group(1))
        unit = match.group(2)
        multipliers = {"": 1, "M": 1, "G": 1024, "T": 1024 * 1024}
        return val * multipliers.get(unit, 1)

    def _partition_disk(self) -> None:
        """Partition the target disk using parted/sgdisk."""
        disk = self._config.target_disk
        if not disk:
            raise ValueError("No target disk specified for partitioning.")

        # Create partition table
        table_type = "gpt" if self._config.partition_scheme == PartitionScheme.GPT else "msdos"
        self._run_cmd(["parted", "-s", disk, "mklabel", table_type])
        self._log_info(f"Created {table_type.upper()} partition table on {disk}")

        # Create partitions with explicit start/end positions
        current_start_mib = 1  # Start after MBR/GPT headers

        for i, part in enumerate(self._config.partitions):
            if self._cancelled:
                return

            part_num = i + 1
            self._partition_path(disk, part_num)
            size_mib = self._parse_size_mib(part.size)

            if size_mib is None:
                # Rest of disk
                end_str = "100%"
            else:
                end_mib = current_start_mib + size_mib
                end_str = f"{end_mib}MiB"

            start_str = f"{current_start_mib}MiB"

            if part.is_efi:
                # EFI system partition
                self._run_cmd(
                    [
                        "parted",
                        "-s",
                        disk,
                        "mkpart",
                        "EFI",
                        "fat32",
                        start_str,
                        end_str,
                    ]
                )
                self._run_cmd(["parted", "-s", disk, "set", str(part_num), "esp", "on"])
                if self._config.partition_scheme == PartitionScheme.GPT:
                    self._run_cmd(["parted", "-s", disk, "set", str(part_num), "boot", "on"])
            elif part.is_swap:
                # Swap partition
                self._run_cmd(
                    [
                        "parted",
                        "-s",
                        disk,
                        "mkpart",
                        "primary",
                        "linux-swap",
                        start_str,
                        end_str,
                    ]
                )
            else:
                # Root or other partition with filesystem
                self._run_cmd(
                    [
                        "parted",
                        "-s",
                        disk,
                        "mkpart",
                        "primary",
                        start_str,
                        end_str,
                    ]
                )

            # Update start for next partition (if not using rest of disk)
            if size_mib is not None:
                current_start_mib = end_mib
            else:
                # If we used 100%, end is beyond measurable range
                current_start_mib += 1  # Won't be used for next iteration

            self._log_info(
                f"Created partition {part_num} at {start_str}-{end_str}: "
                f"{part.mount_point} ({part.size})"
            )

    def _format_partitions(self) -> None:
        """Format all partitions with their filesystems."""
        disk = self._config.target_disk
        for i, part in enumerate(self._config.partitions):
            if self._cancelled:
                return

            part_num = i + 1
            part_path = self._partition_path(disk, part_num)

            if part.is_efi:
                self._run_cmd(["mkfs.fat", "-F32", "-n", part.label or "EFI", part_path])
            elif part.is_swap:
                self._run_cmd(["mkswap", "-L", part.label or "SWAP", part_path])
            else:
                fs_cmd = {
                    FilesystemType.EXT4: ["mkfs.ext4"],
                    FilesystemType.BTRFS: ["mkfs.btrfs", "-f"],
                    FilesystemType.XFS: ["mkfs.xfs", "-f"],
                    FilesystemType.F2FS: ["mkfs.f2fs", "-f"],
                }.get(part.filesystem, ["mkfs.ext4"])

                label_args = ["-L", part.label] if part.label else []
                self._run_cmd(fs_cmd + label_args + [part_path])

            self._log_info(f"Formatted {part_path} as {part.filesystem.value}")

    def _setup_encryption(self) -> None:
        """Setup LUKS encryption on the root partition.

        Uses a restricted-permission temp file for the password
        to avoid exposing it to other local users.
        """
        disk = self._config.target_disk
        root_part_num = len(self._config.partitions)  # Last partition is typically root
        part_path = self._partition_path(disk, root_part_num)

        # Only encrypt if not swap and not EFI
        if not self._config.partitions[-1].is_efi and not self._config.partitions[-1].is_swap:
            # Create a restricted temp file for the password
            pw_file_obj = tempfile.NamedTemporaryFile(
                mode="w",
                prefix="aios-luks-",
                delete=False,
            )
            pw_file = pw_file_obj.name
            try:
                pw_file_obj.write(self._config.encryption_password)
                pw_file_obj.close()
                # Ensure owner-only read/write (tempfile uses umask, which may be permissive)
                os.chmod(pw_file, stat.S_IRUSR | stat.S_IWUSR)

                self._run_cmd(["cryptsetup", "luksFormat", "-q", "--key-file", pw_file, part_path])
                self._run_cmd(
                    [
                        "cryptsetup",
                        "open",
                        "--key-file",
                        pw_file,
                        part_path,
                        "cryptroot",
                    ]
                )
                self._log_info("LUKS encryption configured on root partition.")
            finally:
                if Path(pw_file).exists():
                    Path(pw_file).unlink()

    def _mount_filesystems(self) -> None:
        """Mount all filesystems to the install path."""
        mount_base = self._config.mount_path
        disk = self._config.target_disk

        Path(mount_base).mkdir(parents=True, exist_ok=True)

        for i, part in enumerate(self._config.partitions):
            if self._cancelled:
                return

            part_num = i + 1
            part_path = self._partition_path(disk, part_num)
            mount_point = (
                Path(mount_base) / part.mount_point.lstrip("/")
                if part.mount_point != "/"
                else Path(mount_base)
            )

            if part.is_swap:
                self._run_cmd(["swapon", part_path])
            else:
                mount_point.mkdir(parents=True, exist_ok=True)
                self._run_cmd(["mount", part_path, str(mount_point)])

            self._log_info(f"Mounted {part_path} at {mount_point}")

    # ─── System Installation ───────────────────────

    def _run_pacstrap(self) -> None:
        """Bootstrap the base Arch Linux system with pacstrap."""
        all_packages = (
            self._config.base_packages + self._config.desktop_packages + self._config.aios_packages
        )
        unique_packages = sorted(set(all_packages))
        self._run_cmd(["pacstrap", self._config.mount_path] + unique_packages)
        self._log_info(f"Installed {len(unique_packages)} packages via pacstrap")

    def _generate_fstab(self) -> None:
        """Generate fstab for the installed system."""
        fstab_path = Path(self._config.mount_path) / "etc" / "fstab"
        result = self._run_cmd(
            ["genfstab", "-U", self._config.mount_path],
            capture_output=True,
        )
        fstab_path.write_text(result.stdout)
        self._log_info("Generated fstab")

    def _chroot(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        """Run a command inside the chroot environment.

        Args:
            cmd: Command to run inside chroot.
            **kwargs: Additional arguments for subprocess.run.

        Returns:
            CompletedProcess result.
        """
        full_cmd = ["arch-chroot", self._config.mount_path] + cmd
        return self._run_cmd(full_cmd, **kwargs)

    def _configure_timezone(self) -> None:
        """Set the timezone in the chroot."""
        tz = self._config.timezone
        if self._config.timezone_region and self._config.timezone_city:
            tz = f"{self._config.timezone_region}/{self._config.timezone_city}"

        tz_path = Path(self._config.mount_path) / "usr" / "share" / "zoneinfo" / tz
        if tz_path.exists():
            self._chroot(["ln", "-sf", f"/usr/share/zoneinfo/{tz}", "/etc/localtime"])
            self._chroot(["hwclock", "--systohc"])
            self._log_info(f"Timezone set to {tz}")

    def _configure_locale(self) -> None:
        """Configure locale in the chroot."""
        locale_gen_path = Path(self._config.mount_path) / "etc" / "locale.gen"
        if locale_gen_path.exists():
            content = locale_gen_path.read_text()
            # Uncomment the desired locale
            content = content.replace(
                f"#{self._config.locale}",
                self._config.locale,
            )
            locale_gen_path.write_text(content)
            self._chroot(["locale-gen"])
            self._chroot(
                [
                    "bash",
                    "-c",
                    f"echo 'LANG={self._config.locale}' > /etc/locale.conf",
                ]
            )
            self._log_info(f"Locale set to {self._config.locale}")

        # Set keyboard layout
        vconsole_path = Path(self._config.mount_path) / "etc" / "vconsole.conf"
        vconsole_path.write_text(f"KEYMAP={self._config.keyboard_layout}\n")

    def _configure_hostname(self) -> None:
        """Set the hostname in the chroot."""
        hostname_path = Path(self._config.mount_path) / "etc" / "hostname"
        hostname_path.write_text(f"{self._config.hostname}\n")

        hosts_path = Path(self._config.mount_path) / "etc" / "hosts"
        hosts_path.write_text(
            f"127.0.0.1   localhost\n"
            f"::1         localhost\n"
            f"127.0.1.1   {self._config.hostname}.localdomain {self._config.hostname}\n"
        )
        self._log_info(f"Hostname set to {self._config.hostname}")

    def _configure_users(self) -> None:
        """Set passwords and create the main user.

        Uses stdin-based chpasswd to avoid exposing passwords in process listings.
        """
        # Set root password via stdin (avoid echo in cmdline)
        self._chroot_with_stdin(["chpasswd"], f"root:{self._config.root_password}\n")

        # Create user
        self._chroot(["useradd", "-m", "-G", "wheel", "-s", "/bin/bash", self._config.username])

        # Set user password via stdin (avoid echo in cmdline)
        self._chroot_with_stdin(["chpasswd"], f"{self._config.username}:{self._config.password}\n")

        # Configure sudo
        sudoers_path = Path(self._config.mount_path) / "etc" / "sudoers.d"
        sudoers_path.mkdir(parents=True, exist_ok=True)

        sudo_line = f"{self._config.username} ALL=(ALL:ALL) "
        if self._config.sudo_nopasswd:
            sudo_line += "NOPASSWD: ALL\n"
        else:
            sudo_line += "ALL\n"

        (sudoers_path / f"10-{self._config.username}").write_text(sudo_line)

        # Auto-login if enabled
        if self._config.auto_login:
            getty_path = (
                Path(self._config.mount_path)
                / "etc"
                / "systemd"
                / "system"
                / "getty@tty1.service.d"
            )
            getty_path.mkdir(parents=True, exist_ok=True)
            (getty_path / "autologin.conf").write_text(
                f"[Service]\nExecStart=\nExecStart=-/sbin/agetty "
                "-o '-p -f -- \\\\u'"
                "--noclear --autologin "
                f"{self._config.username} %I $TERM\n"
            )

        self._log_info(f"User '{self._config.username}' created with sudo access.")

    # ─── AIOS Installation ─────────────────────────

    def _install_aios(self) -> None:
        """Install AIOS packages in the chroot."""
        # Enable network manager
        self._chroot(["systemctl", "enable", "NetworkManager"])

        # Install AIOS from pip if configured
        if self._config.install_aios_from_pip:
            self._chroot(["pip", "install", "aios"])

        # Install AIOS from AUR if configured
        if self._config.install_aios_from_aur:
            # Install yay or paru for AUR access
            self._chroot(
                [
                    "bash",
                    "-c",
                    "cd /tmp && "
                    "git clone https://aur.archlinux.org/yay.git && "
                    "cd yay && makepkg -si --noconfirm",
                ]
            )
            self._chroot(["yay", "-S", "--noconfirm", "aios"])

        self._log_info("AIOS packages installed.")

    # ─── Bootloader Installation ───────────────────

    def _install_bootloader(self) -> None:
        """Install the bootloader (GRUB or systemd-boot)."""
        if self._config.bootloader == "grub":
            self._install_grub()
        elif self._config.bootloader == "systemd-boot":
            self._install_systemd_boot()

    def _install_grub(self) -> None:
        """Install GRUB bootloader."""
        # Install GRUB packages
        self._chroot(["pacman", "-S", "--noconfirm", "grub"])

        if self._config.partition_scheme == PartitionScheme.GPT:
            self._chroot(["pacman", "-S", "--noconfirm", "efibootmgr"])

        # Install GRUB
        disk = self._config.target_disk
        if self._config.partition_scheme == PartitionScheme.GPT:
            self._chroot(["grub-install", "--target=x86_64-efi", "--efi-directory=/boot", disk])
        else:
            self._chroot(["grub-install", "--target=i386-pc", disk])

        # Generate GRUB config
        self._chroot(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"])
        self._log_info("GRUB bootloader installed and configured.")

    def _install_systemd_boot(self) -> None:
        """Install systemd-boot bootloader."""
        self._chroot(["bootctl", "install"])
        self._log_info("systemd-boot bootloader installed.")

        # Create loader entry
        entries_path = Path(self._config.mount_path) / "boot" / "loader" / "entries"
        entries_path.mkdir(parents=True, exist_ok=True)

        (entries_path / "aios.conf").write_text(
            "title   AIOS Linux\n"
            "linux   /vmlinuz-linux\n"
            "initrd  /initramfs-linux.img\n"
            "options root=PARTUUID=YOUR-PARTUUID rw\n"
        )

        # Create loader.conf
        (Path(self._config.mount_path) / "boot" / "loader" / "loader.conf").write_text(
            "default aios\ntimeout 5\nconsole-mode keep\n"
        )

    # ─── Utility Methods ───────────────────────────

    def _chroot_with_stdin(self, cmd: list[str], stdin_data: str) -> None:
        """Run a chroot command with stdin input (secure password handling).

        Uses Popen with stdin pipe instead of echo+shell to avoid
        exposing passwords in process listings (/proc/PID/cmdline).

        Args:
            cmd: Command to run inside chroot.
            stdin_data: Data to send via stdin.

        Raises:
            RuntimeError: If the command fails.
        """
        full_cmd = ["arch-chroot", self._config.mount_path] + cmd
        cmd_str = " ".join(full_cmd)
        self._log_info(f"Running (stdin): {full_cmd[0]} {full_cmd[1]} {' '.join(cmd)}")

        try:
            proc = subprocess.Popen(
                full_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            stdout, stderr = proc.communicate(input=stdin_data, timeout=60)

            if proc.returncode != 0:
                error_msg = stderr[-500:] if stderr else "Unknown error"
                self._log_error(f"Command failed (rc={proc.returncode}): {error_msg}")
                raise RuntimeError(f"Command failed: {cmd_str[:120]} — {error_msg}")

        except subprocess.TimeoutExpired:
            proc.kill()
            raise RuntimeError(f"Command timed out: {cmd_str[:120]}")

    def _partition_path(self, disk: str, part_num: int) -> str:
        """Get the correct partition device path for a given disk and partition number.

        Handles different disk naming conventions:
          - /dev/sda  -> /dev/sda1  (SCSI/SATA)
          - /dev/nvme0n1 -> /dev/nvme0n1p1  (NVMe)
          - /dev/mmcblk0 -> /dev/mmcblk0p1  (MMC/eMMC)
          - /dev/vda  -> /dev/vda1  (VirtIO)
          - /dev/loop0 -> /dev/loop0p1  (Loop)

        Args:
            disk: Disk device path (e.g., /dev/sda).
            part_num: Partition number (1-indexed).

        Returns:
            Full partition device path.
        """
        disk_suffixes = ("d", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9")
        if any(disk.endswith(suffix) for suffix in disk_suffixes):
            # These disks use pN convention: nvme0n1p1, mmcblk0p1, loop0p1, etc.
            if "nvme" in disk or "mmcblk" in disk or "loop" in disk:
                return f"{disk}p{part_num}"
            # Some VirtIO or Xen devices
            if "vd" in disk or "xvd" in disk:
                return f"{disk}{part_num}"
        # Standard: sda1, sdb1, etc.
        return f"{disk}{part_num}"

    def _run_cmd(
        self,
        cmd: list[str],
        capture_output: bool = False,
        timeout: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        """Run a system command with proper error handling.

        Args:
            cmd: Command to run (list of strings).
            capture_output: Whether to capture stdout/stderr.
            timeout: Command timeout in seconds.

        Returns:
            CompletedProcess result.

        Raises:
            RuntimeError: If the command fails.
        """
        cmd_str = " ".join(cmd)
        self._log_info(f"Running: {cmd_str}")

        try:
            result = subprocess.run(
                cmd,
                capture_output=capture_output,
                text=True,
                timeout=timeout,
                check=False,
            )

            if result.returncode != 0:
                error_msg = result.stderr[-500:] if result.stderr else "Unknown error"
                self._log_error(f"Command failed (rc={result.returncode}): {cmd_str[:120]}")
                self._log_error(f"Error: {error_msg}")
                raise RuntimeError(f"Command failed: {cmd_str[:120]} — {error_msg}")

            return result

        except FileNotFoundError:
            raise RuntimeError(f"Command not found: {cmd[0]}")
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Command timed out after {timeout}s: {cmd_str[:120]}")

    def generate_install_report(self) -> str:
        """Generate a complete installation report.

        Returns:
            Formatted report string with installation summary.
        """
        lines = [
            "=" * 60,
            "  AIOS Installation Report",
            "=" * 60,
            "",
            f"Date: {datetime.now().isoformat()}",
            f"Hostname: {self._config.hostname}",
            f"Target Disk: {self._config.target_disk or 'N/A'}",
            f"Partition Scheme: {self._config.partition_scheme.value}",
            f"Encryption: {'Yes' if self._config.encrypt_disk else 'No'}",
            f"Username: {self._config.username}",
            "",
            "--- Hardware ---",
        ]

        if self._hardware_profile:
            lines.append(f"  CPU: {self._hardware_profile.cpu_model}")
            lines.append(f"  RAM: {self._hardware_profile.memory_total_gb:.1f} GB")
            lines.append(f"  GPU: {self._hardware_profile.gpu_model or 'Unknown'}")

        lines.extend(
            [
                "",
                "--- Installation Log ---",
            ]
        )

        for level, msg in self._log[-50:]:  # Last 50 entries
            lines.append(f"  [{level}] {msg}")

        lines.extend(
            [
                "",
                "=" * 60,
                "  Thank you for choosing AIOS!",
                "=" * 60,
            ]
        )

        return "\n".join(lines)
