"""AI CEO — The strategic brain of AI-OS.

The AI CEO orchestrates the entire multi-agent system:
1. Analyze user requests
2. Decompose into tasks
3. Select agents
4. Monitor progress
5. Synthesize results

Features:
- Synchronous and async (background) request processing
- SQLite-backed plan persistence (survives restarts)
- Background task registry for long-running operations
- Health check and status endpoints
- Integration with Event Bus for system-wide visibility
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time as time_module
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aios.agents.base import AgentAssignment, AgentContext, AgentResult
from aios.agents.message import AgentMessageBus
from aios.agents.registry import AgentRegistry
from aios.agents.specialized import (
    DatabaseAgent,
    DeveloperAgent,
    DevOpsAgent,
    DocumentationAgent,
    ResearchAgent,
    SecurityAgent,
)
from aios.ceo.decision import DecisionEngine, DecisionRequest
from aios.ceo.planner import Planner, TaskPlan
from aios.ceo.selector import AgentSelector
from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory, EventPriority, EventTypes
from aios.llm.registry import LLMRegistry
from aios.memory.knowledge_base import KnowledgeBase
from aios.observability.metrics import observe_agent_task
from aios.workflow.base import Task, TaskStatus, Workflow
from aios.workflow.engine import WorkflowEngine

logger = logging.getLogger(__name__)


def _create_llm_registry_from_config() -> LLMRegistry | None:
    """Try to create an LLMRegistry from the AIOS configuration.

    Loads the layered config (system → user → project → env → session)
    and creates a registry with all configured providers. If LLM support
    is disabled in config or config loading fails, returns None so agents
    gracefully fall back to template responses.

    Returns:
        An LLMRegistry instance, or None if LLM is disabled or config
        could not be loaded.
    """
    try:
        from aios.config.manager import load_config

        config = load_config()
        if not config.llm.enabled:
            logger.info("LLM support is disabled in config — agents will use templates")
            return None

        registry = LLMRegistry.from_config_dict(config.llm.model_dump())
        provider_count = registry.count
        if provider_count == 0:
            logger.warning("No LLM providers configured — agents will use templates")
            return None

        default = config.llm.default_provider
        if default:
            try:
                provider = registry.get_provider(default)
                is_local = getattr(provider, "_base_url", "").startswith("http://localhost")
                has_key = bool(getattr(provider.config, "api_key", None))
                if not is_local and not has_key:
                    logger.info(
                        "Cloud provider '%s' configured without API key — "
                        "agents will use templates instead of failing",
                        default,
                    )
                    return None
            except (KeyError, Exception):
                pass

        logger.info(
            "Created LLM registry with %d provider(s) (default: %s)",
            provider_count,
            config.llm.default_provider,
        )
        return registry

    except Exception as e:
        logger.warning(
            "Failed to create LLM registry from config: %s — agents will use templates",
            e,
        )
        return None


@dataclass
class CEOConfig:
    """Configuration for the AI CEO."""

    max_tasks_per_plan: int = 20
    max_concurrent_agents: int = 5
    agent_timeout_seconds: int = 300
    require_approval_for: tuple[str, ...] = ("write", "delete", "network", "configure")
    risk_threshold: str = "medium"
    prefer_specialized: bool = True
    persistence_path: str = "~/.aios/ceo.db"
    heartbeat_interval_seconds: int = 30


@dataclass
class CEOStatus:
    """Current status of the AI CEO."""

    is_busy: bool = False
    active_plan_id: str | None = None
    active_agent_count: int = 0
    completed_task_count: int = 0
    total_task_count: int = 0
    current_phase: str = "idle"
    uptime_seconds: float = 0.0
    background_tasks: int = 0
    plans_stored: int = 0


@dataclass
class BackgroundTask:
    """A task running in the background (async, non-blocking).

    Attributes:
        task_id: Unique identifier for this background task.
        request: The original request text.
        status: Current status (running, completed, failed, cancelled).
        created_at: When the task was submitted.
        completed_at: When the task finished (None if still running).
        result: The CEO's response dict (None if still running).
        error: Error message if failed.
        plan_id: The CEO plan ID for this task.
    """

    task_id: str
    request: str
    status: str = "running"
    created_at: float = field(default_factory=time_module.time)
    completed_at: float | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    plan_id: str = ""
    progress: float = 0.0


class AICEO:
    """The AI CEO — orchestrates the entire multi-agent system.

    Processes user requests end-to-end:
    analyze → decompose → select agents → execute → synthesize results

    Supports both synchronous (blocking) and async (background) execution
    modes. Background tasks are tracked in a registry and can be queried
    by ID. Plans are persisted to SQLite for crash recovery.
    """

    def __init__(
        self,
        registry: AgentRegistry | None = None,
        planner: Planner | None = None,
        selector: AgentSelector | None = None,
        decision_engine: DecisionEngine | None = None,
        workflow_engine: WorkflowEngine | None = None,
        message_bus: AgentMessageBus | None = None,
        config: CEOConfig | None = None,
        knowledge_base: KnowledgeBase | None = None,
        llm_registry: LLMRegistry | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self._registry = registry or AgentRegistry()
        self._planner = planner or Planner(knowledge_base=knowledge_base)
        self._selector = selector or AgentSelector(self._registry)
        llm = llm_registry or _create_llm_registry_from_config()
        self._decision_engine = decision_engine or DecisionEngine(llm_registry=llm)
        self._llm_registry = llm
        self._workflow_engine = workflow_engine
        self._message_bus = message_bus or AgentMessageBus()
        self._knowledge_base = knowledge_base
        self._event_bus = event_bus
        self._config = config or CEOConfig()

        self._status = CEOStatus()
        self._current_plan: TaskPlan | None = None
        self._agent_assignments: dict[str, AgentAssignment] = {}
        self._task_results: dict[str, AgentResult] = {}

        # Background task registry
        self._background_tasks: dict[str, BackgroundTask] = {}
        self._background_lock = asyncio.Lock()

        # Livetime tracking
        self._start_time: float = time_module.time()

        # Track background task futures for clean shutdown (task_id -> Task)
        self._bg_futures: dict[str, asyncio.Task[None]] = {}

        # Persistence
        self._db_conn: sqlite3.Connection | None = None
        self._persistence_enabled = False

        # Background maintenance worker
        self._maintenance_task: asyncio.Task[None] | None = None
        self._running = False

        # Auto-register built-in agents
        self._register_default_agents()

    # ── Lifecycle ──────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the CEO background services.

        Initializes persistence and starts the maintenance worker.
        Call this once during daemon startup.
        """
        if self._running:
            return

        # Initialize SQLite persistence
        self._init_persistence()

        # Start background maintenance worker
        self._running = True
        self._maintenance_task = asyncio.create_task(self._maintenance_loop())

        self._start_time = time_module.time()
        self._publish_event(
            EventTypes.SYSTEM_BOOT,
            {"component": "ceo", "agents": self._registry.count},
        )
        logger.info(
            "AI CEO started (agents=%d, persistence=%s)",
            self._registry.count,
            self._persistence_enabled,
        )

    async def stop(self) -> None:
        """Gracefully stop the CEO background services.

        Cancels background tasks and persists final state.
        """
        self._running = False

        # Cancel background maintenance worker
        if self._maintenance_task is not None:
            self._maintenance_task.cancel()
            try:
                await self._maintenance_task
            except asyncio.CancelledError:
                pass
            self._maintenance_task = None

        # Cancel any running background user tasks
        if self._bg_futures:
            logger.info("Cancelling %d background task(s)", len(self._bg_futures))
            for ft in list(self._bg_futures.values()):
                ft.cancel()
            # Wait briefly for cancellation
            try:
                await asyncio.wait(list(self._bg_futures.values()), timeout=5.0)
            except Exception:
                pass
            self._bg_futures.clear()

        # Close persistence
        if self._db_conn is not None:
            self._db_conn.close()
            self._db_conn = None

        self._publish_event(
            EventTypes.SYSTEM_SHUTDOWN,
            {"component": "ceo"},
        )
        logger.info("AI CEO stopped")

    def _register_default_agents(self) -> None:
        """Register the built-in specialized agents with optional LLM access."""
        agents = [
            DeveloperAgent(self._message_bus, llm_registry=self._llm_registry),
            ResearchAgent(self._message_bus, llm_registry=self._llm_registry),
            DevOpsAgent(self._message_bus, llm_registry=self._llm_registry),
            SecurityAgent(self._message_bus, llm_registry=self._llm_registry),
            DatabaseAgent(self._message_bus, llm_registry=self._llm_registry),
            DocumentationAgent(self._message_bus, llm_registry=self._llm_registry),
        ]
        for agent in agents:
            try:
                self._registry.register(agent)
            except Exception:
                logger.warning("Agent %s already registered", agent.agent_id)

    # ── Persistence ───────────────────────────────────────────────

    def _init_persistence(self) -> None:
        """Initialize SQLite persistence for plans and background tasks."""
        try:
            db_path = Path(self._config.persistence_path).expanduser().resolve()
            db_path.parent.mkdir(parents=True, exist_ok=True)

            self._db_conn = sqlite3.connect(str(db_path))
            self._db_conn.row_factory = sqlite3.Row
            self._db_conn.execute("""
                CREATE TABLE IF NOT EXISTS plans (
                    plan_id TEXT PRIMARY KEY,
                    overview TEXT NOT NULL,
                    request_text TEXT NOT NULL,
                    analysis_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'created'
                )
            """)
            self._db_conn.execute("""
                CREATE TABLE IF NOT EXISTS background_tasks (
                    task_id TEXT PRIMARY KEY,
                    request TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'running',
                    created_at REAL NOT NULL,
                    completed_at REAL,
                    result_json TEXT,
                    error TEXT,
                    plan_id TEXT,
                    progress REAL DEFAULT 0.0
                )
            """)
            self._db_conn.commit()

            # Load any previously running background tasks as failed
            cursor = self._db_conn.execute(
                "SELECT task_id FROM background_tasks WHERE status = 'running'"
            )
            for row in cursor.fetchall():
                self._db_conn.execute(
                    "UPDATE background_tasks SET status = ?, error = ? WHERE task_id = ?",
                    ("failed", "CEO restarted while task was running", row["task_id"]),
                )
            self._db_conn.commit()

            self._persistence_enabled = True
            logger.info("CEO persistence initialized at %s", db_path)

        except Exception as e:
            logger.warning("Failed to initialize CEO persistence: %s", e)
            self._persistence_enabled = False

    def _save_plan(self, plan: TaskPlan, request_text: str, analysis_json: str) -> None:
        """Persist a plan to SQLite."""
        if not self._persistence_enabled or self._db_conn is None:
            return
        try:
            self._db_conn.execute(
                """INSERT OR REPLACE INTO plans
                   (plan_id, overview, request_text, analysis_json, created_at, status)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    plan.plan_id,
                    plan.overview,
                    request_text,
                    analysis_json,
                    plan.created_at.isoformat(),
                    "created",
                ),
            )
            self._db_conn.commit()
        except Exception as e:
            logger.warning("Failed to save plan: %s", e)

    def _update_plan_status(self, plan_id: str, status: str) -> None:
        """Update plan status in persistence."""
        if not self._persistence_enabled or self._db_conn is None:
            return
        try:
            self._db_conn.execute(
                "UPDATE plans SET status = ? WHERE plan_id = ?",
                (status, plan_id),
            )
            self._db_conn.commit()
        except Exception as e:
            logger.warning("Failed to update plan status: %s", e)

    def _save_background_task(self, task: BackgroundTask) -> None:
        """Persist a background task to SQLite."""
        if not self._persistence_enabled or self._db_conn is None:
            return
        try:
            self._db_conn.execute(
                """INSERT OR REPLACE INTO background_tasks
                   (task_id, request, status, created_at, completed_at,
                    result_json, error, plan_id, progress)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.task_id,
                    task.request,
                    task.status,
                    task.created_at,
                    task.completed_at,
                    json.dumps(task.result) if task.result else None,
                    task.error,
                    task.plan_id,
                    task.progress,
                ),
            )
            self._db_conn.commit()
        except Exception as e:
            logger.warning("Failed to save background task: %s", e)

    def _load_background_tasks_from_db(self) -> list[BackgroundTask]:
        """Load persisted background tasks."""
        if not self._persistence_enabled or self._db_conn is None:
            return []
        try:
            cursor = self._db_conn.execute(
                "SELECT * FROM background_tasks ORDER BY created_at DESC LIMIT 50"
            )
            tasks = []
            for row in cursor.fetchall():
                result = json.loads(row["result_json"]) if row["result_json"] else None
                tasks.append(
                    BackgroundTask(
                        task_id=row["task_id"],
                        request=row["request"],
                        status=row["status"],
                        created_at=row["created_at"],
                        completed_at=row["completed_at"],
                        result=result,
                        error=row["error"],
                        plan_id=row["plan_id"] or "",
                        progress=row["progress"] or 0.0,
                    )
                )
            return tasks
        except Exception as e:
            logger.warning("Failed to load background tasks: %s", e)
            return []

    # ── Public API: Synchronous Processing ─────────────────────────

    async def process_request(
        self,
        request_text: str,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Process a user request end-to-end (blocking).

        This is the main entry point for synchronous request processing.
        The caller awaits the result.

        For non-blocking execution, use submit_background_request() instead.
        """
        context = context or {}
        plan_id = uuid.uuid4().hex[:16]

        self._status = CEOStatus(
            is_busy=True,
            active_plan_id=plan_id,
            current_phase="analyzing",
        )

        try:
            # Phase 0: Enrich
            self._status.current_phase = "enriching"
            await self._planner.enrich_from_web()

            # Phase 1: Analyze
            self._status.current_phase = "analyzing"
            analysis = self._planner.analyze_request(request_text, context)
            logger.info(
                "Analysis complete: type=%s, complexity=%s",
                analysis["type"],
                analysis["complexity"],
            )

            # Phase 2: Plan
            self._status.current_phase = "planning"
            plan = self._planner.decompose(analysis)
            self._current_plan = plan
            logger.info("Plan created with %d tasks", len(plan.tasks))

            # Persist plan
            self._save_plan(plan, request_text, json.dumps(analysis))
            self._publish_event(
                EventTypes.CEO_PLAN_CREATED,
                {
                    "plan_id": plan.plan_id,
                    "task_count": len(plan.tasks),
                    "overview": plan.overview[:100],
                },
            )

            # Phase 3: Select agents
            self._status.current_phase = "selecting_agents"
            assignments = self._selector.select_all_for_workflow(plan.tasks)
            self._agent_assignments = assignments
            self._status.total_task_count = len(plan.tasks)
            logger.info("Assigned %d agents to tasks", len(assignments))

            self._publish_event(
                EventTypes.CEO_PLAN_STARTED,
                {
                    "plan_id": plan.plan_id,
                    "agent_count": len(set(a.agent_id for a in assignments.values())),
                },
            )
            self._update_plan_status(plan.plan_id, "running")

            # Phase 4: Execute
            self._status.current_phase = "executing"
            results = await self._execute_plan(plan, assignments)
            self._task_results = results

            # Phase 5: Synthesize
            self._status.current_phase = "synthesizing"
            synthesized = self._synthesize_results(analysis, plan, results, request_text)

            self._status.completed_task_count = len(results)
            self._publish_event(
                EventTypes.CEO_PLAN_COMPLETED,
                {
                    "plan_id": plan.plan_id,
                    "success": synthesized["success"],
                    "completed_count": len(results),
                    "total_count": len(plan.tasks),
                },
            )
            self._update_plan_status(
                plan.plan_id, "completed" if synthesized["success"] else "failed"
            )

            return synthesized

        except Exception as e:
            logger.exception("AI CEO processing failed: %s", e)
            if self._current_plan:
                self._update_plan_status(self._current_plan.plan_id, "failed")
            self._publish_event(EventTypes.CEO_PLAN_FAILED, {"error": str(e)})
            return {
                "success": False,
                "error": str(e),
                "summary": f"Failed to process request: {e}",
            }
        finally:
            self._status.is_busy = False
            self._status.current_phase = "idle"

    # ── Public API: Background Processing ──────────────────────────

    async def submit_background_request(
        self,
        request_text: str,
        context: dict[str, Any] | None = None,
    ) -> BackgroundTask:
        """Submit a request for background processing and return immediately.

        The request is processed asynchronously. Use get_background_task()
        to check progress and get results.

        Args:
            request_text: The user request to process.
            context: Optional context dict.

        Returns:
            A BackgroundTask with a task_id for tracking.
        """
        task_id = uuid.uuid4().hex[:16]
        now = time_module.time()

        task = BackgroundTask(
            task_id=task_id,
            request=request_text,
            status="running",
            created_at=now,
        )

        async with self._background_lock:
            self._background_tasks[task_id] = task
        self._save_background_task(task)

        self._publish_event(
            EventTypes.CEO_TASK_SUBMITTED,
            {
                "task_id": task_id,
                "request": request_text[:100],
            },
        )

        # Launch background processing (track for clean shutdown)
        bg_task = asyncio.create_task(
            self._run_background_request(task_id, request_text, context or {})
        )
        self._bg_futures[task_id] = bg_task
        bg_task.add_done_callback(lambda _: self._bg_futures.pop(task_id, None))

        logger.info("Background task %s submitted: %.60s", task_id, request_text)
        return task

    async def _run_background_request(
        self,
        task_id: str,
        request_text: str,
        context: dict[str, Any],
    ) -> None:
        """Process a background request and store the result."""
        try:
            result = await self.process_request(request_text, context)

            async with self._background_lock:
                task = self._background_tasks.get(task_id)
                if task:
                    task.status = "completed"
                    task.completed_at = time_module.time()
                    task.result = result
                    task.progress = 1.0
                    self._save_background_task(task)

            self._publish_event(
                EventTypes.CEO_TASK_COMPLETED,
                {
                    "task_id": task_id,
                    "success": result.get("success", False),
                },
            )

        except asyncio.CancelledError:
            # CEO shutdown - mark as cancelled without publishing event
            async with self._background_lock:
                task = self._background_tasks.get(task_id)
                if task:
                    task.status = "cancelled"
                    task.completed_at = time_module.time()
                    task.error = "CEO shutdown"
                    self._save_background_task(task)
            return

        except Exception as e:
            logger.exception("Background task %s failed: %s", task_id, e)

            async with self._background_lock:
                task = self._background_tasks.get(task_id)
                if task:
                    task.status = "failed"
                    task.completed_at = time_module.time()
                    task.error = str(e)
                    self._save_background_task(task)

            self._publish_event(
                EventTypes.CEO_TASK_FAILED,
                {
                    "task_id": task_id,
                    "error": str(e),
                },
            )

    async def get_background_task(self, task_id: str) -> BackgroundTask | None:
        """Get the status and result of a background task.

        Args:
            task_id: The task ID returned by submit_background_request().

        Returns:
            BackgroundTask with status and result, or None if not found.
        """
        async with self._background_lock:
            task = self._background_tasks.get(task_id)
            if task:
                return task

        # Fall back to persistence
        if self._persistence_enabled and self._db_conn is not None:
            try:
                cursor = self._db_conn.execute(
                    "SELECT * FROM background_tasks WHERE task_id = ?",
                    (task_id,),
                )
                row = cursor.fetchone()
                if row:
                    result = json.loads(row["result_json"]) if row["result_json"] else None
                    return BackgroundTask(
                        task_id=row["task_id"],
                        request=row["request"],
                        status=row["status"],
                        created_at=row["created_at"],
                        completed_at=row["completed_at"],
                        result=result,
                        error=row["error"],
                        plan_id=row["plan_id"] or "",
                        progress=row["progress"] or 0.0,
                    )
            except Exception:
                pass

        return None

    async def list_background_tasks(
        self,
        limit: int = 20,
        include_completed: bool = True,
    ) -> list[BackgroundTask]:
        """List all background tasks.

        Args:
            limit: Maximum number of tasks to return.
            include_completed: Whether to include completed/failed tasks.

        Returns:
            List of BackgroundTask objects, newest first.
        """
        tasks = []
        async with self._background_lock:
            for task in self._background_tasks.values():
                if include_completed or task.status == "running":
                    tasks.append(task)

        # Also load from DB (historical tasks not in memory)
        if self._persistence_enabled:
            db_tasks = self._load_background_tasks_from_db()
            db_ids = {t.task_id for t in tasks}
            for t in db_tasks:
                if t.task_id not in db_ids and (include_completed or t.status == "running"):
                    tasks.append(t)

        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return tasks[:limit]

    async def cancel_background_task(self, task_id: str) -> bool:
        """Cancel a running background task.

        Also cancels the underlying asyncio.Task if it is still running.

        Args:
            task_id: The task ID to cancel.

        Returns:
            True if cancelled, False if not found or already completed.
        """
        async with self._background_lock:
            task = self._background_tasks.get(task_id)
            if task is None:
                return False
            if task.status != "running":
                return False

            task.status = "cancelled"
            task.completed_at = time_module.time()
            task.error = "Cancelled by user"
            self._save_background_task(task)

        # Cancel the underlying asyncio task if tracked
        ft = self._bg_futures.get(task_id)
        if ft is not None and not ft.done():
            ft.cancel()

        logger.info("Background task %s cancelled", task_id)
        return True

    async def update_background_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        progress: float | None = None,
    ) -> bool:
        """Safely update a background task's status and result from outside the CEO.

        This is the public API for external components (e.g., the daemon's
        app runner) to update background task state without directly
        mutating internal data structures.

        Args:
            task_id: The task ID to update.
            status: New status (completed, failed, cancelled).
            result: Result data to attach.
            error: Error message if failed.
            progress: Progress value 0.0-1.0.

        Returns:
            True if the task was found and updated.
        """
        async with self._background_lock:
            task = self._background_tasks.get(task_id)
            if task is None:
                return False

            if status is not None:
                task.status = status
            if result is not None:
                task.result = result
            if error is not None:
                task.error = error
            if progress is not None:
                task.progress = progress
            if status in ("completed", "failed", "cancelled"):
                task.completed_at = time_module.time()

            self._save_background_task(task)

        # Only publish terminal events when a final status is provided
        if status is not None:
            if status in ("failed", "cancelled"):
                self._publish_event(
                    EventTypes.CEO_TASK_FAILED,
                    {
                        "task_id": task_id,
                        "error": error or status,
                    },
                )
            else:
                self._publish_event(
                    EventTypes.CEO_TASK_COMPLETED,
                    {
                        "task_id": task_id,
                        "success": status == "completed",
                        "error": error,
                    },
                )

        logger.info("Background task %s updated: status=%s", task_id, status)
        return True

    # ── Public API: Analysis & Decision ───────────────────────────

    async def analyze_request(
        self,
        request_text: str,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Analyze a request without executing."""
        context = context or {}
        return self._planner.analyze_request(request_text, context)

    def get_status(self) -> CEOStatus:
        """Get the current AI CEO status."""
        if self._status.is_busy:
            completed = len([r for r in self._task_results.values() if r.success])
            self._status.completed_task_count = completed

        # Update dynamic fields
        self._status.uptime_seconds = time_module.time() - self._start_time
        self._status.background_tasks = sum(
            1 for t in self._background_tasks.values() if t.status == "running"
        )

        if self._persistence_enabled and self._db_conn is not None:
            try:
                cursor = self._db_conn.execute("SELECT COUNT(*) as cnt FROM plans")
                row = cursor.fetchone()
                self._status.plans_stored = row["cnt"] if row else 0
            except Exception:
                pass

        return self._status

    def health(self) -> dict[str, Any]:
        """Get a comprehensive health check response.

        Returns:
            Dict with status, uptime, agent stats, background task count, and persistence info.
        """
        status = self.get_status()
        return {
            "status": "healthy" if not status.is_busy else "busy",
            "uptime_seconds": status.uptime_seconds,
            "uptime_formatted": self._format_uptime(status.uptime_seconds),
            "is_busy": status.is_busy,
            "active_plan": status.active_plan_id,
            "current_phase": status.current_phase,
            "agents_registered": self._registry.count,
            "background_tasks_running": status.background_tasks,
            "plans_stored": status.plans_stored,
            "persistence_enabled": self._persistence_enabled,
            "llm_available": self._llm_registry is not None,
            "workflow_engine_available": self._workflow_engine is not None,
        }

    def get_agent_stats(self) -> dict[str, Any]:
        """Get agent statistics for the dashboard."""
        return self._selector.get_agent_stats()

    async def make_decision(
        self,
        context: str,
        options: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Make a decision using the Decision Engine (LLM-powered when available)."""
        from aios.ceo.decision import DecisionOption

        parsed_options: list[DecisionOption] = []
        if options:
            for opt in options:
                parsed_options.append(
                    DecisionOption(
                        name=opt.get("name", f"Option {len(parsed_options) + 1}"),
                        description=opt.get("description", ""),
                        pros=opt.get("pros", []),
                        cons=opt.get("cons", []),
                        estimated_effort=opt.get("estimated_effort", "medium"),
                        risk_level=opt.get("risk_level", "low"),
                    )
                )

        request = DecisionRequest(context=context, options=parsed_options)
        result = await self._decision_engine.analyze(request)
        return {
            "recommendation": result.recommendation,
            "confidence": result.confidence,
            "analysis": result.analysis,
            "risks": result.risks,
            "risk_details": getattr(result, "risk_details", []),
            "requires_approval": result.requires_human_approval,
            "used_llm": result.used_llm,
        }

    # ── Internal: Plan Execution ──────────────────────────────────

    async def _execute_plan(
        self,
        plan: TaskPlan,
        assignments: dict[str, AgentAssignment],
    ) -> dict[str, AgentResult]:
        """Execute all tasks in the plan via the workflow engine."""
        results: dict[str, AgentResult] = {}

        if self._workflow_engine is not None:
            return await self._execute_via_workflow_engine(plan, assignments, results)

        return await self._execute_direct(plan, assignments, results)

    async def _execute_via_workflow_engine(
        self,
        plan: TaskPlan,
        assignments: dict[str, AgentAssignment],
        results: dict[str, AgentResult],
    ) -> dict[str, AgentResult]:
        """Execute plan using the workflow engine."""
        assert self._workflow_engine is not None
        workflow = Workflow(id=plan.plan_id, name=f"Workflow: {plan.overview[:60]}")
        for task in plan.tasks:
            workflow.add_task(task)
        try:
            workflow_result = await self._workflow_engine.execute_workflow(workflow)
            for task_result in workflow_result.task_results:
                task_id = task_result.task_id
                if task_id in assignments:
                    assignment = assignments[task_id]
                    succeeded = task_result.status == TaskStatus.COMPLETED
                    results[task_id] = AgentResult(
                        agent_id=assignment.agent_id,
                        task_id=task_id,
                        success=succeeded,
                        summary=task_result.result or "",
                        duration_ms=task_result.duration_ms,
                    )
                    observe_agent_task(assignment.agent_id, "completed" if succeeded else "failed")
            return results
        except Exception as e:
            logger.warning(
                "Workflow engine execution failed, falling back to direct execution: %s",
                e,
            )
            return await self._execute_direct(plan, assignments, results)

    async def _execute_direct(
        self,
        plan: TaskPlan,
        assignments: dict[str, AgentAssignment],
        results: dict[str, AgentResult],
    ) -> dict[str, AgentResult]:
        """Execute plan directly without workflow engine."""
        semaphore = asyncio.Semaphore(self._config.max_concurrent_agents)

        async def execute_task(task: Task) -> tuple[str, AgentResult]:
            async with semaphore:
                task_id = task.id
                assignment = assignments.get(task_id)
                if assignment is None:
                    observe_agent_task("unassigned", "failed")
                    return task_id, AgentResult(
                        agent_id="",
                        task_id=task_id,
                        success=False,
                        summary="No agent assigned",
                        error_message="No agent found with required capability",
                    )
                try:
                    agent = self._registry.get_agent(assignment.agent_id)
                    context = AgentContext(
                        task_id=task_id,
                        user_id="",
                        session_id="",
                        params=assignment.params,
                    )
                    agent.set_working(task_id)
                    observe_agent_task(assignment.agent_id, "started")
                    result = await asyncio.wait_for(
                        agent.execute(context),
                        timeout=self._config.agent_timeout_seconds,
                    )
                    agent.set_complete()
                    observe_agent_task(assignment.agent_id, "completed")
                    return task_id, result
                except Exception as e:
                    logger.exception("Task %s failed: %s", task_id, e)
                    observe_agent_task(assignment.agent_id, "failed")
                    return task_id, AgentResult(
                        agent_id=assignment.agent_id,
                        task_id=task_id,
                        success=False,
                        summary="Execution error",
                        error_message=str(e),
                    )

        tasks = plan.tasks
        executed: set[str] = set()
        while len(executed) < len(tasks):
            batch = [
                t
                for t in tasks
                if t.id not in executed
                and all(dep in executed for dep in self._get_dependencies(t.id, plan.dependencies))
            ]
            if not batch:
                break
            batch_results = await asyncio.gather(*[execute_task(t) for t in batch])
            for task_id, result in batch_results:
                results[task_id] = result
                executed.add(task_id)

                # Publish progress event
                self._publish_event(
                    EventTypes.CEO_TASK_PROGRESS,
                    {
                        "plan_id": plan.plan_id,
                        "task_id": task_id,
                        "success": result.success,
                        "progress": len(executed) / max(1, len(tasks)),
                    },
                )

        return results

    def _get_dependencies(
        self,
        task_id: str,
        dependencies: list[tuple[str, str]],
    ) -> list[str]:
        """Get the dependency task IDs for a given task."""
        return [dep_from for dep_from, dep_to in dependencies if dep_to == task_id]

    # ── Internal: Result Synthesis ────────────────────────────────

    def _synthesize_results(
        self,
        analysis: dict[str, Any],
        plan: TaskPlan,
        results: dict[str, AgentResult],
        original_request: str,
    ) -> dict[str, Any]:
        """Synthesize all task results into a rich, narrative-style response."""
        successful = [r for r in results.values() if r.success]
        failed = [r for r in results.values() if not r.success]

        artifacts: dict[str, Any] = {}
        agent_outputs: list[str] = []
        for result in successful:
            if result.artifacts:
                artifacts.update(result.artifacts)
            if result.summary and result.summary not in ("", "Execution error"):
                agent_outputs.append(result.summary)

        request_type = analysis.get("type", "general")
        complexity = analysis.get("complexity", "moderate")
        capabilities = analysis.get("required_capabilities", [])
        summary_parts: list[str] = []

        if successful:
            verb = {
                "development": "Built",
                "research": "Investigated",
                "security": "Analyzed",
                "database": "Designed",
                "deployment": "Prepared",
                "documentation": "Created",
                "testing": "Wrote",
                "configuration": "Configured",
            }.get(request_type, "Processed")

            agent_names = {
                "agent-developer": "Developer",
                "agent-research": "Research",
                "agent-devops": "DevOps",
                "agent-security": "Security",
                "agent-database": "Database",
                "agent-documentation": "Documentation",
            }
            agents_involved = list(
                set(agent_names.get(r.agent_id, r.agent_id) for r in results.values() if r.agent_id)
            )

            summary_parts.append(
                f"{verb} {len(successful)} task(s) using {', '.join(agents_involved)} agents."
            )

            for i, output in enumerate(agent_outputs[:3]):
                if len(output) > 10:
                    summary_parts.append(f"• {output[:200]}")

            if complexity == "complex":
                summary_parts.append(
                    f"This was a {complexity} request requiring {len(capabilities)} capabilities — "
                    f"tasks were executed in dependency order for correctness."
                )
            elif complexity == "moderate":
                summary_parts.append(
                    f"Completed across {len(agents_involved)} domain(s) with "
                    "parallel execution where possible."
                )

        if failed:
            summary_parts.append(
                f"⚠️ {len(failed)} task(s) encountered issues — you can retry them individually."
            )

        if not summary_parts:
            if successful:
                summary_parts.append(
                    f"Completed {len(successful)}/{len(results)} tasks successfully."
                )
            else:
                summary_parts.append("No tasks were completed. Please try rephrasing your request.")

        return {
            "success": len(failed) == 0,
            "summary": "\n".join(summary_parts),
            "request": original_request,
            "request_type": request_type,
            "complexity": complexity,
            "plan_overview": plan.overview,
            "task_count": len(plan.tasks),
            "completed_count": len(successful),
            "failed_count": len(failed),
            "reasoning": (
                f"Approach: {request_type.upper()} workflow with {len(capabilities)} capabilities "
                f"({', '.join(capabilities)}). "
                f"Risk level: {plan.risk_level.value}. "
                f"Executed {len(successful)}/{len(results)} tasks."
            ),
            "artifacts": artifacts,
            "task_results": [
                {
                    "task_id": r.task_id,
                    "agent_id": r.agent_id,
                    "success": r.success,
                    "summary": r.summary,
                    "duration_ms": r.duration_ms,
                    "error": r.error_message,
                }
                for r in results.values()
            ],
            "agents_used": list(set(r.agent_id for r in results.values() if r.agent_id)),
        }

    # ── Internal: Background Monitoring ───────────────────────────

    async def _maintenance_loop(self) -> None:
        """Background maintenance loop.

        Publishes heartbeats and cleans up stale state.
        Runs every `heartbeat_interval_seconds`.
        """
        interval = self._config.heartbeat_interval_seconds
        while self._running:
            try:
                await asyncio.sleep(interval)

                # Publish heartbeat
                status = self.get_status()
                self._publish_event(
                    EventTypes.CEO_HEARTBEAT,
                    {
                        "uptime": status.uptime_seconds,
                        "is_busy": status.is_busy,
                        "agents": self._registry.count,
                        "background_tasks": status.background_tasks,
                    },
                )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("CEO maintenance loop error: %s", e)

    # ── Internal: Event Publishing ────────────────────────────────

    def _publish_event(self, event_type: str, payload: Any) -> None:
        """Publish an event to the event bus (fire-and-forget)."""
        if self._event_bus is None:
            return
        try:
            event = AIOSEvent.create(
                event_type=event_type,
                source="system:ceo",
                category=EventCategory.SYSTEM,
                payload=payload,
                priority=EventPriority.LOW,
            )
            loop = asyncio.get_running_loop()
            loop.create_task(self._event_bus.publish(event))
        except (RuntimeError, Exception):
            pass

    # ── Internal: Helpers ─────────────────────────────────────────

    @staticmethod
    def _format_uptime(seconds: float) -> str:
        """Format uptime seconds into a human-readable string."""
        days, remainder = divmod(int(seconds), 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)
        parts = []
        if days > 0:
            parts.append(f"{days}d")
        if hours > 0:
            parts.append(f"{hours}h")
        parts.append(f"{minutes}m")
        parts.append(f"{seconds}s")
        return " ".join(parts)
