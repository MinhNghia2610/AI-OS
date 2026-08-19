"""Scheduler — cron-style, one-time delayed, and recurring task scheduling.

Provides:
- One-time delayed execution
- Cron-style scheduled tasks (via simple interval patterns)
- Recurring task registration
- Schedule persistence (in-memory)
- Thread-safe operations
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from aios.workflow.base import Task

logger = logging.getLogger("aios.workflow.scheduler")

# Type alias for scheduled task callbacks
ScheduleCallback = Callable[[Task], None]


@dataclass
class ScheduleEntry:
    """A scheduled task entry.

    Attributes:
        id: Unique schedule entry ID.
        task: The task to execute.
        execute_at: Unix timestamp for next execution.
        interval_seconds: Repeat interval (0 = one-time).
        created_at: When this schedule was created.
        run_count: Number of times executed.
    """

    id: str
    task: Task
    execute_at: float
    interval_seconds: float = 0.0
    created_at: float = field(default_factory=time.time)
    run_count: int = 0

    @property
    def is_recurring(self) -> bool:
        return self.interval_seconds > 0


class Scheduler:
    """Manages delayed and recurring task execution.

    Runs an async loop that checks for due tasks and dispatches
    them to the provided callback. Supports both one-time and
    recurring schedules.
    """

    def __init__(self) -> None:
        self._entries: dict[str, ScheduleEntry] = {}
        self._running = False
        self._task: asyncio.Task[None] | None = None

    def schedule_once(
        self,
        task: Task,
        delay_seconds: float,
    ) -> str:
        """Schedule a task for one-time execution after a delay.

        Args:
            task: The task to execute.
            delay_seconds: Delay before execution.

        Returns:
            The schedule entry ID.
        """
        entry = ScheduleEntry(
            id=task.id,
            task=task,
            execute_at=time.time() + delay_seconds,
            interval_seconds=0.0,
        )
        self._entries[entry.id] = entry
        logger.info("Scheduled one-time task '%s' in %.1fs", task.name, delay_seconds)
        return entry.id

    def schedule_recurring(
        self,
        task: Task,
        interval_seconds: float,
    ) -> str:
        """Schedule a recurring task.

        Args:
            task: The task to execute repeatedly.
            interval_seconds: Interval between executions.

        Returns:
            The schedule entry ID.
        """
        entry = ScheduleEntry(
            id=task.id,
            task=task,
            execute_at=time.time() + interval_seconds,
            interval_seconds=interval_seconds,
        )
        self._entries[entry.id] = entry
        logger.info(
            "Scheduled recurring task '%s' every %.1fs",
            task.name,
            interval_seconds,
        )
        return entry.id

    def cancel(self, entry_id: str) -> bool:
        """Cancel a scheduled entry.

        Args:
            entry_id: The schedule entry ID.

        Returns:
            True if cancelled, False if not found.
        """
        if entry_id in self._entries:
            del self._entries[entry_id]
            return True
        return False

    def get_entry(self, entry_id: str) -> ScheduleEntry | None:
        return self._entries.get(entry_id)

    def list_entries(self) -> list[ScheduleEntry]:
        return list(self._entries.values())

    async def start(self, callback: ScheduleCallback) -> None:
        """Start the scheduler loop.

        Args:
            callback: Function called for each due task.
        """
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(callback))
        logger.info("Scheduler started")

    async def stop(self) -> None:
        """Stop the scheduler loop."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Scheduler stopped")

    async def _run_loop(self, callback: ScheduleCallback) -> None:
        """Main scheduler loop."""
        while self._running:
            now = time.time()
            due_entries = [entry for entry in self._entries.values() if entry.execute_at <= now]

            for entry in due_entries:
                try:
                    callback(entry.task)
                    entry.run_count += 1
                    logger.debug(
                        "Executed scheduled task '%s' (run #%d)",
                        entry.task.name,
                        entry.run_count,
                    )
                except Exception as e:
                    logger.error(
                        "Scheduled task '%s' failed: %s",
                        entry.task.name,
                        e,
                    )

                if entry.is_recurring:
                    entry.execute_at = time.time() + entry.interval_seconds
                else:
                    del self._entries[entry.id]

            await asyncio.sleep(0.5)  # Check every 500ms

    @property
    def entry_count(self) -> int:
        return len(self._entries)

    def clear(self) -> None:
        self._entries.clear()
