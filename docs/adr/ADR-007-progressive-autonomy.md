# ADR-007: Progressive Autonomy (L0–L4)

- **Status:** ✅ Accepted
- **Area:** Governance
- **Date:** Phase 0

---

## Context

AI systems face a fundamental tension: too little autonomy makes them useless (approval required for every action), while too much autonomy makes them dangerous (unchecked AI actions). The question: *How does AIOS earn and manage autonomy responsibly?*

Two opposing approaches:
- **Always-ask** — Bureaucratic, frustrating for users
- **Always-act** — Dangerous, no human oversight

## Decision

**AIOS uses a progressive autonomy model with five levels (L0–L4).** Autonomy is granted gradually based on demonstrated reliability and user trust.

| Level | Name | Behavior |
|---|---|---|
| **L0** | Manual | AI suggests; human must approve every action |
| **L1** | Advisory | AI suggests with detailed reasoning; human approves |
| **L2** | Supervised | AI executes within defined scope; human can intervene |
| **L3** | Delegated | AI executes and reports; human reviews summary |
| **L4** | Autonomous | AI executes, learns, and adapts within boundaries |

Key rules:
- All sessions start at L0 by default
- Autonomy can be granted per-agent, per-task-type, or per-project
- Autonomy is always revocable by the user
- Autonomy grants can have expiration and scope limits
- Critical operations (write, delete, network, configure) always require at least L2 approval

## Consequences

### Positive
- **User trust** — Users can start conservatively and grant autonomy as trust builds
- **Flexibility** — Different autonomy levels for different task types
- **Safety** — Critical actions always require human oversight
- **Learning** — The system can demonstrate reliability before earning more freedom

### Negative
- **Complexity** — Five autonomy levels add governance and policy overhead
- **Granularity** — Users must understand the level model to configure effectively
- **Edge cases** — What happens when a task straddles autonomy levels?

### Neutral
- The AI CEO manages autonomy enforcement through the Policy Framework
- Autonomy levels align with the Decision Engine's decision levels

## Compliance

- Every action must have an associated autonomy level
- The system must log the autonomy level at which each action was taken
- Users must be able to view and revoke current autonomy grants at any time
- Emergency stop must override all autonomy levels
- Default configuration must start at L0 for all operations

---

## See Also

- [Principles: Progressive Autonomy, Human Always Wins, Governance](../core/PRINCIPLES.md)
- [ADR-001: AI as Operating Layer](ADR-001-ai-as-operating-layer.md)
