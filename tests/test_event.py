"""Tests for AIOS event types and schemas."""

from __future__ import annotations

from aios.events.event import (
    AIOSEvent,
    EventCategory,
    EventMetadata,
    EventPriority,
    EventTypes,
)


class TestEventPriority:
    def test_values(self) -> None:
        assert EventPriority.LOW.value == "low"
        assert EventPriority.MEDIUM.value == "medium"
        assert EventPriority.HIGH.value == "high"
        assert EventPriority.CRITICAL.value == "critical"


class TestEventCategory:
    def test_values(self) -> None:
        assert EventCategory.USER.value == "user"
        assert EventCategory.AGENT.value == "agent"
        assert EventCategory.WORKFLOW.value == "workflow"
        assert EventCategory.SYSTEM.value == "system"
        assert EventCategory.MEMORY.value == "memory"
        assert EventCategory.PLUGIN.value == "plugin"
        assert EventCategory.ERROR.value == "error"


class TestEventMetadata:
    def test_defaults(self) -> None:
        meta = EventMetadata()
        assert meta.priority == EventPriority.MEDIUM
        assert meta.ttl_seconds is None
        assert meta.max_retries == 0

    def test_system(self) -> None:
        meta = EventMetadata.system()
        assert meta.priority == EventPriority.HIGH
        assert meta.auth_user_id == "system"


class TestAIOSEvent:
    def test_create_event(self) -> None:
        event = AIOSEvent.create(
            event_type="task.completed",
            source="agent:dev",
            category=EventCategory.AGENT,
            payload={"task_id": "123"},
        )
        assert event.type == "task.completed"
        assert event.source == "agent:dev"
        assert event.category == EventCategory.AGENT
        assert len(event.id) == 24
        assert event.trace_id is not None

    def test_system_event(self) -> None:
        event = AIOSEvent.system_event(
            "system.boot",
            {"version": "0.1.0"},
        )
        assert event.category == EventCategory.SYSTEM
        assert event.metadata.priority == EventPriority.HIGH

    def test_to_dict(self) -> None:
        event = AIOSEvent.create(
            event_type="test.event",
            source="test",
            category=EventCategory.SYSTEM,
            payload={"key": "value"},
        )
        d = event.to_dict()
        assert d["type"] == "test.event"
        assert d["payload"] == {"key": "value"}
        assert d["category"] == "system"

    def test_event_with_parent(self) -> None:
        parent = AIOSEvent.create("parent", "src", EventCategory.SYSTEM, {})
        child = AIOSEvent.create(
            "child",
            "src",
            EventCategory.SYSTEM,
            {},
            parent_event_id=parent.id,
            trace_id=parent.trace_id,
        )
        assert child.parent_event_id == parent.id
        assert child.trace_id == parent.trace_id

    def test_event_with_custom_metadata(self) -> None:
        event = AIOSEvent.create(
            "critical.event",
            "src",
            EventCategory.ERROR,
            {},
            priority=EventPriority.CRITICAL,
            ttl_seconds=60,
            max_retries=5,
        )
        assert event.metadata.priority == EventPriority.CRITICAL
        assert event.metadata.ttl_seconds == 60
        assert event.metadata.max_retries == 5


class TestEventTypes:
    def test_constants(self) -> None:
        assert EventTypes.USER_REQUEST == "user.request"
        assert EventTypes.TASK_COMPLETED == "task.completed"
        assert EventTypes.WORKFLOW_CREATED == "workflow.created"
        assert EventTypes.SYSTEM_BOOT == "system.boot"
        assert EventTypes.MEMORY_STORE == "memory.store"
        assert EventTypes.PLUGIN_LOADED == "plugin.loaded"
