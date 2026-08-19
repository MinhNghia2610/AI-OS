"""Tests for the MultiRepoReviewBot — multi-repo git monitoring.

Covers:
- MultiRepoReviewBotConfig (from_params with various formats)
- RepoBotState (status tracking, to_dict)
- MultiRepoReviewBot lifecycle (start, run, cancel multi-repos)
- Event publishing (aggregate status, per-repo errors)
- Error isolation (one repo failure doesn't affect others)
- Cancellation (graceful shutdown of all repo bots)
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest

from aios.apps.code_review_bot import CodeReviewBot
from aios.apps.multi_repo_bot import (
    MultiRepoReviewBot,
    MultiRepoReviewBotConfig,
    RepoBotState,
)
from aios.ceo.orchestrator import AICEO
from aios.events.bus import EventBus
from aios.events.event import EventTypes

# Skip tests requiring git if not installed
_has_git = shutil.which("git") is not None
_requires_git = pytest.mark.skipif(not _has_git, reason="git is not installed")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _init_git_repo(path: Path) -> str:
    """Initialise a bare-minimum git repo and return the initial commit SHA."""
    subprocess.run(["git", "init"], cwd=str(path), capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@test.com"],
        cwd=str(path),
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=str(path),
        capture_output=True,
    )
    readme = path / "README.md"
    readme.write_text("# Test Repo\n")
    subprocess.run(["git", "add", "."], cwd=str(path), capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial commit"],
        cwd=str(path),
        capture_output=True,
    )
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(path),
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def git_repo_a() -> Path:
    """Create a temporary git repository A."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        _init_git_repo(repo)
        yield repo


