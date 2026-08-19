"""Tests for the CICDPipeline — CI/CD pipeline that auto-deploys approved reviews.

Covers:
- CICDPipelineConfig parsing (from_params with various formats)
- PipelineStage dataclass
- Review evaluation logic (success, branch filter, quality check, rate limit)
- Pipeline execution (stages, stage commands, dry_run)
- Event publishing (pipeline life cycle events)
- Edge cases: missing params, cancellation, errors
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any

import pytest

from aios.apps.cicd_pipeline import (
    CICDPipeline,
    CICDPipelineConfig,
    PipelineStage,
)
from aios.ceo.orchestrator import AICEO
from aios.events.bus import EventBus
from aios.events.event import EventTypes

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ceo() -> AICEO:
    """A bare AI CEO for app integration testing."""
    return AICEO()


@pytest.fixture
def event_bus() -> EventBus:
    """An in-memory event bus for capturing published events."""
    return EventBus()


@pytest.fixture
def pipeline(ceo: AICEO, event_bus: EventBus) -> CICDPipeline:
    """A CICDPipeline instance."""
    return CICDPipeline(ceo=ceo, event_bus=event_bus)


# ---------------------------------------------------------------------------
# PipelineStage
# ---------------------------------------------------------------------------


class TestPipelineStage:
    """Tests for the PipelineStage dataclass."""

    def test_default_values(self) -> None:
        """PipelineStage has sensible defaults."""
        stage = PipelineStage(name="build", command="make build")
        assert stage.name == "build"
        assert stage.command == "make build"
        assert stage.timeout == 120

    def test_custom_timeout(self) -> None:
        """PipelineStage accepts custom timeout."""
        stage = PipelineStage(name="deploy", command="./deploy.sh", timeout=300)
        assert stage.timeout == 300


# ---------------------------------------------------------------------------
# CICDPipelineConfig
# ---------------------------------------------------------------------------


class TestCICDPipelineConfig:
    """Tests for the CICDPipeline configuration parsing."""

    def test_default_values(self) -> None:
        """Default config has reasonable defaults."""
        config = CICDPipelineConfig()
        assert config.repo_path == ""
        assert config.target_branches == ["main", "staging"]
        assert config.min_quality == "MEDIUM"
        assert config.deploy_interval == 300
        assert config.dry_run is False

    def test_from_params_basic(self) -> None:
        """from_params parses basic fields."""
        config = CICDPipelineConfig.from_params(
            {
                "repo_path": "/home/user/project",
                "target_branches": ["main", "develop"],
                "min_quality": "HIGH",
                "deploy_interval": 600,
                "dry_run": True,
            }
        )
        assert config.repo_path == "/home/user/project"
        assert config.target_branches == ["main", "develop"]
        assert config.min_quality == "HIGH"
        assert config.deploy_interval == 600
        assert config.dry_run is True

    def test_from_params_stages_strings(self) -> None:
        """from_params parses stages as string commands."""
        config = CICDPipelineConfig.from_params(
            {
                "repo_path": "/repo",
                "stages": {
                    "build": "make build",
                    "test": "npm test",
                    "deploy": "./deploy.sh",
                },
            }
        )
        stages = config.get_stages()
        assert len(stages) == 3
        assert stages[0].name == "build"
        assert stages[0].command == "make build"
        assert stages[1].name == "test"
        assert stages[1].command == "npm test"
        assert stages[2].name == "deploy"
        assert stages[2].command == "./deploy.sh"

    def test_from_params_stages_dicts(self) -> None:
        """from_params parses stages as dict with timeout."""
        config = CICDPipelineConfig.from_params(
            {
                "repo_path": "/repo",
                "stages": {
                    "deploy": {
                        "name": "Deploy to Production",
                        "command": "./deploy.sh --env prod",
                        "timeout": 600,
                    },
                },
            }
        )
        stages = config.get_stages()
        assert len(stages) == 1
        assert stages[0].name == "Deploy to Production"
        assert stages[0].command == "./deploy.sh --env prod"
        assert stages[0].timeout == 600

    def test_default_stages(self) -> None:
        """Default stages returned when none configured."""
        config = CICDPipelineConfig(repo_path="/repo")
        stages = config.get_stages()
        assert len(stages) == 4
        assert stages[0].name == "checkout"
        assert stages[1].name == "build"
        assert stages[2].name == "test"
        assert stages[3].name == "deploy"

    def test_empty_stages_dict(self) -> None:
        """Empty stages dict returns default stages."""
        config = CICDPipelineConfig.from_params(
            {
                "repo_path": "/repo",
                "stages": {},
            }
        )
        stages = config.get_stages()
        assert len(stages) == 4  # Defaults


# ---------------------------------------------------------------------------
# CICDPipeline — App Metadata & Creation
# ---------------------------------------------------------------------------


class TestCICDPipelineApp:
    """Tests for the CICDPipeline app configuration."""

    def test_config_metadata(self, pipeline: CICDPipeline) -> None:
        """App config has correct name and tags."""
        cfg = pipeline.config
        assert "CI/CD" in cfg.name
        assert "ci-cd" in cfg.tags
        assert "deployment" in cfg.tags
        assert "automation" in cfg.tags
        assert cfg.timeout_seconds == 0  # Continuous operation

    def test_bot_config_defaults(self, pipeline: CICDPipeline) -> None:
        """Bot-specific config defaults before run()."""
        cfg = pipeline.bot_config
        assert isinstance(cfg, CICDPipelineConfig)
        assert cfg.deploy_interval == 300

    def test_get_status_before_run(self, pipeline: CICDPipeline) -> None:
        """get_status returns default values before run()."""
        status = pipeline.get_status()
        assert status["running"] is False
        assert status["deploy_count"] == 0
        assert status["skip_count"] == 0
        assert status["failed_count"] == 0


# ---------------------------------------------------------------------------
# CICDPipeline — Run Validation
# ---------------------------------------------------------------------------


class TestCICDPipelineRun:
    """Tests for the CICDPipeline.run() method."""

    @pytest.mark.asyncio
    async def test_run_requires_repo_path(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() returns error when no repo_path specified."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        result = await p.run({})
        assert result.success is False
        assert "repo_path" in (result.error or "").lower()

    @pytest.mark.asyncio
    async def test_run_repo_not_found(self, ceo: AICEO, event_bus: EventBus) -> None:
        """run() returns error for non-existent repo path."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        result = await p.run(
            {
                "repo_path": "/nonexistent/path",
                "dry_run": True,
            }
        )
        assert result.success is False
        assert "does not exist" in (result.error or "")

    @pytest.mark.asyncio
    async def test_run_subscribes_to_events(self, event_bus: EventBus, ceo: AICEO) -> None:
        """run() subscribes to git.review.result events."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)

        with tempfile.TemporaryDirectory() as tmp:
            run_task = asyncio.create_task(
                p.run(
                    {
                        "repo_path": str(Path(tmp).resolve()),
                        "dry_run": True,
                    }
                )
            )

            await asyncio.sleep(0.3)

            # Should be subscribed to git.review.result
            # (EventBus stores subscribers internally)
            assert event_bus.subscriber_count >= 1

            run_task.cancel()
            try:
                await run_task
            except asyncio.CancelledError:
                pass

    @pytest.mark.asyncio
    async def test_run_cancels_gracefully(self, event_bus: EventBus, ceo: AICEO) -> None:
        """run() handles cancellation gracefully."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)

        with tempfile.TemporaryDirectory() as tmp:
            run_task = asyncio.create_task(
                p.run(
                    {
                        "repo_path": str(Path(tmp).resolve()),
                        "dry_run": True,
                    }
                )
            )

            await asyncio.sleep(0.3)
            run_task.cancel()

            try:
                result = await asyncio.wait_for(run_task, timeout=3.0)
                assert result is not None
            except asyncio.CancelledError:
                pass


