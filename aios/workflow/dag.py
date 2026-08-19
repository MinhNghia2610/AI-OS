"""Dependency Graph — Directed Acyclic Graph for task dependencies.

Provides:
- Graph construction from task dependencies
- Topological sort for execution order
- Cycle detection (prevents deadlocks)
- Level-based parallel execution groups
- State management (blocked, ready, completed nodes)
"""

from __future__ import annotations

import logging
from collections import deque

from aios.workflow.base import Task, TaskStatus

logger = logging.getLogger("aios.workflow.dag")


class DAGError(Exception):
    """Raised when a DAG operation fails (e.g., cycle detected)."""


class DAG:
    """Directed Acyclic Graph for managing task dependencies.

    Represents tasks as nodes and their dependencies as directed
    edges. Supports topological sorting, cycle detection, and
    ready-task identification for parallel execution.
    """

    def __init__(self) -> None:
        self._nodes: dict[str, Task] = {}
        self._edges: dict[str, list[str]] = {}  # task_id -> [dependent_ids]
        self._reverse_edges: dict[str, list[str]] = {}  # task_id -> [dependency_ids]

    def add_task(self, task: Task) -> None:
        """Add a task node to the graph.

        Args:
            task: The task to add.

        Raises:
            DAGError: If the task's dependencies create a cycle.
        """
        if task.id in self._nodes:
            return  # Already added

        self._nodes[task.id] = task
        self._edges[task.id] = []
        self._reverse_edges[task.id] = []

        for dep_id in task.dependencies:
            if dep_id not in self._nodes:
                # Placeholder for unresolved dependency
                logger.warning(
                    "Creating placeholder for unresolved dependency '%s' (referenced by task '%s')",
                    dep_id,
                    task.name,
                )
                self._nodes[dep_id] = Task.create(
                    name=f"(placeholder: {dep_id})",
                    task_type="placeholder",
                )
                self._edges[dep_id] = []
                self._reverse_edges[dep_id] = []

            self._edges[dep_id].append(task.id)
            self._reverse_edges[task.id].append(dep_id)

        # Check for cycles after adding
        if self._detect_cycle():
            # Rollback
            del self._nodes[task.id]
            self._edges.pop(task.id, None)
            self._reverse_edges.pop(task.id, None)
            for dep_id in task.dependencies:
                if dep_id in self._edges:
                    if task.id in self._edges[dep_id]:
                        self._edges[dep_id].remove(task.id)
            msg = f"Adding task '{task.name}' would create a cycle"
            raise DAGError(msg)

    def get_ready_tasks(self) -> list[Task]:
        """Get tasks whose dependencies are all satisfied.

        Returns:
            List of tasks ready for execution.
        """
        ready: list[Task] = []
        for task_id, task in self._nodes.items():
            if task.status == TaskStatus.PENDING:
                deps = self._reverse_edges.get(task_id, [])
                if all(self._nodes[dep_id].status == TaskStatus.COMPLETED for dep_id in deps):
                    ready.append(task)
        return ready

    def get_blocked_tasks(self) -> list[Task]:
        """Get tasks that are blocked by incomplete dependencies."""
        blocked: list[Task] = []
        for task_id, task in self._nodes.items():
            if task.status == TaskStatus.PENDING:
                deps = self._reverse_edges.get(task_id, [])
                if not deps:
                    continue
                if not all(self._nodes[dep_id].status == TaskStatus.COMPLETED for dep_id in deps):
                    blocked.append(task)
        return blocked

    def topological_sort(self) -> list[Task]:
        """Return tasks in topological order (dependencies first).

        Returns:
            Tasks sorted such that all dependencies come before dependents.

        Raises:
            DAGError: If a cycle is detected.
        """
        if self._detect_cycle():
            msg = "Cannot sort — cycle detected in DAG"
            raise DAGError(msg)

        # Kahn's algorithm
        in_degree: dict[str, int] = {}
        for task_id in self._nodes:
            in_degree[task_id] = len(self._reverse_edges.get(task_id, []))

        queue: deque[str] = deque()
        for task_id, degree in in_degree.items():
            if degree == 0:
                queue.append(task_id)

        sorted_tasks: list[Task] = []
        while queue:
            current = queue.popleft()
            sorted_tasks.append(self._nodes[current])

            for dependent_id in self._edges.get(current, []):
                in_degree[dependent_id] -= 1
                if in_degree[dependent_id] == 0:
                    queue.append(dependent_id)

        if len(sorted_tasks) != len(self._nodes):
            msg = "Topological sort incomplete — possible unresolved dependency"
            raise DAGError(msg)

        return sorted_tasks

    def get_execution_levels(self) -> list[list[Task]]:
        """Group tasks into parallel execution levels.

        Level 0: Tasks with no dependencies (root tasks).
        Level N: Tasks whose dependencies are all in levels < N.

        Returns:
            List of levels, each containing tasks that can run in parallel.
        """
        sorted_tasks = self.topological_sort()

        # Assign levels
        levels: list[list[Task]] = []
        task_level: dict[str, int] = {}

        for task in sorted_tasks:
            if not task.dependencies:
                level = 0
            else:
                dep_levels = [task_level.get(dep_id, -1) for dep_id in task.dependencies]
                level = max(dep_levels) + 1

            task_level[task.id] = level
            while len(levels) <= level:
                levels.append([])
            levels[level].append(task)

        return levels

    def update_status(self, task_id: str, status: TaskStatus) -> None:
        """Update a task's status in the graph.

        Args:
            task_id: The task ID.
            status: The new status.
        """
        if task_id in self._nodes:
            self._nodes[task_id].status = status

    def _detect_cycle(self) -> bool:
        """Detect cycles using DFS-based cycle detection.

        Returns:
            True if a cycle exists, False otherwise.
        """
        white, gray, black = 0, 1, 2
        color: dict[str, int] = {tid: white for tid in self._nodes}

        def dfs(node_id: str) -> bool:
            color[node_id] = gray
            for neighbor in self._edges.get(node_id, []):
                if color[neighbor] == gray:
                    return True  # Back edge = cycle
                if color[neighbor] == white and dfs(neighbor):
                    return True
            color[node_id] = black
            return False

        for task_id in self._nodes:
            if color[task_id] == white and dfs(task_id):
                return True
        return False

    @property
    def task_count(self) -> int:
        return len(self._nodes)

    def get_task(self, task_id: str) -> Task | None:
        return self._nodes.get(task_id)

    def get_all_tasks(self) -> list[Task]:
        return list(self._nodes.values())

    def clear(self) -> None:
        self._nodes.clear()
        self._edges.clear()
        self._reverse_edges.clear()