@pytest.fixture
def git_repo_b() -> Path:
    """Create a temporary git repository B."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        _init_git_repo(repo)
        yield repo


@pytest.fixture
def ceo() -> AICEO:
    """A bare AI CEO for app integration testing."""
    return AICEO()


@pytest.fixture
def event_bus() -> EventBus:
    """An in-memory event bus for capturing published events."""
    return EventBus()


@pytest.fixture
def bot(ceo: AICEO, event_bus: EventBus) -> MultiRepoReviewBot:
    """A MultiRepoReviewBot instance."""
    return MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)


# ---------------------------------------------------------------------------
# MultiRepoReviewBotConfig
# ---------------------------------------------------------------------------


class TestMultiRepoReviewBotConfig:
    """Tests for the MultiRepoReviewBot configuration parsing."""

    def test_default_values(self) -> None:
        """Default config has reasonable defaults."""
        config = MultiRepoReviewBotConfig()
        assert config.repos == {}
        assert config.branch == "main"
        assert config.poll_interval_seconds == 120
        assert config.max_diff_lines == 500
        assert config.notify_on_every_commit is False
        assert config.subscribe_to_heartbeat is True

    def test_from_params_dict(self) -> None:
        """from_params parses a dict of name->path correctly."""
        config = MultiRepoReviewBotConfig.from_params(
            {
                "repos": {
                    "frontend": "/home/user/frontend",
                    "backend": "/home/user/backend",
                },
                "branch": "develop",
                "poll_interval_seconds": 60,
            }
        )
        assert len(config.repos) == 2
        assert config.repos["frontend"] == "/home/user/frontend"
        assert config.repos["backend"] == "/home/user/backend"
        assert config.branch == "develop"
        assert config.poll_interval_seconds == 60

    def test_from_params_list(self) -> None:
        """from_params parses a list of paths, auto-naming from basename."""
        config = MultiRepoReviewBotConfig.from_params(
            {
                "repos": ["/home/user/frontend", "/home/user/backend"],
            }
        )
        # Auto-names from basename of the unresolved path
        assert len(config.repos) >= 2
        # Names come from basename: 'frontend' and 'backend'
        assert "frontend" in config.repos
        assert "backend" in config.repos

    def test_from_params_empty(self) -> None:
        """from_params handles empty/None repos gracefully."""
        config = MultiRepoReviewBotConfig.from_params({})
        assert config.repos == {}

    def test_from_params_invalid_type(self) -> None:
        """from_params handles non-dict, non-list repos gracefully."""
        config = MultiRepoReviewBotConfig.from_params({"repos": "not-a-list"})
        assert config.repos == {}

    def test_from_params_custom_values(self) -> None:
        """from_params overrides all shared fields."""
        config = MultiRepoReviewBotConfig.from_params(
            {
                "repos": {"my-repo": "/path"},
                "branch": "staging",
                "poll_interval_seconds": 30,
                "max_diff_lines": 200,
                "enabled_checks": ["security"],
                "notify_on_every_commit": True,
                "subscribe_to_heartbeat": False,
            }
        )
        assert config.repos == {"my-repo": "/path"}
        assert config.branch == "staging"
        assert config.poll_interval_seconds == 30
        assert config.max_diff_lines == 200
        assert config.enabled_checks == ["security"]
        assert config.notify_on_every_commit is True
        assert config.subscribe_to_heartbeat is False


# ---------------------------------------------------------------------------
# RepoBotState
# ---------------------------------------------------------------------------


class TestRepoBotState:
    """Tests for the RepoBotState tracking class."""

    def test_initial_state(self, ceo: AICEO) -> None:
        """A freshly created RepoBotState has 'pending' status."""
        bot = CodeReviewBot(ceo=ceo)
        state = RepoBotState(name="test", path="/tmp/repo", bot=bot)
        assert state.name == "test"
        assert state.status == "pending"
        assert state.review_count == 0
        assert state.last_error is None
        assert state.uptime == 0.0

    def test_to_dict_returns_all_fields(self, ceo: AICEO) -> None:
        """to_dict serialises all relevant fields."""
        bot = CodeReviewBot(ceo=ceo)
        state = RepoBotState(name="my-repo", path="/some/repo", bot=bot)
        d = state.to_dict()
        assert d["name"] == "my-repo"
        assert d["path"] == "/some/repo"
        assert d["status"] == "pending"
        assert d["review_count"] == 0
        assert "uptime" in d

    @pytest.mark.asyncio
    async def test_status_transitions(self, ceo: AICEO) -> None:
        """Status reflects the lifecycle of the repo bot task."""
        bot = CodeReviewBot(ceo=ceo)
        state = RepoBotState(name="test", path="/tmp/repo", bot=bot)

        # Pending by default
        assert state.status == "pending"

        # Run a quick coroutine and get the done task
        async def noop() -> None:
            pass

        task = asyncio.ensure_future(noop())
        await asyncio.sleep(0.01)  # Let the event loop finish the task
        state.task = task
        # Task is done, not cancelled, no _result set -> 'completed' via task.done() path
        assert state.status == "completed"

    @pytest.mark.asyncio
    async def test_status_cancelled(self, ceo: AICEO) -> None:
        """Status shows 'cancelled' when task is cancelled."""
        bot = CodeReviewBot(ceo=ceo)
        state = RepoBotState(name="test", path="/tmp/repo", bot=bot)

        # Create a never-completing coroutine, cancel it
        async def never_ending() -> None:
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                raise

        task = asyncio.create_task(never_ending())
        state.task = task
        await asyncio.sleep(0.02)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert state.status == "cancelled"

    @pytest.mark.asyncio
    async def test_status_with_error(self, ceo: AICEO) -> None:
        """Status shows 'failed' when _result has success=False."""
        bot = CodeReviewBot(ceo=ceo)
        state = RepoBotState(name="test", path="/tmp/repo", bot=bot)
        state.last_error = "Something went wrong"

        # Run a quick coroutine and get the done task
        async def noop() -> None:
            pass

        task = asyncio.ensure_future(noop())
        await asyncio.sleep(0.01)
        state.task = task

        # Set a failed result (the _run_repo_bot path)
        from aios.apps.base import AppResult

        state._result = AppResult(
            app_id="test",
            success=False,
            error="Something went wrong",
        )
        assert state.status == "failed"


# ---------------------------------------------------------------------------
# MultiRepoReviewBot — App Metadata
# ---------------------------------------------------------------------------


class TestMultiRepoReviewBotApp:
    """Tests for the MultiRepoReviewBot app configuration."""

    def test_config_metadata(self, bot: MultiRepoReviewBot) -> None:
        """App config has correct name and tags."""
        cfg = bot.config
        assert "Multi-Repo" in cfg.name
        assert "multi-repo" in cfg.tags
        assert "development" in cfg.tags
        assert "git" in cfg.tags
        assert cfg.timeout_seconds == 0  # Continuous operation

    def test_bot_config_defaults(self, bot: MultiRepoReviewBot) -> None:
        """Bot-specific config defaults before run()."""
        cfg = bot.bot_config
        assert isinstance(cfg, MultiRepoReviewBotConfig)
        assert cfg.poll_interval_seconds == 120


# ---------------------------------------------------------------------------
# MultiRepoReviewBot — Run Validation
# ---------------------------------------------------------------------------


class TestMultiRepoReviewBotRun:
    """Tests for the MultiRepoReviewBot.run() method."""

    @pytest.mark.asyncio
    async def test_run_requires_repos(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() returns error when no repos specified."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)
        result = await bot.run({})
        assert result.success is False
        assert "at least one repo" in result.summary.lower()

    @pytest.mark.asyncio
    @_requires_git
    async def test_run_starts_repo_bots(
        self,
        git_repo_a: Path,
        git_repo_b: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """run() starts a CodeReviewBot for each repo."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "repo-a": str(git_repo_a),
                        "repo-b": str(git_repo_b),
                    },
                    "branch": "main",
                    "poll_interval_seconds": 300,  # Long interval to avoid extra polls
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(0.5)

        # Both repos should have registered states
        assert len(bot.repo_states) == 2
        assert "repo-a" in bot.repo_states
        assert "repo-b" in bot.repo_states

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

    @pytest.mark.asyncio
    @_requires_git
    async def test_error_isolation(
        self,
        git_repo_a: Path,
        git_repo_b: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """A failure in one repo does NOT affect other repos.

        The invalid repo fails immediately, but the valid repo should
        continue running (its state should show 'running' after startup).
        """
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        # Create a non-git directory alongside the real git repo
        with tempfile.TemporaryDirectory() as bad_dir:
            run_task = asyncio.create_task(
                bot.run(
                    {
                        "repos": {
                            "valid": str(git_repo_a),
                            "invalid": str(bad_dir),  # This is NOT a git repo
                        },
                        "branch": "main",
                        "poll_interval_seconds": 300,
                        "subscribe_to_heartbeat": False,
                    }
                )
            )

            await asyncio.sleep(1.5)

            # Both repos should have state entries
            assert "valid" in bot.repo_states
            assert "invalid" in bot.repo_states

            # The invalid repo should eventually record an error
            invalid_state = bot.repo_states.get("invalid")
            assert invalid_state is not None, "Expected 'invalid' state entry"
            assert invalid_state.last_error is not None, (
                f"Expected error for invalid repo, got {invalid_state.last_error}"
            )

            # The VALID repo should still be RUNNING (error isolation preserved!)
            valid_state = bot.repo_states.get("valid")
            assert valid_state is not None, "Expected 'valid' state entry"
            assert valid_state.status == "running", (
                f"Expected valid repo to be 'running', got '{valid_state.status}' — "
                "error isolation is broken!"
            )

            run_task.cancel()
            try:
                await run_task
            except asyncio.CancelledError:
                pass

    @pytest.mark.asyncio
    @_requires_git
    async def test_cancellation_stops_all_bots(
        self,
        git_repo_a: Path,
        git_repo_b: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Cancellation stops all running repo bots gracefully."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "repo-a": str(git_repo_a),
                        "repo-b": str(git_repo_b),
                    },
                    "branch": "main",
                    "poll_interval_seconds": 300,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(0.5)

        # Cancel the multi-repo bot
        run_task.cancel()
        try:
            result = await asyncio.wait_for(run_task, timeout=5.0)
            # Should return an AppResult with summary
            assert result is not None
            assert result.success  # Cancellation is a graceful stop
        except asyncio.CancelledError:
            pass

        # All repo states should exist
        assert len(bot.repo_states) >= 2


# ---------------------------------------------------------------------------
# MultiRepoReviewBot — Event Publishing
# ---------------------------------------------------------------------------


class TestMultiRepoReviewBotEvents:
    """Tests for MultiRepoReviewBot event publishing."""

    @pytest.mark.asyncio
    @_requires_git
    async def test_publishes_multirepo_status_event(
        self,
        git_repo_a: Path,
        git_repo_b: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Bot publishes GIT_MULTIREPO_STATUS event."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("git.*", capture)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "repo-a": str(git_repo_a),
                        "repo-b": str(git_repo_b),
                    },
                    "branch": "main",
                    "poll_interval_seconds": 300,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(1.0)

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

        # Check for GIT_MULTIREPO_STATUS events
        status_events = [e for e in captured if e["type"] == EventTypes.GIT_MULTIREPO_STATUS]
        assert len(status_events) >= 1

        payload = status_events[0]["payload"]
        assert payload["total_repos"] == 2
        assert "repo-a" in payload["repos"]
        assert "repo-b" in payload["repos"]

    @pytest.mark.asyncio
    @_requires_git
    async def test_publishes_repo_error_on_failure(
        self,
        git_repo_a: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Bot publishes GIT_MULTIREPO_REPO_ERROR when a repo fails."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("git.*", capture)

        with tempfile.TemporaryDirectory() as bad_dir:
            run_task = asyncio.create_task(
                bot.run(
                    {
                        "repos": {
                            "valid": str(git_repo_a),
                            "invalid": str(bad_dir),
                        },
                        "branch": "main",
                        "poll_interval_seconds": 300,
                        "subscribe_to_heartbeat": False,
                    }
                )
            )

            await asyncio.sleep(1.5)

            run_task.cancel()
            try:
                await run_task
            except asyncio.CancelledError:
                pass

        # Should have at least one repo error event
        error_events = [e for e in captured if e["type"] == EventTypes.GIT_MULTIREPO_REPO_ERROR]
        assert len(error_events) >= 1
        assert "invalid" in error_events[0]["payload"].get("repo_name", "")

    @pytest.mark.asyncio
    @_requires_git
    async def test_child_bot_publishes_own_events(
        self,
        git_repo_a: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Each child CodeReviewBot publishes its own git.* events through the shared bus."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("git.*", capture)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "single-repo": str(git_repo_a),
                    },
                    "branch": "main",
                    "poll_interval_seconds": 1,  # Short interval to get poll events
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(1.5)

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

        event_types = {e["type"] for e in captured}

        # The child bot should publish poll events
        assert EventTypes.GIT_POLL_STARTED in event_types, (
            f"Expected GIT_POLL_STARTED in {event_types}"
        )
        assert EventTypes.GIT_POLL_COMPLETED in event_types, (
            f"Expected GIT_POLL_COMPLETED in {event_types}"
        )

        # The wrapper should publish status events
        assert EventTypes.GIT_MULTIREPO_STATUS in event_types, (
            f"Expected GIT_MULTIREPO_STATUS in {event_types}"
        )

    @pytest.mark.asyncio
    @_requires_git
    async def test_health_loop_publishes_periodic_status(
        self,
        git_repo_a: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """The health loop publishes GIT_MULTIREPO_STATUS periodically."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("git.*", capture)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "test-repo": str(git_repo_a),
                    },
                    "branch": "main",
                    "poll_interval_seconds": 300,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(0.5)

        # Manually trigger publish_health_loop by calling _publish_multirepo_status
        bot._publish_multirepo_status()
        await asyncio.sleep(0.1)

        status_events = [e for e in captured if e["type"] == EventTypes.GIT_MULTIREPO_STATUS]
        # Should have at least the initial and manually triggered publish
        assert len(status_events) >= 1

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass


# ---------------------------------------------------------------------------
# MultiRepoReviewBot — Edge Cases
# ---------------------------------------------------------------------------


class TestMultiRepoReviewBotEdgeCases:
    """Tests for edge cases in multi-repo monitoring."""

    @pytest.mark.asyncio
    async def test_run_with_empty_repos_list(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() handles an empty repos list gracefully."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)
        result = await bot.run({"repos": []})
        assert result.success is False
        assert "at least one repo" in result.summary.lower()

    @pytest.mark.asyncio
    async def test_run_with_nonexistent_repos(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() handles nonexistent repo paths gracefully."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "missing": "/nonexistent/path",
                    },
                    "branch": "main",
                    "poll_interval_seconds": 300,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(1.0)

        # The bot should register the state
        assert "missing" in bot.repo_states

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

    @pytest.mark.asyncio
    @_requires_git
    async def test_single_repo_works(
        self,
        git_repo_a: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """MultiRepoReviewBot works correctly with a single repo."""
        bot = MultiRepoReviewBot(ceo=ceo, event_bus=event_bus)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repos": {
                        "single": str(git_repo_a),
                    },
                    "branch": "main",
                    "poll_interval_seconds": 300,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(0.5)

        assert len(bot.repo_states) == 1
        assert "single" in bot.repo_states

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass
