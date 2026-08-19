"""OEM Configuration Profiles — Pre-built hardware-specific configurations for AIOS.

Provides manufacturer-tuned configuration presets for:
- Hardware-specific optimizations (CPU, GPU, memory, storage)
- Pre-installed software and driver selection
- Branding and theming defaults
- Display and input configuration
- Power management profiles

Each OEM profile contains optimized defaults for a specific
hardware configuration, ensuring optimal AIOS performance
out of the box.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from aios.distribution.hardware import HardwareProfile

logger = logging.getLogger(__name__)


class OEMVendor(StrEnum):
    """Supported OEM hardware vendors."""

    GENERIC = "generic"
    APPLE = "apple"
    DELL = "dell"
    HP = "hp"
    LENOVO = "lenovo"
    ASUS = "asus"
    ACER = "acer"
    SAMSUNG = "samsung"
    FRAMEWORK = "framework"
    SYSTEM76 = "system76"
    TUXEDO = "tuxedo"
    RASPBERRY_PI = "raspberry_pi"
    CUSTOM = "custom"


class DeviceClass(StrEnum):
    """Classification of device form factor."""

    DESKTOP = "desktop"
    LAPTOP = "laptop"
    WORKSTATION = "workstation"
    SERVER = "server"
    TABLET = "tablet"
    SINGLE_BOARD = "single_board_computer"
    VIRTUAL = "virtual_machine"


@dataclass
class OEMBootConfig:
    """Bootloader configuration for an OEM profile.

    Attributes:
        kernel_params: Additional kernel command-line parameters.
        timeout: Boot menu timeout in seconds.
        default_entry: Default boot entry name.
        grub_gfxmode: GRUB graphics mode (e.g., "1920x1080x32").
        systemd_boot_timeout: systemd-boot timeout.
        enable_silent_boot: Whether to suppress verbose boot messages.
    """

    kernel_params: list[str] = field(default_factory=list)
    timeout: int = 3
    default_entry: str = "aios"
    grub_gfxmode: str = "auto"
    systemd_boot_timeout: int = 3
    enable_silent_boot: bool = True


@dataclass
class OEMDisplayConfig:
    """Display configuration for an OEM profile.

    Attributes:
        default_resolution: Preferred display resolution.
        scaling_factor: Display scaling factor (1.0 = 100%).
        primary_gpu: Which GPU to use for display (integrated, discrete, auto).
        enable_hdr: Whether HDR is supported.
        refresh_rate: Preferred refresh rate in Hz.
        multiple_monitors: Whether multi-monitor is expected.
    """

    default_resolution: str = "1920x1080"
    scaling_factor: float = 1.0
    primary_gpu: str = "auto"
    enable_hdr: bool = False
    refresh_rate: int = 60
    multiple_monitors: bool = False


@dataclass
class OEMPowerConfig:
    """Power management configuration for an OEM profile.

    Attributes:
        performance_profile: Default power profile (performance, balanced, powersave).
        battery_threshold: Battery charge threshold for longevity (0-100, 0=disabled).
        enable_wake_on_lan: Whether Wake-on-LAN is enabled.
        enable_audio_power_save: Whether audio devices can sleep.
        enable_pcie_aspm: Whether PCI-Express ASPM is enabled.
        s2idle_supported: Whether S2idle sleep state is supported.
    """

    performance_profile: str = "balanced"
    battery_threshold: int = 80
    enable_wake_on_lan: bool = False
    enable_audio_power_save: bool = True
    enable_pcie_aspm: bool = True
    s2idle_supported: bool = False


@dataclass
class OEMSoftwareConfig:
    """Software and driver selection for an OEM profile.

    Attributes:
        preinstalled_packages: Additional packages to pre-install.
        kernel_modules: Kernel modules to load at boot.
        firmware_packages: Firmware packages to include.
        services_to_enable: Systemd services to enable.
        services_to_disable: Systemd services to disable.
        udev_rules: Additional udev rules for hardware support.
        modprobe_configs: Kernel module configuration.
    """

    preinstalled_packages: list[str] = field(default_factory=list)
    kernel_modules: list[str] = field(default_factory=list)
    firmware_packages: list[str] = field(default_factory=list)
    services_to_enable: list[str] = field(default_factory=list)
    services_to_disable: list[str] = field(default_factory=list)
    udev_rules: list[str] = field(default_factory=list)
    modprobe_configs: dict[str, str] = field(default_factory=dict)


@dataclass
class OEMBrandingConfig:
    """Branding and theming for an OEM profile.

    Attributes:
        vendor_name: OEM vendor display name.
        product_name: Product line or model name.
        logo_path: Path to vendor logo.
        wallpaper_path: Path to default wallpaper.
        accent_color: Primary UI accent color (hex).
        background_color: Default background color (hex).
        theme_mode: Default theme mode (dark, light, auto).
        custom_repo_url: Vendor's custom package repository.
        support_url: Vendor support URL.
    """

    vendor_name: str = "AIOS"
    product_name: str = "AIOS Workstation"
    logo_path: str = ""
    wallpaper_path: str = ""
    accent_color: str = "#00f0ff"
    background_color: str = "#0a0a0f"
    theme_mode: str = "dark"
    custom_repo_url: str = ""
    support_url: str = "https://aios.org/support"


@dataclass
class OEMProfile:
    """Complete OEM configuration profile for a specific hardware target.

    Attributes:
        vendor: OEM hardware vendor.
        device_class: Device form factor classification.
        model_patterns: List of model name patterns this profile matches.
        min_ram_gb: Minimum RAM in GB.
        min_storage_gb: Minimum storage in GB.
        display: Display configuration.
        power: Power management configuration.
        boot: Bootloader configuration.
        software: Software and driver configuration.
        branding: Branding and theme configuration.
        description: Human-readable description of this profile.
        version: Profile version.
    """

    vendor: OEMVendor = OEMVendor.GENERIC
    device_class: DeviceClass = DeviceClass.DESKTOP
    model_patterns: list[str] = field(default_factory=list)
    min_ram_gb: float = 0.0
    min_storage_gb: float = 0.0
    display: OEMDisplayConfig = field(default_factory=OEMDisplayConfig)
    power: OEMPowerConfig = field(default_factory=OEMPowerConfig)
    boot: OEMBootConfig = field(default_factory=OEMBootConfig)
    software: OEMSoftwareConfig = field(default_factory=OEMSoftwareConfig)
    branding: OEMBrandingConfig = field(default_factory=OEMBrandingConfig)
    description: str = ""
    version: str = "1.0"

    def matches_hardware(self, hardware: HardwareProfile) -> bool:
        """Check if this profile matches detected hardware.

        Args:
            hardware: Detected hardware profile.

        Returns:
            True if this profile is suitable for the hardware.
        """
        if self.min_ram_gb > 0 and hardware.memory_total_gb < self.min_ram_gb:
            return False
        if self.min_storage_gb > 0 and hardware.total_disk_gb < self.min_storage_gb:
            return False
        return True

    def get_config_yaml(self) -> str:
        """Generate AIOS config.yaml content for this OEM profile."""
        return f"""# AIOS Configuration — {self.branding.vendor_name} {self.branding.product_name}
