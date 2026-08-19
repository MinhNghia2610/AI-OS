# ADR-014: Primary Implementation Language — Python

- **Status:** ✅ Accepted
- **Area:** Technology
- **Date:** Phase 0

---

## Context

AIOS needs a primary implementation language that satisfies a wide range of requirements:

- **CLI binary** with subcommands, REPL mode, shell autocompletion (Phase 1)
- **Plugin system** with dynamic loading, sandboxed execution (Phase 1)
- **Event Bus** with pub/sub, >10k events/sec throughput (Phase 3)
- **Actor-based concurrency** for multi-agent orchestration (Phase 4)
- **Multi-tier memory system** with multiple database backends (Phase 2)
- **LLM provider abstraction** with HTTP streaming (Phase 4)
- **Plugin sandboxing** for security isolation (Phase 1+)
- **Desktop environment** — Web-based JARVIS UI (Phase 5)
- **Cross-platform Linux support** on any distribution
- **Performance targets** — <100ms non-LLM ops, <500ms cold start, <5s boot
- **Open source community** — low barrier for external contributors
- **AI/LLM ecosystem** — ability to leverage the richest ML library ecosystem

Four candidate languages were evaluated: Go, Rust, Python, TypeScript.

| Language | CLI | Sandbox | Concurrency | Perf | LLM Eco | Learning | 
|---|---|---|---|---|---|---|
| **Go** | ⭐⭐⭐ | ⭐⭐ WASM | ⭐⭐ Go channels | ⭐⭐ Good | ⭐⭐ Good | ⭐⭐⭐ Easy |
| **Rust** | ⭐⭐⭐ | ⭐⭐⭐ WASM native | ⭐⭐⭐ Actix/Tokio | ⭐⭐⭐ Max | ⭐⭐ Growing | ⭐ Steep |
| **Python** | ⭐⭐ Typer/Click | ⭐⭐ Subprocess/WASM | ⭐⭐ asyncio+multiprocessing | ⭐⭐ Adequate | ⭐⭐⭐ Best | ⭐⭐⭐ Easy |
| **TypeScript** | ⭐⭐ Good | ⭐⭐ VM | ⭐⭐ Event loop | ⭐⭐ Good | ⭐⭐⭐ Good | ⭐⭐ Moderate |

## Decision

**AIOS will use Python as its primary implementation language**, with Rust reserved for performance-critical sandboxing (the desktop layer is Python-based).

### Mitigation Strategy for Python's Known Trade-offs

| Concern | Mitigation |
|---|---|
| **CLI startup latency** | Use a long-running daemon process (`aiosd`) for the core platform. The `aios` CLI frontend is lightweight and communicates with the daemon via Unix socket or gRPC. Alternatively, use `python -m aios` with lazy imports. |
| **GIL / concurrency** | `asyncio` for I/O-bound operations (HTTP calls, database queries). `multiprocessing` for CPU-bound work (embedding generation, code analysis). Agents run as separate processes. |
| **Actor model (ADR-006)** | Each agent is an isolated process using `multiprocessing.Process`, communicating exclusively through the Event Bus via `asyncio.Queue` bridged to the bus. A supervisor process manages agent lifecycle (spawn, health check via heartbeat, restart on failure). Message-passing uses structured events validated by `pydantic`. This maps directly to ADR-006's actor requirements. |
| **Plugin sandboxing** | Subprocess isolation with Linux namespaces/cgroups for untrusted plugins. WASM runtime via `wasmtime-py` for sandboxed execution. Trusted Python plugins use import isolation. |
| **Packaging / distribution** | `uv`/`pip` for development. `PyInstaller` or `Nuitka` for single-binary production builds. Optional Docker/podman container images. |
| **Performance** | Hot paths optimized with C extensions (Rust via PyO3, C via Cython). The Event Bus and memory router are I/O-bound, not CPU-bound — Python's asyncio handles these well. |

### Layer Breakdown

