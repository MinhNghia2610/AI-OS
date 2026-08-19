"""AIOS Package Repository — Package management and update mechanism for the distro.

Provides the tooling for AIOS package repositories, enabling
package installation, updates, and dependency management
for the AIOS Arch Linux distribution.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class AIOSPackage:
    """Metadata for an AIOS package in the repository."""

    name: str
    version: str
    description: str = ""
    author: str = "AIOS Contributors"
    license_type: str = "MIT"
    dependencies: list[str] = field(default_factory=list)
    arch: str = "x86_64"
    category: str = "core"  # core, extra, community, aur
    checksum: str = ""
    size_bytes: int = 0
    source_url: str = ""
    install_script: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class RepoConfig:
    """Configuration for the AIOS package repository."""

    repo_name: str = "aios"
    repo_root: str = "/var/lib/aios/packages"
    gpg_key: str = ""
    gpg_signing: bool = False
    arch: str = "x86_64"
    repo_server: str = "https://packages.aios.org"


class PackageRepo:
    """Manages the AIOS package repository.

    Handles package indexing, repository database management,
    and update manifests for the distribution's update mechanism.
    """

    def __init__(self, config: RepoConfig | None = None) -> None:
        self._config = config or RepoConfig()

    # ─── Package Indexing ──────────────────────────

    def index_package(self, package: AIOSPackage) -> Path:
        """Index a package in the repository database.

        Creates a JSON metadata file in the repo structure.

        Args:
            package: The package to index.

        Returns:
            Path to the created metadata file.
        """
        repo_path = Path(self._config.repo_root)
        category_dir = repo_path / "packages" / package.category
        category_dir.mkdir(parents=True, exist_ok=True)

        metadata_path = category_dir / f"{package.name}.json"
        metadata_path.write_text(
            json.dumps(
                {
                    "name": package.name,
                    "version": package.version,
                    "description": package.description,
                    "author": package.author,
                    "license": package.license_type,
                    "dependencies": package.dependencies,
                    "arch": package.arch,
                    "category": package.category,
                    "checksum": package.checksum,
                    "size_bytes": package.size_bytes,
                    "source_url": package.source_url,
                    "created_at": package.created_at,
                },
                indent=2,
            )
        )

        logger.info("Indexed package: %s v%s", package.name, package.version)
        return metadata_path

    def remove_package(self, package_name: str, category: str = "core") -> bool:
        """Remove a package from the repository index.

        Args:
            package_name: Name of the package to remove.
            category: Package category.

        Returns:
            True if removed, False if not found.
        """
        metadata_path = (
            Path(self._config.repo_root) / "packages" / category / f"{package_name}.json"
        )
        if metadata_path.exists():
            metadata_path.unlink()
            logger.info("Removed package: %s", package_name)
            return True
        return False

    def get_package(self, package_name: str, category: str = "core") -> dict[str, Any] | None:
        """Get metadata for a specific package.

        Args:
            package_name: Package name.
            category: Package category.

        Returns:
            Package metadata dict, or None.
        """
        metadata_path = (
            Path(self._config.repo_root) / "packages" / category / f"{package_name}.json"
        )
        if metadata_path.exists():
            return json.loads(metadata_path.read_text())  # type: ignore[no-any-return]
        return None

    def list_packages(self, category: str | None = None) -> list[dict[str, Any]]:
        """List all packages in the repository.

        Args:
            category: Optional category filter.

        Returns:
            List of package metadata dicts.
        """
        packages: list[dict[str, Any]] = []
        search_dir = Path(self._config.repo_root) / "packages"

        if not search_dir.exists():
            return packages

        if category:
            dirs = [search_dir / category]
        else:
            dirs = [d for d in search_dir.iterdir() if d.is_dir()]

        for d in dirs:
            if d.exists():
                for f in d.glob("*.json"):
                    try:
                        packages.append(json.loads(f.read_text()))
                    except json.JSONDecodeError:
                        logger.warning("Invalid package metadata: %s", f)

        return sorted(packages, key=lambda p: p.get("name", ""))

    def get_available_updates(self) -> list[dict[str, Any]]:
        """Check for available package updates.

        Compares local package versions against the remote repository.

        Returns:
            List of packages with available updates.
        """
        updates: list[dict[str, Any]] = []
        # In a real implementation, this would query the remote repo
        # For now, it's a stub that demonstrates the pattern
        return updates

    # ─── Repository Database ───────────────────────

    def build_repo_db(self) -> Path:
        """Build the repository database file (aios.db.tar.gz).

        Creates a database file compatible with pacman's repo-add format.

        Returns:
            Path to the generated database file.
        """
        repo_path = Path(self._config.repo_root)
        db_path = repo_path / f"{self._config.repo_name}.db.tar.gz"
        packages = self.list_packages()

        # Create temporary directory for database entries
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)

            for pkg in packages:
                entry_dir = tmp_path / f"{pkg['name']}-{pkg['version']}"
                entry_dir.mkdir(parents=True, exist_ok=True)

                # Write desc file in pacman %KEY% format
                # See: https://archlinux.org/pacman/pacman.conf.5.html
                desc_lines = []
                desc_lines.append("%NAME%")
                desc_lines.append(pkg["name"])
                desc_lines.append("")
                desc_lines.append("%VERSION%")
                desc_lines.append(pkg["version"])
                desc_lines.append("")
                desc_lines.append("%DESC%")
                desc_lines.append(pkg.get("description", ""))
                desc_lines.append("")
                desc_lines.append("%URL%")
                desc_lines.append(pkg.get("source_url", ""))
                desc_lines.append("")
                desc_lines.append("%ARCH%")
                desc_lines.append(pkg.get("arch", "x86_64"))
                desc_lines.append("")
                desc_lines.append("%LICENSE%")
                desc_lines.append(pkg.get("license", "MIT"))
                desc_lines.append("")
                if pkg.get("dependencies"):
                    desc_lines.append("%DEPENDS%")
                    for dep in pkg["dependencies"]:
                        desc_lines.append(dep)
                    desc_lines.append("")

                (entry_dir / "desc").write_text("\n".join(desc_lines) + "\n")

            # Create tar.gz archive
            with tarfile.open(db_path, "w:gz") as tar:
                for entry in tmp_path.iterdir():
                    tar.add(entry, arcname=entry.name)

        logger.info("Built repo database: %s (%d packages)", db_path, len(packages))
        return db_path

    # ─── Update Mechanism ──────────────────────────

    def generate_update_manifest(self) -> dict[str, Any]:
        """Generate an update manifest for the distribution's update mechanism.

        Returns:
            Update manifest with version info and package hashes.
        """
        packages = self.list_packages()
        manifest = {
            "distro_name": "AIOS Linux",
            "version": "0.1.0",
            "update_id": hashlib.sha256(datetime.now(UTC).isoformat().encode()).hexdigest()[:16],
            "generated_at": datetime.now(UTC).isoformat(),
            "packages": [
                {
                    "name": pkg["name"],
                    "version": pkg["version"],
                    "checksum": pkg.get("checksum", ""),
                    "size_bytes": pkg.get("size_bytes", 0),
                }
                for pkg in packages
            ],
            "total_packages": len(packages),
        }
        return manifest

    def check_updates(self, current_version: str) -> dict[str, Any]:
        """Check for available updates against a current version.

        Args:
            current_version: Currently installed version.

        Returns:
            Update check result with available updates.
        """
        manifest = self.generate_update_manifest()
        has_update = manifest["version"] != current_version

        return {
            "has_update": has_update,
            "current_version": current_version,
            "latest_version": manifest["version"],
            "update_count": len(manifest["packages"]) if has_update else 0,
            "manifest": manifest if has_update else None,
        }

    def generate_pacman_conf(self, include_aios_repo: bool = True) -> str:
        """Generate pacman.conf content for AIOS distribution.

        Args:
            include_aios_repo: Whether to include the AIOS repo.

        Returns:
            pacman.conf content as a string.
        """
        conf = f"""# /etc/pacman.conf — AIOS Distribution Configuration
