"""Unit tests for aios.distribution.hardware — HardwareProber and HardwareProfile.

Uses mocked subprocess calls, filesystem reads, and platform calls.
"""

from __future__ import annotations

import json
import subprocess
from unittest.mock import MagicMock, mock_open, patch

import pytest

from aios.distribution.hardware import HardwareProber, HardwareProfile

# ──────────────────────────────────────────────
# HardwareProfile Tests
# ──────────────────────────────────────────────


class TestHardwareProfile:
    """Test the HardwareProfile dataclass."""

    def test_default_profile(self) -> None:
        """Default profile should have zero values."""
        profile = HardwareProfile()
        assert profile.cpu_model == ""
        assert profile.cpu_cores == 0
        assert profile.cpu_threads == 0
        assert profile.memory_total_gb == 0.0
        assert profile.gpu_model == ""
        assert profile.disks == []
        assert profile.interfaces == []
        assert profile.os_name == ""
        assert profile.recommended_memory_gb == 0.0
        assert profile.can_run_local_llm is False

    def test_custom_profile(self) -> None:
        """Custom profile values should be preserved."""
        profile = HardwareProfile(
            cpu_model="Intel Core i9-14900K",
            cpu_cores=16,
            cpu_threads=32,
            memory_total_gb=64.0,
            gpu_model="NVIDIA RTX 4090",
            has_nvidia_gpu=True,
            os_name="Linux",
        )
        assert profile.cpu_model == "Intel Core i9-14900K"
        assert profile.cpu_cores == 16
        assert profile.cpu_threads == 32
        assert profile.memory_total_gb == 64.0
        assert profile.has_nvidia_gpu is True


# ──────────────────────────────────────────────
# HardwareProber Tests
# ──────────────────────────────────────────────


class TestHardwareProberInit:
    """Test HardwareProber initialization."""

    def test_init(self) -> None:
        """Prober should initialize with empty profile."""
        prober = HardwareProber()
        assert prober._profile is not None
        assert prober._profile.cpu_cores == 0


class TestProbeCPU:
    """Test CPU probing with mocked data."""

    @patch("aios.distribution.hardware.platform.machine")
    @patch("aios.distribution.hardware.platform.processor")
    @patch("aios.distribution.hardware.platform.system")
    def test_probe_cpu_linux(
        self, mock_system: MagicMock, mock_processor: MagicMock, mock_machine: MagicMock
    ) -> None:
        """Linux CPU probing should parse /proc/cpuinfo."""
        mock_system.return_value = "Linux"
        mock_processor.return_value = "GenuineIntel"
        mock_machine.return_value = "x86_64"

        cpuinfo_content = (
            "processor\t: 0\n"
            "vendor_id\t: GenuineIntel\n"
            "model name\t: Intel Core i9-14900K\n"
            "cpu cores\t: 8\n"
            "siblings\t: 16\n"
        )

        with patch("builtins.open", mock_open(read_data=cpuinfo_content)):
            prober = HardwareProber()
            prober._probe_cpu()

        assert prober._profile.cpu_model == "Intel Core i9-14900K"
        assert prober._profile.cpu_vendor == "GenuineIntel"
        assert prober._profile.cpu_cores == 8
        assert prober._profile.cpu_threads == 16
        assert prober._profile.cpu_arch == "x86_64"

    @patch("aios.distribution.hardware.platform.system")
    def test_probe_cpu_linux_file_not_found(self, mock_system: MagicMock) -> None:
        """Linux CPU probing should fall back to os.cpu_count on FileNotFound."""
        mock_system.return_value = "Linux"

        with patch("builtins.open", side_effect=FileNotFoundError()):
            prober = HardwareProber()
            prober._probe_cpu()

        assert prober._profile.cpu_cores > 0
        assert prober._profile.cpu_threads > 0

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.platform.machine")
    def test_probe_cpu_macos_intel(self, mock_machine: MagicMock, mock_system: MagicMock) -> None:
        """macOS CPU probing should work for Intel Macs."""
        mock_system.return_value = "Darwin"
        mock_machine.return_value = "x86_64"

        with patch("os.cpu_count", return_value=12):
            prober = HardwareProber()
            prober._probe_cpu()

        assert prober._profile.cpu_cores == 12
        assert prober._profile.cpu_threads == 12
        assert prober._profile.cpu_vendor == "Intel"

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.platform.machine")
    def test_probe_cpu_macos_apple_silicon(
        self, mock_machine: MagicMock, mock_system: MagicMock
    ) -> None:
        """macOS CPU probing should work for Apple Silicon Macs."""
        mock_system.return_value = "Darwin"
        mock_machine.return_value = "arm64"

        with patch("os.cpu_count", return_value=8):
            prober = HardwareProber()
            prober._probe_cpu()

        assert prober._profile.cpu_cores == 8
        assert prober._profile.cpu_threads == 8
        assert prober._profile.cpu_vendor == "Apple"


