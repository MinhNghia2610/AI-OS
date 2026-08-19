# Phase 2: Memory System

> **📝 Status:** ✅ Complete

---

## Objective

Build the multi-tier memory system that provides persistent context across sessions, projects, and users.

## Key Deliverables

### 1. Session Memory — ✅ Complete
- Short-term, ephemeral context for the current session
- **LRU eviction** with configurable capacity (default: 500 entries)
- **TTL-based expiration** with configurable default (default: 1 hour)
- **Automatic summarization** for long sessions (configurable threshold)
- Conversation turn storage (`store_conversation`, `get_recent_conversation`)

### 2. Project Memory — ✅ Complete
- Long-lived persistence of project-specific context
- **Decision recording** with title, description, options, chosen, and rationale
- Tag-based categorization and retrieval
- SQLite-backed persistent storage (database stored in `.aios/memory.db`)

### 3. User Memory — ✅ Complete
- User preferences, habits, and working style
- **Preference management** (`set_preference`, `get_preference`, `get_all_preferences`)
- **Cross-session learning** (`learn_from_session`)
- Privacy-controlled data isolation
- SQLite-backed persistent storage

### 4. Knowledge Base — ✅ Complete
- Document indexing with text embeddings
- **Local embedding computation** (character n-gram hashing, no external API required)
- **Semantic search** via cosine similarity
- **Keyword search** via SQL text matching
- **Hybrid search** with Reciprocal Rank Fusion (RRF) merge
- SQLite-backed persistent storage

### 5. Knowledge Graph — ✅ Complete
- Entity management (add, get, delete, list)
- Relationship mapping between entities
- **Graph traversal** — neighbor lookup with type filtering
- **Path finding** via BFS with configurable max depth
- Entity search by name/description
- Auto-cleanup of relationships when entities are deleted
- SQLite-backed persistent storage

### 6. Memory Router — ✅ Complete
- Central entry point for all memory queries
- **Tier-aware routing** — queries search from fastest (Session) to slowest (Knowledge Graph)
- **Result deduplication** across tiers
- **Relevance scoring** with keyword overlap
- Supports both general and knowledge-specific queries

### 7. Memory Summarizer — ✅ Complete
- Key-based summarization (namespace grouping, entry type counts)
- Content summarization (structured dict extraction, text truncation)
- Heuristic-based (no LLM required in Phase 2; LLM enhancement planned for Phase 4+)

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

### Memory Tiers

| Tier | Scope | Persistence | Backend | Capacity |
|---|---|---|---|---|
| **Session** | Current session | Ephemeral (TTL) | In-memory (LRU) | Small |
| **User** | Current user | Long-lived | SQLite | Medium |
| **Project** | Current project | Project lifetime | SQLite | Large |
| **Knowledge Base** | Documents | Permanent | SQLite | Large |
| **Knowledge Graph** | Relationships | Permanent | SQLite | Graph-scalable |

### Backend Options

| Backend | Type | Used For |
|---|---|---|
| InMemoryStore | In-memory | Session Memory |
| SQLiteStore | Local, file-based | User, Project Memory |

Additional backends (PostgreSQL, Redis, Chroma, Neo4j) can be added as plugins.

## Dependencies

- **Requires:** Phase 1 (CLI, Plugin System, Configuration, Logging)
- **Required by:** Phase 4 (Multi-Agent)

## Files

| File | Purpose |
|---|---|
| `aios/memory/__init__.py` | Package exports |
| `aios/memory/base.py` | Core types: MemoryEntry, MemoryStore ABC, MemoryTier, SearchResult |
| `aios/memory/stores.py` | Storage backends: InMemoryStore (LRU), SQLiteStore (persistent) |
| `aios/memory/session.py` | SessionMemory with LRU, TTL, conversation, and auto-summarization |
| `aios/memory/project.py` | ProjectMemory with decision recording and tag queries |
| `aios/memory/user.py` | UserMemory with preferences, learning, and tag queries |
| `aios/memory/knowledge_base.py` | KnowledgeBase with embeddings, semantic/keyword/hybrid search |
| `aios/memory/knowledge_graph.py` | KnowledgeGraph with entities, relationships, traversal, and path finding |
| `aios/memory/router.py` | MemoryRouter for cross-tier query routing and aggregation |
| `aios/memory/summarizer.py` | MemorySummarizer for heuristic-based content and key summarization |
| `aios/config/schema.py` | MemoryConfig with per-tier sub-configs |

## Success Criteria

- [x] Session memory stores and retrieves ephemeral context
- [x] LRU eviction removes oldest entries when capacity is exceeded
- [x] TTL-based expiration removes stale entries
- [x] Long sessions are automatically summarized
- [x] Project memory persists across sessions with decision history
- [x] User memory stores preferences and learns from sessions
- [x] Knowledge base indexes documents and supports semantic/keyword/hybrid search
- [x] Knowledge graph manages entities, relationships, and supports traversal/path finding
- [x] Memory router aggregates results across tiers with deduplication
- [x] All backends support CRUD, search, list, clear, and count operations
- [ ] Test coverage > 80% (currently 68% — see [Testing Stats](README.md))

---

[← Back to Phase Overview](README.md)
