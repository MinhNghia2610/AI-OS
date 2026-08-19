"""Subscriber interface for the AIOS event bus.

Provides the Subscriber registry and base subscriber class
for components that need to listen to and process events.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any

from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, DeliveryGuarantee

logger = logging.getLogger("aios.events.subscriber")


class EventSubscriber(ABC):
    """Abstract base class for event bus subscribers.

    Components that need to listen to events should subclass this
    and implement handle_event(). Subscriptions are managed
    automatically via the register() and unregister() lifecycle.
    """

    def __init__(self, event_bus: EventBus) -> None:
        self._event_bus = event_bus
        self._subscribed_types: list[str] = []
        self._on_event_cached = self._on_event  # Cache bound method for identity comparisons

    @property
    def event_bus(self) -> EventBus:
        return self._event_bus

    @property
    @abstractmethod
    def id(self) -> str:
        """Unique identifier for this subscriber."""

    @abstractmethod
    async def handle_event(self, event: AIOSEvent) -> None:
        """Process a received event.

        Args:
            event: The event to handle.
        """

    def subscribe(self, event_type: str) -> None:
        """Subscribe to an event type.

        Args:
            event_type: Type pattern to subscribe to.
        """
        self._event_bus.subscribe(
            event_type,
            self._on_event_cached,
            DeliveryGuarantee.AT_LEAST_ONCE,
        )
        self._subscribed_types.append(event_type)
        logger.debug("Subscriber '%s' subscribed to '%s'", self.id, event_type)

    def subscribe_to_many(self, *event_types: str) -> None:
        """Subscribe to multiple event types."""
        for event_type in event_types:
            self.subscribe(event_type)

    def subscribe_all(self) -> None:
        """Subscribe to all event types."""
        self.subscribe("*")

    def unregister(self) -> None:
        """Unsubscribe from all subscribed types."""
        for event_type in self._subscribed_types:
            self._event_bus.unsubscribe(event_type, self._on_event_cached)
        self._subscribed_types.clear()

    def _on_event(self, event: AIOSEvent) -> None:
        """Synchronous bridge to async handle_event.

        Called by the Event Bus dispatcher. Creates an async task
        for the actual handler. If no event loop is running (e.g.,
        during synchronous test calls), the handler is silently dropped.
        """
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.handle_event(event))
        except RuntimeError:
            # No event loop running — event will be missed.
            # This is expected in sync test contexts or during shutdown.
            pass


class SubscriberRegistry:
    """Registry of all active event subscribers.

    Provides centralized management of subscriber lifecycle,
    health monitoring, and event routing metadata.
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, EventSubscriber] = {}

    def register(self, subscriber: EventSubscriber) -> None:
        """Register a subscriber.

        Args:
            subscriber: The subscriber to register.

        Raises:
            ValueError: If a subscriber with the same ID is already registered.
        """
        if subscriber.id in self._subscribers:
            msg = f"Subscriber '{subscriber.id}' is already registered"
            raise ValueError(msg)
        self._subscribers[subscriber.id] = subscriber
        logger.info("Registered subscriber: %s", subscriber.id)

    def unregister(self, subscriber_id: str) -> bool:
        """Unregister a subscriber and clean up its subscriptions.

        Args:
            subscriber_id: The subscriber ID.

        Returns:
            True if unregistered, False if not found.
        """
        subscriber = self._subscribers.pop(subscriber_id, None)
        if subscriber is None:
            return False
        subscriber.unregister()
        logger.info("Unregistered subscriber: %s", subscriber_id)
        return True

    def get(self, subscriber_id: str) -> EventSubscriber | None:
        """Get a subscriber by ID."""
        return self._subscribers.get(subscriber_id)

    def list_subscribers(self) -> list[dict[str, Any]]:
        """List all registered subscribers with metadata."""
        return [
            {
                "id": sub.id,
                "type": type(sub).__name__,
                "subscriptions": list(sub._subscribed_types),
            }
            for sub in self._subscribers.values()
        ]

    @property
    def count(self) -> int:
        return len(self._subscribers)

    def clear(self) -> None:
        """Unregister all subscribers."""
        for subscriber_id in list(self._subscribers.keys()):
            self.unregister(subscriber_id)
