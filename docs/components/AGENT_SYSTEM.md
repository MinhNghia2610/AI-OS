# Agent System

> **📝 Status:** ✅ Complete — Implemented in Phase 4

---

## Overview

The Agent System manages the lifecycle, communication, and coordination of all specialized AI agents within AIOS. It works closely with the AI CEO (which selects and dispatches tasks) and the Workflow Engine (which manages task execution).

## Agent Lifecycle

```
┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────┐
│REGISTERED│───▶│   IDLE   │───▶│  WORKING │───▶│ COMPLETE │
└──────────┘    └──────────┘    └──────────┘    └──────────┘
                     │               │
                     ▼               ▼
                ┌──────────┐   ┌──────────┐
                │  ERROR   │   │ TIMEOUT  │
                └──────────┘   └──────────┘
                     │               │
                     ▼               ▼
                ┌──────────────────────────┐
                │      DEREGISTERED        │
                └──────────────────────────┘
```

## Agent Structure

| Property | Description |
|---|---|
| **agent_id** | Unique agent identifier (e.g., `agent-developer`) |
| **name** | Human-readable name (e.g., "Developer Agent") |
| **capabilities** | List of typed `AgentCapability` this agent provides |
| **model** | LLM model or heuristic engine powering this agent |
| **status** | Current lifecycle state (`AgentStatus`) |
| **current_task_id** | ID of the currently executing task, if any |

## Agent Types

All 6 specialized agents are implemented in `aios/agents/specialized.py`:

| Agent | ID | Capabilities |
|---|---|---|
| **Developer Agent** | `agent-developer` | code_generate, code_review, code_refactor, code_explain, code_test |
| **Research Agent** | `agent-research` | web_search, document_analysis, fact_check, competitive_analysis, technology_research |
| **DevOps Agent** | `agent-devops` | deploy, ci_cd_setup, monitoring, infrastructure, docker_compose |
| **Security Agent** | `agent-security` | vulnerability_scan, threat_modeling, dependency_check, security_best_practices, secret_detection |
| **Database Agent** | `agent-database` | schema_design, query_optimization, migration_generation, data_modeling, index_analysis |
| **Documentation Agent** | `agent-documentation` | api_docs, user_guide, readme_generation, changelog, docstring_generation |

## Agent Registry

The `AgentRegistry` in `aios/agents/registry.py` provides:

- **Registration** — `register(agent)` adds an agent to the registry
- **Deregistration** — `deregister(agent_id)` removes an agent
- **Capability Discovery** — `find_by_capability(name)`, `find_all_by_capability(name)`, `find_by_category(category)`
- **Keyword Search** — `search_capabilities(query)` for natural language capability discovery
- **Health Monitoring** — `heartbeat(agent_id)`, `get_healthy_agents()` for timeout-based health tracking
- **Statistics** — `get_stats()` returns counts by status and category

## Agent Communication Protocol

The `AgentMessageBus` in `aios/agents/message.py` provides:

- **Message Types** — REQUEST, RESPONSE, STREAM_CHUNK, STREAM_END, CANCEL, ERROR, HEARTBEAT, STATUS, LOG
- **Priorities** — LOW, NORMAL, HIGH, CRITICAL
- **Patterns** — Pub/sub with targeted and wildcard (`*`) subscribers
- **Request/Response** — `request()` with configurable timeout
- **Message Expiry** — TTL-based message expiration

```python
# Example: CEO sends a task to the Developer Agent
msg = AgentMessage(
    source_id="ceo",
    target_id="agent-developer",
    payload={"task": "write_code", "language": "python"},
)
response = await message_bus.request(msg, timeout_seconds=30)
```

---

## Related Components

| Component | Relationship |
|---|---|
| [AI CEO](AI_CEO.md) | Selects and dispatches tasks to agents |
| [Workflow Engine](../architecture/ARCHITECTURE.md) | Manages task execution lifecycle |
| [Event Bus](EVENT_BUS.md) | Agent communication backbone |
| [Plugin System](../architecture/ARCHITECTURE.md) | Tools that agents use to perform work |
