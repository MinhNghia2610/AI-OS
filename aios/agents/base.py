"""Agent base classes, enums, and type definitions."""

from __future__ import annotations

import enum
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aios.llm.base import CompletionRequest, Message, ModelCapability
from aios.llm.registry import LLMRegistry
from aios.plugins.base import AIOSPlugin
from aios.plugins.registry import PluginRegistry

logger = logging.getLogger(__name__)


class AgentStatus(enum.Enum):
    """Lifecycle status of an agent."""

    REGISTERED = "registered"
    IDLE = "idle"
    WORKING = "working"
    COMPLETE = "complete"
    ERROR = "error"
    TIMEOUT = "timeout"
    DEREGISTERED = "deregistered"


@dataclass(frozen=True)
class AgentCapability:
    """A typed capability an agent provides."""

    name: str
    description: str
    category: str  # e.g. "code", "research", "devops", "security", "database", "docs"
    required_tools: list[str] = field(default_factory=list)
    required_models: list[str] = field(default_factory=list)
    estimated_cost_per_run: float = 0.0


@dataclass
class AgentContext:
    """Context passed to an agent when executing a task."""

    task_id: str
    user_id: str
    session_id: str
    project_id: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    memory_tiers: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentResult:
    """Result returned by an agent after task execution."""

    agent_id: str
    task_id: str
    success: bool
    summary: str
    artifacts: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None
    duration_ms: float = 0.0
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class Agent(ABC):
    """Abstract base class for all specialized AI agents.

    Provides built-in LLM calling via :meth:`_call_llm` which uses
    the configured ``LLMRegistry``. If no registry is configured,
    agents fall back to template-based responses.
    """

    def __init__(
        self,
        agent_id: str,
        name: str,
        capabilities: list[AgentCapability],
        model: str | None = None,
        model_capability: str = ModelCapability.BALANCED,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        self._agent_id = agent_id
        self._name = name
        self._capabilities = capabilities
        self._model = model
        self._model_capability = model_capability
        self._status = AgentStatus.REGISTERED
        self._current_task_id: str | None = None
        self._llm_registry = llm_registry
        self._plugin_registry = plugin_registry

    # --- Public API ---

    @property
    def agent_id(self) -> str:
        return self._agent_id

    @property
    def name(self) -> str:
        return self._name

    @property
    def capabilities(self) -> list[AgentCapability]:
        return list(self._capabilities)

    @property
    def status(self) -> AgentStatus:
        return self._status

    @property
    def current_task_id(self) -> str | None:
        return self._current_task_id

    @property
    def llm_registry(self) -> LLMRegistry | None:
        return self._llm_registry

    @property
    def plugin_registry(self) -> PluginRegistry | None:
        return self._plugin_registry

    def has_capability(self, capability_name: str) -> bool:
        return any(c.name == capability_name for c in self._capabilities)

    def get_capability(self, capability_name: str) -> AgentCapability | None:
        for c in self._capabilities:
            if c.name == capability_name:
                return c
        return None

    def get_capabilities_by_category(self, category: str) -> list[AgentCapability]:
        return [c for c in self._capabilities if c.category == category]

    # --- Lifecycle ---

    def set_idle(self) -> None:
        self._status = AgentStatus.IDLE
        self._current_task_id = None

    def set_working(self, task_id: str) -> None:
        self._status = AgentStatus.WORKING
        self._current_task_id = task_id

    def set_complete(self) -> None:
        self._status = AgentStatus.COMPLETE
        self._current_task_id = None

    def set_error(self) -> None:
        self._status = AgentStatus.ERROR
        self._current_task_id = None

    def set_timeout(self) -> None:
        self._status = AgentStatus.TIMEOUT
        self._current_task_id = None

    def set_deregistered(self) -> None:
        self._status = AgentStatus.DEREGISTERED
        self._current_task_id = None

    # --- Execution ---

    @abstractmethod
    async def execute(
        self,
        context: AgentContext,
    ) -> AgentResult:
        """Execute a task with the given context.

        Subclasses must implement this method.
        """
        ...

    @abstractmethod
    async def execute_stream(
        self,
        context: AgentContext,
    ) -> AsyncIterator[str]:
        """Execute a task and stream results chunk by chunk.

        Subclasses must implement this method.
        """
        ...  # pragma: no cover
        if False:
            yield  # placate the type checker: marks this as an async generator

    async def cancel(self) -> None:
        """Cancel the current task execution."""
        if self._status == AgentStatus.WORKING:
            self._status = AgentStatus.IDLE
            self._current_task_id = None

    # --- Plugin Helper ---

    def _find_plugin(self, capability: str) -> AIOSPlugin | None:
        """Find an active plugin that provides the given capability.

        Args:
            capability: The capability identifier to search for
                (e.g., 'filesystem.read', 'shell.run').

        Returns:
            The first active plugin providing the capability, or None.
        """
        if self._plugin_registry is None:
            return None
        plugins = self._plugin_registry.find_by_capability(capability)
        return plugins[0] if plugins else None

    def _get_plugins_by_capability(self, capability: str) -> list[AIOSPlugin]:
        """Get all active plugins providing a specific capability.

        Args:
            capability: The capability identifier to search for.

        Returns:
            List of active plugins providing the capability.
        """
        if self._plugin_registry is None:
            return []
        return self._plugin_registry.find_by_capability(capability)

    # --- LLM Helper ---

    async def _call_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        capability: str | None = None,
        provider_name: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str | None:
        """Call the LLM with system and user prompts.

        Model selection is **capability-based** (ADR-008): the agent's
        capability tag (e.g., ``capability-light``) is resolved to a
        concrete model by the chosen provider at runtime — agent code
        never references a concrete model or provider by name.

        Uses the configured LLM registry. If no registry is available,
        returns ``None`` so the caller can fall back to template logic.

        Args:
            system_prompt: System-level instruction for the model.
            user_prompt: The user's request / context.
            capability: Capability tag for model selection (defaults to
                the agent's configured ``model_capability``).
            provider_name: Specific provider to use (default: registry default).
            temperature: Sampling temperature.
            max_tokens: Maximum tokens in response.

        Returns:
            The generated text, or ``None`` if no LLM is available.
        """
        if self._llm_registry is None:
            logger.debug("No LLM registry configured — falling back to template")
            return None

        capability = capability or self._model_capability

        try:
            request = CompletionRequest(
                messages=[
                    Message(role="system", content=system_prompt),
                    Message(role="user", content=user_prompt),
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )

            # Capability is always set (defaults to ModelCapability.BALANCED),
            # so model selection is always capability-based (ADR-008).
            response = await self._llm_registry.complete_for_capability(
                capability,
                request,
                preferred_provider=provider_name,
            )

            logger.debug(
                "LLM call succeeded for %s (model=%s, tokens=%d)",
                self._agent_id,
                response.model,
                response.usage.total_tokens if response.usage else 0,
            )
            return response.content

        except Exception as e:
            logger.warning(
                "LLM call failed for %s: %s — falling back to template",
                self._agent_id,
                e,
            )
            return None


@dataclass
class AgentAssignment:
    """Assignment of an agent to a specific task within a workflow."""

    task_id: str
    agent_id: str
    agent_name: str
    capability: str
    params: dict[str, Any] = field(default_factory=dict)
    assigned_at: datetime = field(default_factory=lambda: datetime.now(UTC))
