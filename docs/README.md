# AIOS — Artificial Intelligence Operating System

> **From Application to Operating System Layer — AI-Native Computing Redefined.**

---

## Overview

AIOS is an AI-native platform built on Linux that transforms artificial intelligence from a mere application into a core operating layer of the computer. It is not a chatbot, not an ordinary virtual assistant, and not initially a Linux distribution. It is an AI Operating System in the truest architectural sense.

| Attribute | Detail |
|---|---|
| **Codename** | AIOS |
| **Base Platform** | Linux (Arch Linux target) |
| **Primary Language** | Python (core platform) + Rust (sandboxing, desktop, performance-critical hot paths) |
| **License** | MIT |
| **Current Phase** | Phase 7 — Distribution (Substantially Complete) |
| **Repository** | `~/Documents/AI-OS` (local) |

---

## Quick Navigation

| Document | Description |
|---|---|
| [Vision & Philosophy](core/VISION.md) | The "why" behind AIOS — principles, mission, and long-term vision |
| [Architecture Overview](architecture/ARCHITECTURE.md) | High-level system architecture and layer diagram |
| [Architecture Decisions](adr/README.md) | Key architectural decisions with rationale and consequences |
| [Core Components](components/) | Deep dives into each subsystem |
| [AIOS Applications](components/APPS.md) | Long-lived apps running on the AI CEO (Code Runner, Research, Code Review Bot, CI/CD) |
| [Terminal Dashboard (TUI)](components/TUI.md) | Native full-screen terminal desktop environment |
| [Development Phases](phases/) | Detailed roadmap from Phase 0 to Phase 7 |
| [Design Principles](core/PRINCIPLES.md) | The inviolable rules governing all design decisions |
| [Infrastructure](reference/INFRASTRUCTURE.md) | Physical and cloud infrastructure |
| [Glossary](reference/GLOSSARY.md) | Terminology reference |

---

## What AIOS Is

- **An AI-native operating layer** that sits on top of Linux
- **A multi-agent orchestration platform** for coordinating specialized AI agents
- **A plugin-driven ecosystem** where every tool is replaceable
- **An event-driven architecture** where all communication flows through an event bus
- **A memory-augmented system** with multiple tiers of persistent context
- **A decision-support engine** that analyzes, compares, and recommends — but never dictates

## What AIOS Is Not

- **Not a chatbot** — AIOS is an operating paradigm, not a conversational interface
- **Not an ordinary virtual assistant** — AIOS controls tools, manages workflows, and coordinates agents
- **Not initially a Linux distribution** — AIOS starts as a software layer and evolves into a distribution
- **Not locked to any AI provider** — Every LLM component is replaceable

---

## System Architecture at a Glance

```
┌─────────────────────────────────────────────────────────────┐
│                        User Interfaces                      │
│         CLI        Desktop        Mobile        API         │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│                    AI CEO (Strategic Brain)                 │
│   Requirement Analysis | Task Decomposition | Agent         │
│   Selection | Progress Tracking | Result Synthesis          │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│                      Workflow Engine                        │
│     Task Manager | Retry | Scheduling | Dependency Graph    │
│     Priority Queue | Parallel Execution                     │
└──────────────────────────┬──────────────────────────────────┘
                           │
┌──────────────────────────▼──────────────────────────────────┐
│                      Event Bus                              │
│        Async Pub/Sub | Event Logging | Inter-Agent          │
│        Communication | System-Wide Observable Events        │
└──────┬──────────┬──────────┬──────────┬──────────────────-──┘
       │          │          │          │
┌──────▼──┐ ┌─────▼─────┐ ┌─▼────────┐ ┌▼──────────────┐
│ Agent   │ │ Agent     │ │ Agent    │ │ Agent         │
│ System  │ │ System    │ │ System   │ │ System        │
│(Dev,    │ │(Research, │ │(Security,│ │(Database,     │
│ DevOps) │ │ Marketing)│ │ Finance) │ │ Documentation)│
└─────────┘ └───────────┘ └──────────┘ └───────────────┘
       │          │          │          │
┌──────┴──────────┴──────────┴──────────┴───────────────────-─┐
│                      Plugin System                          │
│  GitHub │ Docker │ SSH │ Browser │ DB │ Ollama │ Claude     │
│  OpenAI │ Gemini │ Figma │ VS Code │ Slack │ Email │ Notion │
└─────────────────────────────────────────────────────────────┘
       │          │          │          │
┌──────┴──────────┴──────────┴──────────┴────────────────-────┐
│                      Memory System                          │
│  Session | User | Project | Knowledge Base | Knowledge Graph│
└─────────────────────────────────────────────────────────────┘
```

---

## The Seven Development Phases

> **Note on terminology:** AIOS has two numbering systems — **Development Phases** (the project roadmap below) and **System Layers** (the architectural layers 0–7 described in the Architecture doc). They are numbered independently and serve different purposes. Development phases track *project progress*; system layers describe the *runtime architecture*.

| Phase | Name | Focus |
|---|---|---|
| **Phase 0** | Research & Specification | Vision, requirements, architecture, specification, roadmap |
| **Phase 1** | Core CLI | AIOS CLI, Plugin System, Configuration, Logging |
| **Phase 2** | Memory | Session Memory, Project Memory, Knowledge Base |
| **Phase 3** | Workflow | Planner, Queue, Event Bus, Scheduler |
| **Phase 4** | Multi-Agent | AI CEO, Developer, Research, DevOps, Security |
| **Phase 5** | Desktop | AIOS Desktop Environment |
| **Phase 6** | Cloud | AIOS Server, AIOS Sync, AIOS Enterprise |
| **Phase 7** | Distribution | Full Arch Linux-based AIOS Distribution |

[→ View detailed phase documentation](phases/)

> 💡 **The Vision document** summarizes Phase 0–4 as "the core AIOS platform" and Phase 5–7 as desktop, cloud, and distribution milestones. See [Vision & Philosophy](core/VISION.md) for the high-level roadmap.

---

## Physical Infrastructure (Development Setup)

```
MacBook Air M2  ──→  Compute Node (Mini PC/Server)
                        │
                        ├──→ Storage Node (NAS/TrueNAS)
                        │
                        ├──→ GPU Node (AI Server)
                        │
                        └──→ Cloud (GitHub, Cloudflare, OpenRouter, Backup)
```

[→ See Infrastructure Reference](reference/INFRASTRUCTURE.md) for detailed hardware and network specifications.

---

## License

MIT

---

## Terminology

See the [Glossary](reference/GLOSSARY.md) for definitions of AIOS-specific terms and acronyms.