| Layer | Language | Phase | Rationale |
|---|---|---|---|
| **Core CLI** (`aios`) | **Python** | Phase 1 | `typer` + `rich` + `questionary` provide best-in-class CLI experience. Fast with lazy imports. Daemon architecture for responsive feel. |
| **Plugin System** | **Python + Rust (WASM)** | Phase 1 | Plugin registry and lifecycle in Python. WASM runtime via `wasmtime-py` for sandboxed plugins. Python plugins via import isolation. |
| **Configuration Manager** | **Python** | Phase 1 | `pydantic` for schema validation. `PyYAML`/`tomllib` for parsing. Layered config with env var overrides. |
| **Structured Logging** | **Python** | Phase 1 | `structlog` for structured JSON logs. `prometheus-client` for metrics. `opentelemetry-python` for tracing. |
| **Event Bus** | **Python** | Phase 3 | `asyncio` pub/sub with `redis-py` or `nats-py` for persistence. Ordered, durable message queues. |
| **Workflow Engine** | **Python** | Phase 3 | DAG scheduling with `networkx` for dependency graphs. `asyncio` for parallel task execution. |
| **Memory System** | **Python** | Phase 2 | SQLAlchemy/psycopg for relational. `redis-py` for cache. `neo4j` driver for graph. Embedding via `sentence-transformers`. |
| **AI CEO** | **Python** | Phase 4 | Native LangChain/LlamaIndex integration. Direct access to the richest LLM ecosystem. Agent orchestration with `asyncio`. |
| **Plugin Sandbox** | **Rust (WASM)** | Phase 1 | `wasmtime-py` provides WASM runtime with memory isolation. Linux namespace/cgroup fallback for subprocess isolation. |
| **Desktop (JARVIS)** | **Python (FastAPI + WebSocket)** | Phase 5 | Web-based JARVIS interface built with FastAPI and WebSocket. Python core communicates directly with the browser. Future native desktop (Tauri) remains an option. |

### Integration Points

Python and Rust communicate through:
1. **PyO3** — Rust libraries exposed as native Python extensions (for hot paths)
2. **WASM** — Rust-compiled WASM modules loaded via `wasmtime-py`
3. **WebSocket** — Real-time bidirectional communication between Python core and JARVIS web UI (replacing the originally planned Tauri gRPC approach)
4. **Unix sockets** — Lightweight IPC between `aios` CLI and `aiosd` daemon

### Key Python Libraries

| Purpose | Library |
|---|---|
| CLI framework | `typer` + `rich` + `questionary` |
| Async runtime | `asyncio` (stdlib) + `anyio` (trio/curio backend support) |
| Data validation | `pydantic` |
| LLM integration | `langchain`, `llama-index`, `openai`, `anthropic` |
| Database | `sqlalchemy`, `psycopg`, `redis-py`, `neo4j` |
| Event bus | `nats-py`, `redis-py` with `orjson`/`msgspec` for fast serialization |
| Graph processing | `networkx` |
| Embeddings | `sentence-transformers` |
| Actor model | `pykka` or custom asyncio actors (`asyncio.Queue` + multiprocessing isolation) |
| Testing | `pytest`, `pytest-asyncio` |
| HTTP/API server | `uvicorn` + `starlette` (or `granian` for higher performance) |
| Packaging | `uv`, `pyinstaller`, `nuitka` |

## Consequences

### Positive
- **Best AI/LLM ecosystem** — Direct access to LangChain, LlamaIndex, transformers, sentence-transformers, and every major LLM provider SDK
- **Fastest development velocity** — Python's expressiveness and REPL-driven development accelerates prototyping
- **Largest contributor pool** — Python developers are the most abundant; open source contributions will be maximized
- **Rich library ecosystem** — Mature libraries for every subsystem (database, CLI, HTTP, parsing, ML)
- **Readable, auditable code** — Aligns with AIOS's "Everything Is Observable" principle
- **Native embedding/ML support** — Embedding generation, vector search, and ML pipelines work directly without FFI
- **Plugin development accessible** — Community members can write plugins in Python without learning Rust/Go

### Negative
- **Startup latency** — Mitigated by daemon architecture (CLI ↔ daemon via socket)
- **GIL on CPU-bound work** — Mitigated by multiprocessing and PyO3 extensions for hot paths
- **Plugin sandboxing in Python** — Untrusted Python code requires subprocess isolation; WASM for higher security
- **Binary distribution** — More complex than Go/Rust single binary; mitigated by PyInstaller
- **Event Bus throughput ceiling** — asyncio handles 10k+ events/sec on modern hardware; beyond that requires optimization or Rust hot path

### Neutral
- Python's dependency management (virtual environments) is familiar to most developers
- The `.py` source visibility aligns with AIOS's open source philosophy
- PyO3 allows incremental optimization of hot paths without rewriting the entire system

## Compliance

- Phase 1 (CLI, Plugin System, Config, Logging) must be implemented in Python
- The core platform daemon (`aiosd`) must use Python
- Performance-critical hot paths may use PyO3 (Rust) or Cython (C) extensions
- Plugin sandboxing must use WASM runtime (`wasmtime-py`) or Linux subprocess isolation
- Desktop (Phase 5) is implemented as a web-based JARVIS UI (FastAPI + WebSocket). A native desktop via Tauri remains a future option.
- Python type annotations must be used throughout for code quality and tooling support

---

## See Also

- [Phase 1: Core CLI](../phases/PHASE_1_CORE_CLI.md)
- [ADR-004: Plugin Architecture](ADR-004-plugin-architecture.md)
- [ADR-006: Actor-Based Concurrency](ADR-006-actor-concurrency-model.md)
- [ADR-002: Linux as Foundation](ADR-002-linux-foundation.md)
