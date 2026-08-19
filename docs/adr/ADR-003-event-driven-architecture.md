# ADR-003: Event-Driven Architecture

- **Status:** ✅ Accepted
- **Area:** Communication
- **Date:** Phase 0

---

## Context

In a multi-agent system, components need to communicate. The two primary options are:

| Approach | Description | Risk |
|---|---|---|
| **Direct calls** | Agents call each other's APIs directly | Tight coupling, hard to modify/replace agents |
| **Shared state** | Agents read/write to a shared database | Race conditions, coordination complexity |
| **Event-driven** | Agents publish/subscribe to an event bus | Loose coupling, but higher infrastructure complexity |

Given AIOS's requirement for loose coupling and full observability, a communication model was needed that allows any component to be replaced without affecting others.

## Decision

**All inter-component communication in AIOS will flow through an Event Bus.** No component communicates directly with any other component.

Key properties:
- **Asynchronous** — Producers and consumers are decoupled in time
- **Persisted** — Events are stored for replay, audit, and debugging
- **Schema-validated** — Event schemas ensure backward compatibility
- **Traceable** — Every event belongs to a trace, enabling end-to-end flow tracking
- **Immutable** — Events are append-only; they cannot be modified after publication

## Consequences

### Positive
- **Loose coupling** — Agents, plugins, and services can be modified or replaced independently
- **Observability** — The entire system state is observable through the event stream
- **Scalability** — Event-driven architecture scales horizontally naturally
- **Resilience** — Failed consumers don't affect producers; events can be replayed
- **Auditability** — Every action is recorded immutably

### Negative
- **Latency** — Events introduce queuing and processing delay vs direct calls
- **Complexity** — Event schema management, versioning, and broker infrastructure
- **Debugging** — Async flows are harder to trace than synchronous calls (partially mitigated by trace IDs)
- **Eventual consistency** — Components see different states at different times

### Neutral
- Requires upfront investment in event schema design
- Event broker becomes a critical infrastructure component

## Compliance

- All agent-to-agent, agent-to-plugin, and system-to-component communication must go through the Event Bus
- Direct inter-component calls are forbidden (except for synchronous health checks)
- All events must include a `traceId` for distributed tracing
- Event schemas must be versioned and validated

---

## See Also

- [Principle: Everything Is an Event](../core/PRINCIPLES.md#3-everything-is-an-event)
- [Architecture: Event Bus Layer](../architecture/ARCHITECTURE.md#layer-3-event-bus-layer)
- [Component: Event Bus](../components/EVENT_BUS.md)
