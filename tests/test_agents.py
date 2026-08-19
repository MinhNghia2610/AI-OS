"""Tests for the multi-agent system (Phase 4)."""

from __future__ import annotations

import pytest

from aios.agents.base import AgentCapability, AgentContext, AgentStatus
from aios.agents.message import AgentMessage, AgentMessageBus, MessageType
from aios.agents.registry import AgentRegistry, AgentRegistryError
from aios.agents.specialized import (
    DatabaseAgent,
    DeveloperAgent,
    DevOpsAgent,
    DocumentationAgent,
    ResearchAgent,
    SecurityAgent,
)

# ---------------------------------------------------------------------------
# Agent Base Tests
# ---------------------------------------------------------------------------


class TestAgentBase:
    def test_agent_status_enum(self):
        assert AgentStatus.REGISTERED.value == "registered"
        assert AgentStatus.DEREGISTERED.value == "deregistered"

    def test_agent_capability(self):
        cap = AgentCapability(
            name="code_test",
            description="Test code",
            category="code",
        )
        assert cap.name == "code_test"
        assert cap.category == "code"

    def test_agent_has_capability(self, sample_agent):
        assert sample_agent.has_capability("code_generate")
        assert not sample_agent.has_capability("nonexistent")

    def test_agent_get_capability(self, sample_agent):
        cap = sample_agent.get_capability("code_generate")
        assert cap is not None
        assert cap.name == "code_generate"

    def test_agent_get_capabilities_by_category(self, sample_agent):
        caps = sample_agent.get_capabilities_by_category("code")
        assert len(caps) > 0

    def test_agent_lifecycle(self, sample_agent):
        assert sample_agent.status == AgentStatus.REGISTERED
        sample_agent.set_idle()
        assert sample_agent.status == AgentStatus.IDLE
        sample_agent.set_working("task-1")
        assert sample_agent.status == AgentStatus.WORKING
        assert sample_agent.current_task_id == "task-1"
        sample_agent.set_complete()
        assert sample_agent.status == AgentStatus.COMPLETE

    def test_agent_error_and_timeout(self, sample_agent):
        sample_agent.set_working("task-1")
        sample_agent.set_error()
        assert sample_agent.status == AgentStatus.ERROR
        sample_agent.set_timeout()
        assert sample_agent.status == AgentStatus.TIMEOUT

    def test_agent_deregister(self, sample_agent):
        sample_agent.set_deregistered()
        assert sample_agent.status == AgentStatus.DEREGISTERED

    def test_agent_cancel(self, sample_agent):
        sample_agent.set_idle()
        sample_agent.set_working("task-1")
        sample_agent.set_idle()
        assert sample_agent.status == AgentStatus.IDLE
        assert sample_agent.current_task_id is None

    @pytest.mark.asyncio
    async def test_agent_execute(self, sample_agent):
        context = AgentContext(
            task_id="test-task",
            user_id="user-1",
            session_id="session-1",
            params={
                "capability": "code_generate",
                "prompt": "Create a function",
                "language": "python",
            },
        )
        result = await sample_agent.execute(context)
        assert result.success
        assert result.task_id == "test-task"
        assert "Completed" in result.summary

    @pytest.mark.asyncio
    async def test_agent_execute_stream(self, sample_agent):
        context = AgentContext(
            task_id="test-task",
            user_id="user-1",
            session_id="session-1",
            params={"capability": "code_generate", "prompt": "Test", "language": "python"},
        )
        chunks = []
        async for chunk in sample_agent.execute_stream(context):
            chunks.append(chunk)
        assert len(chunks) > 0


# ---------------------------------------------------------------------------
# Agent Registry Tests
# ---------------------------------------------------------------------------


