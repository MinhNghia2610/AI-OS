"""Tests for the `aios dist` CLI commands (aios/cli/dist_cmd.py)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

import aios.distribution.hardware as hardware_module
import aios.distribution.iso_builder as iso_builder_module
import aios.distribution.updater as updater_module
from aios.cli.app import app

runner = CliRunner()


class FakeBuilder:
    """Stand-in for ISOBuilder."""

    def __init__(self, config) -> None:
        self.config = config
        self._config = config
        self.prereqs: dict[str, bool] = {"mkarchiso": True, "pacman": True}
        self.build_result: dict | None = None

    def check_prerequisites(self) -> dict[str, bool]:
        return self.prereqs

    def build_iso(self) -> dict:
        return self.build_result or {"success": True, "iso_path": "/tmp/aios.iso"}


class TestBuildIso:
    """`aios dist build-iso`."""

    def test_check_only_all_available(self, monkeypatch) -> None:
        monkeypatch.setattr(iso_builder_module, "ISOBuilder", FakeBuilder)
        result = runner.invoke(app, ["dist", "build-iso", "--check"])
        assert result.exit_code == 0
        assert "All prerequisites satisfied" in result.stdout
        assert "mkarchiso" in result.stdout

    def test_check_only_missing_tools(self, monkeypatch) -> None:
        builder = FakeBuilder(None)
        builder.prereqs = {"mkarchiso": False, "pacman": True}
        monkeypatch.setattr(iso_builder_module, "ISOBuilder", lambda config: builder)
        result = runner.invoke(app, ["dist", "build-iso", "--check"])
        assert result.exit_code == 0
        assert "Missing" in result.stdout
        assert "mkarchiso" in result.stdout

    def test_dry_run_shows_plan(self, monkeypatch) -> None:
        monkeypatch.setattr(iso_builder_module, "ISOBuilder", FakeBuilder)
        result = runner.invoke(
            app, ["dist", "build-iso", "--dry-run", "-v", "0.2.0", "-n", "aios-test"]
        )
        assert result.exit_code == 0
        assert "Build Plan (dry-run)" in result.stdout
        assert "aios-test-0.2.0.iso" in result.stdout

    def test_missing_prereqs_fails(self, monkeypatch) -> None:
        builder = FakeBuilder(None)
        builder.prereqs = {"mkarchiso": False}
        monkeypatch.setattr(iso_builder_module, "ISOBuilder", lambda config: builder)
        result = runner.invoke(app, ["dist", "build-iso"])
        assert result.exit_code == 1
        assert "Missing required tools" in result.stdout

    def test_build_success_with_manifest(self, monkeypatch, tmp_path: Path) -> None:
        builder = FakeBuilder(None)
        builder.build_result = {
            "success": True,
            "iso_path": "/tmp/aios-linux-0.1.0.iso",
            "size_mb": 250.5,
            "build_id": "build-123",
            "manifest": {"packages": ["aios"]},
        }
        monkeypatch.setattr(iso_builder_module, "ISOBuilder", lambda config: builder)
        out = str(tmp_path)
        result = runner.invoke(app, ["dist", "build-iso", "-o", out])
        assert result.exit_code == 0
        assert "ISO built successfully" in result.stdout
        assert "build-123" in result.stdout
        assert "250.5 MB" in result.stdout
        assert "manifest.json" in result.stdout

    def test_build_failure(self, monkeypatch) -> None:
        builder = FakeBuilder(None)
        builder.build_result = {
            "success": False,
            "error": "mkarchiso exploded",
            "output": "traceback line",
        }
        monkeypatch.setattr(iso_builder_module, "ISOBuilder", lambda config: builder)
        result = runner.invoke(app, ["dist", "build-iso"])
        assert result.exit_code == 1
        assert "Build failed" in result.stdout
        assert "mkarchiso exploded" in result.stdout


class TestCheckUpdates:
    """`aios dist check-updates`."""

    def _patch(self, monkeypatch, result) -> None:
        class FakeUpdateDaemon:
            def __init__(self, config) -> None:
                self.config = config

            async def check_now(self):
                return result

        monkeypatch.setattr(updater_module, "UpdateDaemon", FakeUpdateDaemon)

    def test_up_to_date(self, monkeypatch) -> None:
        self._patch(
            monkeypatch,
            SimpleNamespace(status="up_to_date", current_version="0.1.0", error=None, release=None),
        )
        result = runner.invoke(app, ["dist", "check-updates", "-c", "beta"])
        assert result.exit_code == 0
        assert "up to date" in result.stdout
        assert "beta" in result.stdout

    def test_update_available(self, monkeypatch) -> None:
        self._patch(
            monkeypatch,
            SimpleNamespace(
                status="update_available",
                current_version="0.1.0",
                latest_version="1.0.0",
                checked_at="2025-06-01",
                error=None,
                release=None,
            ),
        )
        result = runner.invoke(app, ["dist", "check-updates"])
        assert result.exit_code == 0
        assert "Update Available" in result.stdout
        assert "v1.0.0" in result.stdout

    def test_failed(self, monkeypatch) -> None:
        self._patch(
            monkeypatch,
            SimpleNamespace(
                status="failed", current_version="0.1.0", error="server down", release=None
            ),
        )
        result = runner.invoke(app, ["dist", "check-updates"])
        assert result.exit_code == 0
        assert "server down" in result.stdout

    def test_unknown_status(self, monkeypatch) -> None:
        self._patch(
            monkeypatch,
            SimpleNamespace(
                status="maintenance", current_version="0.1.0", error="try later", release=None
            ),
        )
        result = runner.invoke(app, ["dist", "check-updates"])
        assert result.exit_code == 0
        assert "maintenance" in result.stdout

    def test_verbose_release_details(self, monkeypatch) -> None:
        release = SimpleNamespace(
            version="1.0.0",
            channel=SimpleNamespace(value="stable"),
            release_date="2025-06-01",
            size_bytes=1048576,
            is_breaking=True,
            release_notes="Big changes",
        )
        self._patch(
            monkeypatch,
            SimpleNamespace(
                status="update_available",
                current_version="0.1.0",
                latest_version="1.0.0",
                checked_at="2025-06-01",
                error=None,
                release=release,
            ),
        )
        result = runner.invoke(app, ["dist", "check-updates", "--verbose"])
        assert result.exit_code == 0
        assert "Release Details" in result.stdout
        assert "1.0 MB" in result.stdout
        assert "Big changes" in result.stdout


class TestHardwareProbe:
    """`aios dist hardware-probe`."""

    def _profile(self) -> SimpleNamespace:
        return SimpleNamespace(
            cpu_model="Apple M2",
            cpu_cores=8,
            cpu_threads=8,
            cpu_arch="arm64",
            cpu_vendor="Apple",
            memory_total_gb=16.0,
            memory_available_gb=12.5,
            swap_total_gb=2.0,
            gpu_model="M2 GPU",
            gpu_vendor="Apple",
            has_nvidia_gpu=False,
            has_amd_gpu=False,
            has_intel_gpu=True,
            disks=[{"name": "disk0", "size": "512GB", "type": "ssd"}],
            total_disk_gb=512.0,
            has_ssd=True,
            has_nvme=False,
            interfaces=["en0", "en1"],
            has_wifi=True,
            has_ethernet=True,
            os_name="macOS",
            os_version="14.5",
            kernel="23.5.0",
            hostname="my-mac",
            virtualization=False,
            recommended_memory_gb=16,
            recommended_threads=8,
            can_run_local_llm=True,
            recommended_llm="llama3-8b",
        )

    def _patch(self, monkeypatch) -> None:
        profile = self._profile()

        class FakeProber:
            def __init__(self) -> None:
                self._profile = profile

            def probe(self):
                return self._profile

            def to_dict(self) -> dict:
                return {"cpu": self._profile.cpu_model}

        monkeypatch.setattr(hardware_module, "HardwareProber", FakeProber)

    def test_hardware_probe_tree(self, monkeypatch) -> None:
        self._patch(monkeypatch)
        result = runner.invoke(app, ["dist", "hardware-probe"])
        assert result.exit_code == 0
        assert "Apple M2" in result.stdout
        assert "16.0 GB" in result.stdout
        assert "llama3-8b" in result.stdout
        assert "512.0 GB" in result.stdout
        assert "en0" in result.stdout

    def test_hardware_probe_json(self, monkeypatch) -> None:
        self._patch(monkeypatch)
        result = runner.invoke(app, ["dist", "hardware-probe", "--json"])
        assert result.exit_code == 0
        assert '"cpu"' in result.stdout

    def test_hardware_probe_fallback_values(self, monkeypatch) -> None:
        class FakeProber:
            def probe(self):
                return SimpleNamespace(
                    cpu_model=None,
                    cpu_cores=4,
                    cpu_threads=4,
                    cpu_arch="x86_64",
                    cpu_vendor=None,
                    memory_total_gb=8.0,
                    memory_available_gb=4.0,
                    swap_total_gb=0.0,
                    gpu_model=None,
                    gpu_vendor=None,
                    has_nvidia_gpu=False,
                    has_amd_gpu=False,
                    has_intel_gpu=False,
                    disks=[],
                    total_disk_gb=0.0,
                    has_ssd=False,
                    has_nvme=False,
                    interfaces=[],
                    has_wifi=False,
                    has_ethernet=False,
                    os_name="Linux",
                    os_version="6.1",
                    kernel="6.1.0",
                    hostname="box",
                    virtualization="kvm",
                    recommended_memory_gb=8,
                    recommended_threads=4,
                    can_run_local_llm=False,
                    recommended_llm="gpt-4o",
                )

            def to_dict(self) -> dict:
                return {"cpu": None}

        monkeypatch.setattr(hardware_module, "HardwareProber", FakeProber)
        result = runner.invoke(app, ["dist", "hardware-probe"])
        assert result.exit_code == 0
        assert "Unknown" in result.stdout
        assert "No disks detected" in result.stdout
        assert "No interfaces detected" in result.stdout


class TestRepoManage:
    """`aios dist repo`."""

    def test_list_empty(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["dist", "repo", "list", "-r", str(tmp_path)])
        assert result.exit_code == 0
        assert "No packages" in result.stdout

    def test_index_requires_name_and_version(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["dist", "repo", "index", "-r", str(tmp_path)])
        assert result.exit_code == 1
        assert "required" in result.stdout

    def test_index_and_list(self, tmp_path: Path) -> None:
        index = runner.invoke(
            app,
            [
                "dist",
                "repo",
                "index",
                "--name",
                "my-pkg",
                "--version",
                "1.0.0",
                "-r",
                str(tmp_path),
            ],
        )
        assert index.exit_code == 0
        assert "Indexed my-pkg v1.0.0" in index.stdout

        listing = runner.invoke(app, ["dist", "repo", "list", "-r", str(tmp_path)])
        assert listing.exit_code == 0
        assert "my-pkg" in listing.stdout
        assert "1.0.0" in listing.stdout

    def test_list_all_categories(self, tmp_path: Path) -> None:
        runner.invoke(
            app,
            ["dist", "repo", "index", "--name", "pkg-a", "--version", "2.0.0", "-r", str(tmp_path)],
        )
        listing = runner.invoke(
            app, ["dist", "repo", "list", "--category", "all", "-r", str(tmp_path)]
        )
        assert listing.exit_code == 0
        assert "pkg-a" in listing.stdout

    def test_build_db(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["dist", "repo", "build-db", "-r", str(tmp_path)])
        assert result.exit_code == 0
        assert "database built" in result.stdout

    def test_manifest(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["dist", "repo", "manifest", "-r", str(tmp_path)])
        assert result.exit_code == 0
        assert "{" in result.stdout  # prints JSON

    def test_show_package(self, tmp_path: Path) -> None:
        runner.invoke(
            app,
            [
                "dist",
                "repo",
                "index",
                "--name",
                "show-me",
                "--version",
                "3.0.0",
                "-r",
                str(tmp_path),
            ],
        )
        result = runner.invoke(
            app, ["dist", "repo", "show", "--name", "show-me", "-r", str(tmp_path)]
        )
        assert result.exit_code == 0
        assert "show-me" in result.stdout

    def test_show_missing_package(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app, ["dist", "repo", "show", "--name", "ghost", "-r", str(tmp_path)]
        )
        assert result.exit_code == 0
        assert "not found" in result.stdout

    def test_show_requires_name(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["dist", "repo", "show", "-r", str(tmp_path)])
        assert result.exit_code == 1
        assert "required" in result.stdout

    def test_unknown_action(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["dist", "repo", "frobnicate", "-r", str(tmp_path)])
        assert result.exit_code == 1
        assert "Unknown action" in result.stdout
