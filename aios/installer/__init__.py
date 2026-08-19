"""AIOS Installer — Guided terminal-based OS installation for the AIOS Arch Linux distribution."""

from aios.installer.app import run_installer
from aios.installer.engine import (
    INSTALL_PHASE_ORDER,
    InstallConfig,
    InstallerEngine,
    InstallPhase,
    PartitionConfig,
)

__all__ = [
    "INSTALL_PHASE_ORDER",
    "InstallConfig",
    "InstallerEngine",
    "InstallPhase",
    "PartitionConfig",
    "run_installer",
]