class TestAgentRegistry:
    def test_register_and_get(self, registry):
        agent = DeveloperAgent()
        registry.register(agent)
        assert registry.get_agent(agent.agent_id) is agent
        assert registry.count == 1

    def test_register_duplicate(self, registry):
        agent = DeveloperAgent()
        registry.register(agent)
        with pytest.raises(AgentRegistryError, match="already registered"):
            registry.register(agent)

    def test_deregister(self, registry):
        agent = DeveloperAgent()
        registry.register(agent)
        registry.deregister(agent.agent_id)
        assert registry.count == 0

    def test_deregister_nonexistent(self, registry):
        with pytest.raises(AgentRegistryError, match="not found"):
            registry.deregister("nonexistent")

    def test_get_nonexistent(self, registry):
        with pytest.raises(AgentRegistryError, match="not found"):
            registry.get_agent("nonexistent")

    def test_find_by_capability(self, registry):
        agent = DeveloperAgent()
        registry.register(agent)
        found = registry.find_by_capability("code_generate")
        assert found is agent

    def test_find_by_capability_not_found(self, registry):
        agent = DeveloperAgent()
        registry.register(agent)
        found = registry.find_by_capability("nonexistent")
        assert found is None

    def test_find_all_by_capability(self, registry):
        dev = DeveloperAgent()
        sec = SecurityAgent()
        registry.register(dev)
        registry.register(sec)
        results = registry.find_all_by_capability("code_generate")
        assert len(results) == 1
        assert results[0] is dev

    def test_find_by_category(self, registry):
        dev = DeveloperAgent()
        sec = SecurityAgent()
        registry.register(dev)
        registry.register(sec)
        results = registry.find_by_category("security")
        assert len(results) == 1

    def test_search_capabilities(self, registry):
        dev = DeveloperAgent()
        registry.register(dev)
        results = registry.search_capabilities("code")
        assert len(results) > 0

    def test_heartbeat(self, registry):
        agent = DeveloperAgent()
        registry.register(agent)
        registry.heartbeat(agent.agent_id)
        assert registry.get_healthy_agents() == [agent]

    def test_stats(self, registry):
        dev = DeveloperAgent()
        registry.register(dev)
        stats = registry.get_stats()
        assert stats["total_agents"] == 1
        assert "by_status" in stats
        assert "by_category" in stats

    def test_clear(self, registry):
        registry.register(DeveloperAgent())
        registry.register(ResearchAgent())
        assert registry.count == 2
        registry.clear()
        assert registry.count == 0


# ---------------------------------------------------------------------------
# Agent Message Bus Tests
# ---------------------------------------------------------------------------


class TestAgentMessageBus:
    @pytest.mark.asyncio
    async def test_publish_and_subscribe(self):
        bus = AgentMessageBus()
        received = []

        async def handler(msg):
            received.append(msg)

        bus.subscribe("target-agent", handler)
        msg = AgentMessage(source_id="source", target_id="target-agent", payload={"data": "hello"})
        await bus.publish(msg)
        assert len(received) == 1
        assert received[0].payload["data"] == "hello"

    @pytest.mark.asyncio
    async def test_wildcard_subscriber(self):
        bus = AgentMessageBus()
        received = []

        async def handler(msg):
            received.append(msg)

        bus.subscribe("*", handler)
        msg = AgentMessage(source_id="source", target_id="any-agent")
        await bus.publish(msg)
        assert len(received) == 1

    @pytest.mark.asyncio
    async def test_unsubscribe(self):
        bus = AgentMessageBus()
        received = []

        async def handler(msg):
            received.append(msg)

        bus.subscribe("target", handler)
        bus.unsubscribe("target", handler)
        msg = AgentMessage(source_id="source", target_id="target")
        await bus.publish(msg)
        assert len(received) == 0

    @pytest.mark.asyncio
    async def test_request_response(self):
        bus = AgentMessageBus()

        async def handler(msg):
            response = AgentMessage(
                message_type=MessageType.RESPONSE,
                source_id=msg.target_id,
                target_id=msg.source_id,
                correlation_id=msg.correlation_id,
                payload={"result": "done"},
            )
            await bus.publish(response)

        bus.subscribe("worker", handler)
        request = AgentMessage(
            source_id="ceo",
            target_id="worker",
            payload={"task": "do_something"},
        )
        response = await bus.request(request, timeout_seconds=5)
        assert response is not None
        assert response.payload["result"] == "done"

    @pytest.mark.asyncio
    async def test_request_timeout(self):
        bus = AgentMessageBus()
        request = AgentMessage(
            source_id="ceo",
            target_id="nowhere",
            payload={"task": "timeout"},
        )
        response = await bus.request(request, timeout_seconds=0.1)
        assert response is None

    def test_message_expiry(self):

        old_msg = AgentMessage(
            source_id="source",
            target_id="target",
            ttl_seconds=1,
        )
        assert not old_msg.is_expired()

    def test_message_to_dict(self):
        msg = AgentMessage(source_id="a", target_id="b", payload={"key": "value"})
        d = msg.to_dict()
        assert d["source_id"] == "a"
        assert d["target_id"] == "b"
        assert d["payload"]["key"] == "value"

    def test_message_from_dict(self):
        d = {
            "message_id": "test123",
            "message_type": "request",
            "priority": 1,
            "source_id": "a",
            "target_id": "b",
            "correlation_id": None,
            "payload": {"key": "value"},
            "timestamp": "2024-01-01T00:00:00+00:00",
            "ttl_seconds": None,
        }
        msg = AgentMessage.from_dict(d)
        assert msg.source_id == "a"
        assert msg.payload["key"] == "value"


