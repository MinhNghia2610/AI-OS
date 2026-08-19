# ADR-010: Seven-Phase Development Roadmap

- **Status:** ✅ Accepted
- **Area:** Process
- **Date:** Phase 0

---

## Context

Building AIOS is a large, multi-year project. Without a structured roadmap, development risks:
- **Scope creep** — Trying to build everything at once
- **Dependency chaos** — Building components in the wrong order
- **No clear milestones** — Difficulty measuring progress
- **Architecture before code** — Premature implementation without design

## Decision

**AIOS development is organized into seven sequential phases**, with clear dependencies and success criteria for each:

| Phase | Focus | Dependencies |
|---|---|---|
| **0** | Research & Specification | None |
| **1** | Core CLI, Plugin System, Config, Logging | Phase 0 |
| **2** | Memory System (all tiers) | Phase 1 |
| **3** | Workflow Engine, Event Bus, Scheduler | Phase 1 |
| **4** | Multi-Agent System (AI CEO + agents) | Phase 2, Phase 3 |
| **5** | Desktop Environment | Phase 4 |
| **6** | Cloud Sync & Enterprise | Phase 4 |
| **7** | Arch Linux Distribution | Phase 5, Phase 6 |

Phase 4 (Multi-Agent) is the convergence point — it depends on both Phase 2 (Memory) for persistent context and Phase 3 (Workflow) for task orchestration.

These phases are **distinct** from the seven system architecture layers — phases track project progress, layers describe runtime architecture.

## Consequences

### Positive
- **Clear milestones** — Each phase has defined deliverables and success criteria
- **Dependency management** — No component is built before its dependencies
- **Incremental value** — Early phases (CLI) provide value before complex agents exist
- **Risk reduction** — Dead ends are discovered early, not after years of work

### Negative
- **Sequential** — Later phases cannot begin until earlier ones are complete
- **Plan rigidity** — The roadmap may need adjustment as development reveals new insights
- **Phase 4 bottleneck** — It's the convergence point; delays there cascade to Phases 5-7

### Neutral
- Scope of each phase may be adjusted based on lessons learned
- The 7-phase structure is a guide, not a rigid contract

## Compliance

- Development must proceed in phase order (no skipping ahead)
- Each phase must document completion before the next begins
- Phase scope adjustments must be recorded as ADR amendments
- The phase status must be reflected in the project README

---

## See Also

- [README: The Seven Development Phases](../README.md#the-seven-development-phases)
- [Vision: Long-Term Goals](../core/VISION.md#long-term-goals-development-phases)
- [Phases Overview](../phases/README.md)
