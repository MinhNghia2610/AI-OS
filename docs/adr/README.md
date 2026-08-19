# AIOS Architecture Decision Records

> **Status:** Active — new ADRs added as decisions are made.

---

## What Is an ADR?

An Architecture Decision Record (ADR) captures a significant architectural decision made during the AIOS project, including the context, the decision itself, and the consequences. ADRs provide a historical record of *why* the system is designed the way it is.

## ADR Format

Each ADR follows the [Lightweight ADR format](https://thinkrelevance.com/blog/2011/11/15/documenting-architecture-decisions):

- **Title** — A short name for the decision
- **Status** — Proposed | Accepted | Deprecated | Superseded
- **Context** — The forces at play and the problem being addressed
- **Decision** — The chosen approach
- **Consequences** — Positive and negative trade-offs
- **Compliance** — How adherence to this decision is verified

---

## Decision Index

| # | Decision | Status | Area | Date |
|---|---|---|---|---|
| 001 | [AI as Operating Layer](ADR-001-ai-as-operating-layer.md) | ✅ Accepted | Paradigm | Phase 0 |
| 002 | [Linux as Foundation](ADR-002-linux-foundation.md) | ✅ Accepted | Platform | Phase 0 |
| 003 | [Event-Driven Architecture](ADR-003-event-driven-architecture.md) | ✅ Accepted | Communication | Phase 0 |
| 004 | [Plugin Architecture](ADR-004-plugin-architecture.md) | ✅ Accepted | Extensibility | Phase 0 |
| 005 | [Multi-Agent Orchestration](ADR-005-multi-agent-orchestration.md) | ✅ Accepted | Intelligence | Phase 0 |
| 006 | [Actor-Based Concurrency](ADR-006-actor-concurrency-model.md) | ✅ Accepted | Execution | Phase 0 |
| 007 | [Progressive Autonomy](ADR-007-progressive-autonomy.md) | ✅ Accepted | Governance | Phase 0 |
| 008 | [Provider-Agnostic LLM Layer](ADR-008-llm-provider-abstraction.md) | ✅ Accepted | AI | Phase 0 |
| 009 | [Multi-Tier Memory Architecture](ADR-009-multi-tier-memory.md) | ✅ Accepted | Data | Phase 0 |
| 010 | [Seven-Phase Development Roadmap](ADR-010-development-phases.md) | ✅ Accepted | Process | Phase 0 |
| 011 | [Observability by Default](ADR-011-observability-by-default.md) | ✅ Accepted | Operations | Phase 0 |
| 012 | [Interface Parity](ADR-012-interface-parity.md) | ✅ Accepted | UX | Phase 0 |
| 013 | [Arch Linux Distribution Target](ADR-013-arch-linux-distribution.md) | ✅ Accepted | Deployment | Phase 0 |
| 014 | [Python Primary Language](ADR-014-language-choice.md) | ✅ Accepted | Technology | Phase 0 |

---

## Decision Flow Diagram

```mermaid
flowchart TD
    subgraph Foundation Decisions
        ADR001[ADR-001: AI as OS Layer]
        ADR002[ADR-002: Linux Foundation]
    end

    subgraph Architectural Decisions
        ADR003[ADR-003: Event-Driven]
        ADR004[ADR-004: Plugin Architecture]
        ADR006[ADR-006: Actor Concurrency]
    end

    subgraph AI & Intelligence
        ADR005[ADR-005: Multi-Agent]
        ADR008[ADR-008: LLM Abstraction]
        ADR007[ADR-007: Progressive Autonomy]
    end

    subgraph Data & Observability
        ADR009[ADR-009: Multi-Tier Memory]
        ADR011[ADR-011: Observability]
    end

    subgraph Delivery
        ADR010[ADR-010: 7-Phase Roadmap]
        ADR012[ADR-012: Interface Parity]
        ADR013[ADR-013: Arch Linux Target]
    end

    subgraph Technology
        ADR014[ADR-014: Python Primary]
    end

    ADR001 --> ADR003
    ADR001 --> ADR005
    ADR002 --> ADR013
    ADR003 --> ADR004
    ADR003 --> ADR006
    ADR004 --> ADR008
    ADR004 --> ADR014
    ADR005 --> ADR007
    ADR005 --> ADR009
    ADR003 --> ADR011
    ADR010 --> ADR013
```

---

## See Also

- [Design Principles](../core/PRINCIPLES.md) — The inviolable rules behind these decisions
- [Architecture Overview](../architecture/ARCHITECTURE.md) — How these decisions manifest in the system
- [Vision & Philosophy](../core/VISION.md) — The "why" that drives the decisions
