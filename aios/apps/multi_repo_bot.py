"""MultiRepoReviewBot — monitors multiple git repositories concurrently.

This AIOS application wraps multiple CodeReviewBot instances, one per
repository, managing their lifecycle, aggregating health/status, and
publishing per-repo and aggregate events.

Each child CodeReviewBot runs independently in its own asyncio task
with its own state, polling loop, and error handling. A failure in
one repo does not affect others. The multi-repo wrapper coordinates
startup, graceful cancellation, and result aggregation.

Architecture:
  MultiRepoReviewBot
    ├── Repo-1: CodeReviewBot (task) ─── poll → detect → review
    ├── Repo-2: CodeReviewBot (task) ─── poll → detect → review
    └── Repo-3: CodeReviewBot (task) ─── poll → detect → review
    └── Aggregate event publisher

Events published (in addition to per-repo events from child bots):
    git.multirepo.status      — Aggregate status of all monitored repos
    git.multirepo.repo_error  — A specific repo encountered an error

Usage in daemon IPC:
  { "command": "app_launch", "args": {
      "app": "multi-repo-bot",
      "params": {
        "repos": {
          "aios": "/path/to/aios",
          "desktop": "/path/to/desktop"
        },
        "branch": "main",
        "poll_interval_seconds": 120,
        "max_diff_lines": 500
      }
    }
  }
"""

from __future__ import annotations

import asyncio
import logging
import time as time_module
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aios.apps.base import AIOSApp, AppConfig, AppResult, AppState
from aios.apps.code_review_bot import CodeReviewBot
from aios.events.event import EventTypes

logger = logging.getLogger("aios.apps.multi_repo_bot")


# ── Configuration ────────────────────────────────────────────────────────


@dataclass
class MultiRepoReviewBotConfig:
    """Configuration for the MultiRepoReviewBot.

    Attributes:
        repos: Mapping of repo name → repo path. Names are used as
            human-readable labels in events and logs. Paths must point
            to valid git repositories.
        branch: Default branch to monitor for all repos (overridable per-repo).
        poll_interval_seconds: Seconds between polling cycles for each repo.
        max_diff_lines: Maximum diff lines per review per repo.
        enabled_checks: List of checks to run (shared default).
        notify_on_every_commit: Review each commit individually per repo.
        subscribe_to_heartbeat: If True, subscribe to system heartbeat events.
    """

    repos: dict[str, str] = field(default_factory=dict)
    branch: str = "main"
    poll_interval_seconds: int = 120
    max_diff_lines: int = 500
    enabled_checks: list[str] = field(default_factory=list)
    notify_on_every_commit: bool = False
    subscribe_to_heartbeat: bool = True

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> MultiRepoReviewBotConfig:
        """Create config from app params, supporting flexible repo formats.

        The 'repos' param can be:
        - A dict[str, str] of name → path
        - A list[str] of paths (auto-named from directory basename)
        """
        repos_raw = params.get("repos", {})
        if isinstance(repos_raw, list):
            repos = {}
            for rp in repos_raw:
                name = Path(rp).expanduser().resolve().name or "unnamed"
                repos[name] = rp
        elif isinstance(repos_raw, dict):
            repos = repos_raw
        else:
            repos = {}

        return cls(
            repos=repos,
            branch=params.get("branch", "main"),
            poll_interval_seconds=params.get("poll_interval_seconds", 120),
            max_diff_lines=params.get("max_diff_lines", 500),
            enabled_checks=params.get("enabled_checks", []),
            notify_on_every_commit=params.get("notify_on_every_commit", False),
            subscribe_to_heartbeat=params.get("subscribe_to_heartbeat", True),
        )


# ── Helper: Repo Bot State ──────────────────────────────────────────────


