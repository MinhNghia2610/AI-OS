# Decision Engine

> **📝 Status:** ✅ Complete — Implemented in Phase 4

---

## Overview

The Decision Engine is the subsystem responsible for multi-option analysis, risk assessment, and recommendation generation. It is invoked by the AI CEO when complex decisions require evaluating multiple alternatives.

## Implementation

The Decision Engine is implemented in `aios/ceo/decision.py` as the `DecisionEngine` class.

### Analysis Flow

```
Input: DecisionRequest { context, options?, constraints?, preferences? }
                 │
                 ▼
        Decision Engine
        ├── 1. Determine decision level (L0–L4)
        ├── 2. Generate options if none provided
        ├── 3. Score each option against criteria
        ├── 4. Rank options by score
        ├── 5. Assess risks and trade-offs
        └── 6. Calculate confidence
                 │
                 ▼
Output: DecisionResult { recommendation, analysis, risks, confidence }
```

### Decision Levels

| Level | Name | Complexity | Human Involvement |
|---|---|---|---|
| **L0 — TRIVIAL** | Auto-decide | < 5 words, no options | None |
| **L1 — SIMPLE** | Rule-based | Short text, few options | Inform after |
| **L2 — MODERATE** | Heuristic | > 3 options | Approve before |
| **L3 — COMPLEX** | Multi-factor | Long context, many options | Present alternatives |
| **L4 — STRATEGIC** | Deep analysis | High-risk keywords (deploy, delete, security) | Human decides |

### Scoring Algorithm

Each option is scored (0.0–1.0) based on:

1. **Base Score**: 0.5
2. **Pros/Cons Ratio**: +0.2 × (pros/total - 0.5)
3. **Risk Adjustment**: +0.1 (low), +0.0 (medium), -0.1 (high)
4. **Effort Adjustment**: +0.05 (low), +0.0 (medium), -0.05 (high)
5. **Preference Matching**: +0.05 per matched preference

### Confidence Calculation

```
confidence = top_score × 0.7 + margin × 0.3
where margin = top_score - runner_up_score
then multiplied by level factor (0.6–1.0)
```

### Example

```python
from aios.ceo.decision import DecisionEngine, DecisionRequest, DecisionOption

engine = DecisionEngine()

options = [
    DecisionOption(
        name="PostgreSQL",
        description="Relational database",
        pros=["ACID compliant", "Mature ecosystem", "Great tooling"],
        cons=["Vertical scaling only", "Schema rigidity"],
        risk_level="low",
    ),
    DecisionOption(
        name="MongoDB",
        description="NoSQL document database",
        pros=["Horizontal scaling", "Flexible schema", "Fast prototyping"],
        cons=["Eventual consistency", "Join limitations"],
        risk_level="medium",
    ),
]

request = DecisionRequest(
    context="Choose a database for a new SaaS application",
    options=options,
)
result = engine.analyze(request)
# result.recommendation → "PostgreSQL"
# result.confidence → 0.72
# result.risks → ["Low confidence in 'MongoDB' — consider alternatives"]
```

---

## Related Components

| Component | Relationship |
|---|---|
| [AI CEO](AI_CEO.md) | Primary consumer of Decision Engine results |
| [Memory System](MEMORY_SYSTEM.md) | Historical decisions for context |
| [Workflow Engine](../architecture/ARCHITECTURE.md) | May trigger decision points during execution |
