"""Agent Registry — capability discovery and lifecycle management."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aios.agents.base import Agent, AgentCapability

logger = logging.getLogger(__name__)


@dataclass
class AgentRegistration:
    """Registration record for an agent in the registry."""

    agent: Agent
    registered_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_heartbeat: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class AgentRegistryError(Exception):
    """Errors raised by the AgentRegistry."""


class AgentRegistry:
    """Central registry for agent discovery, lifecycle, and health.

    The AI CEO uses this registry to find the right agent
    for each subtask based on capability matching.
    """

    def __init__(self) -> None:
        self._agents: dict[str, AgentRegistration] = {}

    # --- Registration ---

    def register(self, agent: Agent, **metadata: Any) -> AgentRegistration:
        """Register an agent with the registry."""
        if agent.agent_id in self._agents:
            raise AgentRegistryError(f"Agent '{agent.agent_id}' is already registered")
        registration = AgentRegistration(agent=agent, metadata=metadata)
        self._agents[agent.agent_id] = registration
        logger.info(
            "Agent registered: %s (%s)",
            agent.name,
            agent.agent_id,
        )
        agent.set_idle()
        return registration

    def deregister(self, agent_id: str) -> None:
        """Remove an agent from the registry."""
        if agent_id not in self._agents:
            raise AgentRegistryError(f"Agent '{agent_id}' not found")
        self._agents[agent_id].agent.set_deregistered()
        del self._agents[agent_id]
        logger.info("Agent deregistered: %s", agent_id)

    # --- Discovery ---

    def get_agent(self, agent_id: str) -> Agent:
        """Get an agent by ID."""
        if agent_id not in self._agents:
            raise AgentRegistryError(f"Agent '{agent_id}' not found")
        return self._agents[agent_id].agent

    def find_by_capability(
        self,
        capability_name: str,
        preferred_id: str | None = None,
    ) -> Agent | None:
        """Find an agent with the given capability.

        If preferred_id is provided, that agent is returned first if capable.
        Otherwise, the first idle agent with the capability is returned.
        """
        if preferred_id and preferred_id in self._agents:
            agent = self._agents[preferred_id].agent
            if agent.has_capability(capability_name) and agent.status.value in (
                "idle",
                "registered",
            ):
                return agent

        for reg in self._agents.values():
            agent = reg.agent
            if agent.has_capability(capability_name) and agent.status.value in (
                "idle",
                "registered",
            ):
                return agent
        return None

    def find_all_by_capability(self, capability_name: str) -> list[Agent]:
        """Find all agents with the given capability."""
        return [
            reg.agent for reg in self._agents.values() if reg.agent.has_capability(capability_name)
        ]

    def find_by_category(self, category: str) -> list[Agent]:
        """Find all agents with capabilities in the given category."""
        return [
            reg.agent
            for reg in self._agents.values()
            if reg.agent.get_capabilities_by_category(category)
        ]

    def search_capabilities(self, query: str) -> list[tuple[Agent, AgentCapability]]:
        """Search agent capabilities by keyword."""
        query_lower = query.lower()
        results: list[tuple[Agent, AgentCapability]] = []
        for reg in self._agents.values():
            agent = reg.agent
            for cap in agent.capabilities:
                if query_lower in cap.name.lower() or query_lower in cap.description.lower():
                    results.append((agent, cap))
        return results

    # --- Lifecycle ---

    def heartbeat(self, agent_id: str) -> None:
        """Record a heartbeat from an agent."""
        if agent_id not in self._agents:
            raise AgentRegistryError(f"Agent '{agent_id}' not found")
        self._agents[agent_id].last_heartbeat = datetime.now(UTC)

    def get_healthy_agents(self) -> list[Agent]:
        """Get all agents that have sent a heartbeat within 60 seconds."""
        now = datetime.now(UTC)
        healthy: list[Agent] = []
        for reg in self._agents.values():
            if reg.last_heartbeat and (now - reg.last_heartbeat).total_seconds() < 60:
                healthy.append(reg.agent)
        return healthy

    @property
    def all_agents(self) -> list[Agent]:
        return [reg.agent for reg in self._agents.values()]

    @property
    def count(self) -> int:
        return len(self._agents)

    def get_stats(self) -> dict[str, Any]:
        """Get registry statistics."""
        by_status: dict[str, int] = {}
        by_category: dict[str, int] = {}
        for reg in self._agents.values():
            agent = reg.agent
            by_status[agent.status.value] = by_status.get(agent.status.value, 0) + 1
            for cap in agent.capabilities:
                by_category[cap.category] = by_category.get(cap.category, 0) + 1
        return {
            "total_agents": self.count,
            "by_status": by_status,
            "by_category": by_category,
            "healthy_count": len(self.get_healthy_agents()),
        }

    def clear(self) -> None:
        """Remove all agents from the registry."""
        for agent_id in list(self._agents.keys()):
            self.deregister(agent_id)
