"""Tests for EventSubscriber and SubscriberRegistry."""

from __future__ import annotations

import asyncio

import pytest

from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory
from aios.events.subscriber import EventSubscriber, SubscriberRegistry


class TestEventSubscriber:
    """EventSubscriber base class."""

    @pytest.mark.asyncio
    async def test_subscribe_and_receive(self) -> None:
        bus = EventBus(db_path=None)
        received: list[str] = []

        class TestSub(EventSubscriber):
            @property
            def id(self) -> str:
                return "test-sub"

            async def handle_event(self, event: AIOSEvent) -> None:
                received.append(event.type)

        sub = TestSub(bus)
        sub.subscribe("test.event")

        # Use async publish so the subscriber's event handler runs
        await bus.publish(AIOSEvent.create("test.event", "src", EventCategory.SYSTEM, {}))
        await asyncio.sleep(0.05)
        assert "test.event" in received

    @pytest.mark.asyncio
    async def test_subscribe_to_many(self) -> None:
        bus = EventBus(db_path=None)
        received: list[str] = []

        class MultiSub(EventSubscriber):
            @property
            def id(self) -> str:
                return "multi-sub"

            async def handle_event(self, event: AIOSEvent) -> None:
                received.append(event.type)

        sub = MultiSub(bus)
        sub.subscribe_to_many("a", "b")

        await bus.publish(AIOSEvent.create("a", "src", EventCategory.SYSTEM, {}))
        await bus.publish(AIOSEvent.create("b", "src", EventCategory.SYSTEM, {}))
        await asyncio.sleep(0.05)
        assert "a" in received
        assert "b" in received

    @pytest.mark.asyncio
    async def test_unregister(self) -> None:
        bus = EventBus(db_path=None)
        received: list[str] = []

        class CleanupSub(EventSubscriber):
            @property
            def id(self) -> str:
                return "cleanup-sub"

            async def handle_event(self, event: AIOSEvent) -> None:
                received.append(event.type)

        sub = CleanupSub(bus)
        sub.subscribe("test.event")

        # Use publish_sync for synchronous handler calls in tests
        bus.publish_sync(AIOSEvent.create("test.event", "src", EventCategory.SYSTEM, {}))
        # Give the async handler a chance to run
        await asyncio.sleep(0.05)
        assert len(received) == 1

        sub.unregister()
        bus.publish_sync(AIOSEvent.create("test.event", "src", EventCategory.SYSTEM, {}))
        await asyncio.sleep(0.05)
        assert len(received) == 1  # No more events


class TestSubscriberRegistry:
    """SubscriberRegistry management."""

    def test_register(self) -> None:
        bus = EventBus(db_path=None)
        registry = SubscriberRegistry()

        class MySub(EventSubscriber):
            @property
            def id(self) -> str:
                return "my-sub"

            async def handle_event(self, event: AIOSEvent) -> None:
                pass

        sub = MySub(bus)
        registry.register(sub)
        assert registry.count == 1
        assert registry.get("my-sub") is sub

    def test_register_duplicate(self) -> None:
        bus = EventBus(db_path=None)
        registry = SubscriberRegistry()

        class MySub(EventSubscriber):
            @property
            def id(self) -> str:
                return "dup"

            async def handle_event(self, event: AIOSEvent) -> None:
                pass

        registry.register(MySub(bus))
        with pytest.raises(ValueError, match="already registered"):
            registry.register(MySub(bus))

    def test_unregister(self) -> None:
        bus = EventBus(db_path=None)
        registry = SubscriberRegistry()

        class MySub(EventSubscriber):
            @property
            def id(self) -> str:
                return "to-remove"

            async def handle_event(self, event: AIOSEvent) -> None:
                pass

        sub = MySub(bus)
        registry.register(sub)
        assert registry.unregister("to-remove") is True
        assert registry.count == 0

    def test_unregister_nonexistent(self) -> None:
        registry = SubscriberRegistry()
        assert registry.unregister("ghost") is False

    def test_list_subscribers(self) -> None:
        bus = EventBus(db_path=None)
        registry = SubscriberRegistry()

        class SubA(EventSubscriber):
            @property
            def id(self) -> str:
                return "sub-a"

            async def handle_event(self, event: AIOSEvent) -> None:
                pass

        registry.register(SubA(bus))
        subs = registry.list_subscribers()
        assert len(subs) == 1
        assert subs[0]["id"] == "sub-a"

    def test_clear(self) -> None:
        bus = EventBus(db_path=None)
        registry = SubscriberRegistry()

        class SubA(EventSubscriber):
            @property
            def id(self) -> str:
                return "sub-a"

            async def handle_event(self, event: AIOSEvent) -> None:
                pass

        registry.register(SubA(bus))
        registry.clear()
        assert registry.count == 0
