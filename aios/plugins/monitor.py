"""System Monitor Plugin — watches CPU, memory, and disk usage, publishing events.

This plugin implements the AIOSPlugin interface and provides:
- Periodic system metrics collection (CPU, memory, disk)
- Event publishing to the Event Bus for real-time awareness
- Configurable check intervals and alert thresholds
- Health status reporting

Usage:
    from aios.plugins.monitor import SystemMonitorPlugin
    from aios.plugins.loader import load_plugin, discover_plugins

    # Auto-discover from plugin directory, or:
    plugin = SystemMonitorPlugin(event_bus=my_bus)
    await load_plugin(plugin.id, config={"interval_seconds": 5})
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory, EventPriority, EventTypes
from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType

logger = logging.getLogger("aios.plugins.monitor")

try:
    import psutil

    _PSUTIL_AVAILABLE = True
except ImportError:
    _PSUTIL_AVAILABLE = False
    psutil = None


# ── Data Models ─────────────────────────────────────────────────────


@dataclass
class MonitorSnapshot:
    """A point-in-time snapshot of system metrics.

    Attributes:
        cpu_percent: Overall CPU usage percentage (0-100).
        memory_percent: Memory usage percentage (0-100).
        memory_used_gb: Used memory in GB.
        memory_total_gb: Total memory in GB.
        disk_percent: Disk usage percentage for root partition (0-100).
        disk_used_gb: Used disk space in GB.
        disk_total_gb: Total disk space in GB.
        gpu_percent: GPU usage percentage if available (0-100).
        gpu_memory_percent: GPU memory usage percentage if available (0-100).
        gpu_temp: GPU temperature in Celsius if available.
        network_rx_kbps: Network receive speed in KB/s.
        network_tx_kbps: Network transmit speed in KB/s.
        processes: Number of running processes.
        uptime_seconds: System uptime in seconds.
        battery_percent: Battery level if on battery (-1 if desktop).
        timestamp: Unix timestamp of the snapshot.
        cpu_per_core: List of per-core CPU percentages.
    """

    cpu_percent: float = 0.0
    memory_percent: float = 0.0
    memory_used_gb: float = 0.0
    memory_total_gb: float = 0.0
    disk_percent: float = 0.0
    disk_used_gb: float = 0.0
    disk_total_gb: float = 0.0
    gpu_percent: float = 0.0
    gpu_memory_percent: float = 0.0
    gpu_temp: float = 0.0
    network_rx_kbps: float = 0.0
    network_tx_kbps: float = 0.0
    processes: int = 0
    uptime_seconds: float = 0.0
    battery_percent: float = -1.0
    timestamp: float = 0.0
    cpu_per_core: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict."""
        return {
            "cpu_percent": round(self.cpu_percent, 1),
            "memory_percent": round(self.memory_percent, 1),
            "memory_used_gb": round(self.memory_used_gb, 2),
            "memory_total_gb": round(self.memory_total_gb, 2),
            "disk_percent": round(self.disk_percent, 1),
            "disk_used_gb": round(self.disk_used_gb, 2),
            "disk_total_gb": round(self.disk_total_gb, 2),
            "gpu_percent": round(self.gpu_percent, 1),
            "gpu_memory_percent": round(self.gpu_memory_percent, 1),
            "gpu_temp": round(self.gpu_temp, 1),
            "network_rx_kbps": round(self.network_rx_kbps, 1),
            "network_tx_kbps": round(self.network_tx_kbps, 1),
            "processes": self.processes,
            "uptime_seconds": round(self.uptime_seconds, 1),
            "battery_percent": round(self.battery_percent, 1),
            "timestamp": self.timestamp,
            "cpu_per_core": [round(c, 1) for c in self.cpu_per_core],
        }

    def to_desktop_stats(self) -> dict[str, Any]:
        """Convert to a desktop-optimized stats payload (lighter, focused on relevant metrics)."""
        return {
            "cpu_percent": round(self.cpu_percent, 1),
            "memory_percent": round(self.memory_percent, 1),
            "gpu_percent": round(self.gpu_percent, 1),
            "disk_percent": round(self.disk_percent, 1),
            "network_rx_kbps": round(self.network_rx_kbps, 1),
            "network_tx_kbps": round(self.network_tx_kbps, 1),
            "processes": self.processes,
            "uptime_hours": round(self.uptime_seconds / 3600, 1),
            "battery_percent": round(self.battery_percent, 1),
            "timestamp": self.timestamp,
        }

    # ── Class-level state for delta computation ─────────────────────
    _last_net_rx: float = 0.0
    _last_net_tx: float = 0.0
    _last_net_time: float = 0.0

    @classmethod
    def collect(cls, disk_path: str = "/") -> MonitorSnapshot:
        """Collect a live snapshot of system metrics.

        Args:
            disk_path: Filesystem path to check disk usage for.

        Returns:
            A MonitorSnapshot with current metrics.
        """
        cpu_percent = psutil.cpu_percent(interval=0.3)
        cpu_per_core = psutil.cpu_percent(interval=0.0, percpu=True)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(disk_path)

        # Network I/O — compute KB/s rate from cumulative counters
        now = time.time()
        net_counters = psutil.net_io_counters()
        processes = len(psutil.pids())
        uptime_seconds = time.time() - psutil.boot_time()

        network_rx_kbps = 0.0
        network_tx_kbps = 0.0
        if net_counters and cls._last_net_time > 0:
            dt = now - cls._last_net_time
            if dt > 0:
                rx_bytes = net_counters.bytes_recv - cls._last_net_rx
                tx_bytes = net_counters.bytes_sent - cls._last_net_tx
                network_rx_kbps = (rx_bytes / 1024) / dt if rx_bytes >= 0 else 0.0
                network_tx_kbps = (tx_bytes / 1024) / dt if tx_bytes >= 0 else 0.0

        cls._last_net_rx = net_counters.bytes_recv if net_counters else 0.0
        cls._last_net_tx = net_counters.bytes_sent if net_counters else 0.0
        cls._last_net_time = now

        # Battery (if available)
        battery_percent = -1.0
        try:
            battery = psutil.sensors_battery()
            if battery is not None:
                battery_percent = battery.percent
        except (AttributeError, NotImplementedError):
            pass

        # GPU stats — captured as 0 if unavailable (would query nvidia-smi / amd)
        gpu_percent = 0.0
        gpu_memory_percent = 0.0
        gpu_temp = 0.0

        return cls(
            cpu_percent=cpu_percent,
            cpu_per_core=cpu_per_core,
            memory_percent=memory.percent,
            memory_used_gb=memory.used / (1024**3),
            memory_total_gb=memory.total / (1024**3),
            disk_percent=disk.percent,
            disk_used_gb=disk.used / (1024**3),
            disk_total_gb=disk.total / (1024**3),
            gpu_percent=gpu_percent,
            gpu_memory_percent=gpu_memory_percent,
            gpu_temp=gpu_temp,
            network_rx_kbps=network_rx_kbps,
            network_tx_kbps=network_tx_kbps,
            processes=processes,
            uptime_seconds=uptime_seconds,
            battery_percent=battery_percent,
            timestamp=now,
        )

    @classmethod
    def _reset_delta(cls) -> None:
        """Reset the network delta counters (for testing)."""
        cls._last_net_rx = 0.0
        cls._last_net_tx = 0.0
        cls._last_net_time = 0.0


