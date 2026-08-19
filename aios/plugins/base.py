"""AIOS plugin system base — plugin interface and types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class PluginType(StrEnum):
    """Categories of AIOS plugins."""

    TOOL = "tool"
    AI_MODEL = "ai_model"
    DATABASE = "database"
    EDITOR = "editor"
    COMMUNICATION = "communication"
    STORAGE = "storage"
    AGENT = "agent"
    CUSTOM = "custom"


class PluginState(StrEnum):
    """Lifecycle states for a plugin."""

    REGISTERED = "registered"
    LOADING = "loading"
    ACTIVE = "active"
    ERROR = "error"
    DISABLED = "disabled"
    UNLOADED = "unloaded"


@dataclass
class PluginContext:
    """Context provided to a plugin during initialization."""

    plugin_id: str
    data_dir: str
    config: dict[str, Any] = field(default_factory=dict)
    trace_id: str | None = None


@dataclass
class HealthStatus:
    """Health check result for a plugin."""

    healthy: bool
    message: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


class AIOSPlugin(ABC):
    """Abstract base class for all AIOS plugins.

    Every plugin must implement this interface to be compatible
    with the AIOS plugin system.
    """

    @property
    @abstractmethod
    def id(self) -> str:
        """Unique identifier for this plugin (e.g., 'github', 'ollama')."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable name (e.g., 'GitHub Plugin')."""

    @property
    @abstractmethod
    def version(self) -> str:
        """SemVer version string (e.g., '1.0.0')."""

    @property
    @abstractmethod
    def plugin_type(self) -> PluginType:
        """Category of this plugin."""

    @property
    @abstractmethod
    def capabilities(self) -> list[str]:
        """List of capability identifiers this plugin provides.

        Examples: 'search_code', 'create_pr', 'read_file'.
        """

    @abstractmethod
    async def init(self, context: PluginContext) -> None:
        """Initialize the plugin with the given context.

        Called once when the plugin is loaded. Perform setup,
        connection checks, and resource allocation here.

        Args:
            context: PluginContext with data directory, config, etc.

        Raises:
            PluginInitError: If initialization fails.
        """

    @abstractmethod
    async def destroy(self) -> None:
        """Clean up plugin resources.

        Called when the plugin is being unloaded. Release
        connections, close files, flush buffers.
        """

    @abstractmethod
    async def health(self) -> HealthStatus:
        """Return the current health status of the plugin.

        Returns:
            HealthStatus with healthy flag and optional diagnostics.
        """
