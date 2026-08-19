# AIOS Infrastructure

> **📝 Status:** ✅ Complete

---

## Development Hardware (Current)

```
┌─────────────────────────────────────────────────────────────────┐
│                    AIOS Development Topology                      │
│                                                                   │
│   MacBook Air M2                                                  │
│   │  • Development workstation                                    │
│   │  • Code editing, documentation, light testing                 │
│   │  • Git client, SSH access to compute nodes                    │
│   │                                                               │
│   └──→ AIOS Runtime (Local)                                       │
│       │  • Full AIOS stack runs locally                           ││   │  • CLI, agents, workflow, memory all local                │
│   │  • 1,914 tests passing, 68% code coverage                │
│       │                                                           │
│       ├──→ Storage                                                │
│       │   │  • SQLite databases for memory persistence            │
│       │   │  • Knowledge base and graph data                     │
│       │   │  • Sync engine state                                  │
│       │   │                                                       │
│       ├──→ Browser (JARVIS UI)                                    │
│       │   │  • Chrome/Edge for WebSocket + TTS/STT               │
│       │   │  • Localhost:8765 for JARVIS interface               │
│       │   │  • Web Speech API for voice                           │
│       │   │                                                       │
│       └──→ Cloud Services                                         │
│           │  • GitHub (code hosting, Actions CI)                  │
│           │  • PyPI (package distribution, future)                │
│                                                                   │
└─────────────────────────────────────────────────────────────────┘
```

## Local Development Setup

### Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | >= 3.12 | Required for typing features |
| pip | Latest | Package management |
| Git | Any | Version control |
| Chrome/Edge | Latest | For JARVIS UI (TTS/STT) |

### Installation

```bash
# Clone the repository
git clone https://github.com/aios/aios.git
cd aios

# Install in development mode
pip install -e ".[dev]"

# Verify installation
python -m aios --version
```

### Running

```bash
# Start the CLI
aios

# Start JARVIS Web UI
aios-jarvis
# Opens at http://127.0.0.1:8765

# Run tests
python -m pytest tests/ -q
```

## Services & Ports

| Service | Port | Protocol | Configurable |
|---|---|---|---|
| JARVIS Web UI | 8765 | HTTP/WebSocket | `start_jarvis(port=...)` |
| AIOS Server | 8766 | TCP | `ServerConfig(port=...)` |
| Daemon Socket | (Unix socket) | IPC | `DaemonConfig(socket_path=...)` |

## Network Requirements

| Service | Port | Protocol | Notes |
|---|---|---|---|
| JARVIS UI | 8765 | HTTP/WS | Web interface and API |
| AIOS Server | 8766 | TCP | Remote execution |
| Daemon IPC | Unix socket | IPC | Local CLI-daemon communication |

## Storage Layout

```
~/.aios/
├── config.yaml          # User configuration
├── plugins/             # Installed plugins
├── memory/
│   ├── user.db          # User memory (SQLite)
│   ├── project.db       # Project memory (SQLite)
│   ├── knowledge.db     # Knowledge base (SQLite)
│   └── graph.db         # Knowledge graph (SQLite)
├── logs/
│   └── aios.log         # Application logs
├── events.db            # Event bus persistence
└── completions/         # Shell completion scripts

.project-dir/
└── .aios/
    ├── config.yaml      # Project configuration
    ├── memory/          # Project memory storage
    └── plugins/         # Project-specific plugins
```

## Docker Deployment

```bash
# Build and run with Docker
docker build -t aios .
docker run -p 8765:8765 -v aios_data:/root/.aios aios

# Or with docker-compose
docker-compose up -d
```

### Docker Compose Service

```yaml
services:
  aios:
    build: .
    ports:
      - "8765:8765"
    volumes:
      - aios_data:/root/.aios
    restart: unless-stopped
```

## Kubernetes Deployment

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: aios
spec:
  replicas: 1
  selector:
    matchLabels:
      app: aios
  template:
    metadata:
      labels:
        app: aios
    spec:
      containers:
      - name: aios
        image: aios:latest
        ports:
        - containerPort: 8765
        volumeMounts:
        - name: aios-data
          mountPath: /root/.aios
```

## Target Production Infrastructure

*To be determined — will depend on deployment scale and requirements.*

Potential components for production:
- **Load Balancer** — Nginx/HAProxy for distributing WebSocket connections
- **Redis** — Session caching and pub/sub scaling
- **PostgreSQL** — Production database (replacing SQLite for multi-user scenarios)
- **Object Storage** — S3/MinIO for knowledge base artifacts
- **Monitoring** — Prometheus + Grafana for metrics and dashboards
- **Reverse Proxy** — Caddy/Nginx for TLS termination and domain routing

## Test & Coverage Summary

| Metric | Value |
|---|---|
| **Total Tests** | **1,914** passed (1,916 collected, 2 skipped) |
| Test Pass Rate | **100%** |
| Code Coverage | **68%** |
| Integration Tests | 14 end-to-end scenarios |
| Memory Tests | 94 |
| Workflow Tests | 66 |
| Agent Tests | 58 |
| Cloud Tests | 174 |
| Distribution Tests | 189 |
| Installer Tests | 128 |
| JARVIS Tests | 124 |
| Apps Tests | 111 |
| TUI Tests | 35 |
| CLI Tests | 153 |
| CEO Tests | 110 |
| Plugins Tests | 211 |
| Full Integration | 14 |

> ℹ️ Per-area counts are approximate (test-function definitions per suite). Unlisted suites include web_search, logging, daemon, config, observability, and LLM; the listed areas therefore do not sum to the total.

---

## Performance Targets

| Metric | Target |
|---|---|
| Agent response time (non-LLM) | < 100ms (p95) |
| Agent response time (LLM) | < 5s |
| Event Bus throughput | > 10,000 events/sec |
| Memory recall | < 50ms |
| Knowledge Graph query | < 200ms |
| Workflow initiation | < 1s |
| System boot time | < 5s |
| Concurrent agents | > 50 |

---

## See Also

- [Architecture Overview](../architecture/ARCHITECTURE.md)
- [Development Phases](../phases/README.md)
- [Docker Setup Documentation](../phases/PHASE_7_DISTRIBUTION.md)
