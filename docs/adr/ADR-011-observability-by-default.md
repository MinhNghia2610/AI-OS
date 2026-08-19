# ADR-011: Observability by Default

- **Status:** ✅ Accepted
- **Area:** Operations
- **Date:** Phase 0

---

## Context

In a system where AI agents make decisions, execute commands, and modify system state, understanding what happened and why is critical. Without built-in observability:
- Users cannot trust the system (they can't see what it's doing)
- Debugging is nearly impossible (agent reasoning is opaque)
- Compliance and audit requirements cannot be met
- System performance cannot be measured or optimized

## Decision

**Every action, decision, and state change in AIOS must be observable** through four pillars:

| Pillar | Tool / Standard | Purpose |
|---|---|---|
| **Logging** | Structured JSON logs | Debugging, operations, troubleshooting |
| **Metrics** | Prometheus-compatible | Performance monitoring, alerting |
| **Tracing** | OpenTelemetry | Distributed request tracing across agents |
| **Audit** | Immutable append-only ledger | Compliance, security, decision history |

Key decisions:
- All logs are structured (JSON), not plain text — enabling programmatic querying
- Every event in the Event Bus carries a `traceId` for end-to-end tracing
- The audit trail is append-only and immutable — no deletions or modifications
- Metrics are real-time (Prometheus scrape) for operational monitoring
- Observability infrastructure is built in from Phase 1, not added later

## Implementation

The four pillars are implemented in the `aios/observability` package
(plus the pre-existing `aios/logging` module):

| Pillar | Module | Implementation |
|---|---|---|
| **Logging** | `aios/logging/setup.py` | structlog JSON output with ISO timestamps, correlation IDs, and rotating file handler |
| **Metrics** | `aios/observability/metrics.py` | Process-local Prometheus registry (`aios_*` metric families), `MetricsMiddleware`, and a `GET /metrics` scrape endpoint (JARVIS at `/metrics`, Cloud at `/api/cloud/metrics`) |
| **Tracing** | `aios/observability/tracing.py` | Opt-in OpenTelemetry SDK tracer (env: `AIOS_OTEL_ENDPOINT` / `AIOS_OTEL_CONSOLE`), per-request spans via `TracingMiddleware`, and `trace_id` bound into structured logs |
| **Audit** | `aios/observability/audit.py` | Immutable append-only JSONL `AuditLedger` (default `~/.aios/audit.jsonl`, override with `AIOS_AUDIT_PATH`) with recursive PII redaction |

**Wiring** — every subsystem feeds the stack through the observation helpers:

- `EventBus.publish` / `publish_sync` → `aios_events_published_total`
- `LLMRegistry` completion paths → `aios_llm_calls_total` + `aios_llm_duration_seconds`
- `WorkflowEngine` lifecycle → `aios_workflow_runs_total` (started / completed / failed / cancelled)
- AI CEO agent execution → `aios_agent_tasks_total` (started / completed / failed)
- JARVIS command execution (REST + WebSocket) → append-only audit entries (`command.execute` / `command.failed`)

## Consequences

### Positive
- **Trust** — Users can see exactly what the system did and why
- **Debugging** — Full traceability from user request to agent actions to system effects
- **Performance** — Metrics enable data-driven optimization
- **Compliance** — Audit trail satisfies regulatory requirements
- **Learning** — Historical data enables system improvement

### Negative
- **Data volume** — Full observability generates significant data (logs, events, traces)
- **Storage cost** — Immutable audit storage grows unboundedly
- **Performance overhead** — Instrumentation adds latency to every operation (mitigated by sampling)
- **Complexity** — Four-pillar observability stack adds infrastructure requirements

### Neutral
- Privacy implications of logging require careful handling (PII redaction)
- Users can configure log levels and retention policies

## Compliance

The normative requirements, each with the implementation that satisfies it and a
concrete command to verify it:

| # | Requirement | Implementation | Verify with |
|---|---|---|---|
| 1 | Metrics exposed in Prometheus-compatible format | `metrics.py` — `GET /metrics` (JARVIS) and `/api/cloud/metrics` (Cloud) | `python3 -m pytest tests/test_observability.py::TestMetrics -q`; live scrape: `curl -s http://127.0.0.1:8765/metrics \| grep '^aios_'` |
| 2 | Every action produces ≥ 1 log entry and ≥ 1 audit entry | structlog (`aios/logging/setup.py`) + `AuditLedger` wired to JARVIS REST/WS command execution | audit side: `python3 -m pytest tests/test_observability.py::TestJarvisAuditIntegration -q`; log side: row 9 |
| 3 | Every event carries a `traceId` | `AIOSEvent.trace_id` auto-generated (uuid4) and propagated to child events | `python3 -m pytest tests/test_event.py -q` |
| 4 | Audit entries are immutable (append-only) | JSONL `AuditLedger` — entries persist across instances, never rewritten | `python3 -m pytest tests/test_observability.py::TestAuditLedger::test_append_only_across_instances -q` |
| 5 | PII automatically redacted (configurable) | recursive redaction in `AuditLedger.record` | `python3 -m pytest tests/test_observability.py::TestAuditLedger::test_pii_redaction -q` |
| 6 | No telemetry or data collection without explicit consent | OTEL opt-in — tracing off unless `AIOS_OTEL_ENDPOINT` / `AIOS_OTEL_CONSOLE` set | `python3 -m pytest tests/test_observability.py::TestTracing::test_tracing_disabled_without_config -q` |
| 7 | LLM latency captured as a distribution | `aios_llm_duration_seconds` histogram with LLM-sized buckets (0.01–300 s) | `python3 -m pytest tests/test_observability.py::TestMetricWiring::test_llm_registry_wiring -q` |
| 8 | Subsystem metrics fire from production call sites | `observe_llm_call`, `observe_workflow_run`, `observe_agent_task` in the LLM registry, workflow engine, and AI CEO | `python3 -m pytest tests/test_observability.py::TestMetricWiring -q` |
| 9 | Logs are structured JSON (not plain text) | structlog JSON renderer with rotating file handler | `python3 -m pytest tests/test_logging.py tests/test_logging_rotation.py -q` |

Full observability compliance pass (runs every check above):

```bash
python3 -m pytest tests/test_observability.py tests/test_event.py \
  tests/test_logging.py tests/test_logging_rotation.py -q
```

> ℹ️ All pytest commands run from the repository root. The `curl` check requires
> a running JARVIS (`aios-jarvis`, default port 8765) and prints every `aios_*`
> metric family (counters, gauges, and the `aios_llm_duration_seconds` histogram).

---

## See Also

- [Principle: Everything Is Observable](../core/PRINCIPLES.md#4-everything-is-observable)
- [Architecture: Observability Layer](../architecture/ARCHITECTURE.md#layer-7-observability-layer)
- [Phase 1: Structured Logging](../phases/PHASE_1_CORE_CLI.md#4-structured-logging)
