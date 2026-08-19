# ADR-009: Multi-Tier Memory Architecture

- **Status:** ✅ Accepted (amended Phase 2)
- **Area:** Data
- **Date:** Phase 0

---

## Context

AIOS agents need to maintain context across different scopes and timeframes. A session's current conversation, a user's long-term preferences, a project's history, and an organization's knowledge all require different storage strategies. A single flat memory store would be inefficient — short-term context would pollute long-term storage, and long-term knowledge would be too expensive to keep in short-term memory.

## Decision

**AIOS uses a multi-tier memory architecture** with five tiers organized by scope, persistence, and capacity:

> **Amendment (Phase 2):** The original six-tier design (Session, User, Project, Company, Long-term, Knowledge Graph) was implemented as **five tiers** — the Company and Long-term tiers were not built; the Knowledge Base serves as the persistent document tier. See [Memory System](../components/MEMORY_SYSTEM.md) for the implemented model.

| Tier | Scope | Persistence | Capacity |
|---|---|---|---|
| **Session** | Current session | Ephemeral (auto-expires) | Small |
| **User** | Current user | Long-lived | Medium |
| **Project** | Current project | Project lifetime | Large |
| **Knowledge Base** | Documents | Permanent | Large |
| **Knowledge Graph** | Relationships | Permanent | Graph-scalable |

Key decisions:
- **Memory Router** — Queries search from fastest (Session) to slowest (Knowledge Graph) and aggregates results with relevance scoring
- **Backend agnostic** — Each tier can use different storage backends (in-memory, SQLite, PostgreSQL, S3, Neo4j)
- **Automatic summarization** — Long sessions are summarized before being evicted from Session memory
- **Privacy-controlled** — User data stays where the user chooses; cloud sync is opt-in

## Consequences

### Positive
- **Efficiency** — Hot data stays in fast storage; cold data moves to cheaper storage
- **Scalability** — Each tier can be scaled independently
- **Flexibility** — Different backends for different needs (SQLite for local, S3 for archival)
- **Contextual relevance** — Memory Router ranks results by recency and relevance

### Negative
- **Complexity** — Five tiers with different backends add operational overhead
- **Latency** — Cross-tier queries take longer (mitigated by caching and tier-aware routing)
- **Consistency** — Eventually consistent across tiers; recent writes may not be immediately visible in all tiers

### Neutral
- Knowledge Graph is a special tier optimized for relationships, not document storage
- Backend choices can evolve independently for each tier

## Compliance

- All memory reads must go through the Memory Router (not directly to backends)
- Each memory write must specify the target tier
- Session memory must support TTL-based eviction
- User memory must support privacy-controlled sharing
- Knowledge Graph must support entity extraction and relationship queries

---

## See Also

- [Architecture: Memory & Data Layer](../architecture/ARCHITECTURE.md#layer-6-memory--data-layer)
- [Component: Memory System](../components/MEMORY_SYSTEM.md)
- [Phase 2: Memory](../phases/PHASE_2_MEMORY.md)
