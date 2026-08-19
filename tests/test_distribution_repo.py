"""Unit tests for aios.distribution.repo — PackageRepo, AIOSPackage, RepoConfig.

Uses tmp_path fixtures for filesystem operations.
"""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

from aios.distribution.repo import AIOSPackage, PackageRepo, RepoConfig

# ──────────────────────────────────────────────
# AIOSPackage Tests
# ──────────────────────────────────────────────


class TestAIOSPackage:
    """Test the AIOSPackage dataclass."""

    def test_default_package(self) -> None:
        """Default package should have sensible defaults."""
        pkg = AIOSPackage(name="test-pkg", version="1.0.0")
        assert pkg.name == "test-pkg"
        assert pkg.version == "1.0.0"
        assert pkg.description == ""
        assert pkg.author == "AIOS Contributors"
        assert pkg.license_type == "MIT"
        assert pkg.dependencies == []
        assert pkg.arch == "x86_64"
        assert pkg.category == "core"
        assert pkg.created_at is not None

    def test_custom_package(self) -> None:
        """Custom values should be preserved."""
        pkg = AIOSPackage(
            name="my-app",
            version="2.1.0",
            description="A test application",
            author="Test Author",
            license_type="GPL-3.0",
            dependencies=["libfoo", "libbar"],
            arch="aarch64",
            category="extra",
            checksum="abc123",
            size_bytes=1024000,
            source_url="https://example.com/pkg.tar.gz",
        )
        assert pkg.name == "my-app"
        assert pkg.version == "2.1.0"
        assert pkg.description == "A test application"
        assert pkg.author == "Test Author"
        assert pkg.license_type == "GPL-3.0"
        assert pkg.dependencies == ["libfoo", "libbar"]
        assert pkg.arch == "aarch64"
        assert pkg.category == "extra"
        assert pkg.checksum == "abc123"
        assert pkg.size_bytes == 1024000
        assert pkg.source_url == "https://example.com/pkg.tar.gz"


# ──────────────────────────────────────────────
# RepoConfig Tests
# ──────────────────────────────────────────────


class TestRepoConfig:
    """Test the RepoConfig dataclass."""

    def test_default_config(self) -> None:
        """Default config should have sensible defaults."""
        config = RepoConfig()
        assert config.repo_name == "aios"
        assert config.repo_root == "/var/lib/aios/packages"
        assert config.arch == "x86_64"
        assert config.repo_server == "https://packages.aios.org"
        assert config.gpg_signing is False

    def test_custom_config(self) -> None:
        """Custom values should be preserved."""
        config = RepoConfig(
            repo_name="test-repo",
            repo_root="/tmp/test-packages",
            arch="aarch64",
            gpg_signing=True,
            gpg_key="A1B2C3D4",
        )
        assert config.repo_name == "test-repo"
        assert config.repo_root == "/tmp/test-packages"
        assert config.arch == "aarch64"
        assert config.gpg_signing is True


# ──────────────────────────────────────────────
# PackageRepo Tests (with tmp_path)
# ──────────────────────────────────────────────


class TestPackageRepoInit:
    """Test PackageRepo initialization."""

    def test_default_init(self) -> None:
        """Repo should initialize with default config."""
        repo = PackageRepo()
        assert repo._config.repo_name == "aios"

    def test_custom_init(self) -> None:
        """Repo should accept custom config."""
        config = RepoConfig(repo_name="custom")
        repo = PackageRepo(config)
        assert repo._config.repo_name == "custom"


