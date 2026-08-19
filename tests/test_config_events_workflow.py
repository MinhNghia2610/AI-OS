"""Tests for event and workflow config schemas."""

from __future__ import annotations

from aios.config.schema import AIOSConfig, EventBusConfig, WorkflowConfig


class TestEventBusConfig:
    def test_defaults(self) -> None:
        config = EventBusConfig()
        assert config.enabled is True
        assert config.max_history == 10000
        # db_path might be None or a string depending on default

    def test_in_config(self) -> None:
        config = AIOSConfig()
        assert config.events.enabled is True

    def test_custom(self) -> None:
        config = AIOSConfig(events={"enabled": False, "max_history": 5000})
        assert config.events.enabled is False
        assert config.events.max_history == 5000


class TestWorkflowConfig:
    def test_defaults(self) -> None:
        config = WorkflowConfig()
        assert config.enabled is True
        assert config.max_concurrent_tasks == 5
        assert config.default_task_timeout_seconds == 300
        assert config.default_max_retries == 3
        assert config.priority_escalation_seconds == 60

    def test_in_config(self) -> None:
        config = AIOSConfig()
        assert config.workflow.enabled is True
        assert config.workflow.max_concurrent_tasks == 5

    def test_custom(self) -> None:
        config = AIOSConfig(
            workflow={
                "max_concurrent_tasks": 10,
                "default_task_timeout_seconds": 600,
            }
        )
        assert config.workflow.max_concurrent_tasks == 10
        assert config.workflow.default_task_timeout_seconds == 600