# ---------------------------------------------------------------------------
# CICDPipeline — Review Evaluation
# ---------------------------------------------------------------------------


class TestEvaluateReview:
    """Tests for the _evaluate_review method."""

    @pytest.mark.asyncio
    async def test_skips_failed_review(self, pipeline: CICDPipeline) -> None:
        """Non-passing reviews are skipped."""
        await pipeline._evaluate_review(
            {
                "success": False,
                "branch": "main",
                "commit_sha": "abc123",
                "commit_message": "Bad commit",
                "quality": "MEDIUM",
            }
        )
        assert pipeline._skip_count == 1

    @pytest.mark.asyncio
    async def test_skips_unwatched_branch(self, pipeline: CICDPipeline) -> None:
        """Reviews for non-target branches are skipped."""
        await pipeline._evaluate_review(
            {
                "success": True,
                "branch": "feature-x",
                "commit_sha": "abc123",
                "quality": "HIGH",
            }
        )
        assert pipeline._skip_count == 1

    @pytest.mark.asyncio
    async def test_skips_low_quality(self, pipeline: CICDPipeline) -> None:
        """Reviews below min_quality are skipped."""
        pipeline._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            min_quality="HIGH",
        )
        await pipeline._evaluate_review(
            {
                "success": True,
                "branch": "main",
                "commit_sha": "abc123",
                "quality": "MEDIUM",
            }
        )
        assert pipeline._skip_count == 1

    @pytest.mark.asyncio
    async def test_accepts_sufficient_quality(self, pipeline: CICDPipeline) -> None:
        """Reviews meeting quality threshold trigger pipeline."""
        pipeline._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            min_quality="MEDIUM",
            dry_run=True,
        )
        await pipeline._evaluate_review(
            {
                "success": True,
                "branch": "main",
                "commit_sha": "abc123def",
                "commit_message": "Great fix",
                "quality": "HIGH",
            }
        )
        # Should have triggered a pipeline
        assert pipeline._deploy_count == 1

    @pytest.mark.asyncio
    async def test_skips_during_running_pipeline(self, pipeline: CICDPipeline) -> None:
        """Reviews are skipped when pipeline is already running."""
        pipeline._is_running_pipeline = True
        await pipeline._evaluate_review(
            {
                "success": True,
                "branch": "main",
                "commit_sha": "abc123",
                "quality": "HIGH",
            }
        )
        assert pipeline._skip_count == 1

    @pytest.mark.asyncio
    async def test_rate_limiting(self, pipeline: CICDPipeline) -> None:
        """Reviews are rate-limited by deploy_interval."""
        pipeline._last_deploy_time = __import__("time").time()  # Just now
        pipeline._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            deploy_interval=3600,  # 1 hour
            dry_run=True,
        )

        await pipeline._evaluate_review(
            {
                "success": True,
                "branch": "main",
                "commit_sha": "abc123",
                "quality": "HIGH",
            }
        )
        assert pipeline._skip_count == 1

    @pytest.mark.asyncio
    async def test_publishes_skipped_event(self, event_bus: EventBus, ceo: AICEO) -> None:
        """Skipped reviews publish PIPELINE_SKIPPED event.

        Uses publish_sync to avoid async event delivery timing issues.
        """
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        captured: list[str] = []

        def capture(event: Any) -> None:
            if hasattr(event, "type"):
                captured.append(event.type)

        event_bus.subscribe("pipeline.*", capture)

        await p._evaluate_review(
            {
                "success": False,
                "branch": "main",
                "commit_sha": "abc123",
            }
        )

        # Yield control to let async event delivery complete
        await asyncio.sleep(0.02)
        assert EventTypes.PIPELINE_SKIPPED in captured


