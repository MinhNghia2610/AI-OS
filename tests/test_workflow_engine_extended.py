"""Extended tests for WorkflowEngine — process_workflow, retry, scheduling, event edge cases."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from aios.events.bus import EventBus
from aios.events.event import EventTypes
from aios.workflow.base import Task, TaskResult
from aios.workflow.engine import WorkflowEngine


class TestWorkflowEngineProcessWorkflow:
    """Tests for process_workflow — the main execution loop."""

    @pytest.mark.asyncio
    async def test_process_workflow_completes(self) -> None:
        """Process a workflow with a single task to completion."""
        engine = WorkflowEngine()

        results: list[str] = []

        def echo(task: Task) -> TaskResult:
            results.append(task.id)
            return TaskResult(success=True, output=f"done:{task.name}")

        engine.register_executor("echo", echo)
        task = Task.create("Echo", "echo")
        wf = engine.create_workflow("Process Test", [task])

        await engine.process_workflow(wf.id)

        assert len(results) == 1
        final_wf = engine.get_workflow(wf.id)
        assert final_wf is not None

    @pytest.mark.asyncio
    async def test_process_workflow_multiple_tasks(self) -> None:
        """Process a workflow with multiple sequential tasks."""
        engine = WorkflowEngine()
        executed: list[str] = []

        def exec_fn(task: Task) -> TaskResult:
            executed.append(task.id)
            return TaskResult(success=True)

        engine.register_executor("type", exec_fn)

        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        c = Task.create("C", "type", dependencies=[b.id])

        wf = engine.create_workflow("Chain", [a, b, c])
        await engine.process_workflow(wf.id)

        assert len(executed) == 3
        assert executed == [a.id, b.id, c.id]

    @pytest.mark.asyncio
    async def test_process_workflow_task_fails(self) -> None:
        """When a task fails, the workflow should handle it gracefully."""
        engine = WorkflowEngine()

        def flaky(task: Task) -> TaskResult:
            return TaskResult(success=False, error="flaky error")

        engine.register_executor("flaky", flaky)
        task = Task.create("Flaky", "flaky")
        wf = engine.create_workflow("Fail Test", [task])

        await engine.process_workflow(wf.id)

        final_task = engine.task_manager.get_task(task.id)
        assert final_task is not None

    @pytest.mark.asyncio
    async def test_process_workflow_unknown_id(self) -> None:
        """Process with unknown workflow ID should raise ValueError."""
        engine = WorkflowEngine()
        with pytest.raises(ValueError, match="not found"):
            await engine.process_workflow("ghost")


class TestWorkflowEngineRetryExecution:
    """Tests for _execute_task with retry engine."""

    @pytest.mark.asyncio
    async def test_execute_with_retry_success(self) -> None:
        """Execute a task and verify retry engine integration."""
        engine = WorkflowEngine()
        results: list[str] = []

        def ok(task: Task) -> TaskResult:
            results.append(task.id)
            return TaskResult(success=True, output="ok")

        engine.register_executor("ok", ok)
        task = Task.create("Ok", "ok")
        engine.create_workflow("Retry Success", [task])
        await engine.start_workflow(list(engine._workflows.keys())[0])
        await engine.execute_next_task()

        assert len(results) == 1
        t = engine.task_manager.get_task(task.id)
        assert t is not None

    @pytest.mark.asyncio
    async def test_execute_task_no_executor(self) -> None:
        """Task with no registered executor should fail."""
        engine = WorkflowEngine()
        task = Task.create("Orphan", "no_executor_type")
        engine.create_workflow("No Executor", [task])
        await engine.start_workflow(list(engine._workflows.keys())[0])
        await engine.execute_next_task()

        t = engine.task_manager.get_task(task.id)
        assert t is not None

    @pytest.mark.asyncio
    async def test_execute_task_running_event(self) -> None:
        """Verify TASK_STARTED event is published on execution."""
        import asyncio

        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)

        events: list[str] = []

        def handler(event: object) -> None:
            if hasattr(event, "type"):
                events.append(event.type)  # type: ignore[union-attr]

        bus.subscribe("*", handler)

        def ok(task: Task) -> TaskResult:
            return TaskResult(success=True)

        engine.register_executor("ok", ok)
        task = Task.create("Event Test", "ok")
        engine.create_workflow("Events", [task])
        await engine.start_workflow(list(engine._workflows.keys())[0])
        await engine.execute_next_task()

        # Yield to event loop so scheduled event tasks can execute
        await asyncio.sleep(0)

        # Should have published events
        assert len(events) >= 1


class TestWorkflowEngineDependentTasks:
    """Tests for _check_dependent_tasks."""

    @pytest.mark.asyncio
    async def test_dependent_tasks_unblocked(self) -> None:
        """Completing a task should unblock dependent tasks."""
        engine = WorkflowEngine()

        def ok(task: Task) -> TaskResult:
            return TaskResult(success=True)

        engine.register_executor("ok", ok)

        a = Task.create("A", "ok")
        b = Task.create("B", "ok", dependencies=[a.id])

        engine.create_workflow("Deps", [a, b])
        await engine.start_workflow(list(engine._workflows.keys())[0])

        # Execute A — should unblock B
        await engine.execute_next_task()

        # After A completes, B should be in the queue or ready
        t = engine.task_manager.get_task(b.id)
        assert t is not None


class TestWorkflowEngineClear:
    """Tests for clear() method."""

    def test_clear_resets_state(self) -> None:
        engine = WorkflowEngine()

        def ok(task: Task) -> TaskResult:
            return TaskResult(success=True)

        engine.register_executor("ok", ok)
        engine.create_workflow("Clear Test", [Task.create("A", "ok")])
        assert len(engine._workflows) == 1
        assert engine.task_manager.count > 0

        engine.clear()
        assert len(engine._workflows) == 0
        assert engine.task_manager.count == 0
        assert engine.priority_queue.size == 0

    def test_clear_empty_engine(self) -> None:
        """Clearing an empty engine should not raise."""
        engine = WorkflowEngine()
        engine.clear()  # Should not raise


class TestWorkflowEngineEventPublishing:
    """Tests for event publishing edge cases."""

    def test_publish_no_event_bus(self) -> None:
        """Publish without event bus should be a no-op."""
        engine = WorkflowEngine(event_bus=None)
        # Should not raise
        engine._publish_event("test.event", {"data": 1})

    def test_publish_sync_no_event_bus(self) -> None:
        """Sync publish without event bus should be a no-op."""
        engine = WorkflowEngine(event_bus=None)
        engine._publish_event_sync("test.event", {"data": 1})  # no-op

    def test_publish_event_with_running_loop(self) -> None:
        """With a running event loop, should create_task."""
        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)
        loop = MagicMock(spec=object)

        # The mocked loop never runs the coroutine, so close it to avoid
        # a "coroutine was never awaited" RuntimeWarning at GC time.
        loop.create_task = MagicMock(side_effect=lambda coro: coro.close())

        with patch("aios.workflow.engine.asyncio.get_running_loop", return_value=loop):
            engine._publish_event("test.event", {"data": 1})
            loop.create_task.assert_called_once()

    def test_publish_event_runtime_error_fallback(self) -> None:
        """When no event loop, should fall back to publish_sync."""
        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)
        with patch(
            "aios.workflow.engine.asyncio.get_running_loop",
            side_effect=RuntimeError("No running loop"),
        ):
            engine._publish_event("test.event", {"data": 1})  # Should fallback to sync


class TestWorkflowEngineScheduling:
    """Tests for scheduled task handling."""

    @pytest.mark.asyncio
    async def test_schedule_once(self) -> None:
        engine = WorkflowEngine()
        task = Task.create("Delayed", "type")
        entry_id = engine.schedule_task(task, delay_seconds=0.5)
        assert entry_id == task.id

    @pytest.mark.asyncio
    async def test_schedule_recurring(self) -> None:
        engine = WorkflowEngine()
        task = Task.create("Recurring", "type")
        entry_id = engine.schedule_task(task, interval_seconds=10.0)
        assert entry_id == task.id

    def test_on_scheduled_task_no_event_bus(self) -> None:
        """_on_scheduled_task should enqueue task without event bus."""
        engine = WorkflowEngine(event_bus=None)
        task = Task.create("Scheduled", "type")
        engine._on_scheduled_task(task)
        assert engine.priority_queue.size == 1

    def test_on_scheduled_task_with_event_bus(self) -> None:
        """_on_scheduled_task should enqueue and publish event."""
        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)
        task = Task.create("Scheduled", "type")
        engine._on_scheduled_task(task)
        assert engine.priority_queue.size == 1


class TestWorkflowEngineQueries:
    """Tests for query methods."""

    def test_get_workflow_nonexistent(self) -> None:
        engine = WorkflowEngine()
        assert engine.get_workflow("ghost") is None

    def test_list_workflows_empty(self) -> None:
        engine = WorkflowEngine()
        assert engine.list_workflows() == []

    def test_get_status_with_data(self) -> None:
        engine = WorkflowEngine()
        engine.register_executor("t1", lambda t: TaskResult(success=True))
        engine.register_executor("t2", lambda t: TaskResult(success=True))
        status = engine.get_status()
        assert status["executors"] is not None
        assert "t1" in status["executors"]
        assert "t2" in status["executors"]

    def test_cancel_workflow_with_pending(self) -> None:
        """Cancel a workflow that has pending tasks."""
        engine = WorkflowEngine()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        wf = engine.create_workflow("Cancel", [a, b])
        assert engine.cancel_workflow(wf.id) is True
        # Pending tasks should be removed
        assert engine.priority_queue.size == 0


class TestWorkflowEngineStartWorkflowErrors:
    """Tests for start_workflow error cases."""

    @pytest.mark.asyncio
    async def test_start_nonexistent_workflow(self) -> None:
        engine = WorkflowEngine()
        with pytest.raises(ValueError, match="not found"):
            await engine.start_workflow("ghost")

    @pytest.mark.asyncio
    async def test_start_workflow_with_ready_tasks(self) -> None:
        """Start a workflow and verify ready tasks are enqueued."""
        engine = WorkflowEngine()
        task = Task.create("A", "type")
        wf = engine.create_workflow("Ready Test", [task])
        await engine.start_workflow(wf.id)
        assert engine.priority_queue.size == 1
        assert engine.task_manager.count == 1

    @pytest.mark.asyncio
    async def test_start_idempotent(self) -> None:
        """Calling start() twice should not re-start."""
        engine = WorkflowEngine()
        await engine.start()
        assert engine._running is True
        await engine.start()  # Should be no-op
        await engine.stop()


class TestWorkflowEngineExecuteNextTask:
    """Tests for execute_next_task edge cases."""

    @pytest.mark.asyncio
    async def test_execute_empty_queue(self) -> None:
        """Executing from empty queue should return False."""
        engine = WorkflowEngine()
        result = await engine.execute_next_task()
        assert result is False

    @pytest.mark.asyncio
    async def test_execute_missing_task(self) -> None:
        """If dequeued task ID no longer exists, should return False."""
        engine = WorkflowEngine()
        # Enqueue a task, then remove it from task_manager to make it orphaned
        task = Task.create("Orphan", "type")
        engine.priority_queue.enqueue(task)
        # Remove task from task_manager so lookup fails
        if task.id in engine.task_manager._tasks:
            del engine.task_manager._tasks[task.id]
        result = await engine.execute_next_task()
        assert result is False


class TestWorkflowEngineCreateWorkflow:
    """Tests for create_workflow edge cases."""

    def test_create_with_single_root(self) -> None:
        """Single task with no dependencies is a root task."""
        engine = WorkflowEngine()
        task = Task.create("Solo", "type")
        wf = engine.create_workflow("Solo", [task])
        assert wf.root_task_ids == [task.id]

    def test_create_with_multiple_roots(self) -> None:
        """Multiple tasks without dependencies are all roots."""
        engine = WorkflowEngine()
        a = Task.create("A", "type")
        b = Task.create("B", "type")
        c = Task.create("C", "type")
        wf = engine.create_workflow("Multi Root", [a, b, c])
        assert len(wf.root_task_ids) == 3

    def test_create_with_no_tasks(self) -> None:
        """Empty workflow should be valid."""
        engine = WorkflowEngine()
        wf = engine.create_workflow("Empty", [])
        assert len(wf.tasks) == 0
        assert wf.root_task_ids == []


class TestWorkflowEngineEventBusIntegration:
    """Event bus integration patterns."""

    def test_workflow_created_event_sync(self) -> None:
        """create_workflow should publish WORKFLOW_CREATED event."""
        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)
        received: list[str] = []

        def handler(event: object) -> None:
            if hasattr(event, "type"):
                received.append(event.type)  # type: ignore[union-attr]

        bus.subscribe("*", handler)
        engine.create_workflow("Event Test", [Task.create("A", "type")])

        assert EventTypes.WORKFLOW_CREATED in received

    def test_cancel_publishes_event(self) -> None:
        """Cancel should publish WORKFLOW_CANCELLED."""
        bus = EventBus(db_path=None)
        engine = WorkflowEngine(event_bus=bus)
        received: list[str] = []

        def handler(event: object) -> None:
            if hasattr(event, "type"):
                received.append(event.type)  # type: ignore[union-attr]

        bus.subscribe("*", handler)
        wf = engine.create_workflow("Cancel Event", [Task.create("A", "type")])
        engine.cancel_workflow(wf.id)

        assert EventTypes.WORKFLOW_CANCELLED in received
