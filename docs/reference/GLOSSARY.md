# AIOS Glossary

> **📝 Status:** ✅ Complete — All system terms documented.

---

## Terms

| Term | Definition |
|---|---|
| **Agent** | A specialized AI component focused on a specific domain (e.g., Developer Agent, Research Agent). Each agent has typed capabilities, a lifecycle state, and implements `execute()` and `execute_stream()`. |
| **Agent Assignment** | A record linking a specific task to a specific agent during workflow execution. Contains the task ID, agent ID, capability name, and execution parameters. |
| **Agent Capability** | A typed, named function an agent exposes (e.g., `code_generate`, `web_search`). Capabilities are registered and discoverable through the Agent Registry with category, required tools, and estimated cost metadata. |
| **Agent Communication Protocol** | Structured message passing system between agents and the AI CEO. Uses `AgentMessage` with types (REQUEST, RESPONSE, STREAM, ERROR), priorities, correlation IDs, and TTL. |
| **Agent Lifecycle** | The state machine governing agent status: REGISTERED → IDLE → WORKING → COMPLETE (or ERROR, TIMEOUT, DEREGISTERED). Managed by the Agent Registry. |
| **Agent Message Bus** | An in-memory pub/sub message bus for inter-agent communication. Supports request/response patterns with timeout and wildcard subscribers. |
| **Agent Registry** | Central registry for agent discovery, capability lookup, health monitoring, and lifecycle management. Used by the AI CEO to find agents for task execution. |
| **Agent Result** | The output of an agent's task execution — contains success status, summary, artifacts, metrics, duration, and optional error message. |
| **AI CEO** | The strategic core of AIOS — responsible for understanding user requests, decomposing them into tasks, selecting agents, monitoring execution, and synthesizing results. Implements the end-to-end pipeline: analyze → plan → select → execute → synthesize. |
| **AIOS** | Artificial Intelligence Operating System — an AI-native platform where AI serves as the central operating layer of the computer, orchestrating agents, tools, and workflows. |
| **AIOS Server** | Headless server mode for remote AIOS execution. Manages client sessions, processes requests through the AI CEO, and provides server statistics. |
| **Autonomy Level** | A scale (L0–L4) defining how much freedom an AI agent has to act without human approval. Ranges from L0 (Manual — every action requires approval) to L4 (Fully Autonomous within boundaries). |
| **Circuit Breaker** | A fault-tolerance pattern in the Retry Engine. Three states: CLOSED (normal), OPEN (failing — rejects requests), HALF_OPEN (testing recovery). Prevents cascading failures. |
| **Command Interface** | The JARVIS UI's primary interaction mode — a chat-like interface where users type commands that are processed by the AI CEO through a WebSocket connection. |
| **Configuration Schema** | Pydantic models defining valid configuration for all AIOS components: logging, plugins, memory (5 tiers), events, workflow, and daemon. Validated and loaded by the ConfigManager. |
| **Connection Manager** | Manages WebSocket connections for real-time communication. Supports connect, disconnect, and broadcast operations for pushing updates to all connected clients. |
| **DAG (Directed Acyclic Graph)** | A task dependency graph used by the Workflow Engine. Supports topological sort (Kahn's algorithm), cycle detection (DFS with coloring), and execution levels for parallel task execution. |
| **Dead Letter Queue (DLQ)** | Storage for tasks that have permanently failed after exhausting all retry attempts. Contains the task, error details, and retry history for later analysis. |
| **Decision Engine** | Subsystem for multi-option analysis and recommendations. Evaluates options against criteria, assesses risks, calculates confidence scores, and determines if human approval is needed. |
| **Decision Level** | Complexity classification for decisions: TRIVIAL (L0 — auto-decide), SIMPLE (L1 — rule-based), MODERATE (L2 — heuristic), COMPLEX (L3 — multi-factor), STRATEGIC (L4 — deep analysis, human decides). |
| **Delivery Guarantee** | Event delivery semantics: AT_MOST_ONCE (fire and forget), AT_LEAST_ONCE (retry until acknowledged), EXACTLY_ONCE (deduplicated delivery). |
| **Event Bus** | The central communication backbone — a publish/subscribe message broker with SQLite persistence, pattern-based subscriptions, retry delivery, and event history/replay capabilities. |
| **Event Category** | Classification of events for routing: USER, AGENT, WORKFLOW, SYSTEM, MEMORY, PLUGIN, ERROR. |
| **Event Metadata** | Delivery and auth metadata attached to every event: priority, TTL, max retries, auth user/session/permissions. |
| **Hybrid Search** | Knowledge Base search combining semantic (vector similarity) and keyword (text matching) approaches using Reciprocal Rank Fusion (RRF) for merged, ranked results. |
| **InMemoryStore** | An LRU-capped in-memory storage backend used by Session Memory. Supports CRUD, search, TTL-based expiration, and configurable capacity. |
| **JARVIS** | Just A Rather Very Intelligent System — the Stark System-inspired web UI for AIOS. Features real-time WebSocket communication, TTS/STT via Web Speech API, agent monitoring, and holographic animations. |
| **Knowledge Base** | Document index with embedding computation and vector search. Supports semantic search (cosine similarity), keyword search (SQL text matching), and hybrid search (RRF fusion). Uses local character n-gram hashing for embeddings (no external API). |
| **Knowledge Graph** | Entity-relationship store with SQLite persistence. Supports entity CRUD, typed relationships, neighbor queries, and BFS path finding between entities. |
| **LLM Provider Abstraction** | Design principle that all model interactions go through a unified interface, enabling provider swapping (OpenAI, Anthropic, Ollama, etc.) without code changes. |
| **Memory Router** | Entry point for cross-tier memory queries. Searches from fastest (Session) to slowest (Knowledge Graph), deduplicates results, and ranks by relevance score. |
| **Memory Summarizer** | Heuristic-based summarization tool. Generates key summaries (namespace grouping, entry counts) and content summaries (structured extraction, text truncation). No LLM required. |
| **Memory Tier** | A level of memory distinguished by scope and persistence: Session (ephemeral, LRU), User (long-lived, SQLite), Project (project lifetime, SQLite), Knowledge Base (permanent, SQLite), Knowledge Graph (permanent, SQLite). |
| **Message Priority** | Priority levels for agent messages: LOW, NORMAL, HIGH, CRITICAL. |
| **Observability Stack** | Four-pillar monitoring: structured logging (structlog), metrics (Prometheus), tracing (OpenTelemetry), audit (immutable ledger). |
| **Planner** | Analyzes user requests and decomposes them into task plans. Detects request type (development, research, deployment, security, etc.), assesses complexity, extracts required capabilities, and computes task dependencies. |
| **Plugin Sandbox** | Subprocess-based isolation for plugin execution. Provides timeout enforcement, resource limits (CPU, memory), JSON communication protocol, and automatic cleanup. |
| **Priority Aging** | Mechanism that escalates task priority in the Priority Queue when tasks have been waiting beyond a configurable timeout. Prevents starvation of lower-priority tasks. |
| **Priority Queue** | Multi-level task queue with four priority levels (CRITICAL, HIGH, MEDIUM, LOW), FIFO ordering within each level, and priority aging for starvation prevention. |
| **Progressive Autonomy** | The principle that AI agents earn trust gradually — starting with manual approval (L0) and progressing toward autonomous operation (L4) as reliability is demonstrated. |
| **Retry Engine** | Manages task retry with exponential backoff, configurable jitter, circuit breaker pattern, and dead letter queue for permanently failed tasks. Pre-defined strategies: fast, default, aggressive, none. |
| **Scheduler** | Async task scheduler for one-time delayed and recurring execution. Configurable check interval, cancel/list operations, and error logging for failed callbacks. |
| **Session Memory** | Ephemeral, short-term memory for the current AIOS session. Features LRU eviction, TTL-based expiration, conversation storage, and automatic summarization for long sessions. |
| **SQLiteStore** | Persistent storage backend using SQLite. Supports CRUD, search (FTS or LIKE), TTL-based expiration, and tag-based filtering. Used by User, Project, Knowledge Base, and Knowledge Graph memories. |
| **Stark System Aesthetic** | The visual design language of the JARVIS UI — dark backgrounds, cyan/blue glow effects, particle networks, holographic scan lines, grid overlays, and Orbitron typography. Inspired by Iron Man's JARVIS system. |
| **Sync Engine** | State synchronization system for multi-device scenarios. Supports version tracking, conflict resolution (last-write-wins), namespace isolation, checksum validation, and batch manifests. |
| **Task** | A single unit of work in a workflow. Contains ID, name, type, priority, status, dependencies, payload, result, timeout, and retry configuration. Created via `Task.create()` factory. |
| **Task Manager** | Manages task lifecycle with validated status transitions: PENDING → READY → RUNNING → COMPLETED/FAILED/TIMEOUT. Supports retry (FAILED → PENDING), duration tracking, and query by status/type. |
| **Task Priority** | Execution priority levels for tasks: CRITICAL (0), HIGH (1), MEDIUM (2), LOW (3). Controls ordering in the Priority Queue. |
| **Task Status** | Lifecycle states: PENDING, READY, BLOCKED, RUNNING, COMPLETED, FAILED, CANCELLED, TIMEOUT. Each with validated transitions enforced by the Task Manager. |
| **Workflow** | A collection of tasks forming a complete executable unit. Tasks can have dependencies forming a DAG. Tracks aggregate status and progress via `status()` and `progress()` properties. |
| **Workflow Engine** | Orchestrator that manages multi-task workflow execution. Validates DAG, publishes lifecycle events, dispatches tasks to registered executors, handles dependency-driven execution, and supports cancel operations. |
| **WebSocket** | Real-time bidirectional communication protocol used by the JARVIS UI for instant command/response with the AI CEO. |


## Acronyms

| Acronym | Expansion |
|---|---|
| AIOS | Artificial Intelligence Operating System |
| CEO | Chief Executive Officer (in AI CEO — strategic orchestrator) |
| CLI | Command-Line Interface |
| DAG | Directed Acyclic Graph |
| DLQ | Dead Letter Queue |
| gRPC | gRPC Remote Procedure Calls |
| JARVIS | Just A Rather Very Intelligent System |
| JWT | JSON Web Token |
| K8s | Kubernetes |
| LLM | Large Language Model |
| LTS | Long-Term Support |
| LRU | Least Recently Used |
| MVP | Minimum Viable Product |
| OIDC | OpenID Connect |
| PVC | Persistent Volume Claim |
| REPL | Read-Eval-Print Loop |
| RRF | Reciprocal Rank Fusion |
| SAML | Security Assertion Markup Language |
| SQL | Structured Query Language |
| SSO | Single Sign-On |
| STT | Speech-to-Text |
| TLS | Transport Layer Security |
| TTL | Time-to-Live |
| TTS | Text-to-Speech |
| UI | User Interface |

---

## See Also

- [Architecture Overview](../architecture/ARCHITECTURE.md)
- [Design Principles](../core/PRINCIPLES.md)
- [Development Phases](../phases/README.md)
