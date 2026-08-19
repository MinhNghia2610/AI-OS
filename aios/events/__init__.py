"""AIOS event system package.

Provides the event-driven communication backbone for the platform.
All inter-component communication flows through the Event Bus.
"""

from aios.events.bus import EventBus, EventBusError
from aios.events.event import (
    AIOSEvent,
    DeliveryGuarantee,
    EventCategory,
    EventMetadata,
    EventPriority,
    EventTypes,
)
from aios.events.subscriber import EventSubscriber, SubscriberRegistry

__all__ = [
    "AIOSEvent",
    "DeliveryGuarantee",
    "EventBus",
    "EventBusError",
    "EventCategory",
    "EventMetadata",
    "EventPriority",
    "EventSubscriber",
    "EventTypes",
    "SubscriberRegistry",
]
