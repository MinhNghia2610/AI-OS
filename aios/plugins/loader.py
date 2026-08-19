"""Plugin loader — discover, load, and manage plugin lifecycle."""

from __future__ import annotations

import importlib
import inspect
import logging
import sys
from pathlib import Path
from typing import Any

from aios.plugins.base import AIOSPlugin, PluginContext, PluginState
from aios.plugins.registry import PluginRegistry, get_registry

logger = logging.getLogger("aios.plugins.loader")


class PluginLoadError(Exception):
    """Raised when a plugin fails to load."""


class PluginInitError(Exception):
    """Raised when a plugin fails to initialize."""


def discover_plugins(
    directory: str | Path,
    registry: PluginRegistry | None = None,
) -> list[AIOSPlugin]:
    """Discover and register plugin modules from a directory.

    Scans the given directory for Python files/modules that
    contain AIOSPlugin subclasses, instantiates them, and
    registers them in the registry.

    Args:
        directory: Path to the plugin directory.
        registry: Optional registry instance. Uses global singleton
            if not provided.

    Returns:
        List of discovered and registered plugin instances.

    Raises:
        PluginLoadError: If plugin discovery fails.
    """
    reg = registry or get_registry()
    directory = Path(directory).expanduser().resolve()
    plugins: list[AIOSPlugin] = []

    if not directory.exists():
        logger.warning("Plugin directory does not exist: %s", directory)
        return plugins

    sys.path.insert(0, str(directory))

    for pyfile in sorted(directory.glob("*.py")):
        if pyfile.name.startswith("_"):
            continue

        module_name = pyfile.stem
        try:
            spec = importlib.util.spec_from_file_location(module_name, pyfile)  # type: ignore[attr-defined]
            if spec is None or spec.loader is None:
                continue

            module = importlib.util.module_from_spec(spec)  # type: ignore[attr-defined]
            spec.loader.exec_module(module)

            for _name, obj in inspect.getmembers(module, inspect.isclass):
                if (
                    issubclass(obj, AIOSPlugin)
                    and obj is not AIOSPlugin
                    and not inspect.isabstract(obj)
                ):
                    instance = obj()
                    reg.register(instance)
                    plugins.append(instance)
                    logger.info(
                        "Discovered plugin: %s v%s (%s)",
                        instance.id,
                        instance.version,
                        instance.name,
                    )

        except Exception as e:
            logger.error("Failed to load plugin module '%s': %s", module_name, e)

    sys.path.pop(0)
    return plugins


async def load_plugin(
    plugin_id: str,
    config: dict[str, Any] | None = None,
    data_dir: str | None = None,
    registry: PluginRegistry | None = None,
) -> AIOSPlugin:
    """Load (initialize) a registered plugin.

    Calls the plugin's init() method and transitions its state
    to ACTIVE on success, ERROR on failure.

    Args:
        plugin_id: The id of the registered plugin.
        config: Optional configuration dict for the plugin.
        data_dir: Optional data directory for the plugin.
        registry: Optional registry instance.

    Returns:
        The initialized plugin instance.

    Raises:
        PluginInitError: If initialization fails.
    """
    reg = registry or get_registry()
    plugin = reg.get(plugin_id)
    if plugin is None:
        msg = f"Plugin '{plugin_id}' is not registered"
        raise PluginLoadError(msg)

    context = PluginContext(
        plugin_id=plugin.id,
        data_dir=data_dir or f"~/.aios/data/{plugin.id}",
        config=config or {},
    )

    try:
        reg.set_state(plugin_id, PluginState.LOADING)
        await plugin.init(context)
        reg.set_state(plugin_id, PluginState.ACTIVE)
        logger.info("Plugin '%s' initialized and active", plugin_id)
        return plugin
    except Exception as e:
        reg.set_state(plugin_id, PluginState.ERROR)
        msg = f"Failed to initialize plugin '{plugin_id}': {e}"
        raise PluginInitError(msg) from e


async def unload_plugin(
    plugin_id: str,
    registry: PluginRegistry | None = None,
) -> None:
    """Unload (destroy) a plugin.

    Calls the plugin's destroy() method and transitions state
    to UNLOADED, then unregisters it.

    Args:
        plugin_id: The id of the plugin to unload.
        registry: Optional registry instance.
    """
    reg = registry or get_registry()
    plugin = reg.get(plugin_id)
    if plugin is None:
        logger.warning("Plugin '%s' not found, nothing to unload", plugin_id)
        return

    try:
        await plugin.destroy()
        logger.info("Plugin '%s' destroyed", plugin_id)
    except Exception as e:
        logger.error("Error destroying plugin '%s': %s", plugin_id, e)
    finally:
        reg.unregister(plugin_id)
