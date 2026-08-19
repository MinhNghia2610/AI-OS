# ADR-001: AI as Operating Layer

- **Status:** ✅ Accepted
- **Area:** Paradigm
- **Date:** Phase 0

---

## Context

Modern operating systems treat AI as an application running *within* the OS. Users open ChatGPT, Claude, or Gemini in a browser window — the AI is a tool you visit, not a layer you inhabit. This creates fundamental limitations:

- **No system-wide context** — AI cannot observe files, processes, or system state
- **No tool orchestration** — AI cannot coordinate Git, Docker, databases, or editors
- **No persistent memory** — AI loses all context when the session ends
- **No inter-agent coordination** — A single model handles everything poorly

The AIOS project asked: *What if we invert this relationship — AI becomes the OS, not an app within it?*

## Decision

**AIOS will be designed as an AI-native operating layer** that sits on top of Linux and serves as the primary medium through which users interact with their machine.

This means:
- AI observes the entire system state (files, processes, network, hardware)
- AI coordinates multiple specialized sub-agents
- AI maintains persistent, multi-tier memory across sessions
- AI controls system tools (Git, Docker, database, browser, editor)
- AI plans, executes, and reports on multi-step workflows

The human interacts with the AI layer, which in turn orchestrates the underlying Linux system.

## Consequences

### Positive
- System-wide intelligence enables holistic automation impossible in app-level AI
- Users have a single intelligent partner, not fragmented AI tools
- Multi-agent architecture allows specialization (each agent excels at its domain)
- Persistent memory enables learning and adaptation over time

### Negative
- Higher architectural complexity than app-level AI
- Requires deep integration with the underlying OS
- Security surface area is larger — the AI layer has broad system access
- Higher performance requirements for real-time system awareness

### Neutral
- Existing Linux applications continue to work unchanged underneath
- The AI layer adds cognitive capability without modifying the kernel

## Compliance

- Every component must be accessible through the AI layer
- No system operation should be impossible via AI (though all require human approval at appropriate autonomy levels)
- The AI layer must never prevent direct human access to the underlying OS

---

## See Also

- [Vision: AI as an Operating Layer](../core/VISION.md#ai-as-an-operating-layer)
- [ADR-002: Linux as Foundation](ADR-002-linux-foundation.md)
- [ADR-005: Multi-Agent Orchestration](ADR-005-multi-agent-orchestration.md)