class TestIndexPackage:
    """Test package indexing into the repository."""

    def test_index_package_creates_file(self, tmp_path: Path) -> None:
        """Indexing should create a JSON metadata file."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        pkg = AIOSPackage(name="hello-world", version="1.0.0")
        result_path = repo.index_package(pkg)

        assert result_path.exists()
        assert result_path.name == "hello-world.json"

    def test_index_package_content(self, tmp_path: Path) -> None:
        """Indexed package JSON should have correct content."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        pkg = AIOSPackage(
            name="my-tool",
            version="2.0.0",
            description="A useful tool",
            dependencies=["python", "libc"],
            category="extra",
        )
        repo.index_package(pkg)

        metadata = json.loads((tmp_path / "packages" / "extra" / "my-tool.json").read_text())
        assert metadata["name"] == "my-tool"
        assert metadata["version"] == "2.0.0"
        assert metadata["description"] == "A useful tool"
        assert metadata["dependencies"] == ["python", "libc"]
        assert metadata["category"] == "extra"

    def test_index_multiple_categories(self, tmp_path: Path) -> None:
        """Packages in different categories should go to different dirs."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        pkg1 = AIOSPackage(name="core-pkg", version="1.0", category="core")
        pkg2 = AIOSPackage(name="extra-pkg", version="2.0", category="extra")

        repo.index_package(pkg1)
        repo.index_package(pkg2)

        assert (tmp_path / "packages" / "core" / "core-pkg.json").exists()
        assert (tmp_path / "packages" / "extra" / "extra-pkg.json").exists()


class TestRemovePackage:
    """Test package removal."""

    def test_remove_existing_package(self, tmp_path: Path) -> None:
        """Removing an existing package should return True."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        pkg = AIOSPackage(name="temp-pkg", version="1.0")
        repo.index_package(pkg)
        assert (tmp_path / "packages" / "core" / "temp-pkg.json").exists()

        result = repo.remove_package("temp-pkg")
        assert result is True
        assert not (tmp_path / "packages" / "core" / "temp-pkg.json").exists()

    def test_remove_nonexistent_package(self, tmp_path: Path) -> None:
        """Removing a non-existent package should return False."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        result = repo.remove_package("nonexistent")
        assert result is False

    def test_remove_from_category(self, tmp_path: Path) -> None:
        """Removing should respect the category parameter."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(AIOSPackage(name="pkg", version="1.0", category="core"))
        repo.index_package(AIOSPackage(name="pkg", version="1.0", category="extra"))

        assert repo.remove_package("pkg", category="core") is True
        # Extra package should still exist
        assert (tmp_path / "packages" / "extra" / "pkg.json").exists()


class TestGetPackage:
    """Test retrieving package metadata."""

    def test_get_existing_package(self, tmp_path: Path) -> None:
        """Getting an existing package should return its metadata."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        pkg = AIOSPackage(name="get-me", version="3.0")
        repo.index_package(pkg)

        metadata = repo.get_package("get-me")
        assert metadata is not None
        assert metadata["name"] == "get-me"
        assert metadata["version"] == "3.0"

    def test_get_nonexistent_package(self, tmp_path: Path) -> None:
        """Getting a non-existent package should return None."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        metadata = repo.get_package("ghost")
        assert metadata is None


class TestListPackages:
    """Test listing packages."""

    def test_list_all_packages(self, tmp_path: Path) -> None:
        """Listing all packages should return all indexed packages."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(AIOSPackage(name="alpha", version="1.0"))
        repo.index_package(AIOSPackage(name="beta", version="2.0", category="extra"))

        packages = repo.list_packages()
        assert len(packages) == 2

    def test_list_by_category(self, tmp_path: Path) -> None:
        """Listing by category should filter results."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(AIOSPackage(name="core-app", version="1.0", category="core"))
        repo.index_package(AIOSPackage(name="extra-app", version="2.0", category="extra"))

        core_pkgs = repo.list_packages(category="core")
        assert len(core_pkgs) == 1
        assert core_pkgs[0]["name"] == "core-app"

    def test_list_sorted_alphabetically(self, tmp_path: Path) -> None:
        """List should return packages sorted by name."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(AIOSPackage(name="z-pkg", version="1.0"))
        repo.index_package(AIOSPackage(name="a-pkg", version="1.0"))
        repo.index_package(AIOSPackage(name="m-pkg", version="1.0"))

        packages = repo.list_packages()
        names = [p["name"] for p in packages]
        assert names == ["a-pkg", "m-pkg", "z-pkg"]

    def test_list_empty_repo(self, tmp_path: Path) -> None:
        """Empty repo should return empty list."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        packages = repo.list_packages()
        assert packages == []


