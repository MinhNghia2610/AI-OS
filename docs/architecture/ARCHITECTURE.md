# AIOS Architecture Overview

> *"A system designed to last and evolve for years — where every component is replaceable, every action is observable, and every interaction is event-driven."*

---

## Architectural Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            USER INTERFACES                                  │
│                                                                            │
│   ┌──────────┐   ┌──────────────┐   ┌──────────┐   ┌──────────────────┐   │
│   │   CLI    │   │   Desktop    │   │  Mobile  │   │   REST/GraphQL  │   │
│   │ (aios)   │   │ (JARVIS/TUI) │   │  (Tauri) │   │     API         │   │
│   └────┬─────┘   └──────┬───────┘   └────┬─────┘   └────────┬─────────┘   │
│        │                │                │                  │             │
└────────┼────────────────┼────────────────┼──────────────────┼─────────────┘
         │                │                │                  │
         ▼                ▼                ▼                  ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           COMMUNICATION LAYER                               │
│                                                                            │
│                ┌─────────────────────────────────────────┐                 │
│                │         API Gateway / Router             │                 │
│                │   (Authentication, Rate Limiting,        │                 │
│                │    Request Routing, Load Balancing)      │                 │
│                └──────────────────┬──────────────────────┘                 │
│                                   │                                        │
└───────────────────────────────────┼────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         ORCHESTRATION LAYER                                 │
│                                                                            │
│   ┌─────────────────────────────────────────────────────────────────────┐  │
│   │                          AI CEO                                      │  │
│   │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│   │  │ Requirement  │  │    Task      │  │   Agent      │              │  │
│   │  │  Analysis   │──▶│Decomposition │──▶│  Selection   │              │  │
│   │  └──────────────┘  └──────────────┘  └──────┬───────┘              │  │
│   │                                              │                      │  │
│   │  ┌──────────────┐  ┌──────────────┐  ┌──────▼───────┐              │  │
│   │  │  Progress    │  │   Result     │  │   Quality    │              │  │
│   │  │  Tracking   │  │  Synthesis   │  │  Assurance   │              │  │
│   │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│   └─────────────────────────────────────────────────────────────────────┘  │
│                                                                            │
│   ┌─────────────────────────────────────────────────────────────────────┐  │
│   │                      Workflow Engine                                 │  │
│   │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│   │  │    Task      │  │  Dependency  │  │   Priority   │              │  │
│   │  │   Manager   │  │    Graph     │  │    Queue     │              │  │
│   │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│   │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│   │  │  Retry/      │  │  Schedule    │  │  Parallel    │              │  │
│   │  │  Error       │  │  (Cron)      │  │  Execution   │              │  │
│   │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│   └─────────────────────────────────────────────────────────────────────┘  │
│                                                                            │
│   ┌─────────────────────────────────────────────────────────────────────┐  │
│   │                       Decision Engine                                │  │
│   │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│   │  │  Analysis   │  │  Comparison   │  │  Risk        │              │  │
│   │  │             │  │              │  │  Assessment  │              │  │
│   │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│   │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │  │
│   │  │ Alternative  │  │ Recommendation│  │  Human       │              │  │
│   │  │ Generation   │  │              │  │  Approval    │              │  │
│   │  └──────────────┘  └──────────────┘  └──────────────┘              │  │
│   └─────────────────────────────────────────────────────────────────────┘  │
│                                                                            │
└───────────────────────────────────┬────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           EVENT BUS LAYER                                   │
│                                                                            │
│   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐                    │
│   │   Pub/Sub    │  │  Event Store │  │   Stream     │                    │
│   │   Broker    │  │  (Persisted) │  │  Processor   │                    │
│   └──────────────┘  └──────────────┘  └──────────────┘                    │
│                                                                            │
└───────────────────────┬───────────────────────┬────────────────────────────┘
                        │                       │
                        ▼                       ▼
