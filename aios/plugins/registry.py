"""Plugin registry — single source of truth for available plugin capabilities."""

from __future__ import annotations

import threading
from typing import Any

from aios.plugins.base import AIOSPlugin, PluginState

_LOCK = threading.Lock()


class PluginRegistry:
    """Central registry for all loaded plugins.

    Thread-safe. Maintains mapping of plugin_id -> (plugin, state).
    """

    def __init__(self) -> None:
        self._plugins: dict[str, tuple[AIOSPlugin, PluginState]] = {}

    def register(self, plugin: AIOSPlugin) -> None:
        """Register a plugin in the registry (set state to REGISTERED).

        Args:
            plugin: The plugin instance to register.

        Raises:
            ValueError: If a plugin with the same id is already registered.
        """
        with _LOCK:
            if plugin.id in self._plugins:
                msg = f"Plugin '{plugin.id}' is already registered"
                raise ValueError(msg)
            self._plugins[plugin.id] = (plugin, PluginState.REGISTERED)

    def unregister(self, plugin_id: str) -> None:
        """Remove a plugin from the registry.

        Args:
            plugin_id: The id of the plugin to unregister.

        Raises:
            KeyError: If the plugin is not found.
        """
        with _LOCK:
            if plugin_id not in self._plugins:
                msg = f"Plugin '{plugin_id}' is not registered"
                raise KeyError(msg)
            del self._plugins[plugin_id]

    def get(self, plugin_id: str) -> AIOSPlugin | None:
        """Get a plugin by its id.

        Args:
            plugin_id: The plugin identifier.

        Returns:
            The plugin instance, or None if not found.
        """
        with _LOCK:
            entry = self._plugins.get(plugin_id)
            return entry[0] if entry else None

    def get_state(self, plugin_id: str) -> PluginState | None:
        """Get the current state of a plugin.

        Args:
            plugin_id: The plugin identifier.

        Returns:
            The plugin state, or None if not found.
        """
        with _LOCK:
            entry = self._plugins.get(plugin_id)
            return entry[1] if entry else None

    def set_state(self, plugin_id: str, state: PluginState) -> None:
        """Update the state of a registered plugin.

        Args:
            plugin_id: The plugin identifier.
            state: The new state.

        Raises:
            KeyError: If the plugin is not found.
        """
        with _LOCK:
            if plugin_id not in self._plugins:
                msg = f"Plugin '{plugin_id}' is not registered"
                raise KeyError(msg)
            plugin, _ = self._plugins[plugin_id]
            self._plugins[plugin_id] = (plugin, state)

    def list_plugins(
        self,
        state_filter: PluginState | None = None,
    ) -> list[dict[str, Any]]:
        """List all registered plugins with their metadata.

        Args:
            state_filter: Optional state to filter by.

        Returns:
            List of dicts with id, name, version, type, state, capabilities.
        """
        with _LOCK:
            result = []
            for plugin_id, (plugin, state) in self._plugins.items():
                if state_filter and state != state_filter:
                    continue
                result.append(
                    {
                        "id": plugin_id,
                        "name": plugin.name,
                        "version": plugin.version,
                        "type": plugin.plugin_type.value,
                        "state": state.value,
                        "capabilities": list(plugin.capabilities),
                    }
                )
            return result

    def find_by_capability(self, capability: str) -> list[AIOSPlugin]:
        """Find all plugins that provide a specific capability.

        Args:
            capability: The capability to search for.

        Returns:
            List of plugins that provide the capability.
        """
        with _LOCK:
            return [
                plugin
                for plugin, state in self._plugins.values()
                if state == PluginState.ACTIVE and capability in plugin.capabilities
            ]

    @property
    def count(self) -> int:
        """Total number of registered plugins."""
        with _LOCK:
            return len(self._plugins)

    @property
    def active_count(self) -> int:
        """Number of active (healthy) plugins."""
        with _LOCK:
            return sum(1 for _, state in self._plugins.values() if state == PluginState.ACTIVE)


# Global registry singleton
_registry: PluginRegistry | None = None


def get_registry() -> PluginRegistry:
    """Get or create the global plugin registry singleton."""
    global _registry  # noqa: PLW0603
    if _registry is None:
        _registry = PluginRegistry()
    return _registry


def reset_registry() -> None:
    """Reset the global registry (useful for testing)."""
    global _registry  # noqa: PLW0603
    _registry = None