class TestGetAvailableUpdates:
    """Test available updates (stub)."""

    def test_get_available_updates_returns_empty(self) -> None:
        """Currently stubbed, should return empty list."""
        repo = PackageRepo()
        updates = repo.get_available_updates()
        assert updates == []


class TestBuildRepoDB:
    """Test building the repository database."""

    def test_build_repo_db_creates_file(self, tmp_path: Path) -> None:
        """Building repo DB should create a .db.tar.gz file."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(AIOSPackage(name="pkg1", version="1.0"))
        db_path = repo.build_repo_db()

        assert db_path.exists()
        assert db_path.name == "aios.db.tar.gz"

    def test_build_repo_db_with_packages(self, tmp_path: Path) -> None:
        """Repo DB should contain entries for all indexed packages."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(
            AIOSPackage(
                name="hello",
                version="1.0.0",
                description="Hello package",
                source_url="https://example.com",
                dependencies=["libx"],
            )
        )

        db_path = repo.build_repo_db()

        # Verify the tar.gz contains desc files with correct format
        with tarfile.open(db_path, "r:gz") as tar:
            names = tar.getnames()
            assert any("hello" in n for n in names)
            # Find the desc file and check content
            desc_member = tar.extractfile("hello-1.0.0/desc")
            assert desc_member is not None
            content = desc_member.read().decode()
            assert "%NAME%" in content
            assert "hello" in content
            assert "%VERSION%" in content
            assert "1.0.0" in content
            assert "%DESC%" in content
            assert "Hello package" in content
            assert "%DEPENDS%" in content
            assert "libx" in content

    def test_build_repo_db_empty(self, tmp_path: Path) -> None:
        """Building repo DB with no packages should create empty archive."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        db_path = repo.build_repo_db()
        assert db_path.exists()

        with tarfile.open(db_path, "r:gz") as tar:
            assert len(tar.getnames()) == 0

    def test_build_repo_db_multiple_packages(self, tmp_path: Path) -> None:
        """Repo DB with multiple packages should contain all entries."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(AIOSPackage(name="alpha", version="1.0"))
        repo.index_package(AIOSPackage(name="beta", version="2.0"))

        db_path = repo.build_repo_db()
        with tarfile.open(db_path, "r:gz") as tar:
            names = tar.getnames()
            assert any("alpha" in n for n in names)
            assert any("beta" in n for n in names)


class TestUpdateManifest:
    """Test update manifest generation."""

    def test_manifest_structure(self, tmp_path: Path) -> None:
        """Update manifest should have all required fields."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        manifest = repo.generate_update_manifest()
        assert "distro_name" in manifest
        assert manifest["distro_name"] == "AIOS Linux"
        assert "version" in manifest
        assert "update_id" in manifest
        assert "generated_at" in manifest
        assert "packages" in manifest
        assert "total_packages" in manifest

    def test_manifest_with_packages(self, tmp_path: Path) -> None:
        """Manifest should include indexed packages."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        repo.index_package(
            AIOSPackage(
                name="my-pkg",
                version="1.5.0",
                checksum="abc123def456",
                size_bytes=500000,
            )
        )

        manifest = repo.generate_update_manifest()
        assert manifest["total_packages"] == 1
        pkg = manifest["packages"][0]
        assert pkg["name"] == "my-pkg"
        assert pkg["version"] == "1.5.0"
        assert pkg["checksum"] == "abc123def456"
        assert pkg["size_bytes"] == 500000


