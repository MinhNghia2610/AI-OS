"""CodeReviewBot — Autonomous code review bot that monitors git events.

This AIOS application watches a git repository for new commits,
analyzes diffs through the AI CEO, and publishes review results
as structured events on the event bus. It runs continuously as
a CEO background task and interacts with JARVIS via events.

Architecture:
  CodeReviewBot
    ├── Polling loop (configurable interval)
    │   ├── git log → detect new commits
    │   └── git diff → extract changed lines
    ├── CEO analysis (via query_ceo)
    │   ├── Security scan (via SecurityAgent)
    │   ├── Code review (via DeveloperAgent)
    │   └── Quality check (via DevOpsAgent)
    └── Event bus publishing (also subscribes to system.heartbeat for poll triggers)

Usage in daemon IPC:
  { "command": "app_launch", "args": {
      "app": "code-review-bot",
      "params": {
        "repo_path": "/path/to/repo",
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
from aios.events.event import EventTypes

logger = logging.getLogger("aios.apps.code_review_bot")

# ── Helpers ──────────────────────────────────────────────────────────────


async def _run_git(
    args: list[str],
    cwd: str,
    timeout: int = 30,
) -> tuple[int, str, str]:
    """Run a git command and return (returncode, stdout, stderr).

    Args:
        args: Git arguments (e.g. ['log', '--oneline', '-5']).
        cwd: Working directory (the repo root).
        timeout: Command timeout in seconds.

    Returns:
        Tuple of (return_code, stdout_str, stderr_str).
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except TimeoutError:
                pass
            return -1, "", f"Git command timed out after {timeout}s"
        return (
            proc.returncode or 0,
            stdout_bytes.decode("utf-8", errors="replace"),
            stderr_bytes.decode("utf-8", errors="replace"),
        )
    except FileNotFoundError:
        return -1, "", "Git is not installed or not found in PATH"
    except Exception as e:
        return -1, "", f"Failed to run git: {e}"


def _parse_log_oneline(log_output: str) -> list[dict[str, str]]:
    """Parse 'git log --oneline --no-decorate' output.

    Each line is '<short_sha> <message>'.
    Returns list of dicts with 'sha' and 'message' keys.
    """
    commits: list[dict[str, str]] = []
    for line in log_output.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        # SHA is the first token, rest is the message
        parts = line.split(" ", 1)
        if len(parts) >= 1:
            sha = parts[0]
            message = parts[1] if len(parts) > 1 else ""
            commits.append({"sha": sha, "message": message})
    return commits


# ── Configuration ────────────────────────────────────────────────────────


@dataclass
class CodeReviewBotConfig:
    """Configuration for the CodeReviewBot monitoring process.

    Attributes:
        repo_path: Absolute path to the git repository to monitor.
        branch: Branch name to watch for new commits.
        poll_interval_seconds: Seconds between polling cycles.
        max_diff_lines: Maximum diff lines to send to the CEO for analysis.
            Longer diffs are truncated. Set to 0 for no limit.
        enabled_checks: List of checks to run. Options:
            'security', 'style', 'quality', 'complexity'.
            Empty list means all checks are enabled.
        notify_on_every_commit: If True, review each commit individually.
            If False, batch all new commits into one review.
        subscribe_to_heartbeat: If True, subscribe to system heartbeat events
            as an additional trigger for polling.
    """

    repo_path: str = ""
    branch: str = "main"
    poll_interval_seconds: int = 120
    max_diff_lines: int = 500
    enabled_checks: list[str] = field(default_factory=list)
    notify_on_every_commit: bool = False
    subscribe_to_heartbeat: bool = True


# ── CodeReviewBot App ────────────────────────────────────────────────────