# ---------------------------------------------------------------------------
# CICDPipeline — Pipeline Execution
# ---------------------------------------------------------------------------


class TestRunPipeline:
    """Tests for the _run_pipeline method."""

    @pytest.mark.asyncio
    async def test_dry_run_succeeds(self, pipeline: CICDPipeline) -> None:
        """Dry run pipeline succeeds without executing commands."""
        pipeline._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            dry_run=True,
        )
        await pipeline._run_pipeline(
            sha="abc1234",
            branch="main",
            commit_message="Test deploy",
        )
        assert pipeline._deploy_count == 1

    @pytest.mark.asyncio
    async def test_dry_run_with_custom_stages(self, pipeline: CICDPipeline) -> None:
        """Dry run with custom stages succeeds."""
        pipeline._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            dry_run=True,
            stages={
                "build": "npm run build",
                "deploy": "rsync -avz dist/ server:/var/www",
            },
        )
        await pipeline._run_pipeline(
            sha="abc1234",
            branch="main",
            commit_message="Custom stages",
        )
        assert pipeline._deploy_count == 1

    @pytest.mark.asyncio
    async def test_publishes_lifecycle_events(self, event_bus: EventBus, ceo: AICEO) -> None:
        """Pipeline publishes start/completed events."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        captured: list[str] = []

        def capture(event: Any) -> None:
            if hasattr(event, "type"):
                captured.append(event.type)

        event_bus.subscribe("pipeline.*", capture)

        p._bot_config = CICDPipelineConfig(repo_path="/tmp", dry_run=True)
        await p._run_pipeline(
            sha="abc1234",
            branch="main",
            commit_message="Test pipeline",
        )

        # Yield control to let async event delivery complete
        await asyncio.sleep(0.02)
        assert EventTypes.PIPELINE_STARTED in captured, f"Got events: {captured}"
        assert EventTypes.PIPELINE_STAGE_STARTED in captured, f"Got events: {captured}"
        assert EventTypes.PIPELINE_STAGE_COMPLETED in captured, f"Got events: {captured}"
        assert EventTypes.PIPELINE_COMPLETED in captured, f"Got events: {captured}"

    @pytest.mark.asyncio
    async def test_publishes_failed_event(self, event_bus: EventBus, ceo: AICEO) -> None:
        """Pipeline publishes PIPELINE_FAILED when stage fails."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        captured: list[str] = []

        def capture(event: Any) -> None:
            if hasattr(event, "type"):
                captured.append(event.type)

        event_bus.subscribe("pipeline.*", capture)

        # Set up a pipeline with a stage command that will fail
        p._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            dry_run=False,
            stages={
                "fail": "exit 1",  # This command will fail
            },
        )
        await p._run_pipeline(
            sha="abc1234",
            branch="main",
            commit_message="Fail test",
        )

        # Yield control to let async event delivery complete
        await asyncio.sleep(0.02)
        assert EventTypes.PIPELINE_STARTED in captured, f"Got events: {captured}"
        assert EventTypes.PIPELINE_STAGE_STARTED in captured, f"Got events: {captured}"
        assert EventTypes.PIPELINE_STAGE_FAILED in captured, f"Got events: {captured}"
        assert EventTypes.PIPELINE_FAILED in captured, f"Got events: {captured}"
        assert p._failed_count == 1