class TestProbeMemory:
    """Test memory probing with mocked data."""

    @patch("aios.distribution.hardware.platform.system")
    def test_probe_memory_linux(self, mock_system: MagicMock) -> None:
        """Linux memory probing should parse /proc/meminfo."""
        mock_system.return_value = "Linux"

        meminfo_content = (
            "MemTotal:       16406124 kB\n"
            "MemFree:         1000000 kB\n"
            "MemAvailable:    8000000 kB\n"
            "SwapTotal:       2097148 kB\n"
        )
        with patch("builtins.open", mock_open(read_data=meminfo_content)):
            prober = HardwareProber()
            prober._probe_memory()

        assert prober._profile.memory_total_gb > 15.0  # ~15.6 GB
        assert prober._profile.memory_available_gb > 7.0  # ~7.6 GB
        assert prober._profile.swap_total_gb > 1.9  # ~2.0 GB

    @patch("aios.distribution.hardware.platform.system")
    def test_probe_memory_linux_file_not_found(self, mock_system: MagicMock) -> None:
        """Linux memory probing should silently fail on FileNotFound."""
        mock_system.return_value = "Linux"

        with patch("builtins.open", side_effect=FileNotFoundError()):
            prober = HardwareProber()
            prober._probe_memory()

        assert prober._profile.memory_total_gb == 0.0

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_memory_macos(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """macOS memory probing should parse sysctl output."""
        mock_system.return_value = "Darwin"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["sysctl", "hw.memsize"],
            returncode=0,
            stdout="hw.memsize: 17179869184\n",
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_memory()

        assert prober._profile.memory_total_gb == pytest.approx(16.0, rel=0.1)


class TestProbeGPU:
    """Test GPU probing with mocked subprocess."""

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_gpu_nvidia_linux(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """Linux GPU probing should detect NVIDIA GPUs."""
        mock_system.return_value = "Linux"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lspci"],
            returncode=0,
            stdout=(
                "01:00.0 VGA compatible controller: NVIDIA Corporation GA102 [GeForce RTX 3080]\n"
            ),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_gpu()

        assert prober._profile.has_nvidia_gpu is True
        assert prober._profile.gpu_vendor == "NVIDIA"
        assert "RTX 3080" in prober._profile.gpu_model

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_gpu_amd_linux(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """Linux GPU probing should detect AMD GPUs."""
        mock_system.return_value = "Linux"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lspci"],
            returncode=0,
            stdout=(
                "0c:00.0 VGA compatible controller: "
                "Advanced Micro Devices, Inc. [AMD/ATI] Radeon RX 6800\n"
            ),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_gpu()

        assert prober._profile.has_amd_gpu is True
        assert prober._profile.gpu_vendor == "AMD"

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_gpu_intel_linux(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """Linux GPU probing should detect Intel integrated GPUs."""
        mock_system.return_value = "Linux"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lspci"],
            returncode=0,
            stdout=(
                "00:02.0 VGA compatible controller: "
                "Intel Corporation Raptor Lake-S GT1 [UHD Graphics 770]\n"
            ),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_gpu()

        assert prober._profile.has_intel_gpu is True
        assert prober._profile.gpu_vendor == "Intel"

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_gpu_macos(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """macOS GPU probing should parse system_profiler output."""
        mock_system.return_value = "Darwin"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["system_profiler", "SPDisplaysDataType"],
            returncode=0,
            stdout="Chipset Model: Apple M2 Pro\n",
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_gpu()

        assert "Apple" in prober._profile.gpu_model
        assert prober._profile.gpu_vendor == "Apple"

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_gpu_timeout(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """GPU probing should handle subprocess timeout gracefully."""
        mock_system.return_value = "Linux"
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="lspci", timeout=10)

        prober = HardwareProber()
        prober._probe_gpu()
        # Should not crash, GPU info stays empty
        assert prober._profile.gpu_model == ""


class TestProbeStorage:
    """Test storage probing with mocked data."""

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_storage_linux_ssd(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """Linux storage probing should detect SSDs."""
        mock_system.return_value = "Linux"
        lsblk_output = {
            "blockdevices": [
                {
                    "name": "nvme0n1",
                    "size": "512.1G",
                    "type": "disk",
                    "rota": 0,
                    "model": "Samsung SSD 980 PRO",
                }
            ]
        }
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lsblk", "-J"],
            returncode=0,
            stdout=json.dumps(lsblk_output),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_storage()

        assert len(prober._profile.disks) == 1
        assert prober._profile.disks[0]["type"] == "ssd"
        assert prober._profile.has_ssd is True
        assert prober._profile.has_nvme is True

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_storage_linux_hdd(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """Linux storage probing should detect HDDs."""
        mock_system.return_value = "Linux"
        lsblk_output = {
            "blockdevices": [
                {
                    "name": "sda",
                    "size": "2.0T",
                    "type": "disk",
                    "rota": 1,
                    "model": "ST2000DM008-2FR102",
                }
            ]
        }
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lsblk", "-J"],
            returncode=0,
            stdout=json.dumps(lsblk_output),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_storage()

        assert len(prober._profile.disks) == 1
        assert prober._profile.disks[0]["type"] == "hdd"
        assert prober._profile.has_ssd is False

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_storage_multiple_disks(
        self, mock_run: MagicMock, mock_system: MagicMock
    ) -> None:
        """Linux storage probing should detect multiple disks."""
        mock_system.return_value = "Linux"
        lsblk_output = {
            "blockdevices": [
                {"name": "nvme0n1", "size": "1.0T", "type": "disk", "rota": 0, "model": "NVMe SSD"},
                {"name": "sda", "size": "4.0T", "type": "disk", "rota": 1, "model": "HDD"},
            ]
        }
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lsblk", "-J"],
            returncode=0,
            stdout=json.dumps(lsblk_output),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_storage()

        assert len(prober._profile.disks) == 2
        assert prober._profile.has_ssd is True
        assert prober._profile.has_nvme is True

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_storage_linux_bad_json(
        self, mock_run: MagicMock, mock_system: MagicMock
    ) -> None:
        """Linux storage probing should handle invalid JSON."""
        mock_system.return_value = "Linux"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lsblk", "-J"],
            returncode=0,
            stdout="not valid json",
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_storage()
        # Should not crash, disks stay empty
        assert prober._profile.disks == []


class TestProbeNetwork:
    """Test network probing with mocked data."""

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_network_linux(self, mock_run: MagicMock, mock_system: MagicMock) -> None:
        """Linux network probing should detect interfaces."""
        mock_system.return_value = "Linux"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["ip", "-o", "link", "show"],
            returncode=0,
            stdout=(
                "1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN\n"
                "2: enp0s3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP\n"
                "3: wlp2s0: <NO-CARRIER,BROADCAST,MULTICAST,UP> mtu 1500 qdisc noqueue state DOWN\n"
            ),
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_network()

        assert "enp0s3" in prober._profile.interfaces
        assert "wlp2s0" in prober._profile.interfaces
        assert prober._profile.has_ethernet is True
        assert prober._profile.has_wifi is True

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.subprocess.run")
    def test_probe_network_linux_loopback_excluded(
        self, mock_run: MagicMock, mock_system: MagicMock
    ) -> None:
        """Linux network probing should exclude loopback interface."""
        mock_system.return_value = "Linux"
        mock_run.return_value = subprocess.CompletedProcess(
            args=["ip", "-o", "link", "show"],
            returncode=0,
            stdout="1: lo    state UP\n",
            stderr="",
        )

        prober = HardwareProber()
        prober._probe_network()

        assert "lo" not in prober._profile.interfaces


class TestRecommendations:
    """Test hardware recommendation generation."""

    def test_recommendations_high_memory(self) -> None:
        """32GB+ RAM should recommend local LLM."""
        profile = HardwareProfile(memory_total_gb=64.0, cpu_threads=16)
        prober = HardwareProber()
        prober._profile = profile
        prober._generate_recommendations()

        assert profile.recommended_memory_gb == 16
        assert profile.can_run_local_llm is True
        assert "llama" in profile.recommended_llm
        assert profile.recommended_threads == 8

    def test_recommendations_medium_memory(self) -> None:
        """16GB RAM should recommend local LLM with smaller models."""
        profile = HardwareProfile(memory_total_gb=16.0, cpu_threads=8)
        prober = HardwareProber()
        prober._profile = profile
        prober._generate_recommendations()

        assert profile.recommended_memory_gb == 8
        assert profile.can_run_local_llm is True
        assert "phi" in profile.recommended_llm

    def test_recommendations_low_memory(self) -> None:
        """8GB RAM should recommend cloud-based LLM."""
        profile = HardwareProfile(memory_total_gb=8.0, cpu_threads=4)
        prober = HardwareProber()
        prober._profile = profile
        prober._generate_recommendations()

        assert profile.recommended_memory_gb == 4
        assert profile.can_run_local_llm is False
        assert "cloud" in profile.recommended_llm

    def test_recommendations_minimal_memory(self) -> None:
        """<8GB RAM should still recommend cloud-based LLM."""
        profile = HardwareProfile(memory_total_gb=4.0, cpu_threads=2)
        prober = HardwareProber()
        prober._profile = profile
        prober._generate_recommendations()

        assert profile.recommended_memory_gb == 2
        assert profile.recommended_threads == 1
        assert profile.can_run_local_llm is False


class TestToDict:
    """Test the to_dict serialization method."""

    def test_to_dict_empty_profile(self) -> None:
        """Empty profile should produce a valid dict."""
        profile = HardwareProfile()
        prober = HardwareProber()
        prober._profile = profile

        data = prober.to_dict()
        assert "cpu" in data
        assert "memory" in data
        assert "gpu" in data
        assert "storage" in data
        assert "network" in data
        assert "system" in data
        assert "recommendations" in data
        assert data["cpu"]["cores"] == 0
        assert data["memory"]["total_gb"] == 0.0

    def test_to_dict_with_data(self) -> None:
        """Profile with data should serialize correctly."""
        profile = HardwareProfile(
            cpu_model="AMD Ryzen 9",
            cpu_cores=12,
            memory_total_gb=32.0,
            has_nvidia_gpu=True,
            has_ssd=True,
        )
        prober = HardwareProber()
        prober._profile = profile

        data = prober.to_dict()
        assert data["cpu"]["model"] == "AMD Ryzen 9"
        assert data["cpu"]["cores"] == 12
        assert data["memory"]["total_gb"] == 32.0
        assert data["gpu"]["nvidia"] is True
        assert data["storage"]["has_ssd"] is True


class TestProbeSystem:
    """Test system probing with mocked platform data."""

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.platform.version")
    @patch("aios.distribution.hardware.platform.release")
    @patch("aios.distribution.hardware.platform.node")
    def test_probe_system_linux(
        self,
        mock_node: MagicMock,
        mock_release: MagicMock,
        mock_version: MagicMock,
        mock_system: MagicMock,
    ) -> None:
        """System probing should collect OS info."""
        mock_system.return_value = "Linux"
        mock_version.return_value = "#1 SMP PREEMPT_DYNAMIC Thu, 01 Jan 2026"
        mock_release.return_value = "6.8.0-arch1-1"
        mock_node.return_value = "aios-box"

        prober = HardwareProber()
        prober._probe_system()

        assert prober._profile.os_name == "Linux"
        assert prober._profile.kernel == "6.8.0-arch1-1"
        assert prober._profile.hostname == "aios-box"

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.platform.version")
    @patch("aios.distribution.hardware.platform.release")
    @patch("aios.distribution.hardware.platform.node")
    def test_probe_system_macos(
        self,
        mock_node: MagicMock,
        mock_release: MagicMock,
        mock_version: MagicMock,
        mock_system: MagicMock,
    ) -> None:
        """System probing should work on macOS."""
        mock_system.return_value = "Darwin"
        mock_version.return_value = "Darwin Kernel Version 24.0.0"
        mock_release.return_value = "24.0.0"
        mock_node.return_value = "MacBook-Pro.local"

        prober = HardwareProber()
        prober._probe_system()

        assert prober._profile.os_name == "Darwin"
        assert prober._profile.hostname == "MacBook-Pro.local"


class TestFullProbe:
    """Test the complete probe() method."""

    @patch("aios.distribution.hardware.platform.system")
    @patch("aios.distribution.hardware.platform.processor")
    @patch("aios.distribution.hardware.platform.machine")
    @patch("aios.distribution.hardware.platform.version")
    @patch("aios.distribution.hardware.platform.release")
    @patch("aios.distribution.hardware.platform.node")
    @patch("aios.distribution.hardware.os.cpu_count")
    def test_full_probe_non_linux(
        self,
        mock_cpu_count: MagicMock,
        mock_node: MagicMock,
        mock_release: MagicMock,
        mock_version: MagicMock,
        mock_machine: MagicMock,
        mock_processor: MagicMock,
        mock_system: MagicMock,
    ) -> None:
        """Full probe on macOS should complete without errors."""
        mock_system.return_value = "Darwin"
        mock_processor.return_value = "arm64"
        mock_machine.return_value = "arm64"
        mock_version.return_value = "24.0.0"
        mock_release.return_value = "24.0.0"
        mock_node.return_value = "mac.local"
        mock_cpu_count.return_value = 10

        prober = HardwareProber()
        profile = prober.probe()

        assert profile is not None
        assert profile.cpu_cores == 10
        assert profile.os_name == "Darwin"
        assert profile.recommended_threads > 0
