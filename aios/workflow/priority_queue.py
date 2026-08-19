"""Priority Queue — multi-level priority queue for task scheduling.

Provides:
- Four priority levels (critical, high, medium, low)
- FIFO ordering within each level
- Priority escalation for aging tasks
- Queue monitoring (size, backpressure)
- Thread-safe operations
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque

from aios.workflow.base import Task, TaskPriority

logger = logging.getLogger("aios.workflow.priority_queue")


class PriorityQueue:
    """Multi-level priority queue for task scheduling.

    Supports four priority levels with FIFO ordering within
    each level. Tasks can be escalated in priority if they
    wait too long (aging).
    """

    def __init__(self, escalation_seconds: int = 60) -> None:
        self._lock = threading.Lock()
        # Priority level -> deque of task IDs
        self._queues: dict[TaskPriority, deque[str]] = {
            TaskPriority.CRITICAL: deque(),
            TaskPriority.HIGH: deque(),
            TaskPriority.MEDIUM: deque(),
            TaskPriority.LOW: deque(),
        }
        # Track enqueue time for aging
        self._enqueue_times: dict[str, float] = {}
        self._escalation_seconds = escalation_seconds

    def enqueue(self, task: Task) -> None:
        """Add a task to the appropriate priority queue.

        Args:
            task: The task to enqueue.

        Raises:
            ValueError: If the task is already queued.
        """
        with self._lock:
            if task.id in self._enqueue_times:
                msg = f"Task '{task.id}' is already queued"
                raise ValueError(msg)
            self._queues[task.priority].append(task.id)
            self._enqueue_times[task.id] = time.monotonic()
            logger.debug(
                "Enqueued task '%s' at priority %s",
                task.name,
                task.priority.name,
            )

    def dequeue(self) -> str | None:
        """Get the next task ID from the highest-priority non-empty queue.

        Applies priority aging: tasks that have been waiting longer
        than the escalation threshold are moved up one priority level.

        Returns:
            Next task ID, or None if all queues are empty.
        """
        with self._lock:
            self._apply_aging()

            for priority in (
                TaskPriority.CRITICAL,
                TaskPriority.HIGH,
                TaskPriority.MEDIUM,
                TaskPriority.LOW,
            ):
                if self._queues[priority]:
                    task_id = self._queues[priority].popleft()
                    self._enqueue_times.pop(task_id, None)
                    return task_id
            return None

    def peek(self) -> str | None:
        """Return the next task ID without removing it."""
        with self._lock:
            for priority in (
                TaskPriority.CRITICAL,
                TaskPriority.HIGH,
                TaskPriority.MEDIUM,
                TaskPriority.LOW,
            ):
                if self._queues[priority]:
                    return self._queues[priority][0]
            return None

    def remove(self, task_id: str) -> bool:
        """Remove a task from any queue.

        Args:
            task_id: The task ID to remove.

        Returns:
            True if removed, False if not found.
        """
        with self._lock:
            for priority, queue in self._queues.items():
                if task_id in queue:
                    # Remove by creating a new deque without the item
                    self._queues[priority] = deque(tid for tid in queue if tid != task_id)
                    self._enqueue_times.pop(task_id, None)
                    return True
            return False

    def promote(self, task_id: str) -> bool:
        """Promote a task to the next higher priority level.

        Args:
            task_id: The task ID to promote.

        Returns:
            True if promoted, False if not found or already at max priority.
        """
        with self._lock:
            for priority in (TaskPriority.LOW, TaskPriority.MEDIUM, TaskPriority.HIGH):
                if task_id in self._queues[priority]:
                    self._queues[priority] = deque(
                        tid for tid in self._queues[priority] if tid != task_id
                    )
                    new_priority = TaskPriority(priority.value - 1)
                    self._queues[new_priority].append(task_id)
                    logger.debug("Promoted task '%s' to %s", task_id, new_priority.name)
                    return True
            return False

    def _apply_aging(self) -> None:
        """Escalate tasks that have been waiting too long.

        Tasks waiting longer than escalation_seconds are moved
        up one priority level (LOW -> MEDIUM, MEDIUM -> HIGH,
        HIGH -> CRITICAL). CRITICAL tasks are not escalated further.
        """
        now = time.monotonic()
        promotions: list[tuple[str, TaskPriority]] = []

        for priority, queue in self._queues.items():
            if priority == TaskPriority.CRITICAL:
                continue
            for task_id in queue:
                enqueue_time = self._enqueue_times.get(task_id, now)
                if now - enqueue_time > self._escalation_seconds:
                    new_priority = TaskPriority(priority.value - 1)
                    promotions.append((task_id, new_priority))

        # Apply promotions
        for task_id, new_priority in promotions:
            self.remove(task_id)
            self._queues[new_priority].append(task_id)

    def clear(self) -> None:
        """Remove all tasks from all queues."""
        with self._lock:
            for queue in self._queues.values():
                queue.clear()
            self._enqueue_times.clear()

    @property
    def size(self) -> int:
        """Total number of tasks across all queues."""
        with self._lock:
            return sum(len(q) for q in self._queues.values())

    def size_by_priority(self) -> dict[str, int]:
        """Return queue sizes per priority level."""
        with self._lock:
            return {priority.name.lower(): len(queue) for priority, queue in self._queues.items()}

    @property
    def is_empty(self) -> bool:
        return self.size == 0
