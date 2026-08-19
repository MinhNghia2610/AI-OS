"""Device registry — identity, trust, and multi-device orchestration.

Manages device identities for multi-device AIOS sync. Each device
generates a unique identity keypair that serves as its fingerprint
for peer-to-peer trust. Devices can be paired, trusted, and revoked.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class DeviceInfo:
    """Information about a registered device.

    Attributes:
        device_id: Unique device identifier (hex string).
        device_name: Human-readable device name (e.g., "MacBook Pro").
        device_type: Device type (e.g., "desktop", "laptop", "server", "phone").
        os_info: Operating system information.
        hostname: Device hostname.
        public_key: Device public key for trust verification (hex-encoded).
        paired_at: Timestamp when the device was first paired.
        last_seen: Timestamp of last contact with this device.
        is_trusted: Whether this device is trusted for sync.
        is_self: Whether this device is the local device.
        version: AIOS software version on this device.
        capabilities: List of device capabilities (e.g., ["sync", "compute", "storage"]).
    """

    device_id: str
    device_name: str = ""
    device_type: str = "desktop"
    os_info: str = ""
    hostname: str = ""
    public_key: str = ""
    paired_at: float = 0.0
    last_seen: float = 0.0
    is_trusted: bool = False
    is_self: bool = False
    version: str = "1.0.0"
    capabilities: list[str] = field(default_factory=lambda: ["sync"])

    @classmethod
    def create_local(cls, device_id: str, hostname: str = "") -> DeviceInfo:
        """Create a DeviceInfo representing the local device."""
        import platform  # noqa: PLC0415

        system = platform.system()
        machine = platform.machine()
        return cls(
            device_id=device_id,
            device_name=f"{system} ({machine})",
            device_type="laptop" if system == "Darwin" else "desktop",
            os_info=f"{system} {platform.release()}",
            hostname=hostname or platform.node(),
            paired_at=time.time(),
            last_seen=time.time(),
            is_trusted=True,
            is_self=True,
            capabilities=["sync", "compute", "storage"],
        )


@dataclass
class DeviceRegistryConfig:
    """Configuration for the device registry.

    Attributes:
        registry_path: Path to the device registry JSON file.
        auto_register_local: Whether to auto-register the local device
            on initialization.
        max_devices: Maximum number of paired devices.
        trust_on_pair: Whether to automatically trust newly paired devices.
    """

    registry_path: str = "~/.aios/cloud/devices.json"
    auto_register_local: bool = True
    max_devices: int = 20
    trust_on_pair: bool = False


class DeviceRegistry:
    """Manages device identities and trust relationships.

    Supports:
    - Local device identity generation and persistence
    - Peer device registration and trust management
    - Device discovery and status tracking
    - Capability-based device selection for orchestration
    """

    def __init__(self, config: DeviceRegistryConfig | None = None) -> None:
        self._config = config or DeviceRegistryConfig()
        self._devices: dict[str, DeviceInfo] = {}
        self._local_device: DeviceInfo | None = None
        self._load()

        if self._config.auto_register_local and self._local_device is None:
            self._register_local()

    # ── Local Device Identity ─────────────────────────────────────

    @property
    def local_device(self) -> DeviceInfo | None:
        """Get the local device info."""
        return self._local_device

    @property
    @property
    def local_device_id(self) -> str:
        """Get the local device ID."""
        if self._local_device is None:
            self._register_local()
        assert self._local_device is not None
        return self._local_device.device_id

    def _register_local(self) -> DeviceInfo:
        """Generate and register a local device identity."""
        import platform  # noqa: PLC0415

        device_id = _generate_device_id()
        hostname = platform.node()
        device = DeviceInfo.create_local(device_id=device_id, hostname=hostname)
        self._local_device = device
        self._devices[device_id] = device
        self._save()
        logger.info("Registered local device: %s (%s)", device_id, device.device_name)
        return device

    # ── Peer Device Management ─────────────────────────────────────

    def register_device(self, device: DeviceInfo) -> DeviceInfo:
        """Register a peer device.

        Args:
            device: DeviceInfo for the peer device.

        Returns:
            The registered DeviceInfo.

        Raises:
            ValueError: If the device limit has been reached.
        """
        if len(self._devices) >= self._config.max_devices + 1:  # +1 for local
            msg = f"Maximum of {self._config.max_devices} paired devices reached"
            raise ValueError(msg)

        device.is_trusted = self._config.trust_on_pair
        device.last_seen = time.time()
        self._devices[device.device_id] = device
        self._save()
        logger.info(
            "Registered device: %s (%s) [trusted=%s]",
            device.device_id,
            device.device_name,
            device.is_trusted,
        )
        return device

    def get_device(self, device_id: str) -> DeviceInfo | None:
        """Get device info by device ID."""
        return self._devices.get(device_id)

    def get_all_devices(self) -> list[DeviceInfo]:
        """Get all registered devices (local + peers)."""
        return list(self._devices.values())

    def get_trusted_devices(self) -> list[DeviceInfo]:
        """Get all trusted peer devices (excluding local)."""
        return [d for d in self._devices.values() if d.is_trusted and not d.is_self]

    def get_online_devices(self, timeout_seconds: int = 300) -> list[DeviceInfo]:
        """Get devices seen within the timeout window.

        Args:
            timeout_seconds: Max seconds since last_seen to consider online.

        Returns:
            List of recently-seen devices.
        """
        now = time.time()
        return [
            d
            for d in self._devices.values()
            if (now - d.last_seen) < timeout_seconds and not d.is_self
        ]

    def update_device_status(self, device_id: str, **updates: Any) -> DeviceInfo | None:
        """Update device status fields.

        Args:
            device_id: Device ID to update.
            **updates: Fields to update on the DeviceInfo.

        Returns:
            Updated DeviceInfo, or None if device not found.
        """
        device = self._devices.get(device_id)
        if device is None:
            return None

        for field_name, value in updates.items():
            if hasattr(device, field_name):
                setattr(device, field_name, value)

        device.last_seen = time.time()
        self._save()
        return device

    def trust_device(self, device_id: str, trusted: bool = True) -> bool:
        """Set trust status for a peer device.

        Args:
            device_id: Device ID to update.
            trusted: Whether the device should be trusted.

        Returns:
            True if the device was found and updated.
        """
        device = self._devices.get(device_id)
        if device is None or device.is_self:
            return False
        device.is_trusted = trusted
        self._save()
        logger.info("Device %s trust set to %s", device_id, trusted)
        return True

    def remove_device(self, device_id: str) -> bool:
        """Remove a peer device from the registry.

        Args:
            device_id: Device ID to remove.

        Returns:
            True if the device was found and removed.
        """
        if device_id in self._devices and not self._devices[device_id].is_self:
            del self._devices[device_id]
            self._save()
            logger.info("Removed device: %s", device_id)
            return True
        return False

    def device_count(self) -> int:
        """Get the total number of registered devices."""
        return len(self._devices)

    def has_device(self, device_id: str) -> bool:
        """Check if a device is registered."""
        return device_id in self._devices

    # ── Capability Queries ────────────────────────────────────────

    def find_devices_with_capability(self, capability: str) -> list[DeviceInfo]:
        """Find trusted devices that support a specific capability.

        Args:
            capability: The capability to search for (e.g., "sync", "compute").

        Returns:
            List of trusted devices with the given capability.
        """
        return [d for d in self.get_trusted_devices() if capability in d.capabilities]

    def get_sync_partners(self) -> list[DeviceInfo]:
        """Get all trusted devices capable of sync."""
        return self.find_devices_with_capability("sync")

    # ── Persistence ───────────────────────────────────────────────

    def _load(self) -> None:
        """Load device registry from disk."""
        path = Path(self._config.registry_path).expanduser()
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            self._devices = {}
            for item in data.get("devices", []):
                device = DeviceInfo(**item)
                self._devices[device.device_id] = device
                if device.is_self:
                    self._local_device = device
            logger.info("Loaded %d devices from registry", len(self._devices))
        except Exception as e:
            logger.warning("Failed to load device registry: %s", e)

    def _save(self) -> None:
        """Save device registry to disk."""
        try:
            path = Path(self._config.registry_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "version": "1.0",
                "device_count": len(self._devices),
                "devices": [
                    {
                        "device_id": d.device_id,
                        "device_name": d.device_name,
                        "device_type": d.device_type,
                        "os_info": d.os_info,
                        "hostname": d.hostname,
                        "public_key": d.public_key,
                        "paired_at": d.paired_at,
                        "last_seen": d.last_seen,
                        "is_trusted": d.is_trusted,
                        "is_self": d.is_self,
                        "version": d.version,
                        "capabilities": d.capabilities,
                    }
                    for d in self._devices.values()
                ],
            }
            path.write_text(json.dumps(data, indent=2, default=str))
        except Exception as e:
            logger.warning("Failed to save device registry: %s", e)


def _generate_device_id() -> str:
    """Generate a unique device identifier.

    Uses a combination of:
    - MAC address hash (for hardware binding)
    - Random entropy (for uniqueness)
    - Timestamp (for ordering)

    Returns:
        A 24-character hex device ID.
    """
    import hashlib  # noqa: PLC0415
    import uuid  # noqa: PLC0415

    entropy = os.urandom(8)
    random_part = uuid.uuid4().hex[:8]

    # Try to get a hardware-bound component
    try:
        mac = uuid.getnode()
        mac_bytes = mac.to_bytes(6, byteorder="big")
        hw_hash = hashlib.sha256(mac_bytes).hexdigest()[:8]
    except Exception:
        hw_hash = os.urandom(4).hex()

    device_id = f"{hw_hash}{random_part}{entropy.hex()[:8]}"
    return device_id[:24]