class TestCheckUpdates:
    """Test the update checking mechanism."""

    def test_check_updates_no_update(self, tmp_path: Path) -> None:
        """Same version should report no update available."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        result = repo.check_updates("0.1.0")
        assert result["has_update"] is False
        assert result["current_version"] == "0.1.0"
        assert result["update_count"] == 0

    def test_check_updates_available(self, tmp_path: Path) -> None:
        """Different version should report update available."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        # Index a package so update_count is > 0
        repo.index_package(AIOSPackage(name="some-pkg", version="1.0"))

        # Manifest version is hardcoded as "0.1.0"
        result = repo.check_updates("0.0.9")
        assert result["has_update"] is True
        assert result["update_count"] > 0
        assert result["manifest"] is not None

    def test_check_updates_manifest_none_when_same(self, tmp_path: Path) -> None:
        """Manifest should be None when no update available."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        result = repo.check_updates("0.1.0")
        assert result["manifest"] is None


class TestPacmanConf:
    """Test pacman.conf generation."""

    def test_default_pacman_conf(self) -> None:
        """Default pacman.conf should include AIOS repo."""
        repo = PackageRepo()
        conf = repo.generate_pacman_conf(include_aios_repo=True)

        assert "[options]" in conf
        assert "Architecture = x86_64" in conf
        assert "[core]" in conf
        assert "[extra]" in conf
        assert "[community]" in conf
        assert "[aios]" in conf
        assert "packages.aios.org" in conf

    def test_pacman_conf_without_aios_repo(self) -> None:
        """Without AIOS repo flag, should exclude AIOS section."""
        repo = PackageRepo()
        conf = repo.generate_pacman_conf(include_aios_repo=False)

        assert "[aios]" not in conf
        assert "[core]" in conf
        assert "[extra]" in conf

    def test_pacman_conf_custom_repo(self) -> None:
        """Custom repo config should be reflected in conf."""
        config = RepoConfig(
            repo_name="my-repo",
            repo_server="https://my-mirror.com/aios",
            arch="aarch64",
        )
        repo = PackageRepo(config)
        conf = repo.generate_pacman_conf(include_aios_repo=True)

        assert "Architecture = aarch64" in conf
        assert "[my-repo]" in conf
        assert "my-mirror.com" in conf


class TestUpdateScript:
    """Test update script generation."""

    def test_script_contains_aios(self) -> None:
        """Update script should reference AIOS."""
        repo = PackageRepo()
        script = repo.generate_update_script()

        assert "#!/bin/bash" in script
        assert "AIOS" in script
        assert "pacman -Syu" in script
        assert "pip install" in script

    def test_script_has_version_check(self) -> None:
        """Update script should include version check."""
        repo = PackageRepo()
        script = repo.generate_update_script()

        assert "CURRENT_VERSION" in script
        assert "AIOS_VERSION" in script


# ──────────────────────────────────────────────
# Integration Tests
# ──────────────────────────────────────────────


class TestPackageRepoFullWorkflow:
    """Test a complete package repository workflow."""

    def test_full_index_remove_list_cycle(self, tmp_path: Path) -> None:
        """Full workflow: index, list, remove, list again."""
        config = RepoConfig(repo_root=str(tmp_path))
        repo = PackageRepo(config)

        # Start empty
        assert repo.list_packages() == []

        # Index packages
        repo.index_package(AIOSPackage(name="first", version="1.0"))
        repo.index_package(AIOSPackage(name="second", version="2.0"))
        assert len(repo.list_packages()) == 2

        # Get specific package
        pkg = repo.get_package("first")
        assert pkg is not None
        assert pkg["version"] == "1.0"

        # Remove one
        assert repo.remove_package("first") is True
        assert len(repo.list_packages()) == 1

        # Build repo DB
        db_path = repo.build_repo_db()
        assert db_path.exists()

        # Generate manifest
        manifest = repo.generate_update_manifest()
        assert manifest["total_packages"] == 1
        assert manifest["packages"][0]["name"] == "second"
