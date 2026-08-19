"""Tests for TaskManager — task lifecycle management."""

from __future__ import annotations

import pytest

from aios.workflow.base import TaskPriority, TaskStatus
from aios.workflow.task_manager import TaskManager, TaskManagerError


class TestTaskManagerCreate:
    """Task creation."""

    def test_create_task(self) -> None:
        tm = TaskManager()
        task = tm.create_task("Test", "code", priority=TaskPriority.HIGH)
        assert task.name == "Test"
        assert task.task_type == "code"
        assert task.priority == TaskPriority.HIGH
        assert tm.count == 1

    def test_create_with_payload(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type", payload={"key": "value"})
        assert task.payload["key"] == "value"


class TestTaskManagerTransitions:
    """Status transitions."""

    def test_pending_to_ready(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        tm.transition_to(task.id, TaskStatus.READY)
        assert tm.get_task(task.id).status == TaskStatus.READY

    def test_ready_to_running(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        assert tm.get_task(task.id).status == TaskStatus.RUNNING
        assert tm.get_task(task.id).started_at is not None

    def test_running_to_completed(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        tm.transition_to(task.id, TaskStatus.COMPLETED)
        assert tm.get_task(task.id).status == TaskStatus.COMPLETED

    def test_invalid_transition(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        with pytest.raises(TaskManagerError, match="Invalid transition"):
            tm.transition_to(task.id, TaskStatus.COMPLETED)  # PENDING -> COMPLETED is invalid

    def test_nonexistent_task(self) -> None:
        tm = TaskManager()
        with pytest.raises(TaskManagerError, match="not found"):
            tm.transition_to("ghost", TaskStatus.READY)


class TestTaskManagerComplete:
    """Task completion."""

    def test_complete_with_output(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        result = tm.complete_task(task.id, {"result": "success"})
        assert result.status == TaskStatus.COMPLETED
        assert result.result is not None
        assert result.result.success is True
        assert result.result.output == {"result": "success"}


class TestTaskManagerFail:
    """Task failure and retry."""

    def test_fail_without_retry(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        result = tm.fail_task(task.id, "error occurred", can_retry=False)
        assert result.status == TaskStatus.FAILED
        assert result.result is not None
        assert result.result.success is False

    def test_fail_with_retry(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type", max_retries=2)
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        result = tm.fail_task(task.id, "transient error", can_retry=True)
        assert result.status == TaskStatus.PENDING  # Back to pending for retry
        assert result.retry_count == 1

    def test_fail_exhausts_retries(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type", max_retries=1)
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        tm.fail_task(task.id, "error 1", can_retry=True)  # Retry 1
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        result = tm.fail_task(task.id, "error 2", can_retry=True)  # No more retries
        assert result.status == TaskStatus.FAILED


class TestTaskManagerCancel:
    """Task cancellation."""

    def test_cancel_pending(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        result = tm.cancel_task(task.id)
        assert result.status == TaskStatus.CANCELLED

    def test_cancel_done_raises(self) -> None:
        tm = TaskManager()
        task = tm.create_task("T", "type")
        tm.transition_to(task.id, TaskStatus.READY)
        tm.transition_to(task.id, TaskStatus.RUNNING)
        tm.complete_task(task.id)
        with pytest.raises(TaskManagerError, match="terminal state"):
            tm.cancel_task(task.id)


class TestTaskManagerQuery:
    """Query methods."""

    def test_get_task_by_status(self) -> None:
        tm = TaskManager()
        t1 = tm.create_task("A", "type")
        tm.create_task("B", "type")
        tm.transition_to(t1.id, TaskStatus.READY)
        ready = tm.get_tasks_by_status(TaskStatus.READY)
        assert len(ready) == 1
        assert ready[0].id == t1.id

    def test_get_task_by_type(self) -> None:
        tm = TaskManager()
        t1 = tm.create_task("A", "code")
        tm.create_task("B", "research")
        code_tasks = tm.get_tasks_by_type("code")
        assert len(code_tasks) == 1
        assert code_tasks[0].id == t1.id

    def test_list_tasks(self) -> None:
        tm = TaskManager()
        tm.create_task("A", "type")
        tm.create_task("B", "type")
        assert len(tm.list_tasks()) == 2

    def test_clear(self) -> None:
        tm = TaskManager()
        tm.create_task("A", "type")
        tm.clear()
        assert tm.count == 0
