# AIOS Applications

> **📝 Status:** ✅ Implemented — long-lived apps running on the AI CEO

---

## Overview

AIOS Applications are long-lived, AI-driven processes that run *within* the AIOS platform. Each app uses the **AI CEO** for orchestration, the **Event Bus** for inter-component communication, and plugins for tool access. Apps are launched as **CEO background tasks** — the CEO continues processing other requests independently after an app starts.

## Architecture

```
Daemon / JARVIS / CLI
         │
         ▼  app_launch (IPC) / direct launch
┌─────────────────────────────────────┐
│            AIOSApp (ABC)            │
│  ┌───────────────┐                 │
│  │  launch()     │  lifecycle:      │
│  │  run(params)  │  CREATED →       │
│  │  cancel()     │  RUNNING →       │
│  └───────────────┘  COMPLETED |     │
│                     FAILED |        │
│                     CANCELLED       │
└───────────────┬─────────────────────┘
                │
        ┌───────┼───────────┐
        ▼       ▼           ▼
   query_ceo()  Event Bus   JARVIS (results)
   (orchestration)  (streaming)  (dashboard)
```

## Implementation

The app framework is implemented in `aios/apps/`:

| Component | File | Description |
|---|---|---|
| **AIOSApp (ABC)** | `base.py` | Base class — lifecycle (`launch`/`cancel`/`run`), CEO queries, event publishing |
| **AppConfig** | `base.py` | App metadata — id, name, version, tags, timeout, network requirement |
| **AppResult** | `base.py` | Execution outcome — success, summary, output, artifacts, duration |
| **AppState** | `base.py` | Lifecycle states: CREATED, RUNNING, COMPLETED, FAILED, CANCELLED |

### App Lifecycle

```
CREATED → RUNNING → COMPLETED (success)
               ↘  → FAILED   (exception or error result)
               ↘  → CANCELLED (via cancel())
```

Apps publish lifecycle events to the Event Bus:
- `app.launched` — app started with params
- `app.stopped` — completed successfully
- `app.error` — failed with error details

## Built-in Applications

All apps are registered with the daemon and launchable via IPC `app_launch`:

| App | ID | Description | Key Agents |
|---|---|---|---|
| **CodeRunner** | `code-runner` | Generate, execute, and analyze code in any language | Developer, Security |
| **Research Assistant** | `research-assistant` | Deep web research with structured reports and source citations | Research, Security |
| **Code Review Bot** | `code-review-bot` | Continuous git monitoring — polls for new commits, analyzes diffs, publishes review results as events | Developer, Security, DevOps |
| **CI/CD Pipeline** | `cicd-pipeline` | Listens to `git.review.result` events; runs multi-stage checkout → build → test → deploy on approved reviews | DevOps |
| **Multi-Repo Bot** | `multi-repo-bot` | Monitors multiple git repositories concurrently, wrapping one CodeReviewBot per repo with aggregate health/status events | Developer, Security |

### Example: Launch via daemon IPC

```json
{ "command": "app_launch", "args": {
    "app": "code-review-bot",
    "params": {
      "repo_path": "/path/to/repo",
      "branch": "main",
      "poll_interval_seconds": 120,
      "max_diff_lines": 500
    }
} }
```

### Application Events

| Event | Meaning |
|---|---|
| `app.launched` | App started |
| `app.stopped` | App completed successfully |
| `app.error` | App failed |
| `app.output` | Streaming output emitted by apps during execution (defined in the event catalog; base lifecycle publishes `app.launched`/`app.stopped`/`app.error`) |
| `git.review.result` | Code review completed (consumed by CICDPipeline) |
| `git.multirepo.status` | Aggregate multi-repo monitoring status |
| `git.multirepo.repo_error` | A specific monitored repo encountered an error |
| `pipeline.*` | CI/CD pipeline lifecycle events (started, stage.*, completed, failed, skipped) |

## Related Components

| Component | Relationship |
|---|---|
| [AI CEO](AI_CEO.md) | Apps are orchestrated by and query the CEO |
| [Event Bus](EVENT_BUS.md) | All app communication and lifecycle events |
| [Agent System](AGENT_SYSTEM.md) | Apps delegate domain work to specialized agents |
| [JARVIS](../phases/PHASE_5_DESKTOP.md) | App results can be streamed to the JARVIS dashboard |
