# ADR-006: Actor-Based Concurrency Model

- **Status:** ✅ Accepted
- **Area:** Execution
- **Date:** Phase 0

---

## Context

AIOS needs to run multiple agents, plugins, and services concurrently. Traditional threading models (shared-state, locks, mutexes) are prone to race conditions, deadlocks, and are difficult to reason about in a multi-agent system. The two main alternatives:

| Model | Description | Suitability |
|---|---|---|
| **Shared-state threading** | Multiple threads access shared memory with locks | Poor — race conditions, hard to debug |
| **Actor model** | Each component is an isolated actor with its own state, communicating via messages | Good — isolation, no shared state |

## Decision

**AIOS uses an actor-based concurrency model:**

- Each **Agent** is an actor with its own event loop
- Each **Plugin** runs in its own sandboxed process
- The **Event Bus** provides message-passing between actors
- The **Workflow Engine** manages task lifecycles across actors

This model provides:
- **Isolation** — A failing actor doesn't crash the system
- **Scalability** — Actors can be distributed across machines
- **Responsiveness** — Long-running tasks don't block other operations
- **Testability** — Each actor can be tested independently

## Consequences

### Positive
- No shared state means no race conditions by design
- Actors can be distributed across processes or machines transparently
- Failure isolation — a crashing agent only loses its own state
- Natural fit with the event-driven architecture (messages = events)

### Negative
- Message-passing adds latency vs shared memory
- Distributed actor systems are harder to debug (eventual consistency, network partitions)
- Actor lifecycle management adds infrastructure complexity
- Requires care with message ordering guarantees

### Neutral
- Many mature actor frameworks exist (Actor model in Rust, Erlang/OTP, Akka)
- The Event Bus serves as the message transport layer between actors

## Compliance

- Each agent and plugin process must maintain its own isolated state
- No shared mutable state between actors
- All inter-actor communication must go through the Event Bus
- Actor lifecycle (spawn, monitor, restart, shutdown) must be managed by the Workflow Engine

---

## See Also

- [Architecture: Concurrency Model](../architecture/ARCHITECTURE.md#concurrency-model)
- [ADR-003: Event-Driven Architecture](ADR-003-event-driven-architecture.md)
- [ADR-005: Multi-Agent Orchestration](ADR-005-multi-agent-orchestration.md)
