"""AIOS Guided Installer — Textual-based terminal OS installation wizard.

A step-by-step guided installer for the AIOS Arch Linux distribution.
All screens are keyboard-driven with forward/backward navigation.

Screens:
  1. Welcome       — AIOS branding and introduction
  2. Locale        — Keyboard layout, locale, timezone
  3. Hardware      — Detected hardware overview
  4. Disk          — Target disk selection and partition scheme
  5. Filesystem    — Filesystem type selection
  6. User          — Hostname, username, passwords
  7. Software      — Package selection
  8. Installing    — Real-time installation progress
  9. Finish        — Summary and reboot option
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, ClassVar

from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import Screen
from textual.widgets import (
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RadioButton,
    RadioSet,
    RichLog,
    Select,
    Static,
)

from aios.installer.engine import (
    FilesystemType,
    InstallConfig,
    InstallerEngine,
    InstallPhase,
    PartitionConfig,
    PartitionScheme,
)

# ──────────────────────────────────────────────
# Shared Constants
# ──────────────────────────────────────────────

APP_NAME = "AIOS Installer"
APP_VERSION = "0.1.0"

LOCALE_OPTIONS = [
    ("en_US.UTF-8 (English)", "en_US.UTF-8"),
    ("de_DE.UTF-8 (German)", "de_DE.UTF-8"),
    ("fr_FR.UTF-8 (French)", "fr_FR.UTF-8"),
    ("es_ES.UTF-8 (Spanish)", "es_ES.UTF-8"),
    ("ja_JP.UTF-8 (Japanese)", "ja_JP.UTF-8"),
    ("zh_CN.UTF-8 (Chinese)", "zh_CN.UTF-8"),
    ("ru_RU.UTF-8 (Russian)", "ru_RU.UTF-8"),
    ("pt_BR.UTF-8 (Brazilian)", "pt_BR.UTF-8"),
]

KEYBOARD_OPTIONS = [
    ("us (US)", "us"),
    ("de (German)", "de"),
    ("fr (French)", "fr"),
    ("gb (UK)", "gb"),
    ("jp (Japanese)", "jp"),
    ("br (Brazilian)", "br"),
    ("it (Italian)", "it"),
    ("es (Spanish)", "es"),
]

TIMEZONE_REGIONS = [
    "Africa",
    "America",
    "Antarctica",
    "Arctic",
    "Asia",
    "Atlantic",
    "Australia",
    "Europe",
    "Indian",
    "Pacific",
]

FILESYSTEM_OPTIONS = [
    ("ext4 – General purpose, stable, widely supported", "ext4"),
    ("btrfs – Snapshots, compression, subvolumes", "btrfs"),
    ("xfs – High performance for large files", "xfs"),
    ("f2fs – Optimized for flash storage (SSD/NVMe)", "f2fs"),
]

SCHEME_OPTIONS = [
    ("GPT – Modern, UEFI-compatible (recommended)", "gpt"),
    ("MBR – Legacy BIOS compatibility", "mbr"),
]

DISK_SIZE_LABELS = ["20G", "50G", "100G", "250G", "500G", "1T", "+ (Use all remaining)"]


# ──────────────────────────────────────────────
# Custom Widgets
# ──────────────────────────────────────────────


class StepIndicator(Static):
    """Shows the current step out of total steps in the installation."""

    def __init__(self, current: int, total: int, label: str) -> None:
        self._current = current
        self._total = total
        self._label = label
        super().__init__()

    def on_mount(self) -> None:
        self._on_render()

    def _on_render(self) -> None:
        dots = ""
        for i in range(1, self._total + 1):
            if i < self._current:
                dots += "● "
            elif i == self._current:
                dots += "◉ "
            else:
                dots += "○ "
        self.update(
            f"[bold cyan]Step {self._current}/{self._total}:[/bold cyan] "
            f"[white]{self._label}[/white]\n"
            f"[dim]{dots.strip()}[/dim]"
        )


class NavigationBar(Static):
    """Bottom navigation bar with Back/Next/Cancel buttons."""

    def __init__(
        self,
        show_back: bool = True,
        show_next: bool = True,
        show_cancel: bool = True,
        next_label: str = "Next →",
        can_proceed: bool = True,
    ) -> None:
        self._show_back = show_back
        self._show_next = show_next
        self._show_cancel = show_cancel
        self._next_label = next_label
        self._can_proceed = can_proceed
        super().__init__()

    def on_mount(self) -> None:
        self._on_render()

    def set_can_proceed(self, value: bool) -> None:
        """Update whether the user can proceed to the next step."""
        self._can_proceed = value
        self._on_render()

    def set_next_label(self, label: str) -> None:
        """Update the next button label."""
        self._next_label = label
        self._render()

    def _on_render(self) -> None:
        parts = []
        if self._show_back:
            parts.append("[bold]← Back (Esc)[/bold]")
        if self._show_cancel:
            parts.append("[dim]Cancel (Ctrl+C)[/dim]")
        if self._show_next:
            style = "bold cyan" if self._can_proceed else "dim"
            parts.append(f"[{style}]{self._next_label} (Enter)[/{style}]")
        self.update("    ".join(parts))


class InfoBox(Static):
    """A styled information box for tips and notes."""

    def __init__(self, text: str, style: str = "cyan") -> None:
        super().__init__(Panel(Text(text, style=style), title="💡 Tip", border_style=style))


# ──────────────────────────────────────────────
# Screen 1: Welcome
# ──────────────────────────────────────────────


class WelcomeScreen(Screen[None]):
    """Welcome screen with AIOS branding."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Begin Installation"),
        Binding("escape", "app.quit", "Exit"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container(id="welcome-container"):
            yield Static(
                "\n\n"
                "[bold cyan]    ╔══════════════════════════════════════╗[/bold cyan]\n"
                "[bold cyan]    ║        AIOS — OS Installer          ║[/bold cyan]\n"
                f"[bold cyan]    ║  Artificial Intelligence OS v{APP_VERSION}  ║[/bold cyan]\n"
                "[bold cyan]    ╚══════════════════════════════════════╝[/bold cyan]\n\n"
                "[italic]    AI is not an application"
                "— AI is the operating layer of computing.[/italic]\n",
                id="welcome-title",
            )
            yield Static(
                "\n"
                "    This guided installer will help you install AIOS\n"
                "    on your system. You will be guided through:\n\n"
                "      [green]1.[/green]  Language & Locale Settings\n"
                "      [green]2.[/green]  Hardware Detection\n"
                "      [green]3.[/green]  Disk Partitioning\n"
                "      [green]4.[/green]  Filesystem Selection\n"
                "      [green]5.[/green]  User Configuration\n"
                "      [green]6.[/green]  Software Selection\n"
                "      [green]7.[/green]  Installation\n\n"
                "    [yellow]Press Enter to begin →[/yellow]\n",
                id="welcome-info",
            )
            yield Static(
                "[dim]    Tip: You can navigate back at any step with Esc.[/dim]\n"
                "[dim]    All settings can be changed before installation begins.[/dim]\n"
                "[dim]    No changes will be made until the 'Install' phase.[/dim]",
                id="welcome-tip",
            )
        yield Footer()

    async def action_next(self) -> None:
        """Proceed to locale selection."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        engine.phase = InstallPhase.LOCALE
        self.app.push_screen("locale")


# ──────────────────────────────────────────────
# Screen 2: Locale Configuration
# ──────────────────────────────────────────────


class LocaleScreen(Screen[None]):
    """Keyboard layout, locale, and timezone selection."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Next"),
        Binding("escape", "back", "Back"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StepIndicator(2, 8, "Language & Region")
        with ScrollableContainer():
            yield Label("\n[bold]Keyboard Layout[/bold]")
            yield Select(
                [(label, val) for label, val in KEYBOARD_OPTIONS],
                prompt="Select keyboard layout:",
                id="keyboard-select",
                value="us",
            )
            yield Label("\n[bold]System Language (Locale)[/bold]")
            yield Select(
                [(label, val) for label, val in LOCALE_OPTIONS],
                prompt="Select system locale:",
                id="locale-select",
                value="en_US.UTF-8",
            )
            yield Label("\n[bold]Timezone Region[/bold]")
            yield Select(
                [(r, r) for r in TIMEZONE_REGIONS],
                prompt="Select region:",
                id="region-select",
                value="America",
            )
            yield Label("\n[bold]Timezone City[/bold]")
            yield Input(
                placeholder="e.g., New_York, Los_Angeles, London, Tokyo",
                id="city-input",
                value="New_York",
            )
            yield InfoBox(
                "You can change these after installationin /etc/locale.conf and /etc/vconsole.conf."
            )
        yield NavigationBar(show_back=True, show_next=True, can_proceed=True)

    async def action_next(self) -> None:
        """Save locale settings and proceed to hardware detection."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        engine.config.keyboard_layout = self.query_one("#keyboard-select", Select).value  # type: ignore[assignment]
        engine.config.locale = self.query_one("#locale-select", Select).value  # type: ignore[assignment]
        engine.config.timezone_region = self.query_one("#region-select", Select).value  # type: ignore[assignment]
        engine.config.timezone_city = self.query_one("#city-input", Input).value
        engine.phase = InstallPhase.HARDWARE
        self.app.push_screen("hardware")

    async def action_back(self) -> None:
        """Go back to welcome screen."""
        self.app.pop_screen()


# ──────────────────────────────────────────────
# Screen 3: Hardware Detection
# ──────────────────────────────────────────────


class HardwareScreen(Screen[None]):
    """Show detected hardware and let user confirm."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Next"),
        Binding("escape", "back", "Back"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StepIndicator(3, 8, "Hardware Detection")
        with ScrollableContainer():
            yield Static("Detecting hardware...", id="hardware-status")
            yield Static("", id="hardware-output")
            yield Static("", id="hardware-tip")
        yield NavigationBar(
            show_back=True,
            show_next=True,
            can_proceed=False,
            next_label="Detecting...",
        )

    def on_mount(self) -> None:
        """Start hardware detection when the screen mounts."""
        self.run_worker(self._detect_hardware())

    async def _detect_hardware(self) -> None:
        """Run hardware detection in a worker."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        status = self.query_one("#hardware-status", Static)
        output = self.query_one("#hardware-output", Static)
        tip = self.query_one("#hardware-tip", Static)
        nav = self.query_one(NavigationBar)

        status.update("[yellow]⟳ Detecting system hardware...[/yellow]")

        # Run detection in a thread to not block the UI
        def _probe() -> Any:
            return engine.detect_hardware()

        profile = await asyncio.get_event_loop().run_in_executor(None, _probe)

        # Format hardware output
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Component", style="cyan", no_wrap=True)
        table.add_column("Detected", style="white")

        table.add_row("CPU", f"{profile.cpu_model} ({profile.cpu_cores}C/{profile.cpu_threads}T)")
        table.add_row("Memory", f"{profile.memory_total_gb:.1f} GB")
        table.add_row("GPU", profile.gpu_model or "Unknown")
        table.add_row("Storage", f"{profile.total_disk_gb:.1f} GB total")
        table.add_row("SSD", "✅ Yes" if profile.has_ssd else "❌ No")
        table.add_row("NVMe", "✅ Yes" if profile.has_nvme else "❌ No")
        table.add_row("Network", f"{len(profile.interfaces)} interface(s)")

        status.update("[green]✅ Hardware detected successfully![/green]")
        output.update(Panel(table, title="System Hardware", border_style="green"))

        llm_msg = (
            "Can run local LLM: " + profile.recommended_llm
            if profile.can_run_local_llm
            else "Cloud-based LLM recommended."
        )
        tip_text = (
            f"Recommended: {profile.recommended_memory_gb:.0f}GB RAM allocation, "
            f"{profile.recommended_threads} threads. {llm_msg}"
        )
        tip.update(
            Panel(
                Text(tip_text, style="cyan"),
                title="💡 Tip",
                border_style="cyan",
            )
        )

        nav.set_can_proceed(True)

    async def action_next(self) -> None:
        """Proceed to disk selection."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        engine.phase = InstallPhase.DISK
        self.app.push_screen("disk")

    async def action_back(self) -> None:
        """Go back to locale selection."""
        self.app.pop_screen()


# ──────────────────────────────────────────────
# Screen 4: Disk Configuration
# ──────────────────────────────────────────────


class DiskScreen(Screen[None]):
    """Target disk selection and partition scheme."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Next"),
        Binding("escape", "back", "Back"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StepIndicator(4, 8, "Disk Configuration")
        with ScrollableContainer():
            yield Label("\n[bold]Available Disks[/bold]")
            yield Static("Detecting disks...", id="disks-info")
            yield Label("\n[bold]Partition Scheme[/bold]")
            yield RadioSet(
                *[RadioButton(label, value=val == "gpt") for label, val in SCHEME_OPTIONS],
                id="scheme-select",
            )
            yield Label("\n[bold]Encryption[/bold]")
            yield RadioSet(
                RadioButton("No encryption (faster)", value=True),
                RadioButton("Encrypt root partition (LUKS)", value=False),
                id="encrypt-select",
            )
            yield InfoBox("GPT is recommended for modern UEFI systems. MBR is for legacy BIOS.")
        yield NavigationBar(show_back=True, show_next=False, can_proceed=False)

    def on_mount(self) -> None:
        """Detect disks on mount."""
        self.run_worker(self._detect_disks())

    async def _detect_disks(self) -> None:
        """Detect available disks and show them."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]

        def _get_disks() -> Any:
            return engine.list_available_disks()

        disks = await asyncio.get_event_loop().run_in_executor(None, _get_disks)
        disks_info = self.query_one("#disks-info", Static)

        if disks:
            table = Table(show_header=True, box=None, padding=(0, 2))
            table.add_column("Device", style="yellow")
            table.add_column("Size", style="cyan")
            table.add_column("Model", style="white")
            table.add_column("Type", style="green")

            for disk in disks:
                table.add_row(
                    disk.get("name", "Unknown"),
                    disk.get("size", "?"),
                    disk.get("model", "Unknown")[:40],
                    disk.get("type", "Unknown"),
                )

            disks_info.update(Panel(table, border_style="cyan"))
        else:
            disks_info.update(
                "[yellow]No disks detected. (Simulated mode — "
                "will use /dev/sda in dry run.)[/yellow]"
            )

        # Enable the proceed button
        nav = self.query_one(NavigationBar)
        nav.set_can_proceed(True)

    async def action_next(self) -> None:
        """Save disk config and proceed to filesystem."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        scheme_radio = self.query_one("#scheme-select", RadioSet)
        encrypt_radio = self.query_one("#encrypt-select", RadioSet)

        engine.config.partition_scheme = (
            PartitionScheme.GPT if scheme_radio.pressed_index == 0 else PartitionScheme.MBR
        )
        engine.config.encrypt_disk = encrypt_radio.pressed_index == 0
        engine.config.target_disk = "/dev/sda"  # Will be set from disk list in real mode

        engine.phase = InstallPhase.FILESYSTEM
        self.app.push_screen("filesystem")

    async def action_back(self) -> None:
        """Go back to hardware screen."""
        self.app.pop_screen()


# ──────────────────────────────────────────────
# Screen 5: Filesystem Selection
# ──────────────────────────────────────────────


class FilesystemScreen(Screen[None]):
    """Select filesystem type for root partition."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Next"),
        Binding("escape", "back", "Back"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StepIndicator(5, 8, "Filesystem")
        with ScrollableContainer():
            yield Label("\n[bold]Root Filesystem Type[/bold]")
            yield RadioSet(
                *[
                    RadioButton(label, value=idx == 0)
                    for idx, (label, _) in enumerate(FILESYSTEM_OPTIONS)
                ],
                id="fs-select",
            )
            yield Label("\n[bold]Home Partition (optional)[/bold]")
            yield RadioSet(
                RadioButton("Same partition as root (recommended)", value=True),
                RadioButton("Separate /home partition", value=False),
                id="home-select",
            )
            yield Label("\n[bold]Swap[/bold]")
            yield RadioSet(
                RadioButton("4GB swap partition", value=True),
                RadioButton("8GB swap partition", value=False),
                RadioButton("Swap file (flexible size)", value=False),
                RadioButton("No swap", value=False),
                id="swap-select",
            )
            yield InfoBox(
                "ext4 is the safest choice for most users. "
                "btrfs offers advanced features like snapshots and compression."
            )
        yield NavigationBar(show_back=True, show_next=True, can_proceed=True)

    async def action_next(self) -> None:
        """Save filesystem config and proceed to user setup."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        fs_radio = self.query_one("#fs-select", RadioSet)
        swap_radio = self.query_one("#swap-select", RadioSet)

        selected_fs = list(FilesystemType)[fs_radio.pressed_index]
        swap_options = ["4G", "8G", "2G", "0"]
        swap_size = swap_options[swap_radio.pressed_index]

        # Update partition config
        partitions = []
        # EFI partition
        partitions.append(
            PartitionConfig(
                mount_point="/boot",
                size="512M",
                filesystem=FilesystemType.EXT4,
                is_efi=True,
                label="EFI",
            )
        )
        # Swap partition (if not swap file)
        if swap_size != "0":
            partitions.append(
                PartitionConfig(mount_point="swap", size=swap_size, is_swap=True, label="SWAP")
            )
        # Root partition
        partitions.append(
            PartitionConfig(mount_point="/", size="+", filesystem=selected_fs, label="ROOT")
        )

        engine.config.partitions = partitions
        engine.phase = InstallPhase.USER
        self.app.push_screen("user")

    async def action_back(self) -> None:
        """Go back to disk screen."""
        self.app.pop_screen()


# ──────────────────────────────────────────────
# Screen 6: User Configuration
# ──────────────────────────────────────────────


class UserScreen(Screen[None]):
    """Hostname, username, and password configuration."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Next"),
        Binding("escape", "back", "Back"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StepIndicator(6, 8, "User Setup")
        with ScrollableContainer():
            yield Label("\n[bold]Hostname[/bold]")
            yield Input(value="aios", placeholder="e.g., my-aios", id="hostname-input")

            yield Label("\n[bold]Username[/bold]")
            yield Input(value="aios", placeholder="e.g., aios", id="username-input")

            yield Label("\n[bold]User Password[/bold]")
            yield Input(
                placeholder="Enter password (min 6 characters)",
                password=True,
                id="password-input",
            )
            yield Input(
                placeholder="Confirm password",
                password=True,
                id="password-confirm-input",
            )

            yield Label("\n[bold]Root Password[/bold]")
            yield Input(
                placeholder="Enter root password",
                password=True,
                id="root-password-input",
            )
            yield Input(
                placeholder="Confirm root password",
                password=True,
                id="root-password-confirm-input",
            )

            yield Label("\n[bold]Additional Options[/bold]")
            yield RadioSet(
                RadioButton("Auto-login on boot (recommended)", value=True),
                RadioButton("Manual login required", value=False),
                id="autologin-select",
            )
            yield RadioSet(
                RadioButton("Passwordless sudo (recommended)", value=True),
                RadioButton("Sudo requires password", value=False),
                id="sudo-select",
            )

            yield Static("", id="user-error")
            yield InfoBox(
                "Use a strong password. You can change these after installation "
                "with 'passwd' and 'usermod' commands."
            )
        yield NavigationBar(show_back=True, show_next=True, can_proceed=True, next_label="Review →")

    async def action_next(self) -> None:
        """Validate user config and proceed to software selection."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        error_widget = self.query_one("#user-error", Static)

        hostname = self.query_one("#hostname-input", Input).value.strip()
        username = self.query_one("#username-input", Input).value.strip()
        password = self.query_one("#password-input", Input).value
        password_confirm = self.query_one("#password-confirm-input", Input).value
        root_password = self.query_one("#root-password-input", Input).value
        root_confirm = self.query_one("#root-password-confirm-input", Input).value

        errors: list[str] = []
        if not hostname:
            errors.append("Hostname cannot be empty.")
        if not username:
            errors.append("Username cannot be empty.")
        if not password:
            errors.append("Password cannot be empty.")
        elif len(password) < 6:
            errors.append("Password must be at least 6 characters.")
        elif password != password_confirm:
            errors.append("Passwords do not match.")
        if not root_password:
            errors.append("Root password cannot be empty.")
        elif root_password != root_confirm:
            errors.append("Root passwords do not match.")

        if errors:
            error_widget.update("\n".join(errors))
            return

        error_widget.update("")

        autologin_radio = self.query_one("#autologin-select", RadioSet)
        sudo_radio = self.query_one("#sudo-select", RadioSet)

        engine.config.hostname = hostname
        engine.config.username = username
        engine.config.password = password
        engine.config.root_password = root_password
        engine.config.auto_login = autologin_radio.pressed_index == 0
        engine.config.sudo_nopasswd = sudo_radio.pressed_index == 0

        engine.phase = InstallPhase.SOFTWARE
        self.app.push_screen("software")

    async def action_back(self) -> None:
        """Go back to filesystem screen."""
        self.app.pop_screen()


# ──────────────────────────────────────────────
# Screen 7: Software Selection
# ──────────────────────────────────────────────


class SoftwareScreen(Screen[None]):
    """Package selection for the installation."""

    BINDINGS: ClassVar = [
        Binding("enter", "next", "Begin Installation"),
        Binding("escape", "back", "Back"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield StepIndicator(7, 8, "Software")
        with ScrollableContainer():
            yield Label("\n[bold]Desktop Environment[/bold]")
            yield RadioSet(
                RadioButton("Minimal (TUI only) — Terminal-based AIOS desktop", value=True),
                RadioButton(
                    "Full Desktop — Adds graphical environment (Xorg/Wayland)",
                    value=False,
                ),
                id="desktop-select",
            )

            yield Label("\n[bold]Development Tools[/bold]")
            yield RadioSet(
                RadioButton("Include dev tools: git, neovim, build tools", value=True),
                RadioButton("Minimal: only base system + AIOS", value=False),
                id="devtools-select",
            )

            yield Label("\n[bold]AIOS Installation Method[/bold]")
            yield RadioSet(
                RadioButton("pip (PyPI) — Install from Python Package Index", value=True),
                RadioButton("AUR (Arch User Repository) — Build from source", value=False),
                RadioButton("Skip AIOS installation (manual later)", value=False),
                id="aios-install-select",
            )

            yield Label("\n[bold]Additional Services[/bold]")
            yield RadioSet(
                RadioButton("Default (SSH + NetworkManager)", value=True),
                RadioButton("Server (adds Docker, PostgreSQL, Nginx)", value=False),
                RadioButton("Developer (adds Docker, databases, language runtimes)", value=False),
                id="services-select",
            )

            yield InfoBox(
                "You can always install additional packages after installation "
                "using 'sudo pacman -S <package>'."
            )
        yield NavigationBar(
            show_back=True,
            show_next=True,
            can_proceed=True,
            next_label="Install ⚡",
        )

    async def action_next(self) -> None:
        """Save software config and proceed to installation."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        desktop_radio = self.query_one("#desktop-select", RadioSet)
        devtools_radio = self.query_one("#devtools-select", RadioSet)
        aios_radio = self.query_one("#aios-install-select", RadioSet)
        services_radio = self.query_one("#services-select", RadioSet)

        # Configure packages based on selections
        if desktop_radio.pressed_index == 1:  # Full desktop
            engine.config.desktop_packages.extend(
                [
                    "xorg",
                    "xorg-server",
                    "xorg-xinit",
                    "wayland",
                    "weston",
                    "qt5-wayland",
                    "firefox",
                    "thunderbird",
                    "libreoffice-fresh",
                    "gimp",
                    "vlc",
                    "gparted",
                ]
            )

        if devtools_radio.pressed_index == 1:  # Full dev tools
            engine.config.base_packages.extend(
                [
                    "base-devel",
                    "git",
                    "neovim",
                    "emacs",
                    "gcc",
                    "make",
                    "cmake",
                    "rust",
                    "go",
                    "nodejs",
                    "npm",
                    "python-pipx",
                ]
            )

        engine.config.install_aios_from_pip = aios_radio.pressed_index == 0
        engine.config.install_aios_from_aur = aios_radio.pressed_index == 1

        if services_radio.pressed_index == 1:  # Server
            engine.config.base_packages.extend(
                [
                    "docker",
                    "docker-compose",
                    "postgresql",
                    "nginx",
                    "certbot",
                ]
            )
        elif services_radio.pressed_index == 2:  # Developer
            engine.config.base_packages.extend(
                [
                    "docker",
                    "docker-compose",
                    "postgresql",
                    "redis",
                    "mariadb",
                ]
            )

        engine.phase = InstallPhase.INSTALLING
        self.app.push_screen("installing")

    async def action_back(self) -> None:
        """Go back to user screen."""
        self.app.pop_screen()


# ──────────────────────────────────────────────
# Screen 8: Installation Progress
# ──────────────────────────────────────────────


class InstallProgressScreen(Screen[None]):
    """Real-time installation progress with log output."""

    BINDINGS: ClassVar = [
        Binding("escape", "app.quit", "Cancel"),
        Binding("ctrl+c", "app.quit", "Cancel"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container():
            yield Static("[bold cyan]Installing AIOS...[/bold cyan]", id="install-title")
            yield ProgressBar(total=100, show_eta=True, id="install-progress")
            yield Static("Initializing...", id="install-status")
            with ScrollableContainer(id="install-log-container"):
                yield RichLog(id="install-log", highlight=True, markup=True, max_lines=100)
        yield Footer()

    def on_mount(self) -> None:
        """Start the installation when the screen mounts."""
        self.run_worker(self._run_installation())

    async def _run_installation(self) -> None:
        """Run the installation with real-time progress updates."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]
        progress = self.query_one("#install-progress", ProgressBar)
        status = self.query_one("#install-status", Static)
        log = self.query_one("#install-log", RichLog)
        self.query_one("#install-log-container", ScrollableContainer)

        log.write("[bold cyan]╔══════════════════════════════════════╗[/bold cyan]")
        log.write("[bold cyan]║     AIOS Installation Started       ║[/bold cyan]")
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log.write(f"[bold cyan]║     {timestamp}            ║[/bold cyan]")
        log.write("[bold cyan]╚══════════════════════════════════════╝[/bold cyan]")
        log.write("")

        # Set up progress callback
        engine.set_progress_callback(
            lambda msg, step, total: self.app.call_from_thread(
                self._update_progress,  # type: ignore[arg-type]
                msg,
                step,
                total,
            )
        )

        # Run installation in a thread
        def _install() -> Any:
            return engine.run_installation()

        result = await asyncio.get_event_loop().run_in_executor(None, _install)

        # Show log entries
        for level, msg in engine.install_log:
            if level == "ERROR":
                log.write(f"[red bold]✗ {msg}[/red bold]")
            elif level == "WARNING":
                log.write(f"[yellow]⚠ {msg}[/yellow]")
            else:
                log.write(msg)

        # Final status
        if result.get("success"):
            progress.update(progress=100)
            status.update("[green bold]✅ Installation complete![/green bold]")
            log.write("")
            log.write("[bold green]✅ Installation completed successfully![/bold green]")
            if result.get("mode") == "simulated":
                log.write("[yellow]⚠ Running in simulated mode (not on live Arch ISO).[/yellow]")
            await asyncio.sleep(1)
            self.app.push_screen("finish")
        else:
            status.update(
                f"[red bold]❌ Installation failed: {
                    result.get('error', 'Unknown error')
                }[/red bold]"
            )
            log.write(
                f"[red bold]❌ Installation failed: {
                    result.get('error', 'Unknown error')
                }[/red bold]"
            )
            # Still allow going to finish screen to see the report
            await asyncio.sleep(2)
            self.app.push_screen("finish")

    async def _update_progress(self, message: str, step: int, total: int) -> None:
        """Update progress bar and status from the callback thread."""
        progress = self.query_one("#install-progress", ProgressBar)
        status = self.query_one("#install-status", Static)
        log = self.query_one("#install-log", RichLog)

        pct = int((step / total) * 100)
        progress.update(progress=pct)
        status.update(f"Step {step}/{total}: {message}")
        log.write(f"[dim]{'─' * 50}[/dim]")
        log.write(f"[cyan]◉ Step {step}/{total}:[/cyan] {message}")


# ──────────────────────────────────────────────
# Screen 9: Finish
# ──────────────────────────────────────────────


class FinishScreen(Screen[None]):
    """Installation complete — summary and reboot option."""

    BINDINGS: ClassVar = [
        Binding("enter", "reboot", "Reboot Now"),
        Binding("escape", "app.quit", "Exit Installer"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container():
            yield Static(
                "\n"
                "[bold green]    ╔══════════════════════════════════════╗[/bold green]\n"
                "[bold green]    ║       Installation Complete!         ║[/bold green]\n"
                "[bold green]    ╚══════════════════════════════════════╝[/bold green]\n",
                id="finish-title",
            )
            yield Static("", id="finish-summary")
            yield Static("", id="finish-report")
            yield Static(
                "\n"
                "[yellow]    Press Enter to reboot into AIOS →[/yellow]\n"
                "[dim]    Press Esc to exit the installer without rebooting.[/dim]",
                id="finish-prompt",
            )
        yield Footer()

    def on_mount(self) -> None:
        """Show installation summary."""
        engine: InstallerEngine = self.app.installer_engine  # type: ignore[attr-defined]

        target_disk = engine.config.target_disk or "/dev/sda"
        partition_scheme = engine.config.partition_scheme.value
        root_fs = engine.config.partitions[-1].filesystem.value
        summary = (
            "[bold]Installation Summary[/bold]\n\n"
            f"[green]●[/green] Hostname: [white]{engine.config.hostname}[/white]\n"
            f"[green]●[/green] Username: [white]{engine.config.username}[/white]\n"
            f"[green]●[/green] Target Disk: [white]{target_disk}[/white]\n"
            f"[green]●[/green] Partition Scheme: [white]{partition_scheme}[/white]\n"
            f"[green]●[/green] Root Filesystem: [white]{root_fs}[/white]\n"
            f"[green]●[/green] Locale: [white]{engine.config.locale}[/white]\n"
            f"[green]●[/green] Keyboard: [white]{engine.config.keyboard_layout}[/white]\n"
        )
        if engine.hardware_profile:
            summary += (
                f"[green]●[/green] CPU: [white]{engine.hardware_profile.cpu_model}[/white]\n"
                f"[green]●[/green] RAM: "
                f"[white]{engine.hardware_profile.memory_total_gb:.1f} GB[/white]\n"
            )

        self.query_one("#finish-summary", Static).update(summary)

    async def action_reboot(self) -> None:
        """Reboot the system (or simulate on dev)."""
        import subprocess

        try:
            subprocess.run(["reboot"], timeout=5)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            self.query_one("#finish-prompt", Static).update(
                "[yellow]    Reboot command issued. (Simulated on this system.)[/yellow]\n"
                "[dim]    Press any key to exit.[/dim]"
            )


# ──────────────────────────────────────────────
# Main Application
# ──────────────────────────────────────────────


class AIOSInstaller(App[Any]):
    """AIOS Guided OS Installer — Full-screen terminal installation wizard."""

    TITLE = f"{APP_NAME} v{APP_VERSION}"
    SUB_TITLE = "Arch Linux Distribution"

    CSS: ClassVar = """
    Screen {
        background: $surface;
    }

    #welcome-container {
        align: center middle;
        padding: 2 4;
    }

    #welcome-title {
        text-align: center;
    }

    #welcome-info {
        text-align: center;
        margin: 1 0;
    }

    #welcome-tip {
        text-align: center;
        color: $text-muted;
        margin: 1 0;
    }

    #hardware-status {
        margin: 0 1;
    }

    #hardware-output {
        margin: 1;
    }

    #hardware-tip {
        margin: 1;
    }

    #install-title {
        content-align: center middle;
        height: 3;
        text-style: bold;
    }

    #install-progress {
        margin: 0 2 1 2;
    }

    #install-status {
        content-align: center middle;
        height: 1;
        margin: 0 0 1 0;
        color: white;
    }

    #install-log-container {
        height: 80%;
        border: solid $primary;
        margin: 0 2;
    }

    #install-log {
        padding: 0 1;
    }

    #finish-title {
        text-align: center;
        margin: 1 0;
    }

    #finish-summary {
        margin: 1 2;
    }

    #finish-report {
        margin: 0 2;
    }

    #finish-prompt {
        text-align: center;
        margin: 2 0;
    }

    #user-error {
        margin: 1 0;
        color: red;
        text-style: bold;
    }

    StepIndicator {
        height: 3;
        content-align: center middle;
        background: $panel;
        border: solid $primary;
        margin: 0 0 1 0;
    }

    NavigationBar {
        height: 3;
        content-align: center middle;
        background: $panel;
        border: solid $primary;
        margin: 1 0 0 0;
    }

    ScrollableContainer {
        padding: 0 2;
    }

    Label {
        margin: 1 0 0 0;
    }

    Input {
        margin: 0 0 0 0;
    }

    Select {
        margin: 0 0 0 0;
    }

    RadioSet {
        margin: 0 0 0 0;
    }

    RadioButton {
        padding: 0 1;
    }

    InfoBox {
        margin: 1 0;
    }

    Header {
        background: $primary-background;
    }

    Footer {
        background: $panel;
    }

    Button {
        margin: 0 1;
    }

    ProgressBar {
        background: $surface;
        color: $primary;
    }
    """

    SCREENS: ClassVar = {
        "welcome": WelcomeScreen,
        "locale": LocaleScreen,
        "hardware": HardwareScreen,
        "disk": DiskScreen,
        "filesystem": FilesystemScreen,
        "user": UserScreen,
        "software": SoftwareScreen,
        "installing": InstallProgressScreen,
        "finish": FinishScreen,
    }

    def __init__(self, config: InstallConfig | None = None) -> None:
        super().__init__()
        self.installer_engine = InstallerEngine(config)

    def on_mount(self) -> None:
        """Start the installer wizard."""
        self.push_screen("welcome")


def run_installer(config: InstallConfig | None = None) -> None:
    """Run the AIOS guided installer.

    Args:
        config: Optional pre-configured InstallConfig. If not provided,
                the user will be guided through all configuration steps.
    """
    app = AIOSInstaller(config)
    app.run()


if __name__ == "__main__":
    run_installer()
