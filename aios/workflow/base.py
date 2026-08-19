"""Workflow base types — Task, TaskStatus, Priority, and related dataclasses."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import Any


class TaskPriority(int, Enum):
    """Priority levels for task execution."""

    CRITICAL = 0
    HIGH = 1
    MEDIUM = 2
    LOW = 3


class TaskStatus(StrEnum):
    """Lifecycle states for a task."""

    PENDING = "pending"
    READY = "ready"  # Dependencies met, waiting for execution
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"  # Dependencies not met
    TIMEOUT = "timeout"


@dataclass
class TaskResult:
    """Result of a completed or failed task."""

    success: bool
    output: Any = None
    error: str | None = None
    duration_ms: float = 0.0


@dataclass
class Task:
    """A single unit of work in a workflow.

    Attributes:
        id: Unique task identifier.
        name: Human-readable task name.
        task_type: Type of task (e.g., 'research', 'code', 'review').
        agent_id: ID of the agent assigned to this task.
        priority: Execution priority.
        status: Current lifecycle status.
        dependencies: List of task IDs that must complete first.
        payload: Task-specific data (instructions, config, etc.).
        result: Task result (populated on completion/failure).
        timeout_seconds: Maximum execution time.
        max_retries: Maximum retry attempts on failure.
        retry_count: Current retry attempt number.
        created_at: When the task was created.
        started_at: When execution began.
        completed_at: When execution finished.
        metadata: Additional metadata (tags, trace_id, etc.).
    """

    id: str
    name: str
    task_type: str
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.PENDING
    dependencies: list[str] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)
    result: TaskResult | None = None
    agent_id: str = ""
    timeout_seconds: int = 300
    max_retries: int = 0
    retry_count: int = 0
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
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
        """Factory method for creating a new task.

        Args:
            name: Human-readable task name.
            task_type: Type of task.
            priority: Execution priority.
            dependencies: List of prerequisite task IDs.
            payload: Task-specific data.
            agent_id: Assigned agent ID.
            timeout_seconds: Maximum execution time.
            max_retries: Max retries on failure.
            **metadata: Additional metadata.

        Returns:
            A new Task with auto-generated ID.
        """
        return cls(
            id=uuid.uuid4().hex[:16],
            name=name,
            task_type=task_type,
            priority=priority,
            dependencies=dependencies or [],
            payload=payload or {},
            agent_id=agent_id,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            metadata=metadata,
        )

    @property
    def is_done(self) -> bool:
        """Check if the task has reached a terminal state."""
        return self.status in (
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
            TaskStatus.TIMEOUT,
        )

    @property
    def duration_ms(self) -> float:
        """Calculate task duration in milliseconds."""
        if self.started_at is None:
            return 0.0
        end = self.completed_at or datetime.now(UTC)
        return (end - self.started_at).total_seconds() * 1000

    def to_dict(self) -> dict[str, Any]:
        """Serialize task to a dict."""
        return {
            "id": self.id,
            "name": self.name,
            "task_type": self.task_type,
            "priority": self.priority.value,
            "status": self.status.value,
            "dependencies": list(self.dependencies),
            "agent_id": self.agent_id,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "retry_count": self.retry_count,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "is_done": self.is_done,
            "duration_ms": self.duration_ms,
            "has_result": self.result is not None,
        }


@dataclass
class WorkflowTaskResult:
    """Result of a single task within a workflow execution.

    Attributes:
        task_id: The task ID.
        task_name: Human-readable task name.
        status: Final status of the task.
        result: String representation of the task output.
        error: Error message if the task failed.
        duration_ms: Execution duration in milliseconds.
    """

    task_id: str
    task_name: str
    status: TaskStatus
    result: str = ""
    error: str | None = None
    duration_ms: float = 0.0


@dataclass
class WorkflowResult:
    """Result of executing an entire workflow to completion.

    Attributes:
        workflow_id: The workflow ID.
        workflow_name: Human-readable workflow name.
        status: Aggregate workflow status.
        task_results: Per-task results.
        progress: Workflow progress ratio (0.0–1.0).
        duration_ms: Total execution duration in milliseconds.
    """

    workflow_id: str
    workflow_name: str
    status: TaskStatus
    task_results: list[WorkflowTaskResult] = field(default_factory=list)
    progress: float = 0.0
    duration_ms: float = 0.0


@dataclass
class Workflow:
    """A collection of tasks forming a complete workflow.

    Attributes:
        id: Unique workflow identifier.
        name: Human-readable workflow name.
        tasks: All tasks in this workflow (keyed by task ID).
        root_task_ids: Task IDs with no dependencies (entry points).
        created_at: When the workflow was created.
        completed_at: When the workflow reached a terminal state.
    """

    id: str
    name: str
    tasks: dict[str, Task] = field(default_factory=dict)
    root_task_ids: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None

    @classmethod
    def create(cls, name: str) -> Workflow:
        """Create a new empty workflow."""
        return cls(
            id=uuid.uuid4().hex[:16],
            name=name,
        )

    def add_task(self, task: Task) -> None:
        """Add a task to this workflow."""
        self.tasks[task.id] = task

    @property
    def status(self) -> TaskStatus:
        """Aggregate workflow status based on task states."""
        if not self.tasks:
            return TaskStatus.PENDING
        if all(t.is_done for t in self.tasks.values()):
            if any(t.status == TaskStatus.FAILED for t in self.tasks.values()):
                return TaskStatus.FAILED
            if any(t.status == TaskStatus.CANCELLED for t in self.tasks.values()):
                return TaskStatus.CANCELLED
            return TaskStatus.COMPLETED
        if any(t.status == TaskStatus.RUNNING for t in self.tasks.values()):
            return TaskStatus.RUNNING
        return TaskStatus.PENDING

    @property
    def progress(self) -> float:
        """Calculate workflow progress as a ratio (0.0–1.0)."""
        if not self.tasks:
            return 0.0
        done = sum(1 for t in self.tasks.values() if t.is_done)
        return done / len(self.tasks)