#
# Generated by AIOS PackageRepo on {datetime.now().isoformat()}

[options]
RootDir     = /
DBPath      = /var/lib/pacman/
CacheDir    = /var/cache/pacman/pkg/
LogFile     = /var/log/pacman.log
HoldPkg     = pacman glibc
Architecture = {self._config.arch}
SigLevel    = Required DatabaseOptional
LocalFileSigLevel = Optional

# Repositories
[core]
Include = /etc/pacman.d/mirrorlist

[extra]
Include = /etc/pacman.d/mirrorlist

[community]
Include = /etc/pacman.d/mirrorlist
"""
        if include_aios_repo:
            conf += f"""
# AIOS Repository
[{self._config.repo_name}]
Server = {self._config.repo_server}/$arch
SigLevel = Optional TrustAll
"""
        return conf

    def generate_update_script(self) -> str:
        """Generate a shell script for the AIOS update mechanism.

        Returns:
            Shell script content.
        """
        return f"""#!/bin/bash
# AIOS Update Script — Generated on {datetime.now().isoformat()}
set -euo pipefail

echo "==> AIOS Update Check"
echo "    Checking for updates..."

# Check current version
CURRENT_VERSION="${{AIOS_VERSION:-0.1.0}}"
echo "    Current version: $CURRENT_VERSION"

# Fetch update manifest (in production: from update server)
# MANIFEST=$(curl -s https://packages.aios.org/update.json)

# Update packages
echo "==> Updating system packages..."
sudo pacman -Syu --noconfirm

echo "==> Updating AIOS..."
pip install --upgrade aios

echo "==> Update complete!"
"""
