# ADR-012: Interface Parity — All UIs Are Equal

- **Status:** ✅ Accepted
- **Area:** UX
- **Date:** Phase 0

---

## Context

Users will interact with AIOS through different interfaces depending on context:
- **CLI** — For developers, automation, and remote access
- **Desktop** — For local interactive use
- **Mobile** — For on-the-go monitoring and quick actions
- **API** — For programmatic access and integration

Historically, systems designate one interface as "primary" and others as secondary afterthoughts. This leads to inconsistent capabilities and a degraded experience on non-primary interfaces.

## Decision

**All AIOS interfaces are equal** — no interface is the "primary" interface from the system's perspective.

Each interface:
- Translates user intent into events (sent to the Event Bus)
- Receives event streams to render (displays system state)
- Has access to the full AIOS feature set
- Is developed concurrently, not sequentially

The core system is completely interface-agnostic. It processes events; it doesn't know whether those events came from a CLI, desktop, mobile, or API client.

## Consequences

### Positive
- **Consistent experience** — All capabilities available through all interfaces
- **Flexibility** — Users can switch interfaces based on context without losing capability
- **Decoupled development** — Interface teams can work independently
- **Future-proof** — New interfaces can be added without core changes
- **Testing efficiency** — Core logic tested once, interfaces tested for rendering only

### Negative
- **Higher initial cost** — Building multiple interfaces concurrently is more expensive
- **Design complexity** — Some features are harder to express in certain interfaces (e.g., complex visual workflows in CLI)
- **Maintenance burden** — Multiple interfaces to maintain, update, and test

### Neutral
- CLI will likely be the *first* interface (Phase 1), but not the *primary* one
- Each interface may have interface-specific optimizations (e.g., desktop notifications, mobile push)

## Compliance

- All new features must be accessible through all interfaces
- No interface may have capabilities unavailable to others
- Interface-specific optimizations are allowed but must not hide core functionality
- Core system must not import or depend on any interface-specific library

---

## See Also

- [Architecture: User Interfaces](../architecture/ARCHITECTURE.md#layer-0-user-interfaces)
- [Phase 1: CLI](../phases/PHASE_1_CORE_CLI.md)
- [Phase 5: Desktop](../phases/PHASE_5_DESKTOP.md)
