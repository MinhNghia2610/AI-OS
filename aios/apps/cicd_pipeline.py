"""CICDPipeline — CI/CD pipeline that auto-deploys code review approved changes.

This AIOS application listens to `git.review.result` events from the
event bus. When a review passes (`success == True`) for a watched branch,
it triggers a multi-stage deployment pipeline: checkout, build, test,
and deploy.

Each stage runs a configurable shell command. Pipeline lifecycle events
are published for observability and dashboard integration.

Architecture:
  CICDPipeline
    ├── Subscribes to: git.review.result
    ├── Each passing review → triggers pipeline
    │   ├── Stage 1: checkout (git checkout <sha>)
    │   ├── Stage 2: build   (e.g. make build)
    │   ├── Stage 3: test    (e.g. make test)
    │   └── Stage 4: deploy  (e.g. ./deploy.sh)
    └── Publishes: pipeline.started, .completed, .failed, .skipped
                   pipeline.stage.started, .completed, .failed

Usage in daemon IPC:
  { "command": "app_launch", "args": {
      "app": "cicd-pipeline",
      "params": {
        "repo_path": "/path/to/repo",
        "target_branches": ["main", "staging"],
        "stages": {
          "build": "make build",
          "test": "make test",
          "deploy": "./deploy.sh --env production"
        },
        "min_quality": "MEDIUM"
      }
    }
  }
"""

from __future__ import annotations

import asyncio
import logging
import time as time_module
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aios.apps.base import AIOSApp, AppConfig, AppResult, AppState
from aios.events.event import EventTypes

logger = logging.getLogger("aios.apps.cicd_pipeline")


# ── Configuration ────────────────────────────────────────────────────────


@dataclass
class PipelineStage:
    """A single stage in the deployment pipeline.

    Attributes:
        name: Human-readable stage name.
        command: Shell command to execute.
        timeout: Maximum execution time in seconds.
    """

    name: str
    command: str
    timeout: int = 120


@dataclass
class CICDPipelineConfig:
    """Configuration for the CICDPipeline.

    Attributes:
        repo_path: Absolute path to the git repository to deploy from.
        target_branches: List of branch names that trigger auto-deploy.
        stages: Ordered dict of stage name -> shell command or PipelineStage.
            Common stages: checkout, build, test, deploy.
        min_quality: Minimum review quality to trigger deploy.
            One of: 'LOW', 'MEDIUM', 'HIGH'. 'LOW' means any passing review.
        deploy_interval: Minimum seconds between deploys (rate limiting).
        run_on_start: If True, run an initial deploy on startup.
        dry_run: If True, log commands but don't execute them.
    """

    repo_path: str = ""
    target_branches: list[str] = field(default_factory=lambda: ["main", "staging"])
    stages: dict[str, PipelineStage | str] = field(default_factory=dict)
    min_quality: str = "MEDIUM"
    deploy_interval: int = 300  # 5 minutes between deploys
    run_on_start: bool = False
    dry_run: bool = False

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> CICDPipelineConfig:
        """Create config from app params.

        The 'stages' param can be:
        - A dict[str, str] mapping stage names to shell commands
        - A dict[str, dict] mapping stage names to PipelineStage dicts

        Default stages are provided if none are specified:
          build:  "make build" or "npm run build"
          test:   "make test"  or "npm test"
          deploy: "./deploy.sh"
        """
        repo_path = params.get("repo_path", "")

        # Parse stages
        stages_raw = params.get("stages", {})
        stages: dict[str, PipelineStage | str] = {}
        if stages_raw:
            for name, value in stages_raw.items():
                if isinstance(value, dict):
                    stages[name] = PipelineStage(
                        name=value.get("name", name),
                        command=value.get("command", ""),
                        timeout=value.get("timeout", 120),
                    )
                else:
                    stages[name] = PipelineStage(
                        name=name,
                        command=str(value),
                        timeout=120,
                    )

        return cls(
            repo_path=repo_path,
            target_branches=params.get("target_branches", ["main", "staging"]),
            stages=stages,
            min_quality=params.get("min_quality", "MEDIUM"),
            deploy_interval=params.get("deploy_interval", 300),
            run_on_start=params.get("run_on_start", False),
            dry_run=params.get("dry_run", False),
        )

    def get_stages(self) -> list[PipelineStage]:
        """Get the ordered list of pipeline stages.

        If no stages were configured, returns sensible defaults
        based on common project conventions.
        """
        if self.stages:
            return [
                s
                if isinstance(s, PipelineStage)
                else PipelineStage(
                    name=k,
                    command=s,
                    timeout=120,
                )
                for k, s in self.stages.items()
            ]
        # Default stages
        return [
            PipelineStage(name="checkout", command="git checkout {sha}", timeout=30),
            PipelineStage(name="build", command="make build", timeout=300),
            PipelineStage(name="test", command="make test", timeout=300),
            PipelineStage(name="deploy", command="./deploy.sh", timeout=120),
        ]


