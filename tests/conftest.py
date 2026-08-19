"""Shared test fixtures for AIOS Phase 1 tests."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

from aios.plugins import PluginRegistry, reset_registry
from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType

# ---------------------------------------------------------------------------
# Observability isolation (ADR-011)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True, scope="session")
def _isolated_audit_path() -> Generator[None, None, None]:
    """Point the JARVIS audit ledger at a temp dir for the whole session.

    Prevents any test that executes a real command (REST or WebSocket)
    from writing audit entries into the user's home directory.
    """
    with tempfile.TemporaryDirectory(prefix="aios-audit-") as tmp:
        original = os.environ.get("AIOS_AUDIT_PATH")
        os.environ["AIOS_AUDIT_PATH"] = str(Path(tmp) / "audit.jsonl")
        try:
            yield
        finally:
            if original is None:
                os.environ.pop("AIOS_AUDIT_PATH", None)
            else:
                os.environ["AIOS_AUDIT_PATH"] = original


# ---------------------------------------------------------------------------
# Config fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def temp_dir() -> Generator[Path, None, None]:
    """Provide a temporary directory for test file operations."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture
def sample_yaml_config(temp_dir: Path) -> Path:
    """Create a sample YAML config file."""
    path = temp_dir / ".aios.yaml"
    content = """
project_name: test-project
logging:
  level: debug
  json_format: false
plugins:
  sandbox: subprocess
"""
    path.write_text(content)
    return path


# ---------------------------------------------------------------------------
# Plugin fixtures
# ---------------------------------------------------------------------------


class MockPlugin(AIOSPlugin):
    """A mock plugin for testing."""

    def __init__(
        self,
        plugin_id: str = "mock-plugin",
        name: str = "Mock Plugin",
        version: str = "1.0.0",
        capabilities: list[str] | None = None,
    ):
        self._id = plugin_id
        self._name = name
        self._version = version
        self._capabilities = capabilities or ["mock_capability"]
        self._initialized = False
        self._destroyed = False
        self._init_context: PluginContext | None = None

    @property
    def id(self) -> str:
        return self._id

    @property
    def name(self) -> str:
        return self._name

    @property
    def version(self) -> str:
        return self._version

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return self._capabilities

    async def init(self, context: PluginContext) -> None:
        self._initialized = True
        self._init_context = context

    async def destroy(self) -> None:
        self._destroyed = True

    async def health(self) -> HealthStatus:
        return HealthStatus(
            healthy=self._initialized and not self._destroyed,
            message="OK" if self._initialized else "Not initialized",
        )


@pytest.fixture
def mock_plugin() -> MockPlugin:
    """Provide a fresh MockPlugin instance."""
    return MockPlugin()


@pytest.fixture
def registry() -> PluginRegistry:
    """Provide a fresh, isolated registry."""
    reset_registry()
    reg = PluginRegistry()
    return reg


@pytest.fixture
def registered_plugin(registry: PluginRegistry) -> MockPlugin:
    """Provide a registry with one registered plugin."""
    plugin = MockPlugin()
    registry.register(plugin)
    return plugin
