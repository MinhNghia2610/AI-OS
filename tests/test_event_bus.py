"""Tests for Event Bus — pub/sub, persistence, and delivery guarantees."""

from __future__ import annotations

from typing import Any

import pytest

from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, DeliveryGuarantee, EventCategory


@pytest.fixture
def bus() -> EventBus:
    return EventBus(db_path=None)


class TestEventBusSubscribe:
    """Subscription management."""

    def test_subscribe_exact(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("task.completed", handler)
        event = AIOSEvent.create("task.completed", "test", EventCategory.AGENT, {})
        bus.publish_sync(event)
        assert "task.completed" in received

    def test_subscribe_wildcard(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("task.*", handler)
        bus.publish_sync(AIOSEvent.create("task.start", "t", EventCategory.AGENT, {}))
        bus.publish_sync(AIOSEvent.create("task.end", "t", EventCategory.AGENT, {}))
        assert "task.start" in received
        assert "task.end" in received

    def test_subscribe_prefix(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("workflow.", handler)
        bus.publish_sync(AIOSEvent.create("workflow.created", "t", EventCategory.WORKFLOW, {}))
        assert "workflow.created" in received

    def test_subscribe_all(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("*", handler)
        bus.publish_sync(AIOSEvent.create("any.type", "t", EventCategory.SYSTEM, {}))
        assert "any.type" in received

    def test_unsubscribe(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("test.event", handler)
        bus.publish_sync(AIOSEvent.create("test.event", "t", EventCategory.SYSTEM, {}))
        assert len(received) == 1

        bus.unsubscribe("test.event", handler)
        bus.publish_sync(AIOSEvent.create("test.event", "t", EventCategory.SYSTEM, {}))
        assert len(received) == 1  # No new events

    def test_unsubscribe_all(self, bus: EventBus) -> None:
        def h1(event: AIOSEvent) -> None:
            pass

        def h2(event: AIOSEvent) -> None:
            pass

        bus.subscribe("e", h1)
        bus.subscribe("e", h2)
        bus.unsubscribe_all("e")
        assert bus.subscriber_count == 0


class TestEventBusPublish:
    """Event publishing."""

    def test_publish_count(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("test.event", handler)
        bus.subscribe("*", handler)

        event = AIOSEvent.create("test.event", "src", EventCategory.SYSTEM, {})
        count = bus.publish_sync(event)
        assert count == 2  # Both subscribers received it

    def test_delivery_guarantee(self, bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("e", handler, DeliveryGuarantee.AT_MOST_ONCE)
        bus.publish_sync(AIOSEvent.create("e", "s", EventCategory.SYSTEM, {}))
        assert len(received) == 1

    def test_handler_error_does_not_affect_others(self, bus: EventBus) -> None:
        good_received: list[str] = []

        def bad_handler(event: AIOSEvent) -> None:
            msg = "oops"
            raise RuntimeError(msg)

        def good_handler(event: AIOSEvent) -> None:
            good_received.append(event.type)

        bus.subscribe("test.event", bad_handler)
        bus.subscribe("test.event", good_handler)
        bus.publish_sync(AIOSEvent.create("test.event", "s", EventCategory.SYSTEM, {}))
        assert len(good_received) == 1


class TestEventBusHistory:
    """In-memory event history."""

    def test_history(self, bus: EventBus) -> None:
        bus.publish_sync(AIOSEvent.create("e1", "s", EventCategory.SYSTEM, {}))
        bus.publish_sync(AIOSEvent.create("e2", "s", EventCategory.SYSTEM, {}))
        history = bus.get_history()
        assert len(history) == 2

    def test_history_filtered(self, bus: EventBus) -> None:
        bus.publish_sync(AIOSEvent.create("a", "s", EventCategory.SYSTEM, {}))
        bus.publish_sync(AIOSEvent.create("b", "s", EventCategory.SYSTEM, {}))
        history = bus.get_history(event_type="a")
        assert len(history) == 1
        assert history[0].type == "a"

    def test_history_limit(self, bus: EventBus) -> None:
        for i in range(10):
            bus.publish_sync(AIOSEvent.create(f"e{i}", "s", EventCategory.SYSTEM, {}))
        history = bus.get_history(limit=3)
        assert len(history) == 3

    def test_clear_history(self, bus: EventBus) -> None:
        bus.publish_sync(AIOSEvent.create("e", "s", EventCategory.SYSTEM, {}))
        bus.clear_history()
        assert bus.history_count == 0


class TestEventBusPersistence:
    """SQLite persistence (db_path provided)."""

    @pytest.fixture
    def persisted_bus(self, tmp_path: Any) -> EventBus:
        db_path = str(tmp_path / "events.db")
        return EventBus(db_path=db_path)

    def test_persist_event(self, persisted_bus: EventBus) -> None:
        persisted_bus.publish_sync(
            AIOSEvent.create("test.event", "src", EventCategory.SYSTEM, {"k": "v"})
        )
        assert persisted_bus.persisted_count == 1

    def test_get_persisted_events(self, persisted_bus: EventBus) -> None:
        persisted_bus.publish_sync(AIOSEvent.create("type.a", "s", EventCategory.SYSTEM, {}))
        persisted_bus.publish_sync(AIOSEvent.create("type.b", "s", EventCategory.SYSTEM, {}))
        events = persisted_bus.get_persisted_events()
        assert len(events) == 2

    def test_get_persisted_filtered(self, persisted_bus: EventBus) -> None:
        persisted_bus.publish_sync(AIOSEvent.create("filter.me", "s", EventCategory.SYSTEM, {}))
        persisted_bus.publish_sync(AIOSEvent.create("other", "s", EventCategory.SYSTEM, {}))
        events = persisted_bus.get_persisted_events(event_type="filter.me")
        assert len(events) == 1
        assert events[0]["type"] == "filter.me"

    def test_replay(self, persisted_bus: EventBus) -> None:
        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        persisted_bus.subscribe("replay.me", handler)
        persisted_bus.publish_sync(AIOSEvent.create("replay.me", "s", EventCategory.SYSTEM, {}))
        assert len(received) == 1

        # Replay from persistence
        count = persisted_bus.replay(event_type="replay.me")
        assert count >= 1
        assert len(received) >= 2

    def test_clear_persisted(self, persisted_bus: EventBus) -> None:
        persisted_bus.publish_sync(AIOSEvent.create("e", "s", EventCategory.SYSTEM, {}))
        persisted_bus.clear_persisted()
        assert persisted_bus.persisted_count == 0


class TestEventBusSubscriberCount:
    def test_subscriber_count(self, bus: EventBus) -> None:
        def h1(event: AIOSEvent) -> None:
            pass

        def h2(event: AIOSEvent) -> None:
            pass

        assert bus.subscriber_count == 0
        bus.subscribe("e1", h1)
        assert bus.subscriber_count == 1
        bus.subscribe("e2", h2)
        assert bus.subscriber_count == 2