┌───────────────────────────────────┐ ┌────────────────────────────────────┐
│        AGENT LAYER                │ │       RESOURCE LAYER                │
│                                   │ │                                    │
│  ┌─────────────────────────────┐  │ │  ┌──────────────────────────────┐  │
│  │     Agent Registry          │  │ │  │      Plugin System           │  │
│  │  ├── Developer Agent        │  │ │  │  ├── GitHub Plugin          │  │
│  │  ├── DevOps Agent           │  │ │  │  ├── Docker Plugin          │  │
│  │  ├── Research Agent         │  │ │  │  ├── Browser Plugin         │  │
│  │  ├── Security Agent         │  │ │  │  ├── Database Plugin        │  │
│  │  ├── Database Agent         │  │ │  │  ├── Editor Plugin          │  │
│  │  ├── Documentation Agent    │  │ │  │  ├── AI Model Plugin        │  │
│  │  ├── Marketing Agent        │  │ │  │  ├── Communication Plugin   │  │
│  │  ├── Finance Agent          │  │ │  │  └── Storage Plugin         │  │
│  │  ├── Linux Agent            │  │ │  └──────────────────────────────┘  │
│  │  ├── Design Agent           │  │ │                                    │
│  │  └── Custom Agent SDK       │  │ │  ┌──────────────────────────────┐  │
│  └─────────────────────────────┘  │ │  │      Tool Registry           │  │
│                                   │ │  │  (Discoverable capabilities) │  │
└───────────────────────────────────┘ │  └──────────────────────────────┘  │
                                      └────────────────────────────────────┘
                                               │
                                               ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                           MEMORY & DATA LAYER                               │
│                                                                            │
│   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐                    │
│   │   Session    │  │    User      │  │   Project    │                    │
│   │   Memory    │  │   Memory     │  │   Memory     │                    │
│   └──────────────┘  └──────────────┘  └──────────────┘                    │
│                                                                            │
│   ┌──────────────┐  ┌──────────────┐                                      │
│   │  Knowledge   │  │  Knowledge   │                                      │
│   │     Base     │  │    Graph     │                                      │
│   └──────────────┘  └──────────────┘                                      │
│                                                                            │
└─────────────────────────────────────────────────────────────────────────────┘
┌─────────────────────────────────────────────────────────────────────────────┐
│                         OBSERVABILITY LAYER                                 │
│                                                                            │
│   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│   │   Logging   │  │   Metrics   │  │   Tracing   │  │    Audit    │  │
│   │ (Structured)│  │(Prometheus) │  │(OpenTelemetry)│  │   (Ledger) │  │
│   └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘  │
│                                                                            │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Layer Architecture

The system is organized into **seven numbered layers** (0–6, with Observability as Layer 7 shared across all). These are distinct from the **seven development phases** described in the README — layers describe runtime architecture, phases track project progress.

### Layer 0: User Interfaces

Multiple interfaces, same backend. The presentation layer is entirely decoupled from the core system.

| Interface | Purpose | Technology Considerations |
|---|---|---|
| **CLI** | Primary development interface | Rich terminal UI with `aios` command |
| **Desktop** | Visual desktop environment | JARVIS web UI (FastAPI + WebSocket), Textual TUI, Rust Wayland compositor |
| **Mobile** | On-the-go interaction | React Native or Flutter |
| **API** | Remote access and automation | REST, GraphQL, WebSocket, gRPC |

**Design principle:** All interfaces are equal. No interface is the "primary" interface from the system's perspective. Each interface translates user intent into events and receives event streams to render.

---

### Layer 1: Communication Layer

Centralized entry point that handles all external requests.

**Components:**
- **API Gateway** — Routes requests, handles authentication, rate limiting
- **Authentication Service** — Identity verification and session management
- **Authorization Service** — Permission checking and policy enforcement

---

### Layer 2: Orchestration Layer

The "brain" of AIOS — where intelligence, planning, and decision-making happen.

**Subsystems:**

| Subsystem | Primary Responsibility |
|---|---|
| **AI CEO** | Strategic planning, task decomposition, agent orchestration |
| **Workflow Engine** | Task execution, dependency management, scheduling |
| **Decision Engine** | Multi-option analysis, risk assessment, recommendations |

---

### Layer 3: Event Bus Layer

The "nervous system" of AIOS — all inter-component communication flows through here.

**Key Properties:**
- **Asynchronous** — Components do not wait for responses
- **Persisted** — Events are stored for replay and audit
- **Schema-validated** — Event schemas ensure compatibility
- **Traceable** — Every event belongs to a trace

---

### Layer 4: Agent Layer

Specialized AI agents, each focused on a specific domain.

**Agent Types:**
| Agent | Domain | Example Tasks |
|---|---|---|
| Developer | Software development | Code generation, review, refactoring |
| DevOps | Infrastructure | Deployment, monitoring, CI/CD |
| Research | Information gathering | Web search, documentation reading, analysis |
| Security | System protection | Vulnerability scanning, threat detection |
| Database | Data management | Schema design, query optimization, migration |
| Documentation | Knowledge management | API docs, user guides, system documentation |
| Marketing | Promotion | Content creation, SEO, campaign analysis |
| Finance | Financial operations | Budgeting, invoicing, reporting |
| Linux | System administration | File management, process control, package mgmt |
| Design | Visual design | UI/UX mockups, design system management |

