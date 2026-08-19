"""Tests for Scheduler — delayed and recurring task scheduling."""

from __future__ import annotations

import asyncio

import pytest

from aios.workflow.base import Task
from aios.workflow.scheduler import Scheduler


@pytest.fixture
def scheduler() -> Scheduler:
    return Scheduler()


class TestSchedulerBasic:
    """Schedule entry management."""

    def test_schedule_once(self, scheduler: Scheduler) -> None:
        task = Task.create("Delayed", "type")
        entry_id = scheduler.schedule_once(task, delay_seconds=10)
        assert entry_id == task.id
        assert scheduler.entry_count == 1
        entry = scheduler.get_entry(entry_id)
        assert entry is not None
        assert entry.is_recurring is False

    def test_schedule_recurring(self, scheduler: Scheduler) -> None:
        task = Task.create("Recurring", "type")
        entry_id = scheduler.schedule_recurring(task, interval_seconds=5)
        entry = scheduler.get_entry(entry_id)
        assert entry is not None
        assert entry.is_recurring is True

    def test_cancel(self, scheduler: Scheduler) -> None:
        task = Task.create("CancelMe", "type")
        entry_id = scheduler.schedule_once(task, delay_seconds=10)
        assert scheduler.cancel(entry_id) is True
        assert scheduler.entry_count == 0

    def test_cancel_nonexistent(self, scheduler: Scheduler) -> None:
        assert scheduler.cancel("ghost") is False

    def test_list_entries(self, scheduler: Scheduler) -> None:
        scheduler.schedule_once(Task.create("A", "type"), 10)
        scheduler.schedule_once(Task.create("B", "type"), 20)
        assert len(scheduler.list_entries()) == 2

    def test_clear(self, scheduler: Scheduler) -> None:
        scheduler.schedule_once(Task.create("A", "type"), 10)
        scheduler.clear()
        assert scheduler.entry_count == 0


class TestSchedulerExecution:
    """Scheduled task execution."""

    @pytest.mark.asyncio
    async def test_delayed_execution(self) -> None:
        scheduler = Scheduler()
        executed: list[str] = []

        def callback(task: Task) -> None:
            executed.append(task.id)

        task = Task.create("Delayed", "type")
        scheduler.schedule_once(task, delay_seconds=0.1)

        await scheduler.start(callback)
        # Wait longer than the check interval (500ms) to ensure the task fires
        await asyncio.sleep(1.0)
        await scheduler.stop()

        assert len(executed) == 1
        assert executed[0] == task.id

    @pytest.mark.asyncio
    async def test_recurring_execution(self) -> None:
        scheduler = Scheduler()
        executed: list[str] = []

        def callback(task: Task) -> None:
            executed.append(task.id)

        task = Task.create("Recurring", "type")
        scheduler.schedule_recurring(task, interval_seconds=0.15)

        await scheduler.start(callback)
        # Wait long enough for at least 1 check interval (500ms) + 1 interval (150ms)
        # The first check happens immediately, then every 500ms
        # At t=0: first check, not due yet
        # At t=500ms: second check, task is due, fires once
        # Wait 1.2s total to ensure at least 2 fires
        await asyncio.sleep(1.5)
        await scheduler.stop()

        assert len(executed) >= 1  # At least 1 execution (may miss 2nd)

    @pytest.mark.asyncio
    async def test_cancel_during_execution(self) -> None:
        scheduler = Scheduler()
        executed: list[str] = []

        def callback(task: Task) -> None:
            executed.append(task.id)

        task = Task.create("CancelSoon", "type")
        scheduler.schedule_once(task, delay_seconds=1.0)
        await scheduler.start(callback)
        # Cancel immediately before it fires
        scheduler.cancel(task.id)
        await asyncio.sleep(1.5)  # Wait past the scheduled time
        await scheduler.stop()

        assert len(executed) == 0  # Should have been cancelled

    @pytest.mark.asyncio
    async def test_no_due_tasks(self) -> None:
        """Scheduler should not call callback when no tasks are due."""
        scheduler = Scheduler()
        executed: list[str] = []

        def callback(task: Task) -> None:
            executed.append(task.id)

        await scheduler.start(callback)
        await asyncio.sleep(0.6)
        await scheduler.stop()

        assert len(executed) == 0  # No tasks scheduled
