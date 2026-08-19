"""Workflow Engine — orchestrates task execution, scheduling, and event integration.

The Workflow Engine composes:
- TaskManager for lifecycle management
- DAG for dependency resolution
- PriorityQueue for scheduling
- Scheduler for delayed/recurring tasks
- RetryEngine for failure recovery
- EventBus for publishing workflow events

This is the primary entry point for executing workflows in AIOS.
"""

from __future__ import annotations

import asyncio
import logging
import time as time_module
from collections.abc import Callable
from typing import Any

from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory, EventTypes
from aios.observability.metrics import observe_workflow_run
from aios.workflow.base import (
    Task,
    TaskResult,
    TaskStatus,
    Workflow,
    WorkflowResult,
    WorkflowTaskResult,
)
from aios.workflow.dag import DAG
from aios.workflow.priority_queue import PriorityQueue
from aios.workflow.retry import RetryEngine
from aios.workflow.scheduler import Scheduler
from aios.workflow.task_manager import TaskManager, TaskManagerError

logger = logging.getLogger("aios.workflow.engine")

# Type alias for task execution function
TaskExecutor = Callable[[Task], TaskResult]


class WorkflowEngine:
    """Central orchestrator for workflow execution.

    Manages the full lifecycle of workflows — from task creation
    and dependency resolution to scheduling, execution, retry,
    and event publication.
    """

    def __init__(
        self,
        event_bus: EventBus | None = None,
    ) -> None:
        self.task_manager = TaskManager()
        self.dag = DAG()
        self.priority_queue = PriorityQueue()
        self.scheduler = Scheduler()
        self.retry_engine = RetryEngine()
        self._event_bus = event_bus
        self._executors: dict[str, TaskExecutor] = {}
        self._workflows: dict[str, Workflow] = {}
        self._running = False

    # ── Executor Registration ───────────────────────────────────────

    def register_executor(self, task_type: str, executor: TaskExecutor) -> None:
        """Register an executor function for a task type.

        Args:
            task_type: The task type this executor handles.
            executor: Function that takes a Task and returns TaskResult.
        """
        self._executors[task_type] = executor
        logger.debug("Registered executor for task type: %s", task_type)

    def register_executors(self, executors: dict[str, TaskExecutor]) -> None:
        """Register multiple executors at once.

        Args:
            executors: Dict of task_type -> executor function.
        """
        for task_type, executor in executors.items():
            self.register_executor(task_type, executor)

    # ── Workflow Creation ────────────────────────────────────────────

    def create_workflow(
        self,
        name: str,
        tasks: list[Task],
    ) -> Workflow:
        """Create a new workflow from a list of tasks.

        Builds the DAG, validates dependencies, and registers
        all tasks with the task manager.

        Args:
            name: Workflow name.
            tasks: List of tasks to include.

        Returns:
            The created Workflow.

        Raises:
            DAGError: If task dependencies contain a cycle.
        """
        workflow = Workflow.create(name=name)

        # Build the DAG
        for task in tasks:
            self.dag.add_task(task)
            self.task_manager._tasks[task.id] = task
            workflow.add_task(task)

        # Identify root tasks (no dependencies)
        workflow.root_task_ids = [t.id for t in tasks if not t.dependencies]

        self._workflows[workflow.id] = workflow

        self._publish_event(
            EventTypes.WORKFLOW_CREATED,
            {
                "workflow_id": workflow.id,
                "name": name,
                "task_count": len(tasks),
            },
        )

        logger.info("Created workflow '%s' with %d tasks", name, len(tasks))
        return workflow

    async def start_workflow(self, workflow_id: str) -> None:
        """Start executing a workflow.

        Enqueues ready tasks and begins processing.

        Args:
            workflow_id: The workflow ID.

        Raises:
            ValueError: If the workflow is not found.
        """
        workflow = self._workflows.get(workflow_id)
        if workflow is None:
            msg = f"Workflow '{workflow_id}' not found"
            raise ValueError(msg)

        self._publish_event(
            EventTypes.WORKFLOW_STARTED,
            {
                "workflow_id": workflow_id,
            },
        )
        observe_workflow_run("started")

        # Enqueue all ready tasks
        ready_tasks = self.dag.get_ready_tasks()
        for task in ready_tasks:
            self.task_manager.transition_to(task.id, TaskStatus.READY)
            self.priority_queue.enqueue(task)
            self._publish_event(EventTypes.TASK_CREATED, task.to_dict())

        logger.info(
            "Started workflow '%s' with %d ready tasks",
            workflow.name,
            len(ready_tasks),
        )

    # ── Task Execution ───────────────────────────────────────────────

    async def execute_next_task(self) -> bool:
        """Execute the next ready task from the priority queue.

        Returns:
            True if a task was executed, False if queue is empty.
        """
        task_id = self.priority_queue.dequeue()
        if task_id is None:
            return False

        task = self.task_manager.get_task(task_id)
        if task is None:
            return False

        await self._execute_task(task)
        return True

    async def _execute_task(self, task: Task) -> None:
        """Execute a single task with retry and event publishing.

        Args:
            task: The task to execute.
        """
        executor = self._executors.get(task.task_type)
        if executor is None:
            logger.error("No executor for task type: %s", task.task_type)
            self.task_manager.fail_task(task.id, f"No executor for task type: {task.task_type}")
            self._publish_event(
                EventTypes.TASK_FAILED, {"task": task.to_dict(), "error": "No executor"}
            )
            return

        try:
            self.task_manager.transition_to(task.id, TaskStatus.RUNNING)
            self._publish_event(EventTypes.TASK_STARTED, task.to_dict())

            # Execute with retry
            result = await self.retry_engine.execute_with_retry_async(
                task=task,
                execute_fn=executor,
                circuit_name=task.task_type,
            )

            if result.success:
                self.task_manager.complete_task(task.id, result.output)
                self._publish_event(
                    EventTypes.TASK_COMPLETED,
                    {
                        "task": task.to_dict(),
                        "result": result.output,
                    },
                )

                # Check for newly unblocked tasks
                self._check_dependent_tasks(task)
            else:
                self.task_manager.fail_task(task.id, result.error or "Unknown error")
                self._publish_event(
                    EventTypes.TASK_FAILED,
                    {
                        "task": task.to_dict(),
                        "error": result.error,
                    },
                )

        except TaskManagerError as e:
            logger.error("Task execution error: %s", e)
            self._publish_event(
                EventTypes.TASK_FAILED,
                {
                    "task_id": task.id,
                    "error": str(e),
                },
            )

    def _check_dependent_tasks(self, completed_task: Task) -> None:
        """Check and unblock tasks that depend on the completed task.

        Args:
            completed_task: The task that just completed.
        """
        self.dag.update_status(completed_task.id, TaskStatus.COMPLETED)
        ready_tasks = self.dag.get_ready_tasks()

        for task in ready_tasks:
            if task.status == TaskStatus.PENDING:
                try:
                    self.task_manager.transition_to(task.id, TaskStatus.READY)
                    self.priority_queue.enqueue(task)
                    self._publish_event(EventTypes.TASK_UNBLOCKED, task.to_dict())
                except TaskManagerError:
                    pass

    # ── Workflow Processing Loop ─────────────────────────────────────

    async def process_workflow(self, workflow_id: str) -> None:
        """Process a workflow to completion.

        Continuously executes tasks from the priority queue
        until all tasks are done.

        Args:
            workflow_id: The workflow to process.
        """
        await self.start_workflow(workflow_id)

        while True:
            executed = await self.execute_next_task()
            if not executed:
                # Check if we're done or blocked
                workflow = self._workflows.get(workflow_id)
                if workflow is None:
                    break
                if workflow.status in (
                    TaskStatus.COMPLETED,
                    TaskStatus.FAILED,
                    TaskStatus.CANCELLED,
                ):
                    break
                # All tasks either done or blocked — wait briefly
                await asyncio.sleep(0.1)

        workflow = self._workflows.get(workflow_id)
        if workflow:
            completed = workflow.status == TaskStatus.COMPLETED
            self._publish_event(
                EventTypes.WORKFLOW_COMPLETED if completed else EventTypes.WORKFLOW_FAILED,
                {
                    "workflow_id": workflow_id,
                    "status": workflow.status.value,
                    "progress": workflow.progress,
                },
            )
            observe_workflow_run("completed" if completed else "failed")
            logger.info(
                "Workflow '%s' completed with status: %s",
                workflow.name,
                workflow.status.value,
            )

    async def execute_workflow(
        self,
        workflow: Workflow,
    ) -> WorkflowResult:
        """Execute a workflow to completion and return structured results.

        This is the primary method for executing a workflow that has been
        built externally (e.g., by the AI CEO). It registers the workflow's
        tasks in the engine, processes them, and collects per-task results.

        Args:
            workflow: A workflow with tasks already populated.

        Returns:
            WorkflowResult with per-task results and aggregate status.
        """
        start_time = time_module.monotonic()

        # Register the workflow's tasks in the engine via create_workflow
        tasks = list(workflow.tasks.values())
        registered_workflow = self.create_workflow(workflow.name, tasks)

        # Process the workflow to completion
        await self.process_workflow(registered_workflow.id)

        # Collect per-task results
        task_results: list[WorkflowTaskResult] = []
        for task in tasks:
            result_str = ""
            if task.result and task.result.output is not None:
                result_str = str(task.result.output)

            task_results.append(
                WorkflowTaskResult(
                    task_id=task.id,
                    task_name=task.name,
                    status=task.status,
                    result=result_str,
                    error=task.result.error if task.result else None,
                    duration_ms=task.duration_ms,
                )
            )

        final_workflow = self._workflows.get(registered_workflow.id)
        duration_ms = (time_module.monotonic() - start_time) * 1000

        return WorkflowResult(
            workflow_id=registered_workflow.id,
            workflow_name=workflow.name,
            status=final_workflow.status if final_workflow else TaskStatus.FAILED,
            task_results=task_results,
            progress=final_workflow.progress if final_workflow else 0.0,
            duration_ms=duration_ms,
        )

    # ── Scheduling ──────────────────────────────────────────────────

    def schedule_task(
        self,
        task: Task,
        delay_seconds: float = 0,
        interval_seconds: float = 0,
    ) -> str:
        """Schedule a task for execution.

        Args:
            task: The task to schedule.
            delay_seconds: Delay before first execution.
            interval_seconds: Repeat interval (0 = one-time).

        Returns:
            The schedule entry ID.
        """
        self.task_manager._tasks[task.id] = task

        if interval_seconds > 0:
            return self.scheduler.schedule_recurring(task, interval_seconds)
        return self.scheduler.schedule_once(task, delay_seconds)

    async def start(self) -> None:
        """Start the workflow engine and scheduler."""
        if self._running:
            return
        self._running = True
        await self.scheduler.start(self._on_scheduled_task)
        logger.info("Workflow engine started")

    async def stop(self) -> None:
        """Stop the workflow engine and scheduler."""
        self._running = False
        await self.scheduler.stop()
        logger.info("Workflow engine stopped")

    def _on_scheduled_task(self, task: Task) -> None:
        """Handle a scheduled task firing."""
        self.priority_queue.enqueue(task)
        self._publish_event_sync(EventTypes.TASK_CREATED, task.to_dict())

    # ── Event Publishing ────────────────────────────────────────────

    def _publish_event(self, event_type: str, payload: Any) -> None:
        """Publish a workflow event to the event bus.

        Uses async publish if an event loop is running, falls back
        to sync publish for non-async contexts (e.g., during setup).
        """
        if self._event_bus is None:
            return
        event = AIOSEvent.create(
            event_type=event_type,
            source="workflow:engine",
            category=EventCategory.WORKFLOW,
            payload=payload,
        )
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._event_bus.publish(event))
        except RuntimeError:
            # No event loop running — publish synchronously
            self._event_bus.publish_sync(event)

    def _publish_event_sync(self, event_type: str, payload: Any) -> None:
        """Publish a workflow event synchronously."""
        if self._event_bus is None:
            return
        event = AIOSEvent.create(
            event_type=event_type,
            source="workflow:engine",
            category=EventCategory.WORKFLOW,
            payload=payload,
        )
        self._event_bus.publish_sync(event)

    # ── Query & Management ──────────────────────────────────────────

    def get_workflow(self, workflow_id: str) -> Workflow | None:
        return self._workflows.get(workflow_id)

    def list_workflows(self) -> list[Workflow]:
        return list(self._workflows.values())

    def cancel_workflow(self, workflow_id: str) -> bool:
        """Cancel a workflow and all its pending tasks.

        Args:
            workflow_id: The workflow to cancel.

        Returns:
            True if cancelled, False if not found.
        """
        workflow = self._workflows.get(workflow_id)
        if workflow is None:
            return False

        for task in workflow.tasks.values():
            if not task.is_done:
                try:
                    self.task_manager.cancel_task(task.id)
                    self.priority_queue.remove(task.id)
                except TaskManagerError:
                    pass

        self._publish_event_sync(
            EventTypes.WORKFLOW_CANCELLED,
            {"workflow_id": workflow_id},
        )
        observe_workflow_run("cancelled")
        logger.info("Cancelled workflow '%s'", workflow.name)
        return True

    def get_status(self) -> dict[str, Any]:
        """Get the current status of the workflow engine."""
        return {
            "running": self._running,
            "workflows": len(self._workflows),
            "tasks": self.task_manager.count,
            "queue_size": self.priority_queue.size,
            "queue_by_priority": self.priority_queue.size_by_priority(),
            "executors": list(self._executors.keys()),
            "scheduled_entries": self.scheduler.entry_count,
            "dlq_size": len(self.retry_engine.get_dlq()),
        }

    def clear(self) -> None:
        """Reset all workflow state."""
        self.task_manager.clear()
        self.dag.clear()
        self.priority_queue.clear()
        self.scheduler.clear()
        self.retry_engine.clear()
        self._workflows.clear()
