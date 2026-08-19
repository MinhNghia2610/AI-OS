# Event Bus

> **📝 Status:** ✅ Complete — Implemented in Phase 3

---

## Overview

The Event Bus is the central nervous system of AIOS. Every communication between components — agents, plugins, the AI CEO, the Workflow Engine — flows through this bus. No component talks directly to any other.

> **"Everything Is an Event"** — Core Principle #3

## Implementation

The Event Bus is implemented in `aios/events/bus.py` as the `EventBus` class, with event types defined in `aios/events/event.py`.

### Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                       Event Bus                              │
│                                                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
│  │   Pub/Sub    │  │  Event Store │  │   Stream     │      │
│  │   Broker    │  │  (Persisted) │  │  Processor   │      │
│  └──────────────┘  └──────────────┘  └──────────────┘      │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### Key Features

- **Pub/Sub messaging** — Pattern-based subscriptions (exact match, wildcard `task.*`, prefix `workflow.`, global `*`)
- **SQLite persistence** — Events stored for replay, audit, and recovery
- **In-memory history** — Configurable capacity (default: 10,000 events)
- **Synchronous and async publishing** — `publish_sync()` and `publish()`
- **Retry delivery** — Exponential backoff for failed handlers
- **Pattern matching** — Full event type pattern matching for subscriptions

### Event Schema

```python
@dataclass
class AIOSEvent:
    id: str                    # Unique event ID (uuid hex)
    type: str                  # Event type (e.g., "task.completed")
    source: str                # Source component (e.g., "agent:developer")
    category: EventCategory    # Category for routing (USER, AGENT, WORKFLOW, etc.)
    payload: Any               # JSON-serializable event data
    timestamp: datetime        # When the event was created
    version: int               # Event schema version
    trace_id: str | None       # Distributed tracing ID
    parent_event_id: str | None# For causal event chains
    metadata: EventMetadata    # Delivery and auth metadata
```

### Event Types

| Category | Types |
|---|---|
| **User Events** | `user.request`, `user.approve`, `user.reject`, `user.cancel`, `user.feedback` |
| **Agent Events** | `agent.task.start`, `agent.task.complete`, `agent.task.fail`, `agent.task.progress`, `agent.error` |
| **Workflow Events** | `workflow.created`, `workflow.started`, `workflow.completed`, `workflow.failed`, `workflow.cancelled`, `task.*` |
| **System Events** | `system.boot`, `system.shutdown`, `system.error`, `system.heartbeat` |
| **Memory Events** | `memory.store`, `memory.recall`, `memory.evict` |
| **Plugin Events** | `plugin.loaded`, `plugin.error`, `plugin.unloaded` |

### Delivery Guarantees

| Guarantee | Description | Use Case |
|---|---|---|
| **AT_MOST_ONCE** | Fire and forget | Log events, metrics |
| **AT_LEAST_ONCE** | Retry until acknowledged | Task dispatch, notifications |
| **EXACTLY_ONCE** | Deduplicated delivery | Payment events, critical operations |

### Priority Levels

| Level | Value | Description |
|---|---|---|
| **LOW** | `low` | Background tasks, telemetry |
| **MEDIUM** | `medium` | Standard operations |
| **HIGH** | `high` | Critical workflows |
| **CRITICAL** | `critical` | System alerts, errors |

### Usage

```python
from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory, EventTypes

bus = EventBus()

# Create and publish an event
event = AIOSEvent.create(
    event_type=EventTypes.AGENT_TASK_COMPLETE,
    source="agent:developer",
    category=EventCategory.AGENT,
    payload={"task_id": "t-123", "result": "success"},
)
await bus.publish(event)

# Subscribe to events
handler_id = await bus.subscribe("agent.task.*", my_handler)

# Get event history
history = bus.get_history(event_type="agent.task.complete")
```

---

## Related Components

| Component | Relationship |
|---|---|
| [Architecture: Event Bus Layer](../architecture/ARCHITECTURE.md#layer-3-event-bus-layer) | Layer description |
| [Workflow Engine](../architecture/ARCHITECTURE.md) | Primary event producer/consumer |
| [AI CEO](AI_CEO.md) | Publishes plans, subscribes to results |
| [Agent System](AGENT_SYSTEM.md) | Communicates exclusively through events |