# Auto-generated from OEM profile v{self.version}
# Generated for: {self.device_class.value} ({self.description})

project_name: "aios-{self.vendor.value}"

logging:
  level: info
  json_format: true

memory:
  enabled: true
  session:
    capacity: 500
    default_ttl_seconds: 3600

workflow:
  enabled: true
  max_concurrent_tasks: 5

events:
  enabled: true
  max_history: 10000

desktop:
  enabled: true
  compositor:
    target_frame_rate: {self.display.refresh_rate}
  theme:
    mode: {self.branding.theme_mode}
    primary_color: "{self.branding.accent_color}"
    background_color: "{self.branding.background_color}"
  ai_overlay_enabled: true
  voice_enabled: true
  display:
    default_resolution: "{self.display.default_resolution}"
    scaling_factor: {self.display.scaling_factor}

oem:
  vendor: "{self.vendor.value}"
  product: "{self.branding.product_name}"
  device_class: "{self.device_class.value}"
  version: "{self.version}"
"""

    def to_dict(self) -> dict[str, Any]:
        return {
            "vendor": self.vendor.value,
            "device_class": self.device_class.value,
            "model_patterns": self.model_patterns,
            "display": {
                "default_resolution": self.display.default_resolution,
                "scaling_factor": self.display.scaling_factor,
                "primary_gpu": self.display.primary_gpu,
                "enable_hdr": self.display.enable_hdr,
                "refresh_rate": self.display.refresh_rate,
            },
            "power": {
                "performance_profile": self.power.performance_profile,
                "battery_threshold": self.power.battery_threshold,
                "enable_wake_on_lan": self.power.enable_wake_on_lan,
            },
            "software": {
                "preinstalled_packages": self.software.preinstalled_packages,
                "services_to_enable": self.software.services_to_enable,
            },
            "branding": {
                "vendor_name": self.branding.vendor_name,
                "product_name": self.branding.product_name,
                "accent_color": self.branding.accent_color,
                "theme_mode": self.branding.theme_mode,
            },
            "description": self.description,
            "version": self.version,
        }


# ── Built-in OEM Profiles ─────────────────────────────────────────────


GENERIC_DESKTOP = OEMProfile(
    vendor=OEMVendor.GENERIC,
    device_class=DeviceClass.DESKTOP,
    description="Generic desktop computer",
    min_ram_gb=4.0,
    branding=OEMBrandingConfig(
        vendor_name="Generic PC",
        product_name="AIOS Desktop",
    ),
)


MACBOOK_AIR_M1 = OEMProfile(
    vendor=OEMVendor.APPLE,
    device_class=DeviceClass.LAPTOP,
    model_patterns=["MacBookAir10,1", "Mac14,2"],
    min_ram_gb=8.0,
    display=OEMDisplayConfig(
        default_resolution="2560x1600",
        scaling_factor=2.0,
        primary_gpu="integrated",
        refresh_rate=60,
    ),
    power=OEMPowerConfig(
        performance_profile="balanced",
        s2idle_supported=True,
    ),
    branding=OEMBrandingConfig(
        vendor_name="Apple",
        product_name="MacBook Air (M1)",
        accent_color="#00f0ff",
    ),
    description="Apple MacBook Air with M1 chip",
)


MACBOOK_PRO_M1 = OEMProfile(
    vendor=OEMVendor.APPLE,
    device_class=DeviceClass.LAPTOP,
    model_patterns=["MacBookPro18,", "MacBookPro17,", "Mac14,", "Mac15,"],
    min_ram_gb=16.0,
    display=OEMDisplayConfig(
        default_resolution="3024x1964",
        scaling_factor=2.0,
        primary_gpu="integrated",
        refresh_rate=120,
        enable_hdr=True,
    ),
    power=OEMPowerConfig(
        performance_profile="balanced",
        s2idle_supported=True,
    ),
    branding=OEMBrandingConfig(
        vendor_name="Apple",
        product_name="MacBook Pro",
        accent_color="#00f0ff",
    ),
    description="Apple MacBook Pro with Apple Silicon",
)


DELL_XPS = OEMProfile(
    vendor=OEMVendor.DELL,
    device_class=DeviceClass.LAPTOP,
    model_patterns=["XPS 13", "XPS 15", "XPS 17"],
    min_ram_gb=8.0,
    display=OEMDisplayConfig(
        default_resolution="1920x1200",
        scaling_factor=1.0,
        primary_gpu="auto",
        refresh_rate=60,
    ),
    power=OEMPowerConfig(
        performance_profile="balanced",
        battery_threshold=80,
    ),
    software=OEMSoftwareConfig(
        preinstalled_packages=["dell-command-configure", "i8kutils"],
        kernel_modules=["dell-smbios", "dell-wmi"],
    ),
    branding=OEMBrandingConfig(
        vendor_name="Dell",
        product_name="XPS Series",
        accent_color="#007db8",
    ),
    description="Dell XPS laptop series",
)


LENOVO_THINKPAD = OEMProfile(
    vendor=OEMVendor.LENOVO,
    device_class=DeviceClass.LAPTOP,
    model_patterns=["ThinkPad X1", "ThinkPad T", "ThinkPad P"],
    min_ram_gb=8.0,
    display=OEMDisplayConfig(
        default_resolution="1920x1080",
        scaling_factor=1.0,
        primary_gpu="auto",
        refresh_rate=60,
    ),
    power=OEMPowerConfig(
        performance_profile="balanced",
        battery_threshold=80,
    ),
    software=OEMSoftwareConfig(
        preinstalled_packages=["tp-smapi-dkms", "thinkfan", "tlp"],
        kernel_modules=["thinkpad_acpi"],
        services_to_enable=["thinkfan", "tlp"],
    ),
    branding=OEMBrandingConfig(
        vendor_name="Lenovo",
        product_name="ThinkPad",
        accent_color="#1a8cff",
    ),
    description="Lenovo ThinkPad laptop series",
)


FRAMEWORK_LAPTOP = OEMProfile(
    vendor=OEMVendor.FRAMEWORK,
    device_class=DeviceClass.LAPTOP,
    model_patterns=["Framework"],
    min_ram_gb=8.0,
    display=OEMDisplayConfig(
        default_resolution="2256x1504",
        scaling_factor=1.5,
        primary_gpu="auto",
        refresh_rate=60,
    ),
    power=OEMPowerConfig(
        performance_profile="balanced",
        battery_threshold=80,
    ),
    software=OEMSoftwareConfig(
        kernel_modules=["framework-laptop-kmod"],
        udev_rules=[
            'ACTION=="add", SUBSYSTEM=="thunderbolt", ATTR{authorized}="0"',
        ],
    ),
    branding=OEMBrandingConfig(
        vendor_name="Framework",
        product_name="Framework Laptop",
        accent_color="#ff5722",
    ),
    description="Framework modular laptop",
)


RASPBERRY_PI_5 = OEMProfile(
    vendor=OEMVendor.RASPBERRY_PI,
    device_class=DeviceClass.SINGLE_BOARD,
    model_patterns=["Raspberry Pi 5", "RPi5"],
    min_ram_gb=4.0,
    display=OEMDisplayConfig(
        default_resolution="1920x1080",
        scaling_factor=1.0,
        primary_gpu="integrated",
        refresh_rate=60,
    ),
    power=OEMPowerConfig(
        performance_profile="powersave",
        enable_pcie_aspm=True,
    ),
    software=OEMSoftwareConfig(
        preinstalled_packages=["raspberrypi-firmware", "raspberrypi-bootloader"],
        kernel_modules=["bcm2712", "i2c-dev", "spi-bcm2835"],
        services_to_disable=["bluetooth"],
    ),
    branding=OEMBrandingConfig(
        vendor_name="Raspberry Pi Foundation",
        product_name="Raspberry Pi 5",
        accent_color="#bc1142",
    ),
    description="Raspberry Pi 5 single-board computer",
)

SYSTEM76_ORVP = OEMProfile(
    vendor=OEMVendor.SYSTEM76,
    device_class=DeviceClass.LAPTOP,
    model_patterns=["Oryx Pro", "Galago Pro", "Lemur Pro", "Darter Pro"],
    min_ram_gb=16.0,
    display=OEMDisplayConfig(
        default_resolution="1920x1080",
        scaling_factor=1.0,
        primary_gpu="discrete",
        refresh_rate=144,
    ),
    power=OEMPowerConfig(
        performance_profile="performance",
        battery_threshold=80,
    ),
    software=OEMSoftwareConfig(
        preinstalled_packages=["system76-firmware", "system76-driver", "system76-power"],
        services_to_enable=["system76-power", "system76-firmware-daemon"],
    ),
    branding=OEMBrandingConfig(
        vendor_name="System76",
        product_name="Oryx Pro",
        accent_color="#e95420",
    ),
    description="System76 Oryx Pro laptop",
)


# ── Pre-built Profile Registry ────────────────────────────────────────

BUILTIN_PROFILES: dict[str, OEMProfile] = {
    "generic-desktop": GENERIC_DESKTOP,
    "macbook-air-m1": MACBOOK_AIR_M1,
    "macbook-pro-m1": MACBOOK_PRO_M1,
    "dell-xps": DELL_XPS,
    "lenovo-thinkpad": LENOVO_THINKPAD,
    "framework-laptop": FRAMEWORK_LAPTOP,
    "raspberry-pi-5": RASPBERRY_PI_5,
    "system76-orvp": SYSTEM76_ORVP,
}


class OEMProfileManager:
    """Manages OEM configuration profiles for AIOS.

    Features:
    - Auto-detection of matching hardware profile from hardware detection
    - Built-in profiles for popular devices
    - Custom profile creation and persistence
    - Profile export for ISO building
    - Config YAML generation
    """

    def __init__(self, profiles_dir: str = "~/.aios/oem") -> None:
        self._profiles: dict[str, OEMProfile] = dict(BUILTIN_PROFILES)
        self._profiles_dir = Path(profiles_dir).expanduser().resolve()
        self._profiles_dir.mkdir(parents=True, exist_ok=True)
        self._load_custom_profiles()

    # ── Profile Management ──────────────────────────────────────────

    def list_profiles(self) -> list[dict[str, Any]]:
        """List all available OEM profiles.

        Returns:
            List of profile summaries.
        """
        return [
            {
                "id": pid,
                "vendor": p.vendor.value,
                "device_class": p.device_class.value,
                "product": p.branding.product_name,
                "description": p.description,
                "is_builtin": pid in BUILTIN_PROFILES,
            }
            for pid, p in self._profiles.items()
        ]

    def get_profile(self, profile_id: str) -> OEMProfile | None:
        """Get an OEM profile by ID."""
        return self._profiles.get(profile_id)

    def add_profile(self, profile_id: str, profile: OEMProfile) -> OEMProfile:
        """Register a custom OEM profile.

        Args:
            profile_id: Unique profile identifier.
            profile: The OEM profile to add.

        Returns:
            The registered profile.

        Raises:
            ValueError: If a profile with the same ID already exists.
        """
        if profile_id in self._profiles and profile_id in BUILTIN_PROFILES:
            msg = f"Cannot override built-in profile: {profile_id}"
            raise ValueError(msg)
        self._profiles[profile_id] = profile
        self._save_custom_profiles()
        logger.info("Added OEM profile: %s (%s)", profile_id, profile.branding.product_name)
        return profile

    def remove_profile(self, profile_id: str) -> bool:
        """Remove a custom OEM profile.

        Args:
            profile_id: Profile ID to remove.

        Returns:
            True if removed, False if not found or built-in.
        """
        if profile_id in BUILTIN_PROFILES:
            logger.warning("Cannot remove built-in OEM profile: %s", profile_id)
            return False
        if profile_id in self._profiles:
            del self._profiles[profile_id]
            self._save_custom_profiles()
            logger.info("Removed OEM profile: %s", profile_id)
            return True
        return False

    # ── Hardware Matching ──────────────────────────────────────────

    def detect_profile(self, hardware: HardwareProfile) -> tuple[str, OEMProfile] | None:
        """Auto-detect the best OEM profile for detected hardware.

        Args:
            hardware: Detected hardware profile.

        Returns:
            Tuple of (profile_id, profile) if match found, None otherwise.
        """
        # Check model patterns first
        for pid, profile in self._profiles.items():
            for pattern in profile.model_patterns:
                if pattern.lower() in hardware.cpu_model.lower():
                    if profile.matches_hardware(hardware):
                        return pid, profile

        # Fall back to device class
        for pid, profile in self._profiles.items():
            if not profile.model_patterns and profile.matches_hardware(hardware):
                return pid, profile

        # Return generic
        return "generic-desktop", self._profiles.get("generic-desktop", GENERIC_DESKTOP)

    def suggest_profiles(self, hardware: HardwareProfile) -> list[tuple[str, OEMProfile]]:
        """Suggest compatible profiles for given hardware.

        Args:
            hardware: Detected hardware profile.

        Returns:
            List of (profile_id, profile) sorted by match quality.
        """
        suggestions: list[tuple[str, OEMProfile]] = []
        for pid, profile in self._profiles.items():
            if profile.matches_hardware(hardware):
                suggestions.append((pid, profile))

        # Sort by model pattern match quality
        def _score(item: tuple[str, OEMProfile]) -> int:
            _, p = item
            matches = sum(
                1 for pattern in p.model_patterns if pattern.lower() in hardware.cpu_model.lower()
            )
            return matches

        suggestions.sort(key=_score, reverse=True)
        return suggestions

    # ── Configuration Generation ────────────────────────────────────

    def generate_config(self, profile_id: str) -> str:
        """Generate AIOS config.yaml content from an OEM profile.

        Args:
            profile_id: Profile ID to generate from.

        Returns:
            config.yaml content string.

        Raises:
            ValueError: If the profile is not found.
        """
        profile = self._profiles.get(profile_id)
        if not profile:
            msg = f"OEM profile not found: {profile_id}"
            raise ValueError(msg)
        return profile.get_config_yaml()

    def export_profile(
        self, profile_id: str, output_path: str | Path | None = None
    ) -> dict[str, Any]:
        """Export an OEM profile to a JSON file.

        Args:
            profile_id: Profile ID to export.
            output_path: Output file path. If None, uses profiles_dir.

        Returns:
            Dict with profile data.

        Raises:
            ValueError: If the profile is not found.
        """
        profile = self._profiles.get(profile_id)
        if not profile:
            msg = f"OEM profile not found: {profile_id}"
            raise ValueError(msg)

        data = profile.to_dict()
        data["profile_id"] = profile_id

        if output_path:
            output = Path(output_path)
            output.write_text(json.dumps(data, indent=2))
            logger.info("Exported OEM profile to %s", output)

        return data

    # ── Stats ───────────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        """Get OEM profile manager statistics."""
        return {
            "total_profiles": len(self._profiles),
            "builtin_profiles": len(BUILTIN_PROFILES),
            "custom_profiles": len(self._profiles) - len(BUILTIN_PROFILES),
            "vendors": list({p.vendor.value for p in self._profiles.values()}),
            "device_classes": list({p.device_class.value for p in self._profiles.values()}),
        }

    # ── Persistence ─────────────────────────────────────────────────

    def _save_custom_profiles(self) -> None:
        """Save custom profiles to disk."""
        try:
            custom = {
                pid: p.to_dict() for pid, p in self._profiles.items() if pid not in BUILTIN_PROFILES
            }
            if not custom:
                return
            profile_file = self._profiles_dir / "custom_profiles.json"
            profile_file.write_text(json.dumps(custom, indent=2))
        except Exception as e:
            logger.warning("Failed to save OEM profiles: %s", e)

    def _load_custom_profiles(self) -> None:
        """Load custom profiles from disk."""
        try:
            profile_file = self._profiles_dir / "custom_profiles.json"
            if not profile_file.exists():
                return
            data = json.loads(profile_file.read_text())
            for pid, pdata in data.items():
                if pid in BUILTIN_PROFILES:
                    continue
                profile = _profile_from_dict(pdata)
                self._profiles[pid] = profile
            logger.info("Loaded %d custom OEM profiles", len(data))
        except Exception as e:
            logger.warning("Failed to load OEM profiles: %s", e)


def _profile_from_dict(data: dict[str, Any]) -> OEMProfile:
    """Create an OEMProfile from a dict (deserialization)."""
    vendor = OEMVendor(data.get("vendor", "generic"))
    device = DeviceClass(data.get("device_class", "desktop"))

    display_data = data.get("display", {})
    power_data = data.get("power", {})
    boot_data = data.get("boot", {})
    software_data = data.get("software", {})
    branding_data = data.get("branding", {})

    return OEMProfile(
        vendor=vendor,
        device_class=device,
        model_patterns=data.get("model_patterns", []),
        min_ram_gb=data.get("min_ram_gb", 0.0),
        min_storage_gb=data.get("min_storage_gb", 0.0),
        display=OEMDisplayConfig(
            default_resolution=display_data.get("default_resolution", "1920x1080"),
            scaling_factor=display_data.get("scaling_factor", 1.0),
            primary_gpu=display_data.get("primary_gpu", "auto"),
            enable_hdr=display_data.get("enable_hdr", False),
            refresh_rate=display_data.get("refresh_rate", 60),
            multiple_monitors=display_data.get("multiple_monitors", False),
        ),
        power=OEMPowerConfig(
            performance_profile=power_data.get("performance_profile", "balanced"),
            battery_threshold=power_data.get("battery_threshold", 80),
            enable_wake_on_lan=power_data.get("enable_wake_on_lan", False),
            enable_audio_power_save=power_data.get("enable_audio_power_save", True),
            enable_pcie_aspm=power_data.get("enable_pcie_aspm", True),
            s2idle_supported=power_data.get("s2idle_supported", False),
        ),
        boot=OEMBootConfig(
            kernel_params=boot_data.get("kernel_params", []),
            timeout=boot_data.get("timeout", 3),
        ),
        software=OEMSoftwareConfig(
            preinstalled_packages=software_data.get("preinstalled_packages", []),
            kernel_modules=software_data.get("kernel_modules", []),
            services_to_enable=software_data.get("services_to_enable", []),
            services_to_disable=software_data.get("services_to_disable", []),
            udev_rules=software_data.get("udev_rules", []),
        ),
        branding=OEMBrandingConfig(
            vendor_name=branding_data.get("vendor_name", "AIOS"),
            product_name=branding_data.get("product_name", "AIOS Device"),
            accent_color=branding_data.get("accent_color", "#00f0ff"),
            theme_mode=branding_data.get("theme_mode", "dark"),
            support_url=branding_data.get("support_url", ""),
        ),
        description=data.get("description", ""),
        version=data.get("version", "1.0"),
    )
