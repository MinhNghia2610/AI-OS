"""Tests for the AIOS plugin system."""

from __future__ import annotations

from pathlib import Path

import pytest

from aios.plugins import (
    PluginLoadError,
    PluginRegistry,
    PluginState,
    discover_plugins,
    get_registry,
    load_plugin,
    reset_registry,
    unload_plugin,
)
from aios.plugins.base import PluginContext, PluginType
from tests.conftest import MockPlugin


class TestPluginRegistry:
    """Tests for the PluginRegistry class."""

    def test_register_plugin(self, registry: PluginRegistry, mock_plugin: MockPlugin) -> None:
        """Register should add a plugin in REGISTERED state."""
        registry.register(mock_plugin)
        assert registry.count == 1
        assert registry.get(mock_plugin.id) is mock_plugin
        assert registry.get_state(mock_plugin.id) == PluginState.REGISTERED

    def test_register_duplicate_raises(self, registry: PluginRegistry) -> None:
        """Registering the same plugin id twice should raise ValueError."""
        registry.register(MockPlugin("test"))
        with pytest.raises(ValueError, match="already registered"):
            registry.register(MockPlugin("test"))

    def test_unregister_plugin(self, registry: PluginRegistry, mock_plugin: MockPlugin) -> None:
        """Unregister should remove the plugin."""
        registry.register(mock_plugin)
        registry.unregister(mock_plugin.id)
        assert registry.count == 0
        assert registry.get(mock_plugin.id) is None

    def test_unregister_missing_raises(self, registry: PluginRegistry) -> None:
        """Unregistering a non-existent plugin should raise KeyError."""
        with pytest.raises(KeyError, match="not registered"):
            registry.unregister("nonexistent")

    def test_set_state(self, registry: PluginRegistry, mock_plugin: MockPlugin) -> None:
        """set_state should update the plugin's state."""
        registry.register(mock_plugin)
        registry.set_state(mock_plugin.id, PluginState.ACTIVE)
        assert registry.get_state(mock_plugin.id) == PluginState.ACTIVE

    def test_set_state_missing_raises(self, registry: PluginRegistry) -> None:
        """set_state on a non-existent plugin should raise KeyError."""
        with pytest.raises(KeyError):
            registry.set_state("nonexistent", PluginState.ACTIVE)

    def test_list_plugins(self, registry: PluginRegistry) -> None:
        """list_plugins should return all plugin metadata."""
        registry.register(MockPlugin("a", "Plugin A"))
        registry.register(MockPlugin("b", "Plugin B"))

        plugins = registry.list_plugins()
        assert len(plugins) == 2
        ids = [p["id"] for p in plugins]
        assert "a" in ids
        assert "b" in ids

    def test_list_plugins_with_filter(self, registry: PluginRegistry) -> None:
        """list_plugins should filter by state."""
        p1 = MockPlugin("p1")
        p2 = MockPlugin("p2")
        registry.register(p1)
        registry.register(p2)
        registry.set_state("p1", PluginState.ACTIVE)

        active = registry.list_plugins(state_filter=PluginState.ACTIVE)
        assert len(active) == 1
        assert active[0]["id"] == "p1"

    def test_find_by_capability(self, registry: PluginRegistry) -> None:
        """find_by_capability should return active plugins providing the capability."""
        p1 = MockPlugin("p1", capabilities=["read", "write"])
        p2 = MockPlugin("p2", capabilities=["read"])
        registry.register(p1)
        registry.register(p2)
        registry.set_state("p1", PluginState.ACTIVE)
        registry.set_state("p2", PluginState.ACTIVE)

        read_plugins = registry.find_by_capability("read")
        assert len(read_plugins) == 2

        write_plugins = registry.find_by_capability("write")
        assert len(write_plugins) == 1
        assert write_plugins[0].id == "p1"

    def test_active_count(self, registry: PluginRegistry) -> None:
        """active_count should reflect ACTIVE plugins only."""
        p1 = MockPlugin("p1")
        p2 = MockPlugin("p2")
        registry.register(p1)
        registry.register(p2)
        assert registry.active_count == 0

        registry.set_state("p1", PluginState.ACTIVE)
        assert registry.active_count == 1