# ---------------------------------------------------------------------------
# CICDPipeline — Stage Execution
# ---------------------------------------------------------------------------


class TestExecuteStage:
    """Tests for the _execute_stage method."""

    @pytest.mark.asyncio
    async def test_dry_run_returns_true(self, pipeline: CICDPipeline) -> None:
        """Dry run returns success without running anything."""
        pipeline._bot_config.dry_run = True
        success, output = await pipeline._execute_stage(
            PipelineStage(name="build", command="make build"),
            sha="abc1234",
            branch="main",
        )
        assert success is True
        assert "DRY RUN" in output

    @pytest.mark.asyncio
    async def test_command_formatting(self, pipeline: CICDPipeline) -> None:
        """Stage commands are formatted with variables."""
        pipeline._bot_config.dry_run = True
        success, output = await pipeline._execute_stage(
            PipelineStage(name="checkout", command="git checkout {sha}"),
            sha="abc1234",
            branch="main",
        )
        assert success is True

    @pytest.mark.asyncio
    async def test_shell_execution_success(self, pipeline: CICDPipeline) -> None:
        """Shell command execution returns success for valid commands."""
        pipeline._bot_config.dry_run = False
        pipeline._bot_config.repo_path = "/tmp"

        success, output = await pipeline._execute_stage(
            PipelineStage(name="echo", command="echo 'hello world'"),
            sha="abc1234",
            branch="main",
        )
        assert success is True
        assert "hello world" in output

    @pytest.mark.asyncio
    async def test_shell_execution_failure(self, pipeline: CICDPipeline) -> None:
        """Shell command failure returns error."""
        pipeline._bot_config.dry_run = False
        pipeline._bot_config.repo_path = "/tmp"

        success, output = await pipeline._execute_stage(
            PipelineStage(name="fail", command="exit 42"),
            sha="abc1234",
            branch="main",
        )
        assert success is False
        assert "42" in output

    @pytest.mark.asyncio
    async def test_command_not_found(self, pipeline: CICDPipeline) -> None:
        """Missing command returns error."""
        pipeline._bot_config.dry_run = False
        pipeline._bot_config.repo_path = "/tmp"

        success, output = await pipeline._execute_stage(
            PipelineStage(name="nonexistent", command="nonexistent_command_xyz"),
            sha="abc1234",
            branch="main",
        )
        assert success is False

    @pytest.mark.asyncio
    async def test_timeout(self, pipeline: CICDPipeline) -> None:
        """Stage timeout returns error."""
        pipeline._bot_config.dry_run = False
        pipeline._bot_config.repo_path = "/tmp"

        success, output = await pipeline._execute_stage(
            PipelineStage(name="sleep", command="sleep 10", timeout=1),
            sha="abc1234",
            branch="main",
        )
        assert success is False
        assert "timed out" in output.lower()


