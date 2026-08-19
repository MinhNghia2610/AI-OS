"""Tests for workflow base types — Task, Workflow, TaskPriority, TaskStatus."""

from __future__ import annotations

from aios.workflow.base import Task, TaskPriority, TaskResult, TaskStatus, Workflow


class TestTaskPriority:
    def test_values(self) -> None:
        assert TaskPriority.CRITICAL.value == 0
        assert TaskPriority.HIGH.value == 1
        assert TaskPriority.MEDIUM.value == 2
        assert TaskPriority.LOW.value == 3


class TestTaskStatus:
    def test_values(self) -> None:
        assert TaskStatus.PENDING.value == "pending"
        assert TaskStatus.READY.value == "ready"
        assert TaskStatus.RUNNING.value == "running"
        assert TaskStatus.COMPLETED.value == "completed"
        assert TaskStatus.FAILED.value == "failed"

    def test_terminal_states(self) -> None:
        done = [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMEOUT]
        for status in done:
            task = Task.create("t", "type")
            task.status = status
            assert task.is_done is True

        task = Task.create("t", "type", status=TaskStatus.PENDING)
        assert task.is_done is False


class TestTask:
    def test_create(self) -> None:
        task = Task.create(
            name="Test Task",
            task_type="test",
            priority=TaskPriority.HIGH,
            payload={"key": "value"},
            tags=["important"],
        )
        assert task.name == "Test Task"
        assert task.task_type == "test"
        assert task.priority == TaskPriority.HIGH
        assert len(task.id) == 16
        assert task.status == TaskStatus.PENDING
        assert task.payload["key"] == "value"

    def test_create_with_dependencies(self) -> None:
        task = Task.create(
            "Child",
            "type",
            dependencies=["parent-1", "parent-2"],
        )
        assert len(task.dependencies) == 2
        assert "parent-1" in task.dependencies

    def test_duration_not_started(self) -> None:
        task = Task.create("t", "type")
        assert task.duration_ms == 0.0

    def test_to_dict(self) -> None:
        task = Task.create("Test", "code", priority=TaskPriority.HIGH)
        d = task.to_dict()
        assert d["name"] == "Test"
        assert d["priority"] == 1
        assert d["status"] == "pending"
        assert d["is_done"] is False

    def test_defaults(self) -> None:
        task = Task.create("t", "type")
        assert task.timeout_seconds == 300
        assert task.max_retries == 0
        assert task.retry_count == 0


class TestTaskResult:
    def test_success(self) -> None:
        r = TaskResult(success=True, output={"data": 42})
        assert r.success is True
        assert r.output == {"data": 42}

    def test_failure(self) -> None:
        r = TaskResult(success=False, error="something broke")
        assert r.success is False
        assert r.error == "something broke"


class TestWorkflow:
    def test_create(self) -> None:
        wf = Workflow.create("My Workflow")
        assert wf.name == "My Workflow"
        assert len(wf.id) == 16
        assert len(wf.tasks) == 0

    def test_add_task(self) -> None:
        wf = Workflow.create("test")
        task = Task.create("t1", "code")
        wf.add_task(task)
        assert task.id in wf.tasks
        assert wf.tasks[task.id].name == "t1"

    def test_status_pending(self) -> None:
        wf = Workflow.create("test")
        assert wf.status == TaskStatus.PENDING

    def test_status_completed(self) -> None:
        wf = Workflow.create("test")
        t1 = Task.create("t1", "code")
        t1.status = TaskStatus.COMPLETED
        t2 = Task.create("t2", "code")
        t2.status = TaskStatus.COMPLETED
        wf.add_task(t1)
        wf.add_task(t2)
        assert wf.status == TaskStatus.COMPLETED

    def test_status_failed(self) -> None:
        wf = Workflow.create("test")
        t1 = Task.create("t1", "code")
        t1.status = TaskStatus.COMPLETED
        t2 = Task.create("t2", "code")
        t2.status = TaskStatus.FAILED
        wf.add_task(t1)
        wf.add_task(t2)
        assert wf.status == TaskStatus.FAILED

    def test_progress(self) -> None:
        wf = Workflow.create("test")
        t1 = Task.create("t1", "code")
        t1.status = TaskStatus.COMPLETED
        t2 = Task.create("t2", "code")
        wf.add_task(t1)
        wf.add_task(t2)
        assert wf.progress == 0.5

    def test_progress_empty(self) -> None:
        wf = Workflow.create("test")
        assert wf.progress == 0.0
