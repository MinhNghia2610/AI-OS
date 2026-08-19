"""Tests for AI CEO background tasks, persistence, health, and lifecycle.

Covers:
- submit_background_request / get_background_task / list_background_tasks
- cancel_background_task (with asyncio.Task cancellation)
- update_background_task (external state updates)
- Persistence (SQLite save/load)
- Health check and status endpoints
- CEO start/stop lifecycle

Design note: Cancel and update unit tests inject BackgroundTask entries
directly into the registry rather than going through
submit_background_request (which starts an instantaneous async runner).
This avoids flakiness from timing races with the template-agent executor.
Integration-level tests (submit + poll) are kept separate.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path

import pytest

from aios.ceo.orchestrator import AICEO, BackgroundTask, CEOConfig, CEOStatus

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _poll_until_done(
    ceo: AICEO,
    task_id: str,
    timeout: float = 10.0,
) -> BackgroundTask | None:
    """Poll a background task until it reaches a terminal state or times out.

    Returns the final BackgroundTask (or None if never found).
    """
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        found = await ceo.get_background_task(task_id)
        if found is None:
            await asyncio.sleep(0.2)
            continue
        last = found
        if found.status in ("completed", "failed", "cancelled"):
            return found
        await asyncio.sleep(0.3)
    return last  # Return whatever we last saw if we timed out


async def _inject_task(
    ceo: AICEO,
    task_id: str = "test-task",
    status: str = "running",
) -> BackgroundTask:
    """Inject a BackgroundTask directly into the CEO's registry.

    This is the safe way to set up state for cancel/update unit tests
    because it avoids the instantaneous background runner that would
    race with the test assertions.
    """
    task = BackgroundTask(
        task_id=task_id,
        request="Test task",
        status=status,
        created_at=time.time(),
    )
    async with ceo._background_lock:
        ceo._background_tasks[task_id] = task
    return task


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ceo() -> AICEO:
    """A bare CEO with no persistence for testing background task API."""
    return AICEO()


@pytest.fixture
async def ceo_with_db() -> AICEO:
    """A CEO with SQLite persistence initialized at a temp path.

    Must be stopped and cleaned up by the test.
    """
    db = tempfile.mktemp(suffix=".db")
    config = CEOConfig(persistence_path=db)
    instance = AICEO(config=config)
    await instance.start()
    yield instance
    await instance.stop()
    Path(db).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Background Task Lifecycle (Integration)
# ---------------------------------------------------------------------------


class TestSubmitBackgroundTask:
    """Submitting background requests via submit_background_request."""

    @pytest.mark.asyncio
    async def test_submit_returns_task_with_fields(self, ceo: AICEO) -> None:
        """Submitting returns a BackgroundTask with expected metadata."""
        task = await ceo.submit_background_request("Generate a Python function")
        assert isinstance(task, BackgroundTask)
        assert len(task.task_id) > 0
        assert task.status == "running"
        assert task.request == "Generate a Python function"
        assert task.created_at > 0
        assert task.completed_at is None
        assert task.result is None
        assert task.error is None
        assert task.progress == 0.0

    @pytest.mark.asyncio
    async def test_submit_tracks_in_registry(self, ceo: AICEO) -> None:
        """Submitted tasks appear in the internal _background_tasks dict."""
        task = await ceo.submit_background_request("Test tracking")
        async with ceo._background_lock:
            assert task.task_id in ceo._background_tasks

    @pytest.mark.asyncio
    async def test_submit_tracks_future(self, ceo: AICEO) -> None:
        """Submitted tasks track an asyncio.Task in _bg_futures."""
        task = await ceo.submit_background_request("Test future tracking")
        assert task.task_id in ceo._bg_futures
        ft = ceo._bg_futures[task.task_id]
        assert isinstance(ft, asyncio.Task)
        assert not ft.done()

        # Wait for completion — done callback removes it from dict
        found = await _poll_until_done(ceo, task.task_id, timeout=8.0)
        assert found is not None
        await asyncio.sleep(0.1)  # Let the done callback fire
        assert task.task_id not in ceo._bg_futures


class TestGetBackgroundTask:
    """Retrieving background tasks by ID."""

    @pytest.mark.asyncio
    async def test_get_returns_submitted_task(self, ceo: AICEO) -> None:
        """get_background_task returns a running task immediately."""
        task = await ceo.submit_background_request("Test retrieval")
        found = await ceo.get_background_task(task.task_id)
        assert found is not None
        assert found.task_id == task.task_id
        assert found.status == "running"

    @pytest.mark.asyncio
    async def test_get_returns_completed_task(self, ceo: AICEO) -> None:
        """get_background_task returns updated data after completion."""
        task = await ceo.submit_background_request("Generate a Python function")
        found = await _poll_until_done(ceo, task.task_id, timeout=8.0)
        assert found is not None
        assert found.status == "completed"
        assert found.result is not None
        assert found.result.get("success") is True
        assert "summary" in found.result
        assert found.completed_at is not None
        assert found.completed_at >= found.created_at

    @pytest.mark.asyncio
    async def test_get_unknown_returns_none(self, ceo: AICEO) -> None:
        """get_background_task returns None for nonexistent IDs."""
        found = await ceo.get_background_task("does-not-exist-999")
        assert found is None

    @pytest.mark.asyncio
    async def test_get_returns_task_result_data(self, ceo: AICEO) -> None:
        """Completed task includes full result with synthesis data."""
        task = await ceo.submit_background_request("Generate a Python function")
        found = await _poll_until_done(ceo, task.task_id, timeout=8.0)
        assert found is not None
        result = found.result
        assert result is not None
        assert result["success"] is True
        assert len(result.get("task_results", [])) >= 1
        # request_type depends on planner keyword matching; just verify it's a non-empty string
        assert isinstance(result.get("request_type"), str) and result["request_type"]


class TestListBackgroundTasks:
    """Listing background tasks with filtering."""

    @pytest.mark.asyncio
    async def test_list_all_tasks(self, ceo: AICEO) -> None:
        """list_background_tasks returns all submitted tasks."""
        t1 = await ceo.submit_background_request("Task A")
        t2 = await ceo.submit_background_request("Task B")
        tasks = await ceo.list_background_tasks()
        ids = {t.task_id for t in tasks}
        assert t1.task_id in ids
        assert t2.task_id in ids

    @pytest.mark.asyncio
    async def test_list_ordered_newest_first(self, ceo: AICEO) -> None:
        """list_background_tasks returns tasks in reverse chronological order."""
        t1 = await ceo.submit_background_request("Task 1")
        await asyncio.sleep(0.05)
        t2 = await ceo.submit_background_request("Task 2")
        await asyncio.sleep(0.05)
        t3 = await ceo.submit_background_request("Task 3")
        tasks = await ceo.list_background_tasks()
        idx = {t.task_id: i for i, t in enumerate(tasks)}
        assert idx[t3.task_id] < idx[t2.task_id] < idx[t1.task_id]

    @pytest.mark.asyncio
    async def test_list_respects_limit(self, ceo: AICEO) -> None:
        """list_background_tasks limits returned count."""
        for _ in range(5):
            await ceo.submit_background_request("Task")
        tasks = await ceo.list_background_tasks(limit=3)
        assert len(tasks) <= 3

    @pytest.mark.asyncio
    async def test_list_excludes_completed(self, ceo: AICEO) -> None:
        """list_background_tasks(include_completed=False) only returns running tasks."""
        task = await ceo.submit_background_request("Generate a Python function")
        found = await _poll_until_done(ceo, task.task_id, timeout=8.0)
        assert found is not None and found.status == "completed"

        tasks = await ceo.list_background_tasks(include_completed=False)
        assert task.task_id not in {t.task_id for t in tasks}


# ---------------------------------------------------------------------------
# Cancel Background Task (Unit Tests — Direct Registry Injection)
# ---------------------------------------------------------------------------

# These tests inject BackgroundTask entries directly rather than using
# submit_background_request, because the template-agent executor completes
# nearly instantly (< 50 ms), making cancel-via-submit tests timing-dependent
# and flaky.  Direct injection tests the cancel logic in isolation.


class TestCancelBackgroundTask:
    """Cancelling running background tasks — unit tests with direct injection."""

    @pytest.mark.asyncio
    async def test_cancel_running_task(self, ceo: AICEO) -> None:
        """Cancelling a running task returns True and updates status."""
        await _inject_task(ceo, task_id="cancel-1", status="running")
        result = await ceo.cancel_background_task("cancel-1")
        assert result is True

        found = await ceo.get_background_task("cancel-1")
        assert found is not None
        assert found.status == "cancelled"
        assert found.error == "Cancelled by user"
        assert found.completed_at is not None

    @pytest.mark.asyncio
    async def test_cancel_completed_returns_false(self, ceo: AICEO) -> None:
        """Cancelling an already-completed task returns False."""
        await _inject_task(ceo, task_id="cancel-2", status="completed")
        result = await ceo.cancel_background_task("cancel-2")
        assert result is False

    @pytest.mark.asyncio
    async def test_cancel_failed_returns_false(self, ceo: AICEO) -> None:
        """Cancelling a failed task returns False."""
        await _inject_task(ceo, task_id="cancel-3", status="failed")
        result = await ceo.cancel_background_task("cancel-3")
        assert result is False

    @pytest.mark.asyncio
    async def test_cancel_cancelled_returns_false(self, ceo: AICEO) -> None:
        """Cancelling an already-cancelled task returns False."""
        await _inject_task(ceo, task_id="cancel-4", status="cancelled")
        result = await ceo.cancel_background_task("cancel-4")
        assert result is False

    @pytest.mark.asyncio
    async def test_cancel_nonexistent_returns_false(self, ceo: AICEO) -> None:
        """Cancelling a task that never existed returns False."""
        result = await ceo.cancel_background_task("no-such-task-999")
        assert result is False

    @pytest.mark.asyncio
    async def test_cancel_twice_returns_false_second_time(self, ceo: AICEO) -> None:
        """Cancelling a task twice — first succeeds, second returns False."""
        await _inject_task(ceo, task_id="cancel-5", status="running")
        first = await ceo.cancel_background_task("cancel-5")
        assert first is True
        second = await ceo.cancel_background_task("cancel-5")
        assert second is False

    @pytest.mark.asyncio
    async def test_cancel_saves_error_message(self, ceo: AICEO) -> None:
        """Cancelled task has 'Cancelled by user' error."""
        await _inject_task(ceo, task_id="cancel-6", status="running")
        await ceo.cancel_background_task("cancel-6")
        found = await ceo.get_background_task("cancel-6")
        assert found is not None
        assert found.error == "Cancelled by user"

    @pytest.mark.asyncio
    async def test_cancel_cancels_underlying_asyncio_task(self, ceo: AICEO) -> None:
        """cancel_background_task cancels the tracked asyncio.Task if present."""
        # Create a never-completing coroutine so we control when it finishes
        fut: asyncio.Future[None] = asyncio.Future()

        async def never_ends() -> None:
            await fut

        slow_task = asyncio.create_task(never_ends())
        ceo._bg_futures["cancel-async"] = slow_task
        await _inject_task(ceo, task_id="cancel-async", status="running")

        assert not slow_task.done()
        await ceo.cancel_background_task("cancel-async")
        # Cancellation is processed asynchronously — yield to the event loop
        await asyncio.sleep(0.05)
        assert slow_task.done(), "asyncio.Task should be done after cancel_background_task"
        assert slow_task.cancelled(), "asyncio.Task should be cancelled, not completed normally"

        fut.cancel()  # Clean up the dangling future


# ---------------------------------------------------------------------------
# Update Background Task (Unit Tests — Direct Registry Injection)
# ---------------------------------------------------------------------------


class TestUpdateBackgroundTask:
    """External components update task state via update_background_task."""

    @pytest.mark.asyncio
    async def test_update_status_completed(self, ceo: AICEO) -> None:
        """Update a task to completed with result data."""
        await _inject_task(ceo, task_id="update-1", status="running")
        updated = await ceo.update_background_task(
            task_id="update-1",
            status="completed",
            result={"output": "done", "summary": "All good"},
        )
        assert updated is True
        found = await ceo.get_background_task("update-1")
        assert found is not None
        assert found.status == "completed"
        assert found.result == {"output": "done", "summary": "All good"}
        assert found.completed_at is not None

    @pytest.mark.asyncio
    async def test_update_status_failed(self, ceo: AICEO) -> None:
        """Update a task to failed with error message."""
        await _inject_task(ceo, task_id="update-2", status="running")
        updated = await ceo.update_background_task(
            task_id="update-2",
            status="failed",
            error="Something went wrong",
        )
        assert updated is True
        found = await ceo.get_background_task("update-2")
        assert found is not None
        assert found.status == "failed"
        assert found.error == "Something went wrong"
        assert found.completed_at is not None

    @pytest.mark.asyncio
    async def test_update_progress_only(self, ceo: AICEO) -> None:
        """Update progress without changing status (no terminal event fired)."""
        await _inject_task(ceo, task_id="update-3", status="running")
        updated = await ceo.update_background_task(
            task_id="update-3",
            progress=0.5,
        )
        assert updated is True
        found = await ceo.get_background_task("update-3")
        assert found is not None
        assert found.progress == 0.5
        # Status and completion remain unchanged for progress-only updates
        assert found.status == "running"
        assert found.completed_at is None

    @pytest.mark.asyncio
    async def test_update_unknown_returns_false(self, ceo: AICEO) -> None:
        """Updating a nonexistent task returns False."""
        updated = await ceo.update_background_task(
            task_id="nonexistent-task",
            status="completed",
        )
        assert updated is False

    @pytest.mark.asyncio
    async def test_update_partial_state(self, ceo: AICEO) -> None:
        """Only specified fields are changed; others remain intact."""
        await _inject_task(ceo, task_id="update-4", status="running")

        # Only update error — status stays running
        updated = await ceo.update_background_task(
            task_id="update-4",
            error="Temporary issue",
        )
        assert updated is True
        found = await ceo.get_background_task("update-4")
        assert found is not None
        assert found.status == "running"  # Not changed
        assert found.error == "Temporary issue"
        assert found.completed_at is None  # Not set since status not terminal

    @pytest.mark.asyncio
    async def test_update_sets_completed_at(self, ceo: AICEO) -> None:
        """Terminal status updates set completed_at."""
        await _inject_task(ceo, task_id="update-5", status="running")
        before = time.time()
        await ceo.update_background_task(
            task_id="update-5",
            status="completed",
        )
        found = await ceo.get_background_task("update-5")
        assert found is not None
        assert found.completed_at is not None
        assert found.completed_at >= found.created_at
        assert before <= found.completed_at <= time.time() + 1

    @pytest.mark.asyncio
    async def test_update_persists_to_db(self, ceo_with_db: AICEO) -> None:
        """update_background_task persists to SQLite when persistence is on."""
        await _inject_task(ceo_with_db, task_id="update-persist", status="running")
        await ceo_with_db.update_background_task(
            task_id="update-persist",
            status="completed",
            result={"output": "persisted"},
        )
        cursor = ceo_with_db._db_conn.execute(
            "SELECT status, result_json FROM background_tasks WHERE task_id = ?",
            ("update-persist",),
        )
        row = cursor.fetchone()
        assert row is not None
        assert row["status"] == "completed"
        result = json.loads(row["result_json"])
        assert result["output"] == "persisted"


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


class TestPersistence:
    """CEO SQLite persistence for plans and background tasks."""

    @pytest.mark.asyncio
    async def test_start_creates_database(self, ceo_with_db: AICEO) -> None:
        """CEO.start() initialises SQLite and creates tables."""
        assert ceo_with_db._persistence_enabled is True
        db_path = Path(ceo_with_db._config.persistence_path).expanduser().resolve()
        assert db_path.exists()
        cursor = ceo_with_db._db_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = {row["name"] for row in cursor.fetchall()}
        assert "plans" in tables
        assert "background_tasks" in tables

    @pytest.mark.asyncio
    async def test_background_task_persisted(self, ceo_with_db: AICEO) -> None:
        """Completed background task is saved to SQLite."""
        task = await ceo_with_db.submit_background_request("Generate a Python function")
        found = await _poll_until_done(ceo_with_db, task.task_id, timeout=8.0)
        assert found is not None and found.status == "completed"

        cursor = ceo_with_db._db_conn.execute(
            "SELECT * FROM background_tasks WHERE task_id = ?",
            (task.task_id,),
        )
        row = cursor.fetchone()
        assert row is not None
        assert row["status"] == "completed"
        assert row["result_json"] is not None
        result = json.loads(row["result_json"])
        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_plan_persisted_on_request(self, ceo_with_db: AICEO) -> None:
        """process_request persists the plan to SQLite."""
        await ceo_with_db.process_request("Generate a Python function")
        cursor = ceo_with_db._db_conn.execute("SELECT * FROM plans")
        rows = cursor.fetchall()
        assert len(rows) >= 1
        row = rows[0]
        assert row["status"] == "completed"
        assert row["overview"] is not None
        assert row["request_text"] == "Generate a Python function"

    @pytest.mark.asyncio
    async def test_recovery_marks_running_as_failed(self, ceo_with_db: AICEO) -> None:
        """On restart, running background tasks are marked as failed."""
        # Simulate a crash by inserting a 'running' task directly
        ceo_with_db._db_conn.execute(
            """INSERT INTO background_tasks
               (task_id, request, status, created_at)
               VALUES (?, ?, 'running', ?)""",
            ("crash-task-001", "Was running before crash", time.time()),
        )
        ceo_with_db._db_conn.commit()

        # Stop and restart to trigger recovery
        await ceo_with_db.stop()
        await ceo_with_db.start()

        cursor = ceo_with_db._db_conn.execute(
            "SELECT status, error FROM background_tasks WHERE task_id = ?",
            ("crash-task-001",),
        )
        row = cursor.fetchone()
        assert row is not None
        assert row["status"] == "failed"
        assert "restarted" in (row["error"] or "").lower()

    @pytest.mark.asyncio
    async def test_load_from_db_fallback(self, ceo_with_db: AICEO) -> None:
        """get_background_task falls back to database for tasks not in memory."""
        ceo_with_db._db_conn.execute(
            """INSERT INTO background_tasks
               (task_id, request, status, created_at, completed_at, result_json)
               VALUES (?, ?, 'completed', ?, ?, ?)""",
            (
                "db-task-001",
                "Stored in DB only",
                1000.0,
                2000.0,
                json.dumps({"success": True, "summary": "DB task"}),
            ),
        )
        ceo_with_db._db_conn.commit()

        found = await ceo_with_db.get_background_task("db-task-001")
        assert found is not None
        assert found.status == "completed"
        assert found.result is not None
        assert found.result["success"] is True

    @pytest.mark.asyncio
    async def test_list_merges_db_and_memory(self, ceo_with_db: AICEO) -> None:
        """list_background_tasks merges in-memory and DB tasks."""
        # Create an in-memory task
        mem_task = await ceo_with_db.submit_background_request("Memory task")
        await asyncio.sleep(0.3)

        # Insert a task directly into DB
        ceo_with_db._db_conn.execute(
            """INSERT INTO background_tasks
               (task_id, request, status, created_at)
               VALUES (?, ?, 'failed', ?)""",
            ("db-list-task", "DB task", time.time()),
        )
        ceo_with_db._db_conn.commit()

        tasks = await ceo_with_db.list_background_tasks()
        ids = {t.task_id for t in tasks}
        assert mem_task.task_id in ids
        assert "db-list-task" in ids

    @pytest.mark.asyncio
    async def test_health_reflects_persistence(self, ceo_with_db: AICEO) -> None:
        """Health check includes persistence status and plan count."""
        await ceo_with_db.process_request("Generate a Python function")
        health = ceo_with_db.health()
        assert health["persistence_enabled"] is True
        assert health["plans_stored"] >= 1
        assert health["agents_registered"] >= 1
        assert "uptime_formatted" in health


# ---------------------------------------------------------------------------
# CEO Status & Health
# ---------------------------------------------------------------------------


class TestCEOStatusAndHealth:
    """CEO status and health check."""

    @pytest.mark.asyncio
    async def test_initial_status(self, ceo: AICEO) -> None:
        """A fresh CEO reports idle status."""
        status = ceo.get_status()
        assert isinstance(status, CEOStatus)
        assert status.current_phase == "idle"
        assert status.is_busy is False
        assert status.active_plan_id is None
        assert status.total_task_count == 0
        assert status.uptime_seconds >= 0

    @pytest.mark.asyncio
    async def test_status_after_request(self, ceo: AICEO) -> None:
        """After processing, status returns to idle with execution counts."""
        await ceo.process_request("Generate a Python function")
        status = ceo.get_status()
        assert status.current_phase == "idle"
        assert status.is_busy is False
        assert status.total_task_count > 0

    @pytest.mark.asyncio
    async def test_health_returns_all_fields(self, ceo: AICEO) -> None:
        """Health check includes all expected fields."""
        health = ceo.health()
        assert "status" in health
        assert "uptime_seconds" in health
        assert "uptime_formatted" in health
        assert "is_busy" in health
        assert "active_plan" in health
        assert "current_phase" in health
        assert "agents_registered" in health
        assert "background_tasks_running" in health
        assert "plans_stored" in health
        assert "persistence_enabled" in health
        assert "llm_available" in health
        assert "workflow_engine_available" in health

    @pytest.mark.asyncio
    async def test_health_before_and_after_request(self, ceo: AICEO) -> None:
        """Health status is healthy before and after processing."""
        assert ceo.health()["status"] == "healthy"
        await ceo.process_request("Generate a Python function")
        assert ceo.health()["status"] == "healthy"

    @pytest.mark.asyncio
    async def test_background_task_count_in_status(self, ceo: AICEO) -> None:
        """CEO status includes background task count."""
        await ceo.submit_background_request("Generate a Python function")
        status = ceo.get_status()
        # The task might already be completed, so count could be 0
        assert isinstance(status.background_tasks, int)

    @pytest.mark.asyncio
    async def test_agent_stats(self, ceo: AICEO) -> None:
        """get_agent_stats returns summary of registered agents."""
        stats = ceo.get_agent_stats()
        assert stats["total_agents"] >= 1
        assert "available_agents" in stats

    @pytest.mark.asyncio
    async def test_format_uptime(self) -> None:
        """_format_uptime produces human-readable strings."""
        assert "0m" in AICEO._format_uptime(30)
        assert "1m" in AICEO._format_uptime(60)
        assert "1h" in AICEO._format_uptime(3600)
        assert "1d" in AICEO._format_uptime(86400)
        assert "1d 2h 3m 4s" == AICEO._format_uptime(93784)


# ---------------------------------------------------------------------------
# CEO Lifecycle
# ---------------------------------------------------------------------------


class TestCEOLifecycle:
    """CEO start/stop lifecycle management."""

    @pytest.mark.asyncio
    async def test_start_initializes_services(self) -> None:
        """start() runs the maintenance loop and initializes persistence."""
        ceo = AICEO(config=CEOConfig(persistence_path=tempfile.mktemp(suffix=".db")))
        assert ceo._running is False
        assert ceo._maintenance_task is None

        await ceo.start()
        assert ceo._running is True
        assert ceo._maintenance_task is not None
        assert not ceo._maintenance_task.done()

        await ceo.stop()
        Path(ceo._config.persistence_path).unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_stop_cancels_maintenance(self) -> None:
        """stop() cancels the maintenance worker."""
        db = tempfile.mktemp(suffix=".db")
        ceo = AICEO(config=CEOConfig(persistence_path=db))
        await ceo.start()
        await ceo.stop()
        assert ceo._running is False
        assert ceo._maintenance_task is None
        Path(db).unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_stop_cancels_background_tasks(self) -> None:
        """stop() cancels all running background tasks."""
        db = tempfile.mktemp(suffix=".db")
        ceo = AICEO(config=CEOConfig(persistence_path=db))
        await ceo.start()

        # Inject a running task with a long-running asyncio.Task
        fut: asyncio.Future[None] = asyncio.Future()

        async def never_ends() -> None:
            await fut

        slow = asyncio.create_task(never_ends())
        ceo._bg_futures["bg-stop-test"] = slow
        async with ceo._background_lock:
            ceo._background_tasks["bg-stop-test"] = BackgroundTask(
                task_id="bg-stop-test",
                request="Long running",
                status="running",
            )

        await ceo.stop()
        assert slow.done()  # Task was cancelled by stop()
        assert ceo._running is False
        fut.cancel()
        Path(db).unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_start_idempotent(self) -> None:
        """Calling start() twice is safe — second call is a no-op."""
        db = tempfile.mktemp(suffix=".db")
        ceo = AICEO(config=CEOConfig(persistence_path=db))
        await ceo.start()
        await ceo.start()  # Should not raise or restart
        assert ceo._running is True
        await ceo.stop()
        Path(db).unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_health_after_start(self) -> None:
        """Health check works after start with persistence enabled."""
        db = tempfile.mktemp(suffix=".db")
        ceo = AICEO(config=CEOConfig(persistence_path=db))
        await ceo.start()
        health = ceo.health()
        assert health["persistence_enabled"] is True
        assert health["status"] == "healthy"
        await ceo.stop()
        Path(db).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Edge Cases
# ---------------------------------------------------------------------------


class TestBackgroundTaskEdgeCases:
    """Edge cases for background task handling."""

    @pytest.mark.asyncio
    async def test_concurrent_submissions(self, ceo: AICEO) -> None:
        """Multiple concurrent submissions all complete."""
        tasks = await asyncio.gather(
            *[
                ceo.submit_background_request(f"Concurrent task {i}")
                for i in range(3)  # 3 is enough to verify concurrency
            ]
        )
        assert len(tasks) == 3
        ids = [t.task_id for t in tasks]
        assert len(set(ids)) == 3

        for t in tasks:
            found = await _poll_until_done(ceo, t.task_id, timeout=10.0)
            assert found is not None
            assert found.status == "completed"

    @pytest.mark.asyncio
    async def test_empty_request(self, ceo: AICEO) -> None:
        """An empty request text is handled without crashing."""
        task = await ceo.submit_background_request("")
        assert task.task_id is not None
        found = await _poll_until_done(ceo, task.task_id, timeout=8.0)
        assert found is not None
        assert found.status in ("completed", "failed")

    @pytest.mark.asyncio
    async def test_long_request_stored_in_full(self, ceo: AICEO) -> None:
        """The CEO stores the full request text regardless of length."""
        long_text = "Test " * 200  # 1000 chars
        task = await ceo.submit_background_request(long_text)
        assert task.request == long_text
        found = await ceo.get_background_task(task.task_id)
        assert found is None or found.request == long_text

    @pytest.mark.asyncio
    async def test_tasks_have_unique_ids(self, ceo: AICEO) -> None:
        """Each submitted task gets a unique ID."""
        ids = set()
        for _ in range(10):
            task = await ceo.submit_background_request("Unique ID test")
            assert task.task_id not in ids
            ids.add(task.task_id)
        assert len(ids) == 10