# ---------------------------------------------------------------------------
# CICDPipeline — Event Publishing from Parent App
# ---------------------------------------------------------------------------


class TestCICDPipelineEvents:
    """Tests for CICDPipeline event publishing."""

    @pytest.mark.asyncio
    async def test_publishes_pipeline_started_event(
        self,
        event_bus: EventBus,
        ceo: AICEO,
    ) -> None:
        """Pipeline execution publishes PIPELINE_STARTED."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("pipeline.*", capture)

        p._bot_config = CICDPipelineConfig(repo_path="/tmp", dry_run=True)
        await p._run_pipeline(sha="abc1234", branch="main", commit_message="Test")

        # Yield control to let async event delivery complete
        await asyncio.sleep(0.02)
        started_events = [e for e in captured if e["type"] == EventTypes.PIPELINE_STARTED]
        assert len(started_events) >= 1
        payload = started_events[0]["payload"]
        assert payload["commit_sha"] == "abc1234"
        assert payload["branch"] == "main"
        assert "stages" in payload

    @pytest.mark.asyncio
    async def test_skipped_event_includes_reason(
        self,
        event_bus: EventBus,
        ceo: AICEO,
    ) -> None:
        """PIPELINE_SKIPPED event includes reason."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("pipeline.*", capture)

        await p._evaluate_review(
            {
                "success": False,
                "branch": "main",
                "commit_sha": "abc1234",
                "commit_message": "Failed review",
            }
        )

        # Yield control to let async event delivery complete
        await asyncio.sleep(0.02)
        skipped = [e for e in captured if e["type"] == EventTypes.PIPELINE_SKIPPED]
        assert len(skipped) >= 1
        assert "reason" in skipped[0]["payload"]

    @pytest.mark.asyncio
    async def test_stage_failed_event_includes_error(
        self,
        event_bus: EventBus,
        ceo: AICEO,
    ) -> None:
        """PIPELINE_STAGE_FAILED event includes error message."""
        p = CICDPipeline(ceo=ceo, event_bus=event_bus)
        captured: list[dict[str, Any]] = []

        def capture(event: Any) -> None:
            captured.append({"type": event.type, "payload": event.payload})

        event_bus.subscribe("pipeline.*", capture)

        p._bot_config = CICDPipelineConfig(
            repo_path="/tmp",
            dry_run=False,
            stages={
                "fail": "exit 1",
            },
        )
        await p._run_pipeline(sha="abc1234", branch="main", commit_message="Fail")

        # Yield control to let async event delivery complete
        await asyncio.sleep(0.02)
        failed_stages = [e for e in captured if e["type"] == EventTypes.PIPELINE_STAGE_FAILED]
        assert len(failed_stages) >= 1
        assert "error" in failed_stages[0]["payload"]
