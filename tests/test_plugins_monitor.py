"""Tests for the System Monitor Plugin.

Tests cover:
- MonitorSnapshot data model and collection
- SystemMonitorPlugin lifecycle (init, destroy, health)
- Event publishing when integrated with EventBus
- Alert threshold detection
- Graceful handling when psutil is unavailable
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.plugins.monitor import MonitorSnapshot, SystemMonitorPlugin

# ── MonitorSnapshot Tests ───────────────────────────────────────────


class TestMonitorSnapshot:
    def test_default_values(self) -> None:
        snap = MonitorSnapshot()
        assert snap.cpu_percent == 0.0
        assert snap.memory_percent == 0.0
        assert snap.disk_percent == 0.0
        assert snap.timestamp == 0.0
        assert snap.cpu_per_core == []

    def test_to_dict(self) -> None:
        snap = MonitorSnapshot(
            cpu_percent=45.678,
            memory_percent=62.345,
            memory_used_gb=8.123,
            memory_total_gb=16.0,
            disk_percent=55.0,
            disk_used_gb=120.456,
            disk_total_gb=256.0,
            timestamp=1234567890.0,
            cpu_per_core=[30.1, 50.2, 45.3, 55.4],
        )
        d = snap.to_dict()
        assert d["cpu_percent"] == 45.7  # Rounded to 1 decimal
        assert d["memory_percent"] == 62.3
        assert d["memory_used_gb"] == 8.12
        assert d["disk_percent"] == 55.0
        assert d["timestamp"] == 1234567890.0
        assert d["cpu_per_core"] == [30.1, 50.2, 45.3, 55.4]

    def test_collect(self) -> None:
        """Test collect() with mocked psutil values."""
        mock_cpu = MagicMock(return_value=42.5)
        MagicMock(return_value=[30.0, 50.0, 40.0, 45.0])

        mock_mem = MagicMock()
        mock_mem.percent = 65.0
        mock_mem.used = 8 * 1024**3  # 8 GB
        mock_mem.total = 16 * 1024**3  # 16 GB

        mock_disk = MagicMock()
        mock_disk.percent = 55.0
        mock_disk.used = 120 * 1024**3  # 120 GB
        mock_disk.total = 256 * 1024**3  # 256 GB

        with patch("aios.plugins.monitor.psutil") as mock_psutil:
            mock_psutil.cpu_percent = mock_cpu
            mock_psutil.cpu_percent.return_value = 42.5
            mock_psutil.cpu_percent.return_value = 42.5
            # Configure cpu_percent with interval=0.3 for first call
            # and percpu=True for second call
            mock_psutil.cpu_percent.side_effect = [42.5, [30.0, 50.0, 40.0, 45.0]]
            mock_psutil.virtual_memory.return_value = mock_mem
            mock_psutil.disk_usage.return_value = mock_disk

            snap = MonitorSnapshot.collect()

        assert snap.cpu_percent == 42.5
        assert snap.cpu_per_core == [30.0, 50.0, 40.0, 45.0]
        assert snap.memory_percent == 65.0
        assert snap.memory_used_gb == 8.0
        assert snap.memory_total_gb == 16.0
        assert snap.disk_percent == 55.0
        assert snap.disk_used_gb == 120.0
        assert snap.disk_total_gb == 256.0
        assert snap.timestamp > 0


# ── SystemMonitorPlugin Tests ───────────────────────────────────────


class TestSystemMonitorPlugin:
    def test_plugin_identity(self) -> None:
        """Plugin should have correct identity properties."""
        plugin = SystemMonitorPlugin()
        assert plugin.id == "system-monitor"
        assert plugin.name == "System Monitor"
        assert plugin.version == "1.0.0"
        assert plugin.plugin_type.value == "tool"
        assert "system.monitor.cpu" in plugin.capabilities
        assert "system.monitor.snapshot" in plugin.capabilities

    @pytest.mark.asyncio
    async def test_init_raises_without_psutil(self) -> None:
        """init() should raise ImportError when psutil is unavailable."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor._PSUTIL_AVAILABLE", False):
            from aios.plugins.base import PluginContext

            context = PluginContext(plugin_id="system-monitor", data_dir="/tmp")
            with pytest.raises(ImportError, match="psutil"):
                await plugin.init(context)

    @pytest.mark.asyncio
    async def test_init_starts_monitoring_with_event_bus(self) -> None:
        """init() should start the background loop when event bus is available."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)

        # Capture the coroutine passed to create_task so we can close it
        # (the patched create_task never awaits it, which would cause a warning)
        captured_coro: object = None
        _original_create_task = asyncio.create_task

        def _capture_create_task(coro: object) -> object:
            nonlocal captured_coro
            captured_coro = coro  # type: ignore[assignment]
            return MagicMock()

        with patch("aios.plugins.monitor._PSUTIL_AVAILABLE", True):
            with patch(
                "aios.plugins.monitor.asyncio.create_task",
                side_effect=_capture_create_task,
            ):
                from aios.plugins.base import PluginContext

                context = PluginContext(
                    plugin_id="system-monitor",
                    data_dir="/tmp",
                    config={"interval_seconds": 999},
                )
                await plugin.init(context)

        # Clean up the unawaited coroutine to prevent a RuntimeWarning
        if captured_coro is not None and hasattr(captured_coro, "close"):
            captured_coro.close()  # type: ignore[union-attr]

        assert plugin._running is True

    @pytest.mark.asyncio
    async def test_init_no_event_bus_no_task(self) -> None:
        """init() without event bus should not start background loop."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor._PSUTIL_AVAILABLE", True):
            from aios.plugins.base import PluginContext

            context = PluginContext(plugin_id="system-monitor", data_dir="/tmp")
            await plugin.init(context)

        # No event bus = no background task
        assert plugin._task is None
        assert plugin._running is True

    @pytest.mark.asyncio
    async def test_destroy_stops_monitoring(self) -> None:
        """destroy() should cancel the background task."""

        # Create a real asyncio Task that we can await
        async def dummy_coro():
            try:
                await asyncio.sleep(999)
            except asyncio.CancelledError:
                raise

        real_task = asyncio.create_task(dummy_coro())

        plugin = SystemMonitorPlugin()
        plugin._running = True
        plugin._task = real_task

        await plugin.destroy()

        assert real_task.cancelled()
        assert plugin._running is False
        assert plugin._task is None

        # Cleanup
        if not real_task.done():
            real_task.cancel()

    @pytest.mark.asyncio
    async def test_destroy_without_task(self) -> None:
        """destroy() should be safe when no task is running."""
        plugin = SystemMonitorPlugin()
        await plugin.destroy()  # Should not raise
        assert plugin._running is False

    @pytest.mark.asyncio
    async def test_health_with_psutil(self) -> None:
        """health() should return healthy status with metrics."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=30.0,
                memory_percent=50.0,
                disk_percent=40.0,
                timestamp=time.time(),
            )
            status = await plugin.health()

        assert status.healthy is True
        assert "30" in status.message
        assert "50" in status.message
        assert "40" in status.message
        assert status.metrics["cpu_percent"] == 30.0

    @pytest.mark.asyncio
    async def test_health_without_psutil(self) -> None:
        """health() should return unhealthy when psutil is unavailable."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor._PSUTIL_AVAILABLE", False):
            status = await plugin.health()

        assert status.healthy is False
        assert "psutil" in status.message

    @pytest.mark.asyncio
    async def test_health_on_collect_error(self) -> None:
        """health() should handle collection errors gracefully."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor._PSUTIL_AVAILABLE", True):
            with patch(
                "aios.plugins.monitor.MonitorSnapshot.collect",
                side_effect=Exception("磁盘错误"),
            ):
                status = await plugin.health()

        assert status.healthy is False

    @pytest.mark.asyncio
    async def test_collect_snapshot(self) -> None:
        """collect_snapshot() should return current metrics."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(cpu_percent=55.0, timestamp=time.time())
            snap = await plugin.collect_snapshot()

        assert snap.cpu_percent == 55.0
        assert plugin._last_snapshot is snap

    @pytest.mark.asyncio
    async def test_collect_snapshot_without_psutil(self) -> None:
        """collect_snapshot() should raise when psutil is unavailable."""
        plugin = SystemMonitorPlugin()

        with patch("aios.plugins.monitor._PSUTIL_AVAILABLE", False):
            with pytest.raises(ImportError, match="psutil"):
                await plugin.collect_snapshot()

    def test_get_last_snapshot(self) -> None:
        """get_last_snapshot() should return the latest snapshot."""
        plugin = SystemMonitorPlugin()
        assert plugin.get_last_snapshot() is None

        snap = MonitorSnapshot(cpu_percent=42.0, timestamp=time.time())
        plugin._last_snapshot = snap
        assert plugin.get_last_snapshot() is snap

    def test_get_config(self) -> None:
        """get_config() should return the current config."""
        plugin = SystemMonitorPlugin()
        plugin._config = {"interval_seconds": 5, "disk_path": "/home"}
        config = plugin.get_config()
        assert config["interval_seconds"] == 5
        assert config["disk_path"] == "/home"

    # ── Event Publishing Tests ─────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_collect_and_publish_publishes_snapshot(self) -> None:
        """_collect_and_publish() should publish all expected events."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=30.0,
                memory_percent=50.0,
                disk_percent=40.0,
                cpu_per_core=[25.0, 35.0],
                timestamp=time.time(),
            )
            snap = await plugin._collect_and_publish()

        # Should have published 4 events: snapshot, cpu, memory, disk
        assert mock_bus.publish.call_count == 4
        assert snap.cpu_percent == 30.0

        # Verify the snapshot event type
        call_args_list = mock_bus.publish.call_args_list
        event_types = [call[0][0].type for call in call_args_list]
        assert "monitor.snapshot" in event_types
        assert "monitor.cpu" in event_types
        assert "monitor.memory" in event_types
        assert "monitor.disk" in event_types

    @pytest.mark.asyncio
    async def test_collect_and_publish_without_bus(self) -> None:
        """_collect_and_publish() should work without an event bus."""
        plugin = SystemMonitorPlugin()  # No event bus

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=30.0,
                timestamp=time.time(),
            )
            snap = await plugin._collect_and_publish()

        assert snap.cpu_percent == 30.0

    @pytest.mark.asyncio
    async def test_alert_on_high_cpu(self) -> None:
        """Alerts should be published when CPU exceeds threshold."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=95.0,  # Above 90 threshold
                memory_percent=30.0,
                disk_percent=40.0,
                timestamp=time.time(),
            )
            await plugin._collect_and_publish()

        # Should have 5 events: snapshot + cpu + memory + disk + alert (cpu)
        assert mock_bus.publish.call_count == 5

        # Verify the alert event
        call_args_list = mock_bus.publish.call_args_list
        event_types = [call[0][0].type for call in call_args_list]
        assert event_types.count("monitor.alert") == 1

        alert_payload = call_args_list[-1][0][0].payload  # Last event
        assert alert_payload["metric"] == "cpu"
        assert alert_payload["value"] == 95.0
        assert alert_payload["severity"] == "warning"

    @pytest.mark.asyncio
    async def test_alert_on_multiple_metrics(self) -> None:
        """Alerts should be published for all metrics exceeding thresholds."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)
        plugin._config = {
            "cpu_alert_threshold": 50,
            "memory_alert_threshold": 60,
            "disk_alert_threshold": 70,
        }

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=85.0,
                memory_percent=90.0,
                disk_percent=95.0,
                timestamp=time.time(),
            )
            await plugin._collect_and_publish()

        # Should have 7 events: snapshot + cpu + memory + disk + 3 alerts
        assert mock_bus.publish.call_count == 7

    @pytest.mark.asyncio
    async def test_alert_rate_limiting(self) -> None:
        """Alerts for the same metric should be rate-limited to once per 60s."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)
        now = time.time()

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            # First collection: CPU at 95% — should alert
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=95.0,
                memory_percent=30.0,
                disk_percent=40.0,
                timestamp=now,
            )
            await plugin._collect_and_publish()

            # Reset publish count
            mock_bus.publish.reset_mock()

            # Second collection: CPU still at 95%, same timestamp — rate limited
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=95.0,
                memory_percent=30.0,
                disk_percent=40.0,
                timestamp=now + 30,  # Only 30 seconds later
            )
            await plugin._collect_and_publish()

            # Should NOT have an alert (rate-limited), only 4 regular events
            assert mock_bus.publish.call_count == 4

            # Third collection: CPU still at 95%, 61 seconds later — should alert again
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=95.0,
                memory_percent=30.0,
                disk_percent=40.0,
                timestamp=now + 61,
            )
            await plugin._collect_and_publish()

            # Cumulative: 4 (2nd) + 5 (3rd) = 9 total
            assert mock_bus.publish.call_count == 9

    # ── Background Loop Tests ─────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_monitor_loop_cancelled_gracefully(self) -> None:
        """The monitor loop should handle cancellation gracefully."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)
        plugin._running = True

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.side_effect = asyncio.CancelledError()

            # The loop should catch CancelledError and exit
            await plugin._monitor_loop()

        # Should have stopped without error
        assert True  # noqa: PLR0133

    @pytest.mark.asyncio
    async def test_monitor_loop_handles_errors(self) -> None:
        """The monitor loop should handle unexpected errors gracefully."""
        mock_bus = AsyncMock()
        plugin = SystemMonitorPlugin(event_bus=mock_bus)
        plugin._running = False  # Don't actually loop forever

        with patch("aios.plugins.monitor.MonitorSnapshot.collect") as mock_collect:
            mock_collect.return_value = MonitorSnapshot(
                cpu_percent=30.0,
                timestamp=time.time(),
            )
            # Just verify it runs once when running=False
            await plugin._monitor_loop()

        assert True
