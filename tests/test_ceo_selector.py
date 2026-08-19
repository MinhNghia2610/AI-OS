"""Tests for AgentSelector — task-to-agent matching."""

from __future__ import annotations

import pytest

from aios.agents.base import Agent, AgentCapability, AgentContext, AgentResult
from aios.agents.registry import AgentRegistry
from aios.ceo.selector import AgentSelector
from aios.workflow.base import Task, TaskPriority


class _MinimalAgent(Agent):
    def __init__(self, agent_id: str, name: str, capabilities: list[AgentCapability]) -> None:
        super().__init__(agent_id=agent_id, name=name, capabilities=capabilities)

    async def execute(self, context: AgentContext) -> AgentResult:
        return AgentResult(
            agent_id=self._agent_id, task_id=context.task_id, success=True, summary="ok"
        )

    async def execute_stream(self, context: AgentContext) -> None:
        yield  # pragma: no cover


@pytest.fixture
def registry() -> AgentRegistry:
    reg = AgentRegistry()
    reg.register(
        _MinimalAgent(
            "agent-dev",
            "Developer",
            [AgentCapability("code_generate", "Generate code", "code")],
        )
    )
    reg.register(
        _MinimalAgent(
            "agent-research",
            "Researcher",
            [AgentCapability("web_search", "Search web", "research")],
        )
    )
    return reg


@pytest.fixture
def selector(registry: AgentRegistry) -> AgentSelector:
    return AgentSelector(registry)


class TestAgentSelector:
    def test_select_for_task(self, selector: AgentSelector) -> None:
        task = Task(
            id="task-1",
            name="Gen code",
            task_type="code",
            priority=TaskPriority.HIGH,
            metadata={"required_capability": "code_generate"},
        )
        assignment = selector.select_for_task(task)
        assert assignment is not None
        assert assignment.agent_id == "agent-dev"
        assert assignment.capability == "code_generate"

    def test_select_no_capability(self, selector: AgentSelector) -> None:
        task = Task(
            id="task-1",
            name="No cap",
            task_type="generic",
            priority=TaskPriority.MEDIUM,
            metadata={},
        )
        assignment = selector.select_for_task(task)
        assert assignment is None

    def test_select_no_agent_found(self, selector: AgentSelector) -> None:
        task = Task(
            id="task-1",
            name="Bad cap",
            task_type="generic",
            priority=TaskPriority.MEDIUM,
            metadata={"required_capability": "nonexistent"},
        )
        assignment = selector.select_for_task(task)
        assert assignment is None

    def test_select_all_for_workflow(self, selector: AgentSelector) -> None:
        tasks = [
            Task(
                id="t1",
                name="Code",
                task_type="code",
                priority=TaskPriority.HIGH,
                metadata={"required_capability": "code_generate"},
            ),
            Task(
                id="t2",
                name="Search",
                task_type="research",
                priority=TaskPriority.MEDIUM,
                metadata={"required_capability": "web_search"},
            ),
        ]
        assignments = selector.select_all_for_workflow(tasks)
        assert len(assignments) == 2
        assert assignments["t1"].agent_id == "agent-dev"
        assert assignments["t2"].agent_id == "agent-research"

    def test_find_alternatives(self, selector: AgentSelector) -> None:
        alts = selector.find_alternatives("code_generate")
        assert len(alts) == 1

    def test_get_agent_stats(self, selector: AgentSelector) -> None:
        stats = selector.get_agent_stats()
        assert stats["total_agents"] == 2
        assert stats["available_agents"] >= 1