class RepoBotState:
    """Tracks the state of one monitored repo's CodeReviewBot instance.

    Attributes:
        name: Human-readable repo label.
        path: Absolute path to the git repository.
        bot: The CodeReviewBot instance monitoring this repo.
        task: The asyncio task running the bot.
        start_time: When the bot was started.
        review_count: Number of reviews completed for this repo.
    """

    def __init__(
        self,
        name: str,
        path: str,
        bot: CodeReviewBot,
    ) -> None:
        self.name = name
        self.path = str(Path(path).expanduser().resolve())
        self.bot = bot
        self.task: asyncio.Task[None] | None = None
        self.start_time = 0.0
        self.review_count = 0
        self.last_error: str | None = None
        self._result: AppResult | None = None

    @property
    def status(self) -> str:
        """Current status: running, completed, failed, cancelled, or pending."""
        if self._result is not None:
            return "completed" if self._result.success else "failed"
        if self.task is not None and self.task.done():
            if self.task.cancelled():
                return "cancelled"
            return "completed"
        if self.task is not None and not self.task.done():
            return "running"
        return "pending"

    @property
    def uptime(self) -> float:
        """Seconds since this repo bot started, or 0 if not started."""
        if self.start_time > 0:
            return time_module.time() - self.start_time
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize state to a dict for event payloads."""
        return {
            "name": self.name,
            "path": self.path,
            "status": self.status,
            "uptime": round(self.uptime, 1),
            "review_count": self.review_count,
            "last_error": self.last_error,
        }


# ── MultiRepoReviewBot App ──────────────────────────────────────────────


class MultiRepoReviewBot(AIOSApp):
    """Monitors multiple git repositories concurrently using CodeReviewBot.

    Spawns one CodeReviewBot per repository, each running in its own
    asyncio task. Repos are monitored independently — a failure in one
    repo does not affect others. Aggregate status is published on the
    event bus alongside each repo's individual events.

    Events published:
        git.multirepo.status       — Aggregate status of all repos
        git.multirepo.repo_error   — A specific repo encountered an error

    Each child CodeReviewBot also publishes its own events:
        git.poll.started, git.poll.completed, git.commit.detected,
        git.diff.analyzed, git.review.result, git.error
    """

    @property
    def config(self) -> AppConfig:
        return AppConfig(
            app_id=f"multi-repo-bot-{id(self)}",
            name="Multi-Repo Review Bot",
            version="1.0.0",
            description="Monitor multiple git repositories with AI-powered code review",
            tags=["development", "code-review", "git", "automation", "multi-repo"],
            timeout_seconds=0,  # Runs until cancelled
        )

    def __init__(
        self,
        ceo: Any,
        event_bus: Any | None = None,
        app_config: AppConfig | None = None,
    ) -> None:
        super().__init__(ceo, event_bus, app_config)
        self._bot_config = MultiRepoReviewBotConfig()
        self._repo_states: dict[str, RepoBotState] = {}
        self._health_task: asyncio.Task[None] | None = None

    @property
    def bot_config(self) -> MultiRepoReviewBotConfig:
        return self._bot_config

    @property
    def repo_states(self) -> dict[str, RepoBotState]:
        return dict(self._repo_states)

    # ── Lifecycle ────────────────────────────────────────────────────────

    async def run(self, params: dict[str, Any]) -> AppResult:
        """Run the multi-repo monitoring bot.

        Args:
            params: Expected keys:
                - repos (required): dict[name→path] or list[path].
                - branch: Default branch for all repos.
                - poll_interval_seconds: Polling interval (default: 120).
                - max_diff_lines: Max diff lines per review (default: 500).
                - enabled_checks: List of check types.
                - notify_on_every_commit: Review commits individually.
                - subscribe_to_heartbeat: Wake on system heartbeat.

        Returns:
            AppResult with per-repo results and aggregate summary.
        """
        self._bot_config = MultiRepoReviewBotConfig.from_params(params)

        if not self._bot_config.repos:
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error="No repositories specified",
                summary="At least one repo is required in 'repos' parameter",
            )

        logger.info(
            "MultiRepoReviewBot monitoring %d repos [interval=%ds]",
            len(self._bot_config.repos),
            self._bot_config.poll_interval_seconds,
        )

        # Start one CodeReviewBot per repo
        self._state = AppState.RUNNING
        self._start_time = time_module.time()

        for name, repo_path in self._bot_config.repos.items():
            await self._start_repo_bot(name, repo_path)

        # Start periodic health/status reporting
        self._health_task = asyncio.create_task(self._publish_health_loop(interval=60.0))

        # Publish initial status
        self._publish_multirepo_status()

        # Repo bots run independently until the wrapper is cancelled.
        # Each child's _run_repo_bot handles its own errors and publishes
        # events — a failure in one repo does NOT affect the others.
        # We just wait here until the wrapper itself is cancelled.
        try:
            # Wait forever — each child CodeReviewBot runs until cancelled
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            logger.info("MultiRepoReviewBot cancelled")

        # Cancel health task first (stops stale status publications)
        if self._health_task is not None and not self._health_task.done():
            self._health_task.cancel()
            try:
                await self._health_task
            except (asyncio.CancelledError, Exception):
                pass

        # Cancel all running repo bots
        await self._cancel_all_bots()

        self._state = AppState.CANCELLED
        duration_ms = (time_module.time() - self._start_time) * 1000

        # Aggregate results
        total_reviews = sum(s.review_count for s in self._repo_states.values())
        success_count = sum(1 for s in self._repo_states.values() if s.status == "completed")
        failed_count = sum(1 for s in self._repo_states.values() if s.status == "failed")

        return AppResult(
            app_id=self._config.app_id,
            success=failed_count == 0,
            summary=(
                f"Monitored {len(self._repo_states)} repos, "
                f"{total_reviews} reviews ({success_count} ok, {failed_count} failed)"
            ),
            output={
                "total_repos": len(self._repo_states),
                "successful_repos": success_count,
                "failed_repos": failed_count,
                "total_reviews": total_reviews,
                "repos": {name: state.to_dict() for name, state in self._repo_states.items()},
            },
            duration_ms=duration_ms,
        )

    async def _start_repo_bot(self, name: str, repo_path: str) -> RepoBotState:
        """Start a single CodeReviewBot for one repo.

        Args:
            name: Human-readable repo label.
            repo_path: Path to the git repository.

        Returns:
            RepoBotState tracking the running bot.
        """
        bot = CodeReviewBot(ceo=self._ceo, event_bus=self._event_bus)

        merged_params = {
            "repo_path": repo_path,
            "branch": self._bot_config.branch,
            "poll_interval_seconds": self._bot_config.poll_interval_seconds,
            "max_diff_lines": self._bot_config.max_diff_lines,
            "enabled_checks": self._bot_config.enabled_checks,
            "notify_on_every_commit": self._bot_config.notify_on_every_commit,
            "subscribe_to_heartbeat": self._bot_config.subscribe_to_heartbeat,
        }

        state = RepoBotState(name=name, path=repo_path, bot=bot)
        state.start_time = time_module.time()

        # Create the task
        state.task = asyncio.create_task(
            self._run_repo_bot(state, bot, merged_params),
            name=f"repo-bot:{name}",
        )

        self._repo_states[name] = state
        logger.info("Started repo bot '%s' for %s", name, repo_path)
        return state

    async def _run_repo_bot(
        self,
        state: RepoBotState,
        bot: CodeReviewBot,
        params: dict[str, Any],
    ) -> None:
        """Run a single CodeReviewBot and capture its result.

        Args:
            state: The RepoBotState to update.
            bot: The CodeReviewBot instance.
            params: Merged parameters for the bot.
        """
        try:
            result = await bot.run(params)
            state._result = result

            if result.success:
                state.review_count = result.output.get("review_count", 0)
                logger.info("Repo '%s' completed: %s", state.name, result.summary)
            else:
                state.last_error = result.error
                logger.warning("Repo '%s' failed: %s", state.name, result.error)
                self._publish_event(
                    EventTypes.GIT_MULTIREPO_REPO_ERROR,
                    {
                        "repo_name": state.name,
                        "repo_path": state.path,
                        "error": result.error,
                    },
                )

        except asyncio.CancelledError:
            logger.info("Repo '%s' cancelled", state.name)
            raise  # Re-raise so the task is properly marked as cancelled

        except Exception as e:
            state.last_error = str(e)
            logger.exception("Repo '%s' error: %s", state.name, e)
            self._publish_event(
                EventTypes.GIT_MULTIREPO_REPO_ERROR,
                {
                    "repo_name": state.name,
                    "repo_path": state.path,
                    "error": str(e),
                },
            )

    async def _cancel_all_bots(self) -> None:
        """Cancel all running repo bot tasks gracefully."""
        if not self._repo_states:
            return

        cancel_tasks = []
        for name, state in self._repo_states.items():
            if state.task is not None and not state.task.done():
                state.task.cancel()
                cancel_tasks.append(state.task)

        if cancel_tasks:
            # Wait for all cancellations with a timeout
            try:
                await asyncio.wait_for(
                    asyncio.gather(*cancel_tasks, return_exceptions=True),
                    timeout=10.0,
                )
            except TimeoutError:
                logger.warning(
                    "Timed out waiting for %d repo bots to cancel",
                    len(cancel_tasks),
                )

    async def _publish_health_loop(self, interval: float = 60.0) -> None:
        """Periodically publish aggregate multirepo status.

        Args:
            interval: Seconds between status publications.
        """
        try:
            while self._state == AppState.RUNNING:
                await asyncio.sleep(interval)
                if self._state == AppState.RUNNING:
                    self._publish_multirepo_status()
        except asyncio.CancelledError:
            pass

    def _publish_multirepo_status(self) -> None:
        """Publish aggregate status of all monitored repos."""
        repo_statuses = {name: state.to_dict() for name, state in self._repo_states.items()}
        total = len(self._repo_states)
        running = sum(1 for s in self._repo_states.values() if s.status == "running")
        completed = sum(1 for s in self._repo_states.values() if s.status == "completed")
        failed = sum(1 for s in self._repo_states.values() if s.status == "failed")

        self._publish_event(
            EventTypes.GIT_MULTIREPO_STATUS,
            {
                "total_repos": total,
                "running": running,
                "completed": completed,
                "failed": failed,
                "repos": repo_statuses,
            },
        )
