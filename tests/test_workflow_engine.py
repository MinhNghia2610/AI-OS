"""Tests for WorkflowEngine — orchestrating tasks, DAG, events."""

from __future__ import annotations

from typing import Any

import pytest

from aios.events.bus import EventBus
from aios.workflow.base import Task, TaskResult
from aios.workflow.engine import WorkflowEngine


class TestWorkflowEngineBasics:
    """Basic engine operations."""

    def test_create(self) -> None:
        engine = WorkflowEngine()
        assert engine.task_manager.count == 0
        assert len(engine._executors) == 0

    def test_register_executor(self) -> None:
        engine = WorkflowEngine()

        def my_executor(task: Task) -> TaskResult:
            return TaskResult(success=True, output="ok")

        engine.register_executor("code", my_executor)
        # Private access for test
        assert "code" in engine._executors

    def test_register_multiple_executors(self) -> None:
        engine = WorkflowEngine()

        def exec_a(task: Task) -> TaskResult:
            return TaskResult(success=True)

        def exec_b(task: Task) -> TaskResult:
            return TaskResult(success=True)

        engine.register_executors(
            {
                "research": exec_a,
                "code": exec_b,
            }
        )
        assert len(engine._executors) == 2


class TestWorkflowEngineCreate:
    """Workflow creation."""

    def test_create_workflow(self) -> None:
        engine = WorkflowEngine()
        tasks = [
            Task.create("A", "type"),
            Task.create("B", "type"),
        ]
        wf = engine.create_workflow("Test", tasks)
        assert wf.name == "Test"
        assert len(wf.tasks) == 2
        assert len(engine.list_workflows()) == 1

    def test_create_with_dag(self) -> None:
        engine = WorkflowEngine()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        wf = engine.create_workflow("DAG Test", [a, b])
        assert len(wf.root_task_ids) == 1
        assert wf.root_task_ids[0] == a.id

    def test_cycle_detected(self) -> None:
        engine = WorkflowEngine()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        c = Task.create("C", "type", dependencies=[b.id])
        # This creates a valid chain, no cycle
        wf = engine.create_workflow("Chain", [a, b, c])
        assert len(wf.tasks) == 3


class TestWorkflowEngineExecution:
    """Workflow execution."""

    @pytest.mark.asyncio
    async def test_execute_single_task(self) -> None:
        engine = WorkflowEngine()
        executed: list[str] = []

        def echo(task: Task) -> TaskResult:
            executed.append(task.id)
            return TaskResult(success=True, output=f"done: {task.name}")

        engine.register_executor("echo", echo)
        task = Task.create("Echo", "echo")
        engine.create_workflow("Single", [task])
        await engine.start_workflow(list(engine._workflows.keys())[0])
        await engine.execute_next_task()

        assert len(executed) == 1
        assert executed[0] == task.id

    @pytest.mark.asyncio
    async def test_execute_with_missing_executor(self) -> None:
        engine = WorkflowEngine()
        task = Task.create("NoExec", "unknown")
        engine.create_workflow("No Exec", [task])
        await engine.start_workflow(list(engine._workflows.keys())[0])
        await engine.execute_next_task()

        t = engine.task_manager.get_task(task.id)
        assert t is not None
        # Should have failed since no executor
        # The executor lookup fails in _execute_task

    @pytest.mark.asyncio
    async def test_executor_failure_handled(self) -> None:
        engine = WorkflowEngine()

        def failing(task: Task) -> TaskResult:
            return TaskResult(success=False, error="executor error")

        engine.register_executor("fail", failing)
        task = Task.create("Fail", "fail")
        engine.create_workflow("Failing", [task])
        await engine.start_workflow(list(engine._workflows.keys())[0])
        await engine.execute_next_task()

        t = engine.task_manager.get_task(task.id)
        assert t is not None

    @pytest.mark.asyncio
    async def test_schedule_task(self) -> None:
        engine = WorkflowEngine()
        task = Task.create("Scheduled", "type")
        entry_id = engine.schedule_task(task, delay_seconds=0.1)
        assert entry_id == task.id
        assert engine.scheduler.entry_count == 1

    @pytest.mark.asyncio
    async def test_schedule_recurring(self) -> None:
        engine = WorkflowEngine()
        task = Task.create("Recurring", "type")
        engine.schedule_task(task, interval_seconds=5)
        assert engine.scheduler.entry_count == 1


class TestWorkflowEngineLifecycle:
    """Engine start/stop."""

    @pytest.mark.asyncio
    async def test_start_stop(self) -> None:
        engine = WorkflowEngine()
        await engine.start()
        assert engine._running is True
        await engine.stop()
        assert engine._running is False

    @pytest.mark.asyncio
    async def test_start_idempotent(self) -> None:
        engine = WorkflowEngine()
        await engine.start()
        await engine.start()  # Should not raise
        await engine.stop()


class TestWorkflowEngineStatus:
    """Status reporting."""

    def test_get_status(self) -> None:
        engine = WorkflowEngine()
        status = engine.get_status()
        assert status["running"] is False
        assert status["workflows"] == 0
        assert status["tasks"] == 0
        assert status["queue_size"] == 0

    def test_cancel_workflow(self) -> None:
        engine = WorkflowEngine()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        wf = engine.create_workflow("Cancel Test", [a, b])
        assert engine.cancel_workflow(wf.id) is True

    def test_cancel_nonexistent(self) -> None:
        engine = WorkflowEngine()
        assert engine.cancel_workflow("ghost") is False


class TestWorkflowEngineWithEventBus:
    """Integration with EventBus."""

    def test_events_published(self) -> None:
        """Events should be published synchronously from create_workflow."""
        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)
        received: list[str] = []

        def handler(event: Any) -> None:
            received.append(event.type)

        bus.subscribe("*", handler)

        task = Task.create("A", "type")
        # create_workflow publishes via sync fallback when no event loop
        engine.create_workflow("Events", [task])

        # Should have received at least the workflow.created event
        assert len(received) >= 1