class TestPluginLifecycle:
    """Tests for plugin lifecycle (init, destroy, load, unload)."""

    @pytest.mark.asyncio
    async def test_load_plugin(self, registry: PluginRegistry) -> None:
        """load_plugin should initialize the plugin and set state to ACTIVE."""
        plugin = MockPlugin("test-plugin")
        registry.register(plugin)
        assert registry.get_state("test-plugin") == PluginState.REGISTERED

        result = await load_plugin("test-plugin", registry=registry)
        assert result is plugin
        assert plugin._initialized is True
        assert registry.get_state("test-plugin") == PluginState.ACTIVE

    @pytest.mark.asyncio
    async def test_load_plugin_with_context(self, registry: PluginRegistry) -> None:
        """load_plugin should pass context to the plugin."""
        plugin = MockPlugin("test-plugin")
        registry.register(plugin)

        await load_plugin(
            "test-plugin",
            config={"key": "value"},
            data_dir="/tmp/test-data",
            registry=registry,
        )

        assert plugin._init_context is not None
        assert plugin._init_context.config == {"key": "value"}
        assert plugin._init_context.data_dir == "/tmp/test-data"

    @pytest.mark.asyncio
    async def test_load_nonexistent_plugin(self, registry: PluginRegistry) -> None:
        """load_plugin should raise PluginLoadError for unregistered plugins."""
        with pytest.raises(PluginLoadError, match="not registered"):
            await load_plugin("nonexistent", registry=registry)

    @pytest.mark.asyncio
    async def test_unload_plugin(self, registry: PluginRegistry) -> None:
        """unload_plugin should destroy the plugin and unregister it."""
        plugin = MockPlugin("test-plugin")
        registry.register(plugin)
        await load_plugin("test-plugin", registry=registry)

        await unload_plugin("test-plugin", registry=registry)
        assert plugin._destroyed is True
        assert registry.get("test-plugin") is None

    @pytest.mark.asyncio
    async def test_unload_nonexistent_plugin(self, registry: PluginRegistry) -> None:
        """unload_plugin should not raise for unregistered plugins."""
        # Should not raise
        await unload_plugin("nonexistent", registry=registry)

    @pytest.mark.asyncio
    async def test_health_check(self) -> None:
        """Plugin health check should return expected status."""
        plugin = MockPlugin()
        health = await plugin.health()
        assert health.healthy is False  # Not initialized yet

        context = PluginContext(plugin_id="test", data_dir="/tmp")
        await plugin.init(context)
        health = await plugin.health()
        assert health.healthy is True

    def test_plugin_type_enum(self) -> None:
        """PluginType should have expected values."""
        assert PluginType.TOOL.value == "tool"
        assert PluginType.AGENT.value == "agent"
        assert PluginType.CUSTOM.value == "custom"

    def test_plugin_state_enum(self) -> None:
        """PluginState should have expected lifecycle states."""
        assert PluginState.REGISTERED.value == "registered"
        assert PluginState.ACTIVE.value == "active"
        assert PluginState.ERROR.value == "error"
        assert PluginState.DISABLED.value == "disabled"


class TestPluginDiscovery:
    """Tests for plugin discovery from directories."""

    def test_discover_from_nonexistent_dir(self) -> None:
        """Discovering from a non-existent directory should return empty list."""
        plugins = discover_plugins("/nonexistent/path")
        assert plugins == []

    def test_discover_from_empty_dir(self, temp_dir: Path) -> None:
        """Discovering from an empty directory should return empty list."""
        plugins = discover_plugins(temp_dir)
        assert plugins == []

    def test_global_registry(self) -> None:
        """get_registry should return a singleton."""
        reg1 = get_registry()
        reg2 = get_registry()
        assert reg1 is reg2

        reset_registry()
        reg3 = get_registry()
        assert reg3 is not reg1