---

### Layer 5: Resource Layer

The "muscles" of AIOS — plugins that connect to external tools and services.

**Plugin Categories:**
| Category | Examples |
|---|---|
| Version Control | GitHub, GitLab, Bitbucket |
| Container & VM | Docker, Podman, systemd-nspawn |
| Web Automation | Browser, Puppeteer, Playwright |
| Databases | PostgreSQL, MySQL, MongoDB, Redis |
| AI Providers | Ollama, OpenAI, Anthropic, Google |
| Editors | VS Code, Vim, JetBrains |
| Communication | Discord, Slack, Email |
| Productivity | Notion, Obsidian, Linear |
| Cloud Services | AWS, GCP, Cloudflare |

---

### Layer 6: Memory & Data Layer

Persistent, multi-tier storage of context, knowledge, and relationships.

**Memory Tiers:**
| Tier | Scope | Persistence | Capacity |
|---|---|---|---|
| Session | Current session | Ephemeral | Small |
| User | Current user | Long-lived | Medium |
| Project | Current project | Project lifetime | Large |
| Knowledge Base | Documents | Permanent | Large |
| Knowledge Graph | Relationships | Permanent | Graph-scalable |

---

### Layer 7: Observability Layer

Complete visibility into system operations.

**Pillars:**
| Pillar | Tool / Approach | Purpose |
|---|---|---|
| Logging | Structured JSON logs | Debugging and operations |
| Metrics | Prometheus-compatible | Performance monitoring |
| Tracing | OpenTelemetry | Distributed request tracing |
| Audit | Immutable append-only ledger | Compliance and security |

**Implementation (`aios/observability/`):**

| Pillar | Component | Notes |
|---|---|---|
| Logging | `aios/logging/setup.py` | structlog JSON logs with correlation IDs |
| Metrics | `aios/observability/metrics.py` | Prometheus registry + `MetricsMiddleware`; `GET /metrics` on JARVIS, `/api/cloud/metrics` on Cloud; events, LLM calls, workflow runs, and agent tasks feed the `aios_*` metric families |
| Tracing | `aios/observability/tracing.py` | Opt-in OTEL tracer (`AIOS_OTEL_ENDPOINT` / `AIOS_OTEL_CONSOLE`); per-request spans; trace IDs in logs |
| Audit | `aios/observability/audit.py` | Append-only JSONL ledger at `~/.aios/audit.jsonl` with PII redaction |

---

## Data Flow: End-to-End Example

Below is a typical interaction flow when a user asks AIOS to implement a new feature:

```
User (CLI): "Add user authentication to the project"
    │
    ▼
[API Gateway] ─→ Authenticate ─→ Authorize
    │
    ▼
[AI CEO]
    ├── 1. Analyze requirement: "Add user auth" → understand scope, tech stack
    ├── 2. Decompose into tasks:
    │     a. Research auth libraries
    │     b. Design database schema
    │     c. Implement registration endpoint
    │     d. Implement login endpoint
    │     e. Add JWT middleware
    │     f. Write tests
    ├── 3. Select agents: Developer, Database, Research, Security
    ├── 4. Create workflow with dependencies
    └── 5. Present plan to user for approval
    │
    ▼
[User approves plan]
    │
    ▼
[Workflow Engine]
    ├── Enqueue tasks with priority and dependencies
    ├── Dispatch to Event Bus
    └── Monitor execution
    │
    ▼
[Event Bus]
    ├── Research task → Research Agent
    ├── Schema design → Database Agent
    ├── Implementation → Developer Agent
    └── Review → Security Agent
    │
    ▼
[Agent Layer]
    ├── Research Agent reads docs, returns recommendations
    ├── Database Agent designs schema, generates migration
    ├── Developer Agent implements code
    └── Security Agent reviews for vulnerabilities
    │
    ▼
[Workflow Engine]
    ├── Collects all results
    ├── Verifies dependencies completed
    └── Signals AI CEO for synthesis
    │
    ▼
[AI CEO]
    ├── Synthesizes results into coherent output
    ├── Performs quality checks
    └── Presents final result to user
    │
    ▼
[User reviews and accepts]
    │
    ▼
[Plugin System]
    ├── Git Plugin: Commit and push code
    ├── Editor Plugin: Open files for review
    └── CI Plugin: Trigger build pipeline
    │
    ▼
[Memory System]
    ├── Store in Project Memory: what was done, why, and how
    ├── Update Knowledge Graph: new entities and relationships
    └── Record in Session Memory: for current context
    │
    ▼
[Observability]
    ├── Log: Complete interaction log
    ├── Metrics: Response time, agent usage, success rate
    ├── Trace: Full distributed trace across all components
    └── Audit: User decision recorded immutably
```

