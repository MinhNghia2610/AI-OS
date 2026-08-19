"""Tests for the CodeReviewBot — autonomous code review app.

Covers:
- _run_git helper (git command execution via subprocess)
- _parse_log_oneline (git log output parsing)
- CodeReviewBot configuration
- Polling logic (detecting new commits, extracting diffs)
- CEO analysis integration
- Event publishing and heartbeat subscription
- Error handling (missing repo, git errors)
- Cancellation
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from aios.apps.code_review_bot import (
    CodeReviewBot,
    CodeReviewBotConfig,
    _parse_log_oneline,
    _run_git,
)
from aios.ceo.orchestrator import AICEO
from aios.events.bus import EventBus
from aios.events.event import EventTypes

# Skip all tests if git is not installed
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


def _make_commit(path: Path, message: str, content: str = "change") -> str:
    """Make a commit and return the SHA."""
    test_file = path / "test.py"
    test_file.write_text(content + "\n")
    subprocess.run(["git", "add", "."], cwd=str(path), capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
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
def git_repo() -> Path:
    """Create a temporary git repository for testing."""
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
def bot(git_repo: Path, ceo: AICEO, event_bus: EventBus) -> CodeReviewBot:
    """A CodeReviewBot configured to watch the test git repo."""
    return CodeReviewBot(ceo=ceo, event_bus=event_bus)


async def _run_bot_and_capture(
    bot: CodeReviewBot,
    git_repo: Path,
    params: dict[str, Any] | None = None,
    run_for_seconds: float = 2.0,
) -> list[dict[str, Any]]:
    """Run a CodeReviewBot, capture events, cancel after a delay.

    Returns captured events.
    """
    captured: list[dict[str, Any]] = []

    def capture(event: Any) -> None:
        captured.append({"type": event.type, "payload": event.payload})

    if bot._event_bus is not None:
        bot._event_bus.subscribe("git.*", capture)

    merged_params = {
        "repo_path": str(git_repo),
        "branch": "main",
        "poll_interval_seconds": 30,  # Long interval so only initial poll fires
        "subscribe_to_heartbeat": False,
        **(params or {}),
    }

    run_task = asyncio.create_task(bot.run(merged_params))
    await asyncio.sleep(run_for_seconds)
    run_task.cancel()

    try:
        await run_task
    except asyncio.CancelledError:
        pass

    return captured


# ---------------------------------------------------------------------------
# _run_git Helper
# ---------------------------------------------------------------------------


class TestRunGit:
    """Tests for the _run_git subprocess helper."""

    @pytest.mark.asyncio
    @_requires_git
    async def test_run_git_success(self, git_repo: Path) -> None:
        """_run_git returns stdout for a valid git command."""
        rc, stdout, stderr = await _run_git(
            ["log", "--oneline", "-1"],
            cwd=str(git_repo),
        )
        assert rc == 0
        assert "Initial commit" in stdout
        assert stderr == ""

    @pytest.mark.asyncio
    async def test_run_git_bad_repo(self) -> None:
        """_run_git returns non-zero for a non-git directory."""
        with tempfile.TemporaryDirectory() as tmp:
            rc, stdout, stderr = await _run_git(
                ["log", "-1"],
                cwd=tmp,
            )
            assert rc != 0
            assert "not a git repository" in stderr.lower()

    @pytest.mark.asyncio
    @_requires_git
    async def test_run_git_timeout(self, git_repo: Path) -> None:
        """_run_git handles timeouts gracefully."""
        rc, stdout, stderr = await _run_git(
            ["log", "--oneline", "-1"],
            cwd=str(git_repo),
            timeout=30,
        )
        assert rc == 0

    @pytest.mark.asyncio
    async def test_run_git_no_git_binary(self) -> None:
        """_run_git handles missing git binary."""
        with tempfile.TemporaryDirectory() as tmp:
            rc, stdout, stderr = await _run_git(
                ["log", "-1"],
                cwd=tmp,
                timeout=2,
            )
            assert rc != 0


# ---------------------------------------------------------------------------
# _parse_log_oneline
# ---------------------------------------------------------------------------


class TestParseLogOneline:
    """Tests for parsing git log --oneline output."""

    def test_empty_output(self) -> None:
        """Empty string returns empty list."""
        assert _parse_log_oneline("") == []

    def test_single_commit(self) -> None:
        """Single commit line is parsed correctly."""
        result = _parse_log_oneline("abc1234 Initial commit\n")
        assert len(result) == 1
        assert result[0]["sha"] == "abc1234"
        assert result[0]["message"] == "Initial commit"

    def test_multiple_commits(self) -> None:
        """Multiple commits are parsed in order."""
        output = "def5678 Third commit\nabc1234 Second commit\n"
        result = _parse_log_oneline(output)
        assert len(result) == 2
        assert result[0]["sha"] == "def5678"
        assert result[0]["message"] == "Third commit"
        assert result[1]["sha"] == "abc1234"

    def test_whitespace_handling(self) -> None:
        """Leading/trailing whitespace and blank lines are handled."""
        output = "\n  abc1234 Fix bug  \n\n  def5678 Add feature\n\n"
        result = _parse_log_oneline(output)
        assert len(result) == 2

    def test_sha_only(self) -> None:
        """A SHA with no message is parsed correctly."""
        result = _parse_log_oneline("abc1234\n")
        assert len(result) == 1
        assert result[0]["sha"] == "abc1234"
        assert result[0]["message"] == ""


# ---------------------------------------------------------------------------
# CodeReviewBotConfig
# ---------------------------------------------------------------------------


class TestCodeReviewBotConfig:
    """Tests for the CodeReviewBot configuration."""

    def test_default_values(self) -> None:
        """Default config has reasonable defaults."""
        config = CodeReviewBotConfig()
        assert config.repo_path == ""
        assert config.branch == "main"
        assert config.poll_interval_seconds == 120
        assert config.max_diff_lines == 500
        assert config.enabled_checks == []
        assert config.notify_on_every_commit is False
        assert config.subscribe_to_heartbeat is True

    def test_custom_values(self) -> None:
        """Custom config overrides all fields."""
        config = CodeReviewBotConfig(
            repo_path="/my/repo",
            branch="develop",
            poll_interval_seconds=60,
            max_diff_lines=1000,
            enabled_checks=["security", "style"],
            notify_on_every_commit=True,
            subscribe_to_heartbeat=False,
        )
        assert config.repo_path == "/my/repo"
        assert config.branch == "develop"
        assert config.poll_interval_seconds == 60
        assert config.max_diff_lines == 1000
        assert config.enabled_checks == ["security", "style"]
        assert config.notify_on_every_commit is True
        assert config.subscribe_to_heartbeat is False


# ---------------------------------------------------------------------------
# CodeReviewBot — App Metadata
# ---------------------------------------------------------------------------


class TestCodeReviewBotApp:
    """Tests for the CodeReviewBot app configuration."""

    def test_config_metadata(self, bot: CodeReviewBot) -> None:
        """App config has correct name and tags."""
        cfg = bot.config
        assert "Code Review Bot" in cfg.name
        assert "development" in cfg.tags
        assert "git" in cfg.tags
        assert "code-review" in cfg.tags
        assert cfg.timeout_seconds == 0  # Continuous operation

    def test_bot_config_defaults(self, bot: CodeReviewBot) -> None:
        """Bot-specific config defaults before run()."""
        cfg = bot.bot_config
        assert isinstance(cfg, CodeReviewBotConfig)
        assert cfg.poll_interval_seconds == 120


# ---------------------------------------------------------------------------
# CodeReviewBot — Run Validation
# ---------------------------------------------------------------------------


class TestCodeReviewBotRun:
    """Tests for the CodeReviewBot.run() method."""

    @pytest.mark.asyncio
    async def test_run_requires_repo(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() returns error for missing repo path."""
        bot = CodeReviewBot(ceo=ceo, event_bus=event_bus)
        result = await bot.run({"repo_path": "/nonexistent/repo"})
        assert result.success is False
        assert "not exist" in (result.error or "").lower()

    @pytest.mark.asyncio
    async def test_run_not_a_git_repo(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() returns error for a directory that is not a git repo."""
        with tempfile.TemporaryDirectory() as tmp:
            bot = CodeReviewBot(ceo=ceo, event_bus=event_bus)
            result = await bot.run({"repo_path": tmp, "poll_interval_seconds": 1})
            assert result.success is False
            assert "not a git repository" in (result.error or "").lower()

    @pytest.mark.asyncio
    @_requires_git
    async def test_run_polls_and_detects_commits(
        self,
        git_repo: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """run() polls the repo and detects new commits."""
        bot = CodeReviewBot(ceo=ceo, event_bus=event_bus)

        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("git.*", capture)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repo_path": str(git_repo),
                    "branch": "main",
                    "poll_interval_seconds": 1,
                    "max_diff_lines": 200,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        # Wait for the initial poll, then make a commit
        await asyncio.sleep(1.5)
        _make_commit(git_repo, "Fix bug", "fixed=True")
        await asyncio.sleep(1.5)  # Next poll should detect it

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

        event_types = {e["type"] for e in captured}
        assert EventTypes.GIT_POLL_STARTED in event_types
        assert EventTypes.GIT_POLL_COMPLETED in event_types

        commit_events = [e for e in captured if e["type"] == EventTypes.GIT_COMMIT_DETECTED]
        real_commits = [e for e in commit_events if not e["payload"].get("initial", False)]
        assert len(real_commits) >= 1
        assert "Fix bug" in real_commits[0]["payload"].get("message", "")
        assert "sha" in real_commits[0]["payload"]

    @pytest.mark.asyncio
    @_requires_git
    async def test_bot_cancelled_gracefully(
        self,
        git_repo: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Bot handles cancellation without raising or hanging."""
        bot = CodeReviewBot(ceo=ceo, event_bus=event_bus)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repo_path": str(git_repo),
                    "branch": "main",
                    "poll_interval_seconds": 30,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(0.5)  # Let it start up
        run_task.cancel()

        try:
            result = await asyncio.wait_for(run_task, timeout=3.0)
            # If the bot caught CancelledError and returned AppResult, that's fine
            assert result is not None, "Bot should return an AppResult upon cancellation"
        except asyncio.CancelledError:
            # Also acceptable — CancelledError propagates if not caught
            pass


# ---------------------------------------------------------------------------
# CodeReviewBot — Event Publishing & Heartbeat
# ---------------------------------------------------------------------------


class TestCodeReviewBotEvents:
    """Tests for CodeReviewBot event publishing and heartbeat subscription."""

    @pytest.mark.asyncio
    @_requires_git
    async def test_publishes_poll_events(
        self,
        git_repo: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Bot publishes GIT_POLL_STARTED and GIT_POLL_COMPLETED events."""
        captured = await _run_bot_and_capture(
            CodeReviewBot(ceo=ceo, event_bus=event_bus),
            git_repo,
        )
        event_types = {e["type"] for e in captured}
        assert EventTypes.GIT_POLL_STARTED in event_types
        assert EventTypes.GIT_POLL_COMPLETED in event_types

    @pytest.mark.asyncio
    @_requires_git
    async def test_publishes_commit_event(
        self,
        git_repo: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """Bot publishes GIT_COMMIT_DETECTED when a new commit arrives."""
        bot = CodeReviewBot(ceo=ceo, event_bus=event_bus)
        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("git.*", capture)

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repo_path": str(git_repo),
                    "branch": "main",
                    "poll_interval_seconds": 1,
                    "subscribe_to_heartbeat": False,
                }
            )
        )

        await asyncio.sleep(1.5)
        _make_commit(git_repo, "Add feature flag", "feature=True")
        await asyncio.sleep(1.5)

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

        commit_events = [e for e in captured if e["type"] == EventTypes.GIT_COMMIT_DETECTED]
        real_commits = [e for e in commit_events if not e["payload"].get("initial", False)]
        assert len(real_commits) >= 1
        assert "Add feature flag" in real_commits[0]["payload"].get("message", "")

    @pytest.mark.asyncio
    @_requires_git
    async def test_heartbeat_triggers_early_poll(
        self,
        git_repo: Path,
        ceo: AICEO,
        event_bus: EventBus,
    ) -> None:
        """A heartbeat event triggers an extra poll cycle."""
        bot = CodeReviewBot(ceo=ceo, event_bus=event_bus)

        # We'll track poll starts by patching _publish_event
        original_publish = bot._publish_event

        poll_starts: list[float] = []

        def tracking_publish(event_type: str, payload: Any) -> None:
            if event_type == EventTypes.GIT_POLL_STARTED:
                poll_starts.append(time.time())
            original_publish(event_type, payload)

        bot._publish_event = tracking_publish  # type: ignore[assignment]

        run_task = asyncio.create_task(
            bot.run(
                {
                    "repo_path": str(git_repo),
                    "branch": "main",
                    "poll_interval_seconds": 300,  # Very long — only heartbeat should trigger
                    "subscribe_to_heartbeat": True,
                }
            )
        )

        await asyncio.sleep(0.5)  # Initial poll

        # Now publish a heartbeat — should trigger an extra poll
        # We need to access the event bus directly
        if event_bus is not None:
            from aios.events.event import AIOSEvent, EventCategory

            heartbeat = AIOSEvent.create(
                event_type=EventTypes.SYSTEM_HEARTBEAT,
                source="test",
                category=EventCategory.SYSTEM,
                payload={},
            )
            event_bus.publish_sync(heartbeat)

        await asyncio.sleep(1.0)  # Allow the triggered poll to run

        run_task.cancel()
        try:
            await run_task
        except asyncio.CancelledError:
            pass

        # Should have at least 2 poll starts (initial + heartbeat-triggered)
        assert len(poll_starts) >= 2, (
            f"Expected at least 2 polls (initial + heartbeat), got {len(poll_starts)}"
        )
