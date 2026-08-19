"""Tests for the plugin loader module — discovery, lifecycle, and error paths."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from aios.plugins import (
    PluginInitError,
    PluginLoadError,
    PluginRegistry,
    PluginState,
    discover_plugins,
    load_plugin,
    unload_plugin,
)
from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType
from tests.conftest import MockPlugin

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_plugin_module(path: Path, name: str, source: str) -> Path:
    """Write a Python source file to the given path."""
    p = path / f"{name}.py"
    p.write_text(textwrap.dedent(source))
    return p


VALID_PLUGIN_SOURCE = """
from aios.plugins.base import AIOSPlugin, PluginContext, PluginType, HealthStatus


class TestPlugin(AIOSPlugin):
    @property
    def id(self) -> str:
        return "test-plugin"

    @property
    def name(self) -> str:
        return "Test Plugin"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return ["test_capability"]

    async def init(self, context: PluginContext) -> None:
        pass

    async def destroy(self) -> None:
        pass

    async def health(self) -> HealthStatus:
        return HealthStatus(healthy=True)
"""

ABSTRACT_PLUGIN_SOURCE = """
from abc import ABC
from aios.plugins.base import AIOSPlugin


class AbstractSubPlugin(AIOSPlugin, ABC):
    @property
    def id(self) -> str:
        return "abstract-plugin"
"""

NON_PLUGIN_SOURCE = """
class NotAPlugin:
    def do_something(self) -> str:
        return "hello"
"""

MULTI_PLUGIN_A_SOURCE = """
from aios.plugins.base import AIOSPlugin, PluginContext, PluginType, HealthStatus


class PluginA(AIOSPlugin):
    @property
    def id(self) -> str:
        return "plugin-a"

    @property
    def name(self) -> str:
        return "Plugin A"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return ["cap_a"]

    async def init(self, context: PluginContext) -> None:
        pass

    async def destroy(self) -> None:
        pass

    async def health(self) -> HealthStatus:
        return HealthStatus(healthy=True)
"""

MULTI_PLUGIN_B_SOURCE = """
from aios.plugins.base import AIOSPlugin, PluginContext, PluginType, HealthStatus


class PluginB(AIOSPlugin):
    @property
    def id(self) -> str:
        return "plugin-b"

    @property
    def name(self) -> str:
        return "Plugin B"

    @property
    def version(self) -> str:
        return "2.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.AGENT

    @property
    def capabilities(self) -> list[str]:
        return ["cap_b"]

    async def init(self, context: PluginContext) -> None:
        pass

    async def destroy(self) -> None:
        pass

    async def health(self) -> HealthStatus:
        return HealthStatus(healthy=True)
"""

BROKEN_SOURCE = "this is not valid python @@@"


# ---------------------------------------------------------------------------
# Tests: discover_plugins
# ---------------------------------------------------------------------------


class TestDiscoverPlugins:
    """Cover all branches in discover_plugins()."""

    def test_valid_plugin_discovery(self, temp_dir: Path) -> None:
        """A directory with a valid plugin module should discover it."""
        _write_plugin_module(temp_dir, "my_plugin", VALID_PLUGIN_SOURCE)
        reg = PluginRegistry()
        plugins = discover_plugins(temp_dir, registry=reg)
        assert len(plugins) == 1
        assert plugins[0].id == "test-plugin"
        assert plugins[0].name == "Test Plugin"
        assert plugins[0].version == "1.0.0"
        assert reg.count == 1

    def test_discover_multiple_plugins(self, temp_dir: Path) -> None:
        """Multiple valid plugin files should all be discovered."""
        _write_plugin_module(temp_dir, "plugin_a", MULTI_PLUGIN_A_SOURCE)
        _write_plugin_module(temp_dir, "plugin_b", MULTI_PLUGIN_B_SOURCE)
        reg = PluginRegistry()
        plugins = discover_plugins(temp_dir, registry=reg)
        assert len(plugins) == 2
        ids = {p.id for p in plugins}
        assert ids == {"plugin-a", "plugin-b"}
        assert reg.count == 2

    def test_skipped_private_files(self, temp_dir: Path) -> None:
        """Files starting with underscore should be skipped."""
        _write_plugin_module(temp_dir, "_private", VALID_PLUGIN_SOURCE)
        _write_plugin_module(temp_dir, "__init__", VALID_PLUGIN_SOURCE)
        plugins = discover_plugins(temp_dir)
        assert plugins == []

    def test_non_plugin_file_skipped(self, temp_dir: Path) -> None:
        """A .py file without an AIOSPlugin subclass should not register anything."""
        _write_plugin_module(temp_dir, "not_a_plugin", NON_PLUGIN_SOURCE)
        plugins = discover_plugins(temp_dir)
        assert plugins == []

    def test_abstract_class_skipped(self, temp_dir: Path) -> None:
        """Abstract AIOSPlugin subclasses should not be instantiated."""
        _write_plugin_module(temp_dir, "abs_plugin", ABSTRACT_PLUGIN_SOURCE)
        plugins = discover_plugins(temp_dir)
        assert plugins == []

    def test_broken_module_handled_gracefully(self, temp_dir: Path) -> None:
        """A syntactically invalid module should be logged and skipped."""
        _write_plugin_module(temp_dir, "broken_mod", BROKEN_SOURCE)
        # Should not raise — the error is caught internally
        plugins = discover_plugins(temp_dir)
        assert plugins == []

    def test_broken_alongside_valid(self, temp_dir: Path) -> None:
        """A broken module should not prevent valid ones from being discovered."""
        _write_plugin_module(temp_dir, "broken_mod", BROKEN_SOURCE)
        _write_plugin_module(temp_dir, "good_mod", VALID_PLUGIN_SOURCE)
        reg = PluginRegistry()
        plugins = discover_plugins(temp_dir, registry=reg)
        assert len(plugins) == 1
        assert plugins[0].id == "test-plugin"
        assert reg.count == 1

    def test_custom_registry(self, temp_dir: Path) -> None:
        """A custom registry should receive discovered plugins."""
        _write_plugin_module(temp_dir, "my_plugin", VALID_PLUGIN_SOURCE)
        reg = PluginRegistry()
        plugins = discover_plugins(temp_dir, registry=reg)
        assert len(plugins) == 1
        assert reg.count == 1
        assert reg.get("test-plugin") is plugins[0]

    def test_nonexistent_directory_returns_empty(self) -> None:
        """A non-existent directory should log a warning and return empty list."""
        plugins = discover_plugins("/tmp/nonexistent_aios_plugins_xyz")
        assert plugins == []

    def test_empty_directory_returns_empty(self, temp_dir: Path) -> None:
        """An empty directory should return empty list."""
        plugins = discover_plugins(temp_dir)
        assert plugins == []

    def test_discover_orders_by_filename(self, temp_dir: Path) -> None:
        """Discovered plugins should be in sorted filename order."""
        _write_plugin_module(temp_dir, "z_plugin", MULTI_PLUGIN_B_SOURCE)
        _write_plugin_module(temp_dir, "a_plugin", MULTI_PLUGIN_A_SOURCE)
        reg = PluginRegistry()
        plugins = discover_plugins(temp_dir, registry=reg)
        assert len(plugins) == 2
        # a_plugin.py sorts before z_plugin.py
        assert plugins[0].id == "plugin-a"
        assert plugins[1].id == "plugin-b"
        assert reg.count == 2


# ---------------------------------------------------------------------------
# Tests: load_plugin
# ---------------------------------------------------------------------------


class TestLoadPlugin:
    """Cover load_plugin error and edge paths."""

    @pytest.mark.asyncio
    async def test_load_unregistered_raises(self) -> None:
        """Loading an unregistered plugin should raise PluginLoadError."""
        reg = PluginRegistry()
        with pytest.raises(PluginLoadError, match="not registered"):
            await load_plugin("nonexistent", registry=reg)

    @pytest.mark.asyncio
    async def test_load_success(self, registry: PluginRegistry) -> None:
        """A registered plugin should load and become ACTIVE."""
        plugin = MockPlugin("good-plugin")
        registry.register(plugin)
        result = await load_plugin("good-plugin", registry=registry)
        assert result is plugin
        assert result._initialized is True
        assert registry.get_state("good-plugin") == PluginState.ACTIVE

    @pytest.mark.asyncio
    async def test_load_init_failure_sets_error_state(self, registry: PluginRegistry) -> None:
        """If init() raises, the plugin should enter ERROR state and PluginInitError raised."""

        class FailingPlugin(AIOSPlugin):
            @property
            def id(self) -> str:
                return "fail-plugin"

            @property
            def name(self) -> str:
                return "Fail Plugin"

            @property
            def version(self) -> str:
                return "0.1.0"

            @property
            def plugin_type(self) -> PluginType:
                return PluginType.CUSTOM

            @property
            def capabilities(self) -> list[str]:
                return []

            async def init(self, context: PluginContext) -> None:
                msg = "Intentional init failure"
                raise RuntimeError(msg)

            async def destroy(self) -> None:
                pass

            async def health(self) -> HealthStatus:
                return HealthStatus(healthy=False)

        plugin = FailingPlugin()
        registry.register(plugin)
        assert registry.get_state("fail-plugin") == PluginState.REGISTERED

        with pytest.raises(PluginInitError, match="Intentional init failure"):
            await load_plugin("fail-plugin", registry=registry)

        # State should be ERROR after failure
        assert registry.get_state("fail-plugin") == PluginState.ERROR


# ---------------------------------------------------------------------------
# Tests: unload_plugin
# ---------------------------------------------------------------------------


class TestUnloadPlugin:
    """Cover unload_plugin error and edge paths."""

    @pytest.mark.asyncio
    async def test_unload_nonexistent_does_not_raise(self) -> None:
        """Unloading an unregistered plugin should not raise."""
        reg = PluginRegistry()
        # Should complete silently
        await unload_plugin("ghost", registry=reg)

    @pytest.mark.asyncio
    async def test_unload_success(self, registry: PluginRegistry) -> None:
        """A loaded plugin should be destroyed and unregistered."""
        plugin = MockPlugin("unload-me")
        registry.register(plugin)
        await load_plugin("unload-me", registry=registry)
        assert registry.get("unload-me") is not None

        await unload_plugin("unload-me", registry=registry)
        assert plugin._destroyed is True
        assert registry.get("unload-me") is None

    @pytest.mark.asyncio
    async def test_unload_destroy_failure_still_unregisters(self, registry: PluginRegistry) -> None:
        """If destroy() raises, the plugin should still be unregistered."""

        class FailingDestroyPlugin(AIOSPlugin):
            @property
            def id(self) -> str:
                return "fail-destroy"

            @property
            def name(self) -> str:
                return "Fail Destroy"

            @property
            def version(self) -> str:
                return "0.2.0"

            @property
            def plugin_type(self) -> PluginType:
                return PluginType.CUSTOM

            @property
            def capabilities(self) -> list[str]:
                return []

            async def init(self, context: PluginContext) -> None:
                pass

            async def destroy(self) -> None:
                msg = "Intentional destroy failure"
                raise RuntimeError(msg)

            async def health(self) -> HealthStatus:
                return HealthStatus(healthy=True)

        plugin = FailingDestroyPlugin()
        registry.register(plugin)
        await load_plugin("fail-destroy", registry=registry)
        assert registry.get("fail-destroy") is not None

        # Should not raise — the error is caught and logged
        await unload_plugin("fail-destroy", registry=registry)

        # Plugin should still be fully removed
        assert registry.get("fail-destroy") is None


# ---------------------------------------------------------------------------
# Tests: Exception classes
# ---------------------------------------------------------------------------


class TestPluginExceptions:
    """PluginLoadError and PluginInitError should be catchable."""

    def test_plugin_load_error_is_exception(self) -> None:
        """PluginLoadError is a standard Exception subclass."""
        err = PluginLoadError("load failed")
        assert isinstance(err, Exception)
        assert str(err) == "load failed"

    def test_plugin_load_error_catchable(self) -> None:
        """PluginLoadError should be catchable as Exception."""
        with pytest.raises(Exception) as exc_info:
            raise PluginLoadError("custom message")
        assert isinstance(exc_info.value, PluginLoadError)
        assert "custom message" in str(exc_info.value)

    def test_plugin_init_error_is_exception(self) -> None:
        """PluginInitError is a standard Exception subclass."""
        err = PluginInitError("init failed")
        assert isinstance(err, Exception)
        assert str(err) == "init failed"

    def test_plugin_init_error_catchable(self) -> None:
        """PluginInitError should be catchable as Exception."""
        with pytest.raises(Exception) as exc_info:
            raise PluginInitError("initialization error")
        assert isinstance(exc_info.value, PluginInitError)
        assert "initialization error" in str(exc_info.value)

    def test_plugin_init_error_chained(self) -> None:
        """PluginInitError should preserve the original cause."""
        try:
            try:
                raise ValueError("original cause")
            except ValueError as cause:
                raise PluginInitError("wrapped") from cause
        except PluginInitError as e:
            assert e.__cause__ is not None
            assert isinstance(e.__cause__, ValueError)
            assert "original cause" in str(e.__cause__)
