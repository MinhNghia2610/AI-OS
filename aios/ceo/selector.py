"""AgentSelector — matches tasks to capable agents via the Agent Registry."""

from __future__ import annotations

import logging
from typing import Any

from aios.agents.base import Agent, AgentAssignment
from aios.agents.registry import AgentRegistry
from aios.workflow.base import Task

logger = logging.getLogger(__name__)


class AgentSelector:
    """Selects the best agent for each task based on capability matching.

    Uses the Agent Registry for capability discovery and load balancing.
    """

    def __init__(self, registry: AgentRegistry) -> None:
        self._registry = registry

    def select_for_task(self, task: Task) -> AgentAssignment | None:
        """Select the best agent for a given task.

        Returns None if no capable agent is available.
        """
        required_capability = task.metadata.get("required_capability", "")
        preferred_agent = task.metadata.get("preferred_agent")

        if not required_capability:
            logger.warning("Task %s has no required capability", task.id)
            return None

        agent = self._registry.find_by_capability(
            required_capability,
            preferred_id=preferred_agent,
        )
        if agent is None:
            logger.warning(
                "No available agent for capability '%s' (task: %s)",
                required_capability,
                task.id,
            )
            return None

        return AgentAssignment(
            task_id=task.id,
            agent_id=agent.agent_id,
            agent_name=agent.name,
            capability=required_capability,
            params=task.metadata.get("params", {}),
        )

    def select_all_for_workflow(
        self,
        tasks: list[Task],
    ) -> dict[str, AgentAssignment]:
        """Select agents for all tasks in a workflow.

        Returns a dict of task_id → AgentAssignment.
        """
        assignments: dict[str, AgentAssignment] = {}
        for task in tasks:
            assignment = self.select_for_task(task)
            if assignment:
                assignments[task.id] = assignment
        return assignments

    def find_alternatives(
        self,
        capability_name: str,
        exclude_agent_id: str | None = None,
    ) -> list[Agent]:
        """Find alternative agents that can handle the given capability."""
        agents = self._registry.find_all_by_capability(capability_name)
        if exclude_agent_id:
            agents = [a for a in agents if a.agent_id != exclude_agent_id]
        return agents

    def get_agent_stats(self) -> dict[str, Any]:
        """Get agent availability statistics for the CEO dashboard."""
        registry_stats = self._registry.get_stats()
        return {
            "total_agents": registry_stats["total_agents"],
            "available_agents": registry_stats["by_status"].get("idle", 0),
            "busy_agents": registry_stats["by_status"].get("working", 0),
            "by_category": registry_stats["by_category"],
            "healthy_count": registry_stats["healthy_count"],
        }
