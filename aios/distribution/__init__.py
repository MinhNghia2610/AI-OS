"""AIOS Distribution — installation, packaging, Docker, ISO building,
OEM profiles, update management, and hardware probing."""

from aios.distribution.docker_setup import (
    DockerConfig,
    generate_docker_compose,
    generate_dockerfile,
)
from aios.distribution.hardware import HardwareProber, HardwareProfile
from aios.distribution.installer import InstallConfig, Installer
from aios.distribution.iso_builder import ISOBuilder, ISOConfig
from aios.distribution.oem import (
    BUILTIN_PROFILES,
    DeviceClass,
    OEMBootConfig,
    OEMBrandingConfig,
    OEMDisplayConfig,
    OEMPowerConfig,
    OEMProfile,
    OEMProfileManager,
    OEMSoftwareConfig,
    OEMVendor,
)
from aios.distribution.repo import AIOSPackage, PackageRepo, RepoConfig
from aios.distribution.updater import (
    ReleaseInfo,
    UpdateChannel,
    UpdateCheckResult,
    UpdateDaemon,
    UpdateDaemonConfig,
    UpdateStatus,
)

__all__ = [
    "AIOSPackage",
    "DockerConfig",
    "generate_docker_compose",
    "generate_dockerfile",
    "HardwareProfile",
    "HardwareProber",
    "InstallConfig",
    "Installer",
    "ISOBuilder",
    "ISOConfig",
    "PackageRepo",
    "ReleaseInfo",
    "RepoConfig",
    "UpdateChannel",
    "UpdateCheckResult",
    "UpdateDaemon",
    "UpdateDaemonConfig",
    "UpdateStatus",
    # OEM
    "BUILTIN_PROFILES",
    "DeviceClass",
    "OEMBootConfig",
    "OEMBrandingConfig",
    "OEMDisplayConfig",
    "OEMPowerConfig",
    "OEMProfile",
    "OEMProfileManager",
    "OEMSoftwareConfig",
    "OEMVendor",
]