---

## Component Interaction Diagram

```
┌──────────────┐       publish        ┌──────────────┐
│  AI CEO      │──────────────────────▶│  Event Bus   │
│  (Producer)  │                       │  (Broker)   │
└──────────────┘                       └──────┬───────┘
                                              │
                    ┌─────────────────────────┼────────────┐
                    │                         │            │
                    ▼                         ▼            ▼
           ┌──────────────┐          ┌──────────────┐
           │  Agent A     │          │  Agent B     │
           │ (Consumer)   │          │ (Consumer)   │
           └──────┬───────┘          └──────┬───────┘
                  │                         │
                  └──────────┬──────────────┘
                             │
                             ▼
                    ┌────────────────┐
                    │  Plugin System │
                    └───────┬────────┘
                            │
                            ▼
                    ┌────────────────┐
                    │  External API  │
                    │  / Tool        │
                    └────────────────┘
```

---

## State Management

### System States

| State | Description |
|---|---|
| **BOOTING** | System initializing, loading plugins, warming caches |
| **IDLE** | Ready, waiting for user input |
| **PROCESSING** | Actively executing tasks |
| **BUSY** | High load, potential queuing delays |
| **DEGRADED** | Some components unavailable |
| **ERROR** | Critical component failure |
| **SHUTDOWN** | Graceful shutdown in progress |

### Session States

| State | Description |
|---|---|
| **INITIATED** | Session created, user authenticating |
| **ACTIVE** | User interacting with system |
| **IDLE** | No interaction for configured timeout period |
| **LOCKED** | Security lock triggered |
| **EXPIRED** | Session duration exceeded |
| **TERMINATED** | Session ended normally |

---

## Concurrency Model

AIOS uses an **actor-based concurrency model**:

- Each **Agent** is an actor with its own event loop
- Each **Plugin** runs in its own sandboxed process
- The **Event Bus** provides message-passing between actors
- The **Workflow Engine** manages task lifecycles

This model provides:
- **Isolation** — A failing agent doesn't crash the system
- **Scalability** — Agents can be distributed across machines
- **Responsiveness** — Long-running tasks don't block other operations
- **Testability** — Each actor can be tested independently

---

## Fault Tolerance

### Failure Modes

| Failure | Detection | Recovery |
|---|---|---|
| Agent crash | Heartbeat timeout | Workflow Engine reassigns |
| Plugin failure | Health check failure | Plugin Manager restarts |
| LLM provider down | API timeout | Automatic failover to backup provider |
| Database unavailable | Connection pool exhaustion | Read from cache, queue writes |
| Event Bus partition | Cluster health check | Automatic rebalancing |
| Memory corruption | Checksum verification | Restore from last snapshot |

### Retry Strategy

```typescript
interface RetryStrategy {
  maxAttempts: number;       // Default: 3
  initialDelay: number;      // Default: 1 second
  backoffMultiplier: number; // Default: 2
  maxDelay: number;          // Default: 60 seconds
  jitter: number;            // Default: 0.1 (10%)
}
```

---

## Security Architecture

### Authentication Flow

```
User ─→ API Gateway ─→ Auth Service
                          │
                    ┌─────▼──────┐
                    │  Identity  │
                    │  Provider  │
                    │ (Local/OIDC)│
                    └─────┬──────┘
                          │
                    ┌─────▼──────┐
                    │   Issue    │
                    │   Token   │
                    │  (JWT)    │
                    └─────┬──────┘
                          │
User ◀─── Token ──────────┘
```

### Authorization Matrix

| Action | Required Permission | Default |
|---|---|---|
| Read files | `files.read` | Allowed |
| Write files | `files.write` | User must approve |
| Execute commands | `system.execute` | User must approve |
| Access network | `network.access` | Plugin-scoped |
| Modify system | `system.modify` | Admin only |
| Access user data | `user.data.read` | User must approve |

---

## Performance Targets

| Metric | Target | Measurement |
|---|---|---|
| Agent response time | < 100ms (p95) for non-LLM operations; < 5s for LLM-invoked operations | Internal latency tracking |
| Event Bus throughput | > 10,000 events/sec | Load testing |
| Plugin cold start | < 500ms | Startup profiling |
| Memory recall | < 50ms | Query timing |
| Knowledge Graph query | < 200ms | Graph traversal timing |
| Workflow initiation | < 1s | Pipeline timing |
| System boot time | < 5s | Cold start timing |
| Concurrent agents | > 50 | Stress testing |
