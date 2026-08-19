"""Task Manager — lifecycle management for tasks.

Handles task creation, status transitions, result storage,
and integration with the DAG and priority queue.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from aios.workflow.base import Task, TaskPriority, TaskResult, TaskStatus

logger = logging.getLogger("aios.workflow.task_manager")


class TaskManagerError(Exception):
    """Raised when a task operation fails."""


class TaskManager:
    """Manages task lifecycle from creation to completion.

    Handles status transitions, duration tracking, result
    storage, and enforces valid state transitions.
    """

    # Valid status transitions
    _VALID_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
        TaskStatus.PENDING: {TaskStatus.READY, TaskStatus.BLOCKED, TaskStatus.CANCELLED},
        TaskStatus.READY: {TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED},
        TaskStatus.RUNNING: {
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.TIMEOUT,
            TaskStatus.PENDING,
        },
        TaskStatus.BLOCKED: {TaskStatus.READY, TaskStatus.CANCELLED},
        TaskStatus.COMPLETED: set(),
        TaskStatus.FAILED: {TaskStatus.PENDING},  # Retry
        TaskStatus.CANCELLED: set(),
        TaskStatus.TIMEOUT: {TaskStatus.PENDING},  # Retry
    }

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}

    def create_task(
        self,
        name: str,
        task_type: str,
        *,
        priority: TaskPriority = TaskPriority.MEDIUM,
        dependencies: list[str] | None = None,
        payload: dict[str, Any] | None = None,
        agent_id: str = "",
        timeout_seconds: int = 300,
        max_retries: int = 0,
        **metadata: Any,
    ) -> Task:
        """Create a new task.

        Args:
            name: Human-readable task name.
            task_type: Type of task.
            priority: Execution priority.
            dependencies: List of prerequisite task IDs.
            payload: Task-specific data.
            agent_id: Assigned agent ID.
            timeout_seconds: Max execution time.
            max_retries: Max retries on failure.
            **metadata: Additional metadata.

        Returns:
            The created Task.
        """
        task = Task.create(
            name=name,
            task_type=task_type,
            priority=priority or TaskPriority.MEDIUM,
            dependencies=dependencies,
            payload=payload,
            agent_id=agent_id,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            **metadata,
        )
        self._tasks[task.id] = task
        logger.info("Created task: %s (%s)", task.id, name)
        return task

    def transition_to(self, task_id: str, new_status: TaskStatus) -> Task:
        """Transition a task to a new status.

        Validates that the transition is allowed and updates
        timestamps appropriately.

        Args:
            task_id: The task ID.
            new_status: The target status.

        Returns:
            The updated Task.

        Raises:
            TaskManagerError: If the transition is invalid or task not found.
        """
        task = self._tasks.get(task_id)
        if task is None:
            msg = f"Task '{task_id}' not found"
            raise TaskManagerError(msg)

        allowed = self._VALID_TRANSITIONS.get(task.status, set())
        if new_status not in allowed:
            msg = (
                f"Invalid transition: {task.status.value} -> "
                f"{new_status.value} for task '{task.name}'"
            )
            raise TaskManagerError(msg)

        # Update timestamps
        now = datetime.now(UTC)
        if new_status == TaskStatus.RUNNING:
            task.started_at = now
        elif task.is_done or new_status in (
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
            TaskStatus.TIMEOUT,
        ):
            task.completed_at = now

        task.status = new_status
        logger.debug(
            "Task '%s' transitioned: %s -> %s", task.name, task.status.value, new_status.value
        )
        return task

    def complete_task(
        self,
        task_id: str,
        output: Any = None,
    ) -> Task:
        """Mark a task as completed with its output.

        Args:
            task_id: The task ID.
            output: The task's output data.

        Returns:
            The completed Task.
        """
        task = self.transition_to(task_id, TaskStatus.COMPLETED)
        task.result = TaskResult(success=True, output=output, duration_ms=task.duration_ms)
        logger.info("Task '%s' completed in %.0fms", task.name, task.duration_ms)
        return task

    def fail_task(
        self,
        task_id: str,
        error: str = "",
        can_retry: bool = True,
    ) -> Task:
        """Mark a task as failed.

        If the task can be retried and max_retries hasn't been
        reached, transitions back to PENDING for retry.

        Args:
            task_id: The task ID.
            error: Error description.
            can_retry: Whether retry is possible.

        Returns:
            The failed Task.
        """
        task = self._tasks.get(task_id)
        if task is None:
            msg = f"Task '{task_id}' not found"
            raise TaskManagerError(msg)

        task.retry_count += 1
        if can_retry and task.retry_count <= task.max_retries:
            logger.info(
                "Task '%s' failed, retrying (%d/%d)",
                task.name,
                task.retry_count,
                task.max_retries,
            )
            task = self.transition_to(task_id, TaskStatus.PENDING)
            task.result = TaskResult(success=False, error=error, duration_ms=task.duration_ms)
            task.started_at = None
            task.completed_at = None
        else:
            task = self.transition_to(task_id, TaskStatus.FAILED)
            task.result = TaskResult(success=False, error=error, duration_ms=task.duration_ms)
            logger.error("Task '%s' failed: %s", task.name, error)

        return task

    def cancel_task(self, task_id: str) -> Task:
        """Cancel a pending or running task."""
        task = self._tasks.get(task_id)
        if task is None:
            msg = f"Task '{task_id}' not found"
            raise TaskManagerError(msg)
        if task.is_done:
            msg = f"Task '{task_id}' is already in terminal state"
            raise TaskManagerError(msg)
        return self.transition_to(task_id, TaskStatus.CANCELLED)

    def get_task(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def get_tasks_by_status(self, status: TaskStatus) -> list[Task]:
        return [t for t in self._tasks.values() if t.status == status]

    def get_tasks_by_type(self, task_type: str) -> list[Task]:
        return [t for t in self._tasks.values() if t.task_type == task_type]

    def list_tasks(self) -> list[Task]:
        return list(self._tasks.values())

    @property
    def count(self) -> int:
        return len(self._tasks)

    def clear(self) -> None:
        self._tasks.clear()