# ── CICDPipeline App ────────────────────────────────────────────────────


class CICDPipeline(AIOSApp):
    """CI/CD pipeline that auto-deploys code review approved changes.

    Listens for `git.review.result` events on the event bus. When a
    review passes with sufficient quality on a watched branch, it
    triggers a deployment pipeline with configurable stages.

    Pipeline lifecycle events are published for real-time observability
    and can be consumed by dashboards, notification systems, or other
    AIOS components.

    Events published:
        pipeline.started            — Pipeline execution started
        pipeline.completed          — Pipeline completed successfully
        pipeline.failed             — Pipeline failed
        pipeline.skipped            — Review did not meet deploy criteria
        pipeline.stage.started      — A pipeline stage started
        pipeline.stage.completed    — A pipeline stage completed
        pipeline.stage.failed       — A pipeline stage failed

    Events subscribed:
        git.review.result           — Code review results to evaluate
    """

    @property
    def config(self) -> AppConfig:
        return AppConfig(
            app_id=f"cicd-pipeline-{id(self)}",
            name="CI/CD Pipeline",
            version="1.0.0",
            description="Auto-deploy approved code review changes",
            tags=["development", "ci-cd", "deployment", "automation"],
            timeout_seconds=0,  # Runs until cancelled
        )

    def __init__(
        self,
        ceo: Any,
        event_bus: Any | None = None,
        app_config: AppConfig | None = None,
    ) -> None:
        super().__init__(ceo, event_bus, app_config)
        self._bot_config = CICDPipelineConfig()
        self._last_deploy_time: float = 0.0
        self._deploy_count: int = 0
        self._skip_count: int = 0
        self._failed_count: int = 0
        self._is_running_pipeline: bool = False

    @property
    def bot_config(self) -> CICDPipelineConfig:
        return self._bot_config

    # ── Lifecycle ────────────────────────────────────────────────────────

    async def run(self, params: dict[str, Any]) -> AppResult:
        """Run the CI/CD pipeline listener.

        Subscribes to git.review.result events and triggers pipelines
        for approved reviews. Runs until cancelled.

        Args:
            params: Expected keys:
                - repo_path (required): Path to git repository.
                - target_branches: Branches to auto-deploy.
                - stages: Pipeline stage definitions.
                - min_quality: Minimum review quality (LOW/MEDIUM/HIGH).
                - deploy_interval: Min seconds between deploys.
                - run_on_start: Run initial deploy.
                - dry_run: Log commands without executing.

        Returns:
            AppResult with deployment summary.
        """
        self._bot_config = CICDPipelineConfig.from_params(params)

        if not self._bot_config.repo_path:
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error="No repo_path specified",
                summary="A repo_path is required for the CI/CD pipeline",
            )

        repo = Path(self._bot_config.repo_path).expanduser().resolve()
        if not repo.is_dir():
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error=f"Repository path does not exist: {repo}",
                summary="Invalid repository path",
            )

        logger.info(
            "CICDPipeline monitoring %s [branches=%s, quality=%s, dry_run=%s]",
            repo,
            ", ".join(self._bot_config.target_branches),
            self._bot_config.min_quality,
            self._bot_config.dry_run,
        )

        # Subscribe to git review result events
        unsub: Any = None
        if self._event_bus is not None:

            def on_review_result(event: Any) -> None:
                """Handle an incoming review result."""
                payload = getattr(event, "payload", {}) or {}
                # Fire-and-forget to avoid blocking the event bus
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(self._evaluate_review(payload))
                except RuntimeError:
                    pass

            self._event_bus.subscribe("git.review.result", on_review_result)

            def unsub() -> None:
                if self._event_bus is not None:
                    self._event_bus.unsubscribe("git.review.result", on_review_result)

            logger.debug("Subscribed to %s events", EventTypes.GIT_REVIEW_RESULT)

        self._state = AppState.RUNNING
        self._start_time = time_module.time()

        # Optionally run an initial deploy
        if self._bot_config.run_on_start:
            logger.info("Running initial deploy on startup")
            asyncio.create_task(
                self._run_pipeline(
                    sha="HEAD",
                    branch=self._bot_config.target_branches[0],
                    commit_message="Initial startup deploy",
                )
            )

        # Wait until cancelled
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            logger.info("CICDPipeline cancelled")
            self._state = AppState.CANCELLED
        finally:
            if unsub is not None:
                try:
                    unsub()
                except Exception:
                    pass

        duration_ms = (time_module.time() - self._start_time) * 1000
        return AppResult(
            app_id=self._config.app_id,
            success=True,
            summary=(
                f"Pipeline: {self._deploy_count} deployed, "
                f"{self._skip_count} skipped, {self._failed_count} failed"
            ),
            output={
                "deploy_count": self._deploy_count,
                "skip_count": self._skip_count,
                "failed_count": self._failed_count,
            },
            duration_ms=duration_ms,
        )

    # ── Review Evaluation ────────────────────────────────────────────────

    async def _evaluate_review(self, payload: dict[str, Any]) -> None:
        """Evaluate a review result and trigger pipeline if approved.

        Args:
            payload: The git.review.result event payload.
        """
        try:
            success = payload.get("success", False)
            branch = payload.get("branch", "")
            commit_sha = payload.get("commit_sha", "")
            commit_message = payload.get("commit_message", "")
            quality = (payload.get("quality", "") or "").upper()

            # Check: review must have passed
            if not success:
                logger.info("Skipping deploy: review did not pass (%s)", commit_sha[:8])
                self._skip_count += 1
                self._publish_event(
                    EventTypes.PIPELINE_SKIPPED,
                    {
                        "commit_sha": commit_sha,
                        "commit_message": commit_message[:80],
                        "branch": branch,
                        "reason": "Review did not pass",
                    },
                )
                return

            # Check: branch must be in target list
            if branch not in self._bot_config.target_branches:
                logger.info(
                    "Skipping deploy: branch '%s' not in targets %s",
                    branch,
                    self._bot_config.target_branches,
                )
                self._skip_count += 1
                self._publish_event(
                    EventTypes.PIPELINE_SKIPPED,
                    {
                        "commit_sha": commit_sha,
                        "commit_message": commit_message[:80],
                        "branch": branch,
                        "reason": f"Branch '{branch}' not in target list",
                    },
                )
                return

            # Check: quality must meet minimum threshold
            quality_levels = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
            min_level = quality_levels.get(self._bot_config.min_quality, 1)
            actual_level = quality_levels.get(quality, 0)
            if actual_level < min_level:
                logger.info(
                    "Skipping deploy: quality '%s' < minimum '%s'",
                    quality,
                    self._bot_config.min_quality,
                )
                self._skip_count += 1
                self._publish_event(
                    EventTypes.PIPELINE_SKIPPED,
                    {
                        "commit_sha": commit_sha,
                        "commit_message": commit_message[:80],
                        "branch": branch,
                        "reason": (
                            f"Quality '{quality}' below minimum '{self._bot_config.min_quality}'"
                        ),
                    },
                )
                return

            # Check: must not be in the middle of another pipeline
            if self._is_running_pipeline:
                logger.info("Skipping deploy: pipeline already running")
                self._skip_count += 1
                return

            # Check: rate limiting
            elapsed = time_module.time() - self._last_deploy_time
            if elapsed < self._bot_config.deploy_interval and self._last_deploy_time > 0:
                remaining = int(self._bot_config.deploy_interval - elapsed)
                logger.info("Skipping deploy: rate limited (%ds remaining)", remaining)
                self._skip_count += 1
                self._publish_event(
                    EventTypes.PIPELINE_SKIPPED,
                    {
                        "commit_sha": commit_sha,
                        "commit_message": commit_message[:80],
                        "branch": branch,
                        "reason": f"Rate limited ({remaining}s remaining)",
                    },
                )
                return

            # All checks passed — trigger pipeline!
            await self._run_pipeline(
                sha=commit_sha,
                branch=branch,
                commit_message=commit_message,
            )

        except Exception as e:
            logger.exception("Error evaluating review: %s", e)

    # ── Pipeline Execution ──────────────────────────────────────────────

    async def _run_pipeline(
        self,
        sha: str,
        branch: str,
        commit_message: str,
    ) -> None:
        """Execute the full deployment pipeline.

        Args:
            sha: Commit SHA to deploy.
            branch: Branch being deployed.
            commit_message: Commit message for logging.
        """
        self._is_running_pipeline = True
        self._last_deploy_time = time_module.time()
        pipeline_id = f"pipe-{uuid.uuid4().hex[:12]}"

        logger.info(
            "Pipeline %s starting: [%s] %s (%s)",
            pipeline_id,
            sha[:8],
            commit_message[:50],
            branch,
        )

        # Publish pipeline started
        self._publish_event(
            EventTypes.PIPELINE_STARTED,
            {
                "pipeline_id": pipeline_id,
                "commit_sha": sha,
                "commit_message": commit_message[:120],
                "branch": branch,
                "stages": [s.name for s in self._bot_config.get_stages()],
            },
        )

        stages = self._bot_config.get_stages()
        pipeline_success = True
        failed_stage: str | None = None

        for stage in stages:
            # Check for cancellation
            if self._state == AppState.CANCELLED:
                logger.info("Pipeline %s cancelled during stage '%s'", pipeline_id, stage.name)
                pipeline_success = False
                break

            # Publish stage started
            self._publish_event(
                EventTypes.PIPELINE_STAGE_STARTED,
                {
                    "pipeline_id": pipeline_id,
                    "stage": stage.name,
                    "command": stage.command,
                    "commit_sha": sha,
                    "branch": branch,
                },
            )

            logger.info("Pipeline %s stage '%s': %s", pipeline_id, stage.name, stage.command)

            # Execute the stage
            stage_success, stage_output = await self._execute_stage(
                stage,
                sha=sha,
                branch=branch,
            )

            if stage_success:
                self._publish_event(
                    EventTypes.PIPELINE_STAGE_COMPLETED,
                    {
                        "pipeline_id": pipeline_id,
                        "stage": stage.name,
                        "output": stage_output[:500] if stage_output else "",
                        "commit_sha": sha,
                        "branch": branch,
                    },
                )
                logger.info("Pipeline %s stage '%s' completed", pipeline_id, stage.name)
            else:
                self._publish_event(
                    EventTypes.PIPELINE_STAGE_FAILED,
                    {
                        "pipeline_id": pipeline_id,
                        "stage": stage.name,
                        "error": stage_output[:500] if stage_output else "Unknown error",
                        "commit_sha": sha,
                        "branch": branch,
                    },
                )
                logger.error(
                    "Pipeline %s stage '%s' failed: %s",
                    pipeline_id,
                    stage.name,
                    stage_output[:200],
                )
                pipeline_success = False
                failed_stage = stage.name
                break

        # Publish pipeline result
        if pipeline_success:
            self._deploy_count += 1
            self._publish_event(
                EventTypes.PIPELINE_COMPLETED,
                {
                    "pipeline_id": pipeline_id,
                    "commit_sha": sha,
                    "commit_message": commit_message[:120],
                    "branch": branch,
                    "stages_completed": len(stages),
                },
            )
            logger.info(
                "Pipeline %s completed successfully (%d stages)",
                pipeline_id,
                len(stages),
            )
        else:
            self._failed_count += 1
            self._publish_event(
                EventTypes.PIPELINE_FAILED,
                {
                    "pipeline_id": pipeline_id,
                    "commit_sha": sha,
                    "commit_message": commit_message[:120],
                    "branch": branch,
                    "failed_stage": failed_stage or "unknown",
                },
            )
            logger.warning(
                "Pipeline %s failed at stage '%s'",
                pipeline_id,
                failed_stage,
            )

        self._is_running_pipeline = False

    async def _execute_stage(
        self,
        stage: PipelineStage,
        sha: str,
        branch: str,
    ) -> tuple[bool, str]:
        """Execute a single pipeline stage.

        Args:
            stage: The pipeline stage to execute.
            sha: Commit SHA being deployed.
            branch: Branch being deployed.

        Returns:
            Tuple of (success, output_message).
        """
        if self._bot_config.dry_run:
            logger.info("[DRY RUN] Would execute: %s", stage.command)
            return True, "[DRY RUN] Command skipped"

        # Format the command with variables
        command = stage.command.format(
            sha=sha,
            branch=branch,
            repo_path=self._bot_config.repo_path,
        )

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self._bot_config.repo_path,
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(), timeout=stage.timeout
                )
            except TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                return False, f"Stage timed out after {stage.timeout}s"

            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")

            if proc.returncode == 0:
                return True, stdout.strip() or "Completed"
            else:
                error_msg = stderr.strip() or stdout.strip() or f"Exit code: {proc.returncode}"
                return False, error_msg

        except FileNotFoundError:
            return False, f"Command not found: {command}"
        except Exception as e:
            return False, f"Stage execution error: {e}"

    # ── IPC Commands ────────────────────────────────────────────────────

    def get_status(self) -> dict[str, Any]:
        """Get current pipeline status (for IPC queries)."""
        return {
            "running": self._is_running_pipeline,
            "deploy_count": self._deploy_count,
            "skip_count": self._skip_count,
            "failed_count": self._failed_count,
            "last_deploy_time": self._last_deploy_time,
            "state": self._state.value,
            "target_branches": self._bot_config.target_branches,
            "repo_path": self._bot_config.repo_path,
            "dry_run": self._bot_config.dry_run,
        }
