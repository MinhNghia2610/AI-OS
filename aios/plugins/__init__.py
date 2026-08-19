"""AIOS plugin system package."""

from aios.plugins.base import (
    AIOSPlugin,
    HealthStatus,
    PluginContext,
    PluginState,
    PluginType,
)
from aios.plugins.docker import DockerPlugin
from aios.plugins.fs import FileSystemError, FileSystemPlugin
from aios.plugins.github import GitHubIssue, GitHubPlugin, GitHubRepo, GitHubSearchResult
from aios.plugins.loader import (
    PluginInitError,
    PluginLoadError,
    discover_plugins,
    load_plugin,
    unload_plugin,
)
from aios.plugins.registry import PluginRegistry, get_registry, reset_registry
from aios.plugins.sandbox import (
    SandboxError,
    SandboxResult,
    SandboxTimeoutError,
    SubprocessSandbox,
)
from aios.plugins.shell import ShellPlugin, ShellResult

__all__ = [
    "AIOSPlugin",
    "DockerPlugin",
    "discover_plugins",
    "FileSystemError",
    "FileSystemPlugin",
    "get_registry",
    "GitHubIssue",
    "GitHubPlugin",
    "GitHubRepo",
    "GitHubSearchResult",
    "HealthStatus",
    "load_plugin",
    "PluginContext",
    "PluginInitError",
    "PluginLoadError",
    "PluginRegistry",
    "PluginState",
    "PluginType",
    "reset_registry",
    "SandboxError",
    "SandboxResult",
    "SandboxTimeoutError",
    "ShellPlugin",
    "ShellResult",
    "SubprocessSandbox",
    "unload_plugin",
]