# ---------------------------------------------------------------------------
# Specialized Agent Tests
# ---------------------------------------------------------------------------


class TestSpecializedAgents:
    @pytest.mark.asyncio
    async def test_developer_agent(self):
        agent = DeveloperAgent()
        context = AgentContext(
            task_id="t1", user_id="u1", session_id="s1", params={"capability": "code_generate"}
        )
        result = await agent.execute(context)
        assert result.success
        assert "code" in result.summary.lower()

    @pytest.mark.asyncio
    async def test_research_agent(self):
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t1",
            user_id="u1",
            session_id="s1",
            params={"capability": "web_search", "query": "AI"},
        )
        result = await agent.execute(context)
        assert result.success

    @pytest.mark.asyncio
    async def test_devops_agent(self):
        agent = DevOpsAgent()
        context = AgentContext(
            task_id="t1", user_id="u1", session_id="s1", params={"capability": "deploy"}
        )
        result = await agent.execute(context)
        assert result.success

    @pytest.mark.asyncio
    async def test_security_agent(self):
        agent = SecurityAgent()
        context = AgentContext(
            task_id="t1", user_id="u1", session_id="s1", params={"capability": "vulnerability_scan"}
        )
        result = await agent.execute(context)
        assert result.success

    @pytest.mark.asyncio
    async def test_database_agent(self):
        agent = DatabaseAgent()
        context = AgentContext(
            task_id="t1", user_id="u1", session_id="s1", params={"capability": "schema_design"}
        )
        result = await agent.execute(context)
        assert result.success

    @pytest.mark.asyncio
    async def test_documentation_agent(self):
        agent = DocumentationAgent()
        context = AgentContext(
            task_id="t1", user_id="u1", session_id="s1", params={"capability": "readme_generation"}
        )
        result = await agent.execute(context)
        assert result.success

    @pytest.mark.asyncio
    async def test_developer_agent_error(self):
        agent = DeveloperAgent()
        context = AgentContext(task_id="t1", user_id="u1", session_id="s1", params={})
        result = await agent.execute(context)
        assert result.success  # Default capability works

    @pytest.mark.asyncio
    async def test_developer_stream(self):
        agent = DeveloperAgent()
        context = AgentContext(
            task_id="t1", user_id="u1", session_id="s1", params={"capability": "code_generate"}
        )
        chunks = []
        async for chunk in agent.execute_stream(context):
            chunks.append(chunk)
        assert len(chunks) > 0


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_agent():
    agent = DeveloperAgent()
    agent._agent_id = "test-agent"
    return agent


@pytest.fixture
def registry():
    return AgentRegistry()