# ── Plugin ──────────────────────────────────────────────────────────


class SystemMonitorPlugin(AIOSPlugin):
    """Monitors CPU, memory, and disk usage, publishing events to the bus.

    Designed to be loaded by the AIOS plugin system and integrated with
    the Event Bus. Can also be used standalone for testing.

    Configuration (via PluginContext.config):
        interval_seconds: How often to collect and publish metrics (default: 10).
        disk_path: Filesystem path to monitor (default: "/").
        cpu_alert_threshold: CPU % that triggers an alert (default: 90).
        memory_alert_threshold: Memory % that triggers an alert (default: 85).
        disk_alert_threshold: Disk % that triggers an alert (default: 90).
    """

    # ── Plugin Interface ────────────────────────────────────────────

    @property
    def id(self) -> str:
        return "system-monitor"

    @property
    def name(self) -> str:
        return "System Monitor"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return [
            "system.monitor.cpu",
            "system.monitor.memory",
            "system.monitor.disk",
            "system.monitor.snapshot",
        ]

    def __init__(self, event_bus: EventBus | None = None) -> None:
        """Initialize the monitor plugin.

        Args:
            event_bus: Optional EventBus to publish events to.
                If None, snapshot data is still collectable but no
                events are published.
        """
        self._event_bus = event_bus
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._config: dict[str, Any] = {}
        self._last_cpu_alert: float = 0.0
        self._last_memory_alert: float = 0.0
        self._last_disk_alert: float = 0.0
        self._last_snapshot: MonitorSnapshot | None = None

    async def init(self, context: PluginContext) -> None:
        """Initialize the monitor plugin.

        Validates psutil availability and starts the background
        monitoring loop if an event bus is available.

        Args:
            context: Plugin context with config.

        Raises:
            ImportError: If psutil is not installed.
        """
        if not _PSUTIL_AVAILABLE:
            msg = (
                "SystemMonitorPlugin requires psutil. "
                "Install it with: pip install aios[monitor] or pip install psutil"
            )
            raise ImportError(msg)

        self._config = context.config
        self._running = True

        # Start background monitoring if we have an event bus
        if self._event_bus is not None:
            self._task = asyncio.create_task(self._monitor_loop())
            logger.info(
                "System monitor started (interval=%ds, disk=%s)",
                self._get_interval(),
                self._get_disk_path(),
            )

    async def destroy(self) -> None:
        """Stop the monitoring loop and clean up."""
        self._running = False

        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        logger.info("System monitor stopped")

    async def health(self) -> HealthStatus:
        """Report the health status of the monitor.

        Returns:
            HealthStatus with healthy flag and current metrics.
        """
        if not _PSUTIL_AVAILABLE:
            return HealthStatus(
                healthy=False,
                message="psutil is not installed",
            )

        try:
            snapshot = MonitorSnapshot.collect(disk_path=self._get_disk_path())
            self._last_snapshot = snapshot
            return HealthStatus(
                healthy=True,
                message=f"CPU: {snapshot.cpu_percent}% | "
                f"Memory: {snapshot.memory_percent}% | "
                f"Disk: {snapshot.disk_percent}%",
                metrics=snapshot.to_dict(),
            )
        except Exception as e:
            return HealthStatus(
                healthy=False,
                message=f"Health check failed: {e}",
            )

    # ── Public API ──────────────────────────────────────────────────

    async def collect_snapshot(self) -> MonitorSnapshot:
        """Collect a single metrics snapshot.

        Useful for on-demand monitoring without enabling the background
        loop. Can be called even if the plugin is not initialized.

        Returns:
            A current MonitorSnapshot.
        """
        if not _PSUTIL_AVAILABLE:
            msg = "psutil is required for system monitoring"
            raise ImportError(msg)

        snapshot = MonitorSnapshot.collect(disk_path=self._get_disk_path())
        self._last_snapshot = snapshot
        return snapshot

    def get_last_snapshot(self) -> MonitorSnapshot | None:
        """Get the most recently collected snapshot.

        Returns:
            The last MonitorSnapshot, or None if none collected yet.
        """
        return self._last_snapshot

    def get_config(self) -> dict[str, Any]:
        """Get the current monitor configuration."""
        return dict(self._config)

    # ── Background Loop ─────────────────────────────────────────────

    async def _monitor_loop(self) -> None:
        """Background loop that collects metrics and publishes events.

        Runs at the configured interval. Publishes:
        - Periodic snapshot events with full metrics
        - Individual component events (CPU, memory, disk) each cycle
        - Alert events when thresholds are exceeded (with rate limiting)
        """
        interval = self._get_interval()

        while self._running:
            try:
                await self._collect_and_publish()
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Monitor loop error: %s", e)
                await asyncio.sleep(min(interval, 5))

    async def _collect_and_publish(self) -> MonitorSnapshot:
        """Collect a snapshot and publish all events.

        Returns:
            The collected snapshot.
        """
        snapshot = MonitorSnapshot.collect(disk_path=self._get_disk_path())
        self._last_snapshot = snapshot

        if self._event_bus is None:
            return snapshot

        # 1. Publish full snapshot event
        await self._publish(
            EventTypes.MONITOR_SNAPSHOT,
            snapshot.to_dict(),
        )

        # 2. Publish individual component events
        await self._publish(
            EventTypes.MONITOR_CPU,
            {
                "percent": round(snapshot.cpu_percent, 1),
                "per_core": snapshot.cpu_per_core,
                "timestamp": snapshot.timestamp,
            },
        )

        await self._publish(
            EventTypes.MONITOR_MEMORY,
            {
                "percent": round(snapshot.memory_percent, 1),
                "used_gb": round(snapshot.memory_used_gb, 2),
                "total_gb": round(snapshot.memory_total_gb, 2),
                "timestamp": snapshot.timestamp,
            },
        )

        await self._publish(
            EventTypes.MONITOR_DISK,
            {
                "percent": round(snapshot.disk_percent, 1),
                "used_gb": round(snapshot.disk_used_gb, 2),
                "total_gb": round(snapshot.disk_total_gb, 2),
                "path": self._get_disk_path(),
                "timestamp": snapshot.timestamp,
            },
        )

        # 3. Check thresholds and publish alerts (rate-limited)
        await self._check_thresholds(snapshot)

        return snapshot

    async def _check_thresholds(self, snapshot: MonitorSnapshot) -> None:
        """Check if any metrics exceed alert thresholds.

        Alerts are rate-limited to one per metric per 60 seconds
        to prevent alert storms.

        Args:
            snapshot: The current metrics snapshot.
        """
        now = snapshot.timestamp
        cpu_threshold = self._config.get("cpu_alert_threshold", 90)
        mem_threshold = self._config.get("memory_alert_threshold", 85)
        disk_threshold = self._config.get("disk_alert_threshold", 90)

        # CPU alert
        if snapshot.cpu_percent >= cpu_threshold and now - self._last_cpu_alert > 60:
            self._last_cpu_alert = now
            await self._publish(
                EventTypes.MONITOR_ALERT,
                {
                    "metric": "cpu",
                    "value": round(snapshot.cpu_percent, 1),
                    "threshold": cpu_threshold,
                    "severity": "warning",
                    "message": f"High CPU usage: {snapshot.cpu_percent:.1f}% "
                    f"(threshold: {cpu_threshold}%)",
                    "timestamp": now,
                },
            )

        # Memory alert
        if snapshot.memory_percent >= mem_threshold and now - self._last_memory_alert > 60:
            self._last_memory_alert = now
            await self._publish(
                EventTypes.MONITOR_ALERT,
                {
                    "metric": "memory",
                    "value": round(snapshot.memory_percent, 1),
                    "threshold": mem_threshold,
                    "severity": "warning",
                    "message": f"High memory usage: {snapshot.memory_percent:.1f}% "
                    f"(threshold: {mem_threshold}%)",
                    "timestamp": now,
                },
            )

        # Disk alert
        if snapshot.disk_percent >= disk_threshold and now - self._last_disk_alert > 60:
            self._last_disk_alert = now
            await self._publish(
                EventTypes.MONITOR_ALERT,
                {
                    "metric": "disk",
                    "value": round(snapshot.disk_percent, 1),
                    "threshold": disk_threshold,
                    "severity": "warning",
                    "message": f"High disk usage: {snapshot.disk_percent:.1f}% "
                    f"(threshold: {disk_threshold}%)",
                    "timestamp": now,
                },
            )

    # ── Helpers ─────────────────────────────────────────────────────

    async def _publish(self, event_type: str, payload: Any) -> None:
        """Publish an event to the event bus.

        Args:
            event_type: The event type string.
            payload: Event payload data.
        """
        if self._event_bus is None:
            return

        event = AIOSEvent.create(
            event_type=event_type,
            source="plugin:system-monitor",
            category=EventCategory.SYSTEM,
            payload=payload,
            priority=EventPriority.LOW,
        )
        await self._event_bus.publish(event)

    def _get_interval(self) -> int:
        """Get the configured check interval in seconds."""
        val: int = self._config.get("interval_seconds", 10)
        return val

    def _get_disk_path(self) -> str:
        """Get the configured disk path to monitor."""
        val: str = self._config.get("disk_path", "/")
        return val
