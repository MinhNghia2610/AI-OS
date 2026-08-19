# ADR-005: Multi-Agent Orchestration with AI CEO

- **Status:** ✅ Accepted
- **Area:** Intelligence
- **Date:** Phase 0

---

## Context

AIOS needs to handle diverse tasks — from writing code to managing infrastructure to researching topics. A single monolithic AI model cannot excel at all these domains equally. The alternatives:

| Model | Pros | Cons |
|---|---|---|
| **Single monolithic agent** | Simple to build | Poor specialization, context conflicts, no parallel work |
| **Swarm of equal agents** | Flexible | No coordination, duplicated effort, conflicts |
| **Hierarchical with orchestrator** | Specialization + coordination | More complex to build |

Given AIOS's design goals, a hierarchical model was chosen to balance specialization with coherent orchestration.

## Decision

**AIOS uses a hierarchical multi-agent architecture** with a central **AI CEO** orchestrator and specialized domain agents.

- **AI CEO** — The strategic brain responsible for requirement analysis, task decomposition, agent selection, plan approval, progress tracking, and result synthesis
- **Specialized Agents** — Domain experts (Developer, DevOps, Research, Security, Database, etc.) that execute specific tasks
- **Agent Registry** — Central catalog of agent capabilities, used by the AI CEO for task assignment
- **Agent Communication** — All agent communication flows through the Event Bus

The AI CEO does **not** write code, manage servers, or perform operational work. It analyzes, plans, decides, and orchestrates.

## Consequences

### Positive
- **Specialization** — Each agent can be optimized for its domain (different models, tools, prompts)
- **Parallel execution** — Independent tasks run concurrently across agents
- **Scalability** — New agents can be added without changing existing ones
- **Coherent results** — The AI CEO synthesizes outputs into a unified response
- **Observability** — Each agent's work is isolated and traceable

### Negative
- **Orchestration overhead** — Task decomposition and result synthesis add latency
- **Integration complexity** — Agents must agree on communication protocols and data formats
- **Single point of coordination** — The AI CEO is critical; must be highly reliable (mitigated by event-driven architecture)
- **Cost** — Multiple model invocations per request

### Neutral
- Agent specialization often means different LLM providers for different agents
- Custom agents can be built via the Agent SDK

## Compliance

- All tasks must be dispatched through the AI CEO (not via direct agent-to-agent calls)
- Agents must register their capabilities in the Agent Registry
- Agent outputs must be structured for machine consumption
- The AI CEO must present plans for human approval before execution (at appropriate autonomy levels)

---

## See Also

- [Component: AI CEO](../components/AI_CEO.md)
- [Component: Agent System](../components/AGENT_SYSTEM.md)
- [ADR-006: Actor-Based Concurrency](ADR-006-actor-concurrency-model.md)
- [ADR-007: Progressive Autonomy](ADR-007-progressive-autonomy.md)
