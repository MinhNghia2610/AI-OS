"""Tests for the Agent Registry — capability discovery and lifecycle management."""

from __future__ import annotations

import pytest

from aios.agents.base import Agent, AgentCapability, AgentContext, AgentResult, AgentStatus
from aios.agents.registry import AgentRegistry, AgentRegistryError


class _TestAgent(Agent):
    """Minimal concrete agent for testing."""

    def __init__(self, agent_id: str, name: str, capabilities: list[AgentCapability]) -> None:
        super().__init__(agent_id=agent_id, name=name, capabilities=capabilities)

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        self.set_complete()
        return AgentResult(
            agent_id=self._agent_id,
            task_id=context.task_id,
            success=True,
            summary="Done",
        )

    async def execute_stream(self, context: AgentContext) -> None:
        yield  # pragma: no cover


@pytest.fixture
def registry() -> AgentRegistry:
    return AgentRegistry()


@pytest.fixture
def code_agent() -> _TestAgent:
    return _TestAgent(
        agent_id="agent-code",
        name="Code Agent",
        capabilities=[
            AgentCapability(name="code_generate", description="Generate code", category="code"),
        ],
    )


@pytest.fixture
def research_agent() -> _TestAgent:
    return _TestAgent(
        agent_id="agent-research",
        name="Research Agent",
        capabilities=[
            AgentCapability(name="web_search", description="Search web", category="research"),
        ],
    )


class TestAgentRegistry:
    """Unit tests for AgentRegistry."""

    def test_register(self, registry: AgentRegistry, code_agent: _TestAgent) -> None:
        reg = registry.register(code_agent)
        assert reg.agent.agent_id == "agent-code"
        assert reg.agent.status == AgentStatus.IDLE
        assert registry.count == 1

    def test_register_duplicate_raises(
        self, registry: AgentRegistry, code_agent: _TestAgent
    ) -> None:
        registry.register(code_agent)
        with pytest.raises(AgentRegistryError, match="already registered"):
            registry.register(code_agent)

    def test_deregister(self, registry: AgentRegistry, code_agent: _TestAgent) -> None:
        registry.register(code_agent)
        registry.deregister("agent-code")
        assert registry.count == 0

    def test_deregister_not_found_raises(self, registry: AgentRegistry) -> None:
        with pytest.raises(AgentRegistryError, match="not found"):
            registry.deregister("nonexistent")

    def test_get_agent(self, registry: AgentRegistry, code_agent: _TestAgent) -> None:
        registry.register(code_agent)
        agent = registry.get_agent("agent-code")
        assert agent.agent_id == "agent-code"

    def test_get_agent_not_found_raises(self, registry: AgentRegistry) -> None:
        with pytest.raises(AgentRegistryError, match="not found"):
            registry.get_agent("nonexistent")

    def test_find_by_capability(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
        research_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        registry.register(research_agent)
        found = registry.find_by_capability("code_generate")
        assert found is not None
        assert found.agent_id == "agent-code"

    def test_find_by_capability_preferred(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        found = registry.find_by_capability("code_generate", preferred_id="agent-code")
        assert found is not None
        assert found.agent_id == "agent-code"

    def test_find_by_capability_not_found(self, registry: AgentRegistry) -> None:
        found = registry.find_by_capability("nonexistent")
        assert found is None

    def test_find_all_by_capability(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        agents = registry.find_all_by_capability("code_generate")
        assert len(agents) == 1

    def test_find_by_category(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        agents = registry.find_by_category("code")
        assert len(agents) == 1

    def test_search_capabilities(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        results = registry.search_capabilities("generate")
        assert len(results) == 1
        agent, cap = results[0]
        assert agent.agent_id == "agent-code"
        assert cap.name == "code_generate"

    def test_heartbeat(self, registry: AgentRegistry, code_agent: _TestAgent) -> None:
        registry.register(code_agent)
        registry.heartbeat("agent-code")
        reg = registry._agents["agent-code"]
        assert reg.last_heartbeat is not None

    def test_heartbeat_not_found_raises(self, registry: AgentRegistry) -> None:
        with pytest.raises(AgentRegistryError, match="not found"):
            registry.heartbeat("nonexistent")

    def test_get_stats_empty(self, registry: AgentRegistry) -> None:
        stats = registry.get_stats()
        assert stats["total_agents"] == 0

    def test_get_stats_with_agents(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
        research_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        registry.register(research_agent)
        stats = registry.get_stats()
        assert stats["total_agents"] == 2
        assert stats["by_status"].get("idle", 0) == 2
        assert stats["by_category"]["code"] == 1
        assert stats["by_category"]["research"] == 1

    def test_all_agents(
        self,
        registry: AgentRegistry,
        code_agent: _TestAgent,
        research_agent: _TestAgent,
    ) -> None:
        registry.register(code_agent)
        registry.register(research_agent)
        assert len(registry.all_agents) == 2

    def test_clear(self, registry: AgentRegistry, code_agent: _TestAgent) -> None:
        registry.register(code_agent)
        registry.clear()
        assert registry.count == 0
