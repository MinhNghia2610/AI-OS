"""Hardware Probing — Detect and configure hardware for AIOS distribution.

Provides auto-detection of system hardware and generates
appropriate configuration for optimal AIOS operation.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class HardwareProfile:
    """Complete hardware profile of the system."""

    # CPU
    cpu_model: str = ""
    cpu_cores: int = 0
    cpu_threads: int = 0
    cpu_arch: str = ""
    cpu_vendor: str = ""

    # Memory
    memory_total_gb: float = 0.0
    memory_available_gb: float = 0.0
    swap_total_gb: float = 0.0

    # GPU
    gpu_model: str = ""
    gpu_vendor: str = ""
    gpu_memory_mb: int = 0
    has_nvidia_gpu: bool = False
    has_amd_gpu: bool = False
    has_intel_gpu: bool = False

    # Storage
    disks: list[dict[str, Any]] = field(default_factory=list)
    total_disk_gb: float = 0.0
    has_ssd: bool = False
    has_nvme: bool = False

    # Network
    interfaces: list[str] = field(default_factory=list)
    has_wifi: bool = False
    has_ethernet: bool = False
    ip_address: str = ""

    # System
    os_name: str = ""
    os_version: str = ""
    kernel: str = ""
    hostname: str = ""
    virtualization: str = ""  # none, vm, container, wsl

    # AIOS recommendations
    recommended_memory_gb: float = 0.0
    recommended_threads: int = 0
    can_run_local_llm: bool = False
    recommended_llm: str = ""


class HardwareProber:
    """Detects system hardware and generates AIOS configuration.

    Works on Linux (native) and macOS (development).
    Designed for the AIOS Arch Linux distribution installer.
    """

    def __init__(self) -> None:
        self._profile = HardwareProfile()

    def probe(self) -> HardwareProfile:
        """Run all hardware detection probes."""
        self._probe_cpu()
        self._probe_memory()
        self._probe_gpu()
        self._probe_storage()
        self._probe_network()
        self._probe_system()
        self._generate_recommendations()
        return self._profile

    def _probe_cpu(self) -> None:
        """Detect CPU information."""
        self._profile.cpu_arch = platform.machine()
        self._profile.cpu_model = platform.processor()

        if platform.system() == "Linux":
            try:
                with open("/proc/cpuinfo") as f:
                    content = f.read()
                lines = content.split("\n")
                for line in lines:
                    if line.startswith("model name"):
                        self._profile.cpu_model = line.split(":")[1].strip()
                    elif line.startswith("vendor_id"):
                        self._profile.cpu_vendor = line.split(":")[1].strip()
                    elif line.startswith("cpu cores"):
                        self._profile.cpu_cores = int(line.split(":")[1].strip())
                    elif line.startswith("siblings"):
                        self._profile.cpu_threads = int(line.split(":")[1].strip())

                if not self._profile.cpu_threads:
                    self._profile.cpu_threads = os.cpu_count() or 1
                if not self._profile.cpu_cores:
                    self._profile.cpu_cores = max(1, (os.cpu_count() or 1) // 2)
            except (FileNotFoundError, PermissionError):
                self._profile.cpu_cores = os.cpu_count() or 1
                self._profile.cpu_threads = os.cpu_count() or 1
        else:
            # macOS fallback
            self._profile.cpu_cores = os.cpu_count() or 1
            self._profile.cpu_threads = os.cpu_count() or 1
            self._profile.cpu_vendor = "Apple" if "arm" in platform.machine().lower() else "Intel"

    def _probe_memory(self) -> None:
        """Detect memory information."""
        if platform.system() == "Linux":
            try:
                with open("/proc/meminfo") as f:
                    content = f.read()

                for line in content.split("\n"):
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        self._profile.memory_total_gb = kb / (1024 * 1024)
                    elif line.startswith("MemAvailable:"):
                        kb = int(line.split()[1])
                        self._profile.memory_available_gb = kb / (1024 * 1024)
                    elif line.startswith("SwapTotal:"):
                        kb = int(line.split()[1])
                        self._profile.swap_total_gb = kb / (1024 * 1024)
            except (FileNotFoundError, PermissionError):
                pass
        else:
            # macOS fallback
            try:
                result = subprocess.run(
                    ["sysctl", "hw.memsize"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    bytes_val = int(result.stdout.split(":")[1].strip())
                    self._profile.memory_total_gb = bytes_val / (1024**3)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

    def _probe_gpu(self) -> None:
        """Detect GPU information."""
        if platform.system() == "Linux":
            try:
                result = subprocess.run(
                    ["lspci"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                for line in result.stdout.split("\n"):
                    lower = line.lower()
                    if "vga" in lower or "3d" in lower or "display" in lower:
                        if "nvidia" in lower:
                            self._profile.has_nvidia_gpu = True
                            self._profile.gpu_vendor = "NVIDIA"
                            self._profile.gpu_model = line.split(":")[-1].strip()
                        elif "amd" in lower or "advanced micro" in lower:
                            self._profile.has_amd_gpu = True
                            self._profile.gpu_vendor = "AMD"
                            self._profile.gpu_model = line.split(":")[-1].strip()
                        elif "intel" in lower:
                            self._profile.has_intel_gpu = True
                            self._profile.gpu_vendor = "Intel"
                            self._profile.gpu_model = line.split(":")[-1].strip()
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass
        else:
            # macOS fallback
            try:
                result = subprocess.run(
                    ["system_profiler", "SPDisplaysDataType"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                for line in result.stdout.split("\n"):
                    if "Chipset Model" in line:
                        self._profile.gpu_model = line.split(":")[1].strip()
                        if "Apple" in self._profile.gpu_model:
                            self._profile.gpu_vendor = "Apple"
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

    def _probe_storage(self) -> None:
        """Detect storage devices."""
        if platform.system() == "Linux":
            try:
                result = subprocess.run(
                    ["lsblk", "-J", "-o", "NAME,SIZE,TYPE,ROTA,MODEL"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                data = json.loads(result.stdout)
                for device in data.get("blockdevices", []):
                    if device.get("type") == "disk":
                        size_str = device.get("size", "0B")
                        is_rotational = device.get("rota", 1) == 1
                        disk_info = {
                            "name": device.get("name", ""),
                            "size": size_str,
                            "model": device.get("model", "Unknown"),
                            "type": "hdd" if is_rotational else "ssd",
                        }
                        self._profile.disks.append(disk_info)

                        if not is_rotational:
                            self._profile.has_ssd = True
                        if "nvme" in device.get("name", "").lower():
                            self._profile.has_nvme = True

            except (FileNotFoundError, json.JSONDecodeError, subprocess.TimeoutExpired):
                pass
        else:
            # macOS fallback — use system_profiler
            try:
                result = subprocess.run(
                    ["system_profiler", "SPStorageDataType"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if result.returncode == 0:
                    total_bytes = 0.0
                    for line in result.stdout.split("\n"):
                        lower = line.strip().lower()
                        if lower.startswith("mount point:"):
                            name = line.split(":")[-1].strip()
                            disk_info = {
                                "name": name,
                                "size": "",
                                "model": "macOS Volume",
                                "type": "ssd",
                            }
                            self._profile.disks.append(disk_info)
                            self._profile.has_ssd = True
                        elif lower.startswith("capacity:"):
                            size_str = line.split(":")[-1].strip()
                            if size_str and self._profile.disks:
                                self._profile.disks[-1]["size"] = size_str
                                # Parse size for total calculation
                                size_lower = size_str.lower()
                                try:
                                    if "tb" in size_lower:
                                        total_bytes = float(size_str.split()[0]) * 1024**4
                                    elif "gb" in size_lower:
                                        total_bytes += float(size_str.split()[0]) * 1024**3
                                    elif "mb" in size_lower:
                                        total_bytes += float(size_str.split()[0]) * 1024**2
                                except (ValueError, IndexError):
                                    pass
                    if total_bytes > 0:
                        self._profile.total_disk_gb = total_bytes / (1024**3)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

    def _probe_network(self) -> None:
        """Detect network interfaces."""
        if platform.system() == "Linux":
            try:
                result = subprocess.run(
                    ["ip", "-o", "link", "show"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                for line in result.stdout.split("\n"):
                    if ":" in line:
                        parts = line.split(":")
                        if len(parts) >= 2:
                            iface = parts[1].strip().split("@")[0]
                            if iface != "lo":
                                self._profile.interfaces.append(iface)
                                if "wl" in iface:
                                    self._profile.has_wifi = True
                                if "eth" in iface or "en" in iface:
                                    self._profile.has_ethernet = True
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass

    def _probe_system(self) -> None:
        """Detect system information."""
        self._profile.os_name = platform.system()
        self._profile.os_version = platform.version()
        self._profile.kernel = platform.release()
        self._profile.hostname = platform.node()

        # Detect virtualization
        if platform.system() == "Linux":
            try:
                with open("/proc/cpuinfo") as f:
                    content = f.read()
                if "hypervisor" in content.lower():
                    self._profile.virtualization = "vm"
            except FileNotFoundError:
                pass

    def _generate_recommendations(self) -> None:
        """Generate AIOS configuration recommendations based on hardware."""
        mem = self._profile.memory_total_gb
        threads = self._profile.cpu_threads

        # Memory recommendations
        if mem >= 32:
            self._profile.recommended_memory_gb = 16
            self._profile.can_run_local_llm = True
            self._profile.recommended_llm = "llama-3-8b or mistral-7b"
        elif mem >= 16:
            self._profile.recommended_memory_gb = 8
            self._profile.can_run_local_llm = True
            self._profile.recommended_llm = "phi-3 or tiny-llama"
        elif mem >= 8:
            self._profile.recommended_memory_gb = 4
            self._profile.can_run_local_llm = False
            self._profile.recommended_llm = "cloud-based (OpenAI/Anthropic)"
        else:
            self._profile.recommended_memory_gb = 2
            self._profile.can_run_local_llm = False
            self._profile.recommended_llm = "cloud-based"

        self._profile.recommended_threads = max(1, threads // 2)

    def to_dict(self) -> dict[str, Any]:
        """Convert the hardware profile to a JSON-serializable dict."""
        p = self._profile
        return {
            "cpu": {
                "model": p.cpu_model,
                "cores": p.cpu_cores,
                "threads": p.cpu_threads,
                "arch": p.cpu_arch,
                "vendor": p.cpu_vendor,
            },
            "memory": {
                "total_gb": round(p.memory_total_gb, 1),
                "available_gb": round(p.memory_available_gb, 1),
                "swap_gb": round(p.swap_total_gb, 1),
            },
            "gpu": {
                "model": p.gpu_model,
                "vendor": p.gpu_vendor,
                "nvidia": p.has_nvidia_gpu,
                "amd": p.has_amd_gpu,
                "intel": p.has_intel_gpu,
            },
            "storage": {
                "disks": p.disks,
                "total_gb": round(p.total_disk_gb, 1),
                "has_ssd": p.has_ssd,
                "has_nvme": p.has_nvme,
            },
            "network": {
                "interfaces": p.interfaces,
                "wifi": p.has_wifi,
                "ethernet": p.has_ethernet,
            },
            "system": {
                "os": f"{p.os_name} {p.os_version}",
                "kernel": p.kernel,
                "hostname": p.hostname,
                "virtualization": p.virtualization,
            },
            "recommendations": {
                "memory_gb": p.recommended_memory_gb,
                "threads": p.recommended_threads,
                "can_run_local_llm": p.can_run_local_llm,
                "recommended_llm": p.recommended_llm,
            },
        }