class CodeReviewBot(AIOSApp):
    """Autonomous code review bot for AIOS.

    Monitors a git repository for new commits, analyzes diffs
    using the AI CEO's agents, and publishes review results as
    structured events on the event bus. Designed for continuous
    operation as a CEO background task.

    The bot subscribes to system.heartbeat events as an additional
    trigger for polling, making it a true event-bus citizen in
    addition to its own timer-based polling.

    Events published:
        git.commit.detected  — A new commit was found
        git.diff.analyzed     — A diff was extracted and sent for analysis
        git.review.result    — CEO review analysis is ready
        git.poll.started     — Polling cycle started
        git.poll.completed   — Polling cycle finished
        git.error            — An error occurred during monitoring

    Events subscribed:
        system.heartbeat     — Triggers an early poll (configurable)
    """

    @property
    def config(self) -> AppConfig:
        return AppConfig(
            app_id=f"code-review-bot-{id(self)}",
            name="Code Review Bot",
            version="1.0.0",
            description="Autonomous code review using AI CEO analysis",
            tags=["development", "code-review", "git", "automation"],
            timeout_seconds=0,  # Runs until cancelled
        )

    def __init__(
        self,
        ceo: Any,
        event_bus: Any | None = None,
        app_config: AppConfig | None = None,
    ) -> None:
        super().__init__(ceo, event_bus, app_config)
        self._bot_config = CodeReviewBotConfig()
        self._last_known_sha: str | None = None
        self._poll_task: asyncio.Task[None] | None = None
        self._review_count: int = 0
        self._heartbeat_trigger: asyncio.Event = asyncio.Event()
        self._poll_lock = asyncio.Lock()

    @property
    def bot_config(self) -> CodeReviewBotConfig:
        """Get the current bot configuration (merged with params)."""
        return self._bot_config

    # ── Lifecycle ────────────────────────────────────────────────────────

    async def run(self, params: dict[str, Any]) -> AppResult:
        """Run the code review bot monitoring loop.

        Args:
            params: Expected keys:
                - repo_path (required): Absolute path to git repository.
                - branch: Branch to monitor (default: main).
                - poll_interval_seconds: Polling interval (default: 120).
                - max_diff_lines: Max diff lines to analyze (default: 500).
                - enabled_checks: List of check types (default: all).
                - notify_on_every_commit: Review each commit individually.

        Returns:
            AppResult with summary of reviews performed.
        """
        # Resolve configuration
        self._bot_config = CodeReviewBotConfig(
            repo_path=params.get("repo_path", ""),
            branch=params.get("branch", "main"),
            poll_interval_seconds=params.get("poll_interval_seconds", 120),
            max_diff_lines=params.get("max_diff_lines", 500),
            enabled_checks=params.get("enabled_checks", []),
            notify_on_every_commit=params.get("notify_on_every_commit", False),
            subscribe_to_heartbeat=params.get("subscribe_to_heartbeat", True),
        )

        # Validate repo path
        repo = Path(self._bot_config.repo_path).expanduser().resolve()
        git_dir = repo / ".git"
        if not repo.is_dir():
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error=f"Repository path does not exist: {repo}",
                summary="Invalid repository path",
            )
        if not git_dir.is_dir():
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error=f"Not a git repository (no .git directory): {repo}",
                summary="Not a git repository",
            )

        logger.info(
            "CodeReviewBot monitoring %s [branch=%s, interval=%ds]",
            repo,
            self._bot_config.branch,
            self._bot_config.poll_interval_seconds,
        )

        # Discover the latest commit on the target branch
        rc, stdout, stderr = await _run_git(
            ["log", self._bot_config.branch, "--oneline", "--no-decorate", "-1"],
            cwd=str(repo),
        )
        if rc != 0:
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error=f"Failed to read git log: {stderr}",
                summary="Git repository error",
            )
        commits = _parse_log_oneline(stdout)
        if commits:
            self._last_known_sha = commits[0]["sha"]
            logger.info("Starting from commit %s: %s", self._last_known_sha, commits[0]["message"])
        else:
            logger.warning("No commits found on branch '%s'", self._bot_config.branch)

        # Subscribe to heartbeat events as an additional poll trigger
        heartbeat_unsub: Any = None
        if self._bot_config.subscribe_to_heartbeat and self._event_bus is not None:

            def on_heartbeat(_event: Any) -> None:
                """Wake the polling loop on heartbeat."""
                self._heartbeat_trigger.set()

            self._event_bus.subscribe(EventTypes.SYSTEM_HEARTBEAT, on_heartbeat)

            def heartbeat_unsub() -> None:
                if self._event_bus is not None:
                    self._event_bus.unsubscribe(EventTypes.SYSTEM_HEARTBEAT, on_heartbeat)

            logger.debug("Subscribed to %s events", EventTypes.SYSTEM_HEARTBEAT)

        # Enter the monitoring loop
        self._state = AppState.RUNNING
        self._start_time = time_module.time()
        review_summaries: list[str] = []

        try:
            while self._state == AppState.RUNNING:
                await self._poll_once(str(repo), review_summaries)

                # Wait for either the timer or a heartbeat trigger
                try:
                    await asyncio.wait_for(
                        self._wait_for_trigger(),
                        timeout=self._bot_config.poll_interval_seconds,
                    )
                except TimeoutError:
                    pass  # Timer expired — normal poll cycle

        except asyncio.CancelledError:
            logger.info("CodeReviewBot cancelled")
            self._state = AppState.CANCELLED
        except Exception as e:
            logger.exception("CodeReviewBot error: %s", e)
            self._publish_event(
                EventTypes.GIT_ERROR,
                {
                    "error": str(e),
                },
            )
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error=str(e),
                summary=f"CodeReviewBot failed: {e}",
            )
        finally:
            # Clean up heartbeat subscription
            if heartbeat_unsub is not None:
                try:
                    heartbeat_unsub()
                except Exception:
                    pass

        duration_ms = (time_module.time() - self._start_time) * 1000
        return AppResult(
            app_id=self._config.app_id,
            success=True,
            summary=f"CodeReviewBot completed {self._review_count} reviews",
            output={
                "review_count": self._review_count,
                "reviews": review_summaries,
            },
            duration_ms=duration_ms,
        )

    async def _wait_for_trigger(self) -> None:
        """Wait for a heartbeat trigger event.

        If a heartbeat arrives, the Event is cleared and we return
        so the next poll cycle starts early.
        """
        await self._heartbeat_trigger.wait()
        self._heartbeat_trigger.clear()

    # ── Core Logic ───────────────────────────────────────────────────────

    async def _poll_once(
        self,
        repo_path: str,
        review_summaries: list[str],
    ) -> None:
        """Execute one polling cycle.

        Checks for new commits on the target branch. If found,
        extracts diffs and submits them to the CEO for review.
        Uses a lock to prevent concurrent polls.

        Args:
            repo_path: Resolved git repository path.
            review_summaries: Running list of review summaries.
        """
        # Prevent overlapping polls (e.g., heartbeat + timer firing together)
        if self._poll_lock.locked():
            logger.debug("Poll already in progress — skipping")
            return

        async with self._poll_lock:
            self._publish_event(
                EventTypes.GIT_POLL_STARTED,
                {
                    "repo": repo_path,
                    "branch": self._bot_config.branch,
                },
            )
            logger.debug("Polling %s [branch=%s]", repo_path, self._bot_config.branch)
            ts = time_module.time()

            try:
                # Get the latest commits on the target branch
                rc, stdout, stderr = await _run_git(
                    ["log", self._bot_config.branch, "--oneline", "--no-decorate", "-10"],
                    cwd=repo_path,
                )
                if rc != 0:
                    logger.warning("Git log failed: %s", stderr)
                    self._publish_event(
                        EventTypes.GIT_ERROR,
                        {
                            "error": f"git log failed: {stderr}",
                        },
                    )
                    return

                commits = _parse_log_oneline(stdout)
                if not commits:
                    logger.debug("No commits found on branch '%s'", self._bot_config.branch)
                    return

                latest_sha = commits[0]["sha"]

                # Check if there are new commits
                if self._last_known_sha is None:
                    self._last_known_sha = latest_sha
                    logger.info("Initial commit recorded: %s", latest_sha)
                    self._publish_event(
                        EventTypes.GIT_COMMIT_DETECTED,
                        {
                            "sha": latest_sha,
                            "message": commits[0]["message"],
                            "branch": self._bot_config.branch,
                            "initial": True,
                        },
                    )
                    return

                if latest_sha == self._last_known_sha:
                    logger.debug("No new commits since %s", self._last_known_sha[:12])
                    return

                # New commits detected!
                logger.info(
                    "New commits detected: %s → %s (branch=%s)",
                    self._last_known_sha[:12],
                    latest_sha[:12],
                    self._bot_config.branch,
                )

                new_commits = self._get_new_commits(commits, self._last_known_sha)

                # Publish commit detected event
                self._publish_event(
                    EventTypes.GIT_COMMIT_DETECTED,
                    {
                        "sha": latest_sha,
                        "message": commits[0]["message"],
                        "branch": self._bot_config.branch,
                        "since": self._last_known_sha,
                        "new_commits": len(new_commits),
                    },
                )

                # Handle individual-commit vs batched review
                if self._bot_config.notify_on_every_commit and len(new_commits) > 1:
                    # Review each new commit individually
                    for i, new_sha in enumerate(new_commits):
                        diff_text = await self._get_commit_diff(
                            repo_path, new_sha, new_sha == new_commits[0]
                        )
                        if diff_text is None:
                            continue

                        review = await self._analyze_diff(
                            diff_text,
                            new_sha,
                            next(
                                (c["message"] for c in commits if c["sha"] == new_sha),
                                "Commit",
                            ),
                        )
                        self._review_count += 1
                        review_summaries.append(
                            f"[{new_sha[:8]}] {commits[0]['message'][:60]} — "
                            f"{'PASS' if review.get('success', False) else 'ISSUES'}"
                        )

                    self._last_known_sha = latest_sha
                else:
                    # Batch all new commits into one diff
                    await self._review_batch_diff(
                        repo_path, commits, new_commits, latest_sha, review_summaries
                    )

            except Exception as e:
                logger.exception("Poll cycle error: %s", e)
                self._publish_event(
                    EventTypes.GIT_ERROR,
                    {
                        "error": f"Poll error: {e}",
                    },
                )

            finally:
                elapsed = time_module.time() - ts
                self._publish_event(
                    EventTypes.GIT_POLL_COMPLETED,
                    {
                        "repo": repo_path,
                        "branch": self._bot_config.branch,
                        "duration_ms": round(elapsed * 1000, 1),
                    },
                )

    def _get_new_commits(
        self,
        commits: list[dict[str, str]],
        last_known_sha: str,
    ) -> list[str]:
        """Get SHAs of new commits not yet reviewed.

        Scans the commit list until it finds the last known SHA.
        Everything before it is new.

        Args:
            commits: Parsed commit list (newest first).
            last_known_sha: The SHA we last reviewed.

        Returns:
            List of new commit SHAs (newest first).
        """
        new_shas: list[str] = []
        for c in commits:
            if c["sha"] == last_known_sha:
                break
            new_shas.append(c["sha"])
        return new_shas

    async def _get_commit_diff(
        self,
        repo_path: str,
        sha: str,
        is_first: bool,
    ) -> str | None:
        """Get the diff for a single commit.

        Args:
            repo_path: Git repository path.
            sha: Commit SHA to diff.
            is_first: If True, diff against parent. Otherwise, the
                parent-based diff is always used.

        Returns:
            Diff text, or None if the diff failed.
        """
        rc, diff_stdout, diff_stderr = await _run_git(
            ["diff", f"{sha}^..{sha}", "--unified=3"],
            cwd=repo_path,
        )
        if rc != 0:
            logger.warning("Git diff for %s failed: %s", sha[:12], diff_stderr)
            return None
        return self._truncate_diff(diff_stdout)

    async def _review_batch_diff(
        self,
        repo_path: str,
        commits: list[dict[str, str]],
        new_shas: list[str],
        latest_sha: str,
        review_summaries: list[str],
    ) -> None:
        """Review all new commits as a single batched diff."""
        rc, diff_stdout, diff_stderr = await _run_git(
            ["diff", f"{self._last_known_sha}..{latest_sha}", "--unified=3"],
            cwd=repo_path,
        )
        if rc != 0:
            logger.warning("Git diff failed: %s", diff_stderr)
            self._publish_event(
                EventTypes.GIT_ERROR,
                {
                    "error": f"git diff failed: {diff_stderr}",
                },
            )
            return

        diff_text = self._truncate_diff(diff_stdout)
        if not diff_text.strip():
            logger.info("Empty diff — likely a merge commit or non-code change")
            self._last_known_sha = latest_sha
            return

        # Publish diff analyzed event
        self._publish_event(
            EventTypes.GIT_DIFF_ANALYZED,
            {
                "sha": latest_sha,
                "since": self._last_known_sha,
                "diff_size": len(diff_text),
                "diff_lines": len(diff_text.split("\n")),
            },
        )

        review = await self._analyze_diff(diff_text, latest_sha, commits[0]["message"])
        self._review_count += 1
        review_summaries.append(
            f"[{latest_sha[:8]}] {commits[0]['message'][:60]} — "
            f"{'PASS' if review.get('success', False) else 'ISSUES'}: "
            f"{review.get('summary', '')[:100]}"
        )
        self._last_known_sha = latest_sha

    def _truncate_diff(self, diff_text: str) -> str:
        """Truncate a diff to the configured maximum line count."""
        if self._bot_config.max_diff_lines <= 0:
            return diff_text
        lines = diff_text.split("\n")
        if len(lines) <= self._bot_config.max_diff_lines:
            return diff_text
        truncated = "\n".join(lines[: self._bot_config.max_diff_lines])
        truncated += (
            f"\n\n... (truncated from {len(lines)} lines to {self._bot_config.max_diff_lines})"
        )
        return truncated

    async def _analyze_diff(
        self,
        diff_text: str,
        commit_sha: str,
        commit_message: str,
    ) -> dict[str, Any]:
        """Analyze a code diff using the AI CEO.

        Submits the diff to the CEO's agents for a comprehensive review
        focusing on bugs, security, style, and improvements.

        Args:
            diff_text: The unified diff output.
            commit_sha: Full SHA of the commit.
            commit_message: The commit message.

        Returns:
            Dict from the CEO response with success, summary, and task_results.
        """
        checks_description = ""
        if self._bot_config.enabled_checks:
            checks_description = (
                f"Focus on these checks: {', '.join(self._bot_config.enabled_checks)}."
            )

        request = (
            f"Review the following code diff from commit {commit_sha[:12]}:\n"
            f"Commit message: {commit_message}\n"
            f"Branch: {self._bot_config.branch}\n\n"
            f"{checks_description}\n"
            f"Analyze this diff for:\n"
            f"1. Bugs or logic errors\n"
            f"2. Security vulnerabilities\n"
            f"3. Code style and maintainability issues\n"
            f"4. Performance concerns\n"
            f"5. Potential improvements or best practices\n\n"
            f"```diff\n{diff_text}\n```\n\n"
            f"Provide a structured review with specific line references "
            f"where applicable. Rate the overall quality as HIGH, MEDIUM, or LOW."
        )

        logger.info(
            "Submitting diff for CEO analysis (commit=%s, diff=%d chars)",
            commit_sha[:12],
            len(diff_text),
        )
        result = await self.query_ceo(request)

        # Publish the review result event
        self._publish_event(
            EventTypes.GIT_REVIEW_RESULT,
            {
                "commit_sha": commit_sha,
                "commit_message": commit_message[:120],
                "branch": self._bot_config.branch,
                "success": result.get("success", False),
                "quality": result.get("summary", "")[:200],
                "issues_found": len(result.get("task_results", [])),
                "full_result": {
                    "summary": result.get("summary", ""),
                    "task_count": result.get("task_count", 0),
                    "completed_count": result.get("completed_count", 0),
                    "failed_count": result.get("failed_count", 0),
                    "agents_used": result.get("agents_used", []),
                },
            },
        )

        return result
