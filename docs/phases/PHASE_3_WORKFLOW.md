# Phase 3: Workflow Engine & Event Bus

> **📝 Status:** ✅ Complete

---

## Objective

Build the event-driven workflow engine that manages task execution, scheduling, and inter-agent communication.

## Key Deliverables

### 1. Event System — ✅ Complete
- **AIOSEvent** — Immutable event structure with `id`, `type`, `source`, `category`, `payload`, `trace_id`, and metadata
- **EventTypes** — Pre-defined constants for user, agent, workflow, system, memory, and plugin events
- **EventMetadata** — Priority (low/medium/high/critical), TTL, retry count, auth context
- **DeliveryGuarantee** — AT_MOST_ONCE, AT_LEAST_ONCE, EXACTLY_ONCE support

### 2. Event Bus — ✅ Complete
- **Pub/Sub messaging** with pattern-based subscriptions (exact, wildcard `task.*`, prefix `workflow.`, global `*`)
- **SQLite persistence** for event storage, replay, and audit
- **In-memory history** with configurable capacity (default: 10,000)
- **Synchronous (`publish_sync`) and async (`publish`) publishing**
- **Retry delivery** with exponential backoff for failed handlers
- **Thread-safe** operations

### 3. Subscriber System — ✅ Complete
- **EventSubscriber** ABC — base class for components that listen to events
- **SubscriberRegistry** — central lifecycle management with subscribe/unsubscribe/clear
- **Bound method caching** — ensures correct identity-based handler removal
- Convenience methods: `subscribe_to_many()`, `subscribe_all()`, `unregister()`

### 4. Task Manager — ✅ Complete
- Task lifecycle: PENDING → READY → RUNNING → COMPLETED | FAILED | TIMEOUT
- Valid status transitions with enforcement
- Retry support: FAILED → PENDING with configurable max_retries
- Duration tracking, result storage, query by status/type

### 5. Dependency Graph (DAG) — ✅ Complete
- Directed Acyclic Graph construction from task dependencies
- **Topological sort** (Kahn's algorithm) for execution ordering
- **Cycle detection** via DFS with coloring (WHITE/GRAY/BLACK)
- **Execution levels** — groups independent tasks for parallel execution
- Ready/blocked task identification
- Warning logs for unresolved dependency placeholders

### 6. Priority Queue — ✅ Complete
- Four priority levels: CRITICAL, HIGH, MEDIUM, LOW
- FIFO ordering within each level
- **Priority aging** — tasks escalated after configurable timeout
- Promote/remove operations
- Queue monitoring (size by priority, backpressure)

### 7. Scheduler — ✅ Complete
- One-time delayed execution (`schedule_once`)
- Recurring execution (`schedule_recurring`)
- Async event loop with configurable check interval
- Cancel and list operations
- Error logging for failed callback executions

### 8. Retry Engine — ✅ Complete
- **Exponential backoff** with configurable base, max, and multiplier
- **Jitter** for thundering herd prevention
- **Circuit breaker** — three-state (CLOSED/OPEN/HALF_OPEN) with configurable thresholds
- **Dead letter queue** — stores permanently failed tasks with error details
- Pre-defined strategies: `fast()`, `default()`, `aggressive()`, `none()`
- `execute_with_retry_async()` for non-blocking retry

### 9. Workflow Engine — ✅ Complete
- Workflow creation from task lists with DAG validation
- **Event integration** — publishes workflow lifecycle events (created, started, completed, failed, cancelled)
- **Executor registration** — type-based dispatch to task handlers
- **Dependency-driven execution** — after task completion, unblocks dependents
- **Workflow lifecycle** — create, start, process, cancel, status
- Sync/async event publishing with no-event-loop fallback

## Files

| File | Purpose |
|---|---|
| `aios/events/event.py` | Event types: AIOSEvent, EventMetadata, EventPriority, EventTypes |
| `aios/events/bus.py` | EventBus: pub/sub, persistence, replay, delivery guarantees |
| `aios/events/subscriber.py` | EventSubscriber ABC, SubscriberRegistry |
| `aios/events/__init__.py` | Package exports |
| `aios/workflow/base.py` | Task, Workflow, TaskStatus, TaskPriority, TaskResult |
| `aios/workflow/dag.py` | DAG: topological sort, cycle detection, execution levels |
| `aios/workflow/task_manager.py` | Task lifecycle, transitions, retry |
| `aios/workflow/priority_queue.py` | Multi-level priority queue with aging |
| `aios/workflow/scheduler.py` | Delayed and recurring task scheduler |
| `aios/workflow/retry.py` | RetryEngine: backoff, circuit breaker, DLQ |
| `aios/workflow/engine.py` | WorkflowEngine: orchestrator for all components |
| `aios/workflow/__init__.py` | Package exports |
| `aios/config/schema.py` | EventBusConfig, WorkflowConfig |

## Success Criteria

- [x] Events can be published and consumed with pattern-based subscriptions
- [x] Events are persisted to SQLite and can be replayed
- [x] Subscribers can register, receive events, and clean up
- [x] Tasks have clear lifecycle states with validated transitions
- [x] DAG enforces topological ordering and detects cycles
- [x] Priority queue respects priority levels with aging
- [x] Scheduler handles delayed and recurring task execution
- [x] Retry engine implements backoff, circuit breaker, and dead letter queue
- [x] Workflow engine orchestrates multi-task workflows with event integration
- [x] All components thread-safe and well-tested

---

[← Back to Phase Overview](README.md)
