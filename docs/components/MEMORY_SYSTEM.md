# Memory System

> **📝 Status:** ✅ Complete — Implemented in Phase 2

---

## Overview

The Memory System is the persistent, multi-tier storage layer that provides AIOS agents with context across sessions, projects, and users. It is the system's "long-term memory" — enabling learning, adaptation, and continuity.

## Architecture

```
Agent / System Component
         │
         ▼
┌─────────────────┐
│  Memory Router   │  ← Primary interface for all reads/writes
└────────┬────────┘
         │
    ┌────┴────┬────┬────┬─────┐
    │         │    │    │     │
    ▼         ▼    ▼    ▼     ▼
 Session   User  Proj.  KB   Graph
 (Memory) (SQLite)(SQLite)(SQLite)(SQLite)
```

## Implementation

All memory components are implemented under `aios/memory/`:

| Component | File | Description |
|---|---|---|
| **MemoryEntry** | `base.py` | Core data type for all memory entries |
| **MemoryStore (ABC)** | `base.py` | Abstract interface for storage backends |
| **InMemoryStore** | `stores.py` | LRU-capped in-memory backend (Session) |
| **SQLiteStore** | `stores.py` | Persistent SQLite backend (User, Project) |
| **SessionMemory** | `session.py` | Ephemeral session context with LRU + TTL |
| **UserMemory** | `user.py` | User preferences and cross-session learning |
| **ProjectMemory** | `project.py` | Project context with decision recording |
| **KnowledgeBase** | `knowledge_base.py` | Document index with embedding + vector search |
| **KnowledgeGraph** | `knowledge_graph.py` | Entity-relationship graph with traversal |
| **MemoryRouter** | `router.py` | Cross-tier query routing and aggregation |
| **MemorySummarizer** | `summarizer.py` | Heuristic-based content summarization |

### Memory Tiers

| Tier | Scope | Persistence | Backend | Capacity |
|---|---|---|---|---|
| **Session** | Current session | Ephemeral (TTL) | In-memory (LRU) | Small — 500 entries |
| **User** | Current user | Long-lived | SQLite | Medium |
| **Project** | Current project | Project lifetime | SQLite | Large |
| **Knowledge Base** | Documents | Permanent | SQLite | Large |
| **Knowledge Graph** | Relationships | Permanent | SQLite | Graph-scalable |

### Data Flow

```
Agent queries context
       │
       ▼
Memory Router
├── Check Session Memory (fastest, LRU)
├── Check User Memory (SQLite)
├── Check Project Memory (SQLite)
│   (Knowledge Base and Graph for semantic queries)
       │
       ▼
Result Aggregation
├── Deduplicate by entry key
├── Sort by relevance score (descending)
└── Return ranked results
```

### Key Features

- **LRU eviction** — Session memory removes oldest entries when capacity exceeded
- **TTL-based expiration** — Entries expire after configured timeout
- **Automatic summarization** — Long sessions summarized at configurable threshold
- **Local embeddings** — Character n-gram hashing for vector computation (no external API)
- **Hybrid search** — Reciprocal Rank Fusion merging semantic + keyword results
- **BFS pathfinding** — Knowledge graph traversal with configurable depth (up to 4)
- **Entity-relationship management** — Typed entities with weighted relationships

---

## Related Components

| Component | Relationship |
|---|---|
| [AI CEO](AI_CEO.md) | Reads context for planning, writes outcomes for learning |
| [Agents](AGENT_SYSTEM.md) | Read/write agent-specific memory |
| [Event Bus](EVENT_BUS.md) | Memory events (store, recall, evict) published to bus |
