"""Tests for the AIOS observability stack (ADR-011).

Covers the three new pillars:
- Metrics: Prometheus /metrics endpoints, HTTP middleware, event-bus counter
- Tracing: OpenTelemetry SDK setup, per-request spans, trace-ID helpers
- Audit: immutable append-only JSONL ledger with PII redaction
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from aios.agents.base import AgentAssignment
from aios.ceo.orchestrator import AICEO
from aios.ceo.planner import TaskPlan
from aios.cloud.api import create_cloud_router
from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory
from aios.jarvis.server import create_app
from aios.llm import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    LLMProvider,
    Message,
    ProviderCapabilities,
    ProviderConfig,
)
from aios.llm.registry import LLMRegistry, register_provider_type
from aios.observability import audit as obs_audit
from aios.observability import metrics as obs_metrics
from aios.observability import tracing as obs_tracing
from aios.workflow.base import Task, TaskResult, TaskStatus, Workflow
from aios.workflow.engine import WorkflowEngine

# ═══════════════════════════════════════════════════════════════
# Metrics (Prometheus)
# ═══════════════════════════════════════════════════════════════


class TestMetrics:
    def test_jarvis_metrics_endpoint(self) -> None:
        """create_app() should expose a Prometheus /metrics endpoint."""
        app = create_app()
        client = TestClient(app)
        response = client.get("/metrics")
        assert response.status_code == 200
        assert "text/plain" in response.headers.get("content-type", "")
        body = response.text
        assert "aios_http_requests_total" in body
        assert "aios_http_request_duration_seconds" in body
        assert "aios_events_published_total" in body
        assert "aios_uptime_seconds" in body

    def test_metrics_middleware_records_http_metrics(self) -> None:
        """Hitting a route should increment the HTTP request counter."""
        app = create_app()
        client = TestClient(app)
        client.get("/api/status")
        client.get("/api/agents")
        total = obs_metrics.get_metric_value(
            "aios_http_requests_total",
            {"method": "GET", "route": "/api/status", "status": "200"},
        )
        assert total >= 1.0
        # No request should still be in flight after synchronous requests
        assert obs_metrics.get_metric_value("aios_http_requests_in_flight") == 0.0

    def test_cloud_router_exposes_metrics(self) -> None:
        """The cloud router should expose /api/cloud/metrics (ADR-011)."""
        router = create_cloud_router()
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        response = client.get("/api/cloud/metrics")
        assert response.status_code == 200
        assert "aios_http_requests_total" in response.text
        assert "text/plain" in response.headers.get("content-type", "")

    def test_event_bus_publish_records_metric(self) -> None:
        """EventBus.publish should increment the event counter (wired)."""
        bus = EventBus()
        event = AIOSEvent.create("test.bus", "test", EventCategory.SYSTEM, {})
        bus.publish_sync(event)
        value = obs_metrics.get_metric_value(
            "aios_events_published_total", {"event_type": "test.bus"}
        )
        assert value >= 1.0

    def test_observation_helpers(self) -> None:
        """LLM / workflow / agent helpers should populate their metrics."""
        obs_metrics.observe_llm_call("test-provider", "balanced", 0.25)
        obs_metrics.observe_workflow_run("completed")
        obs_metrics.observe_agent_task("developer", "completed")
        assert (
            obs_metrics.get_metric_value(
                "aios_llm_calls_total",
                {"provider": "test-provider", "capability": "balanced"},
            )
            >= 1.0
        )
        assert (
            obs_metrics.get_metric_value("aios_workflow_runs_total", {"status": "completed"}) >= 1.0
        )
        assert (
            obs_metrics.get_metric_value(
                "aios_agent_tasks_total", {"agent": "developer", "status": "completed"}
            )
            >= 1.0
        )
        # Duration distribution: the 0.25s observation must be recorded as a
        # histogram (sum reflects the duration, and the cumulative <=0.25s
        # bucket increments) rather than just a call counter.
        assert (
            obs_metrics.get_metric_value(
                "aios_llm_duration_seconds_sum",
                {"provider": "test-provider", "capability": "balanced"},
            )
            >= 0.25
        )
        assert (
            obs_metrics.get_metric_value(
                "aios_llm_duration_seconds_bucket",
                {
                    "provider": "test-provider",
                    "capability": "balanced",
                    "le": "0.25",
                },
            )
            >= 1.0
        )


# ═══════════════════════════════════════════════════════════════
# Tracing (OpenTelemetry)
# ═══════════════════════════════════════════════════════════════


class TestTracing:
    @pytest.fixture
    def exporter(self) -> Any:
        span_exporter = InMemorySpanExporter()
        assert obs_tracing.setup_tracing("aios-test", exporter=span_exporter)
        yield span_exporter
        obs_tracing.shutdown_tracing()

    def test_tracing_disabled_without_config(self) -> None:
        """setup_tracing() without an exporter should stay disabled (opt-in)."""
        assert not obs_tracing.setup_tracing("noop")
        assert not obs_tracing.tracing_active()

    def test_tracing_active_after_setup(self, exporter: Any) -> None:
        assert obs_tracing.tracing_active()

    def test_span_capture(self, exporter: Any) -> None:
        """Spans created through the SDK tracer should be exported."""
        tracer = obs_tracing.get_tracer("aios.test")
        with tracer.start_as_current_span("test-span") as span:
            span.set_attribute("key", "value")
        spans = exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == "test-span"
        assert spans[0].attributes.get("key") == "value"

    def test_current_trace_id_inside_span(self, exporter: Any) -> None:
        """current_trace_id() should return the active span's trace ID."""
        tracer = obs_tracing.get_tracer("aios.test")
        with tracer.start_as_current_span("tid-span"):
            trace_id = obs_tracing.current_trace_id()
        assert trace_id is not None
        assert len(trace_id) == 32
        assert all(c in "0123456789abcdef" for c in trace_id)

    def test_current_trace_id_none_outside_span(self, exporter: Any) -> None:
        assert obs_tracing.current_trace_id() is None

    def test_trace_span_context_manager(self, exporter: Any) -> None:
        """trace_span() should create and finish a span (and be a no-op when off)."""
        with obs_tracing.trace_span("cm-span", {"attr": 1}) as span:
            assert span is not None
        assert [s.name for s in exporter.get_finished_spans()] == ["cm-span"]

    def test_tracing_middleware_records_request_span(self, exporter: Any) -> None:
        """Each HTTP request should produce a SERVER span with attributes."""
        app = FastAPI()

        @app.get("/hello")
        async def hello() -> dict[str, str]:
            return {"message": "hi"}

        app.add_middleware(obs_tracing.TracingMiddleware)
        client = TestClient(app)
        response = client.get("/hello")
        assert response.status_code == 200

        spans = [s for s in exporter.get_finished_spans() if s.name == "GET /hello"]
        assert len(spans) == 1
        span = spans[0]
        assert span.attributes.get("http.request.method") == "GET"
        assert span.attributes.get("http.response.status_code") == 200
        assert span.kind.name == "SERVER"


# ═══════════════════════════════════════════════════════════════
# Audit (immutable ledger)
# ═══════════════════════════════════════════════════════════════


class TestAuditLedger:
    def test_record_and_read(self, tmp_path: Path) -> None:
        ledger = obs_audit.AuditLedger(str(tmp_path / "audit.jsonl"))
        ledger.record("test.action", actor="user-1", trace_id="abc", detail="hello")
        ledger.record("test.action", actor="user-2")
        entries = ledger.read()
        assert len(entries) == 2
        assert entries[0]["action"] == "test.action"
        assert entries[0]["actor"] == "user-1"
        assert entries[0]["trace_id"] == "abc"
        assert entries[0]["seq"] == 1
        assert entries[1]["seq"] == 2
        assert ledger.count() == 2

    def test_append_only_across_instances(self, tmp_path: Path) -> None:
        """Entries must persist and never be modified across ledger instances."""
        ledger_path = tmp_path / "audit.jsonl"
        obs_audit.AuditLedger(str(ledger_path)).record("first")
        ledger2 = obs_audit.AuditLedger(str(ledger_path))
        ledger2.record("second")
        entries = ledger2.read()
        assert [e["action"] for e in entries] == ["first", "second"]
        assert [e["seq"] for e in entries] == [1, 2]

    def test_pii_redaction(self, tmp_path: Path) -> None:
        ledger = obs_audit.AuditLedger(str(tmp_path / "audit.jsonl"))
        entry = ledger.record(
            "login",
            password="hunter2",
            token="xyz",
            nested={"api_key": "secret", "name": "ok"},
        )
        assert entry["password"] == "[REDACTED]"
        assert entry["token"] == "[REDACTED]"
        assert entry["nested"]["api_key"] == "[REDACTED]"
        assert entry["nested"]["name"] == "ok"

    def test_read_limit(self, tmp_path: Path) -> None:
        ledger = obs_audit.AuditLedger(str(tmp_path / "audit.jsonl"))
        for i in range(5):
            ledger.record(f"action-{i}")
        assert len(ledger.read(limit=2)) == 2
        assert len(ledger.read()) == 5

    def test_read_missing_file(self, tmp_path: Path) -> None:
        ledger = obs_audit.AuditLedger(str(tmp_path / "missing.jsonl"))
        assert ledger.read() == []
        assert ledger.count() == 0


class TestJarvisAuditIntegration:
    def test_empty_command_writes_no_audit(self, tmp_path: Path, monkeypatch: Any) -> None:
        """Empty commands short-circuit before any audit entry is written."""
        audit_path = tmp_path / "audit.jsonl"
        monkeypatch.setenv("AIOS_AUDIT_PATH", str(audit_path))
        app = create_app()
        client = TestClient(app)
        response = client.post("/api/command", json={"command": ""})
        assert response.status_code == 200
        assert not response.json()["success"]
        assert not audit_path.exists()

    def test_command_execution_writes_audit(self, tmp_path: Path, monkeypatch: Any) -> None:
        """Executed commands should append an immutable audit entry."""
        audit_path = tmp_path / "audit.jsonl"
        monkeypatch.setenv("AIOS_AUDIT_PATH", str(audit_path))

        import aios.jarvis.server as server_module

        app = create_app()
        # Drop any ledger cached by an earlier test so the env var above wins
        server_module._audit = None

        async def fake_process(command: str) -> dict[str, Any]:
            return {"success": True, "summary": "ok"}

        assert server_module._ceo is not None
        monkeypatch.setattr(server_module._ceo, "process_request", fake_process)

        client = TestClient(app)
        response = client.post("/api/command", json={"command": "hello"})
        assert response.status_code == 200

        entries = obs_audit.AuditLedger(str(audit_path)).read()
        assert len(entries) == 1
        assert entries[0]["action"] == "command.execute"
        assert entries[0]["actor"] == "user"
        assert entries[0]["command"] == "hello"
        assert entries[0]["success"] is True


# ═══════════════════════════════════════════════════════════════
# Production wiring (helpers must fire from real call sites)
# ═══════════════════════════════════════════════════════════════


class _StubLLMProvider(LLMProvider):
    """Minimal LLM provider for registry wiring tests."""

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(supports_streaming=True)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        return CompletionResponse(content="stub", model=request.model or "stub-model")

    async def complete_stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        yield CompletionChunk(content="stub", done=True)

    async def embed(self, text: str) -> list[float]:
        return []

    def count_tokens(self, text: str) -> int:
        return len(text)


class TestMetricWiring:
    """The observation helpers must be wired into production call sites."""

    @pytest.mark.asyncio
    async def test_llm_registry_wiring(self) -> None:
        """LLM calls should increment aios_llm_calls_total + duration histogram."""
        register_provider_type("obs_stub", _StubLLMProvider)
        registry = LLMRegistry()
        registry.add_provider(
            "obs-primary",
            ProviderConfig(provider_type="obs_stub", model="stub-model"),
        )

        await registry.complete(
            "obs-primary",
            CompletionRequest(messages=[Message(role="user", content="Hi")]),
        )
        await registry.complete_for_capability(
            "capability-light",
            CompletionRequest(messages=[Message(role="user", content="Hi")]),
        )

        assert (
            obs_metrics.get_metric_value(
                "aios_llm_calls_total",
                {"provider": "obs-primary", "capability": "direct"},
            )
            >= 1.0
        )
        assert (
            obs_metrics.get_metric_value(
                "aios_llm_calls_total",
                {"provider": "obs-primary", "capability": "capability-light"},
            )
            >= 1.0
        )
        assert (
            obs_metrics.get_metric_value(
                "aios_llm_duration_seconds_count",
                {"provider": "obs-primary", "capability": "direct"},
            )
            >= 1.0
        )
        # The duration histogram must record the full distribution: a positive
        # sum, and the cumulative +Inf bucket equal to the sample count
        # (prometheus_client histogram invariant).
        assert (
            obs_metrics.get_metric_value(
                "aios_llm_duration_seconds_sum",
                {"provider": "obs-primary", "capability": "direct"},
            )
            > 0.0
        )
        assert obs_metrics.get_metric_value(
            "aios_llm_duration_seconds_bucket",
            {"provider": "obs-primary", "capability": "direct", "le": "+Inf"},
        ) == obs_metrics.get_metric_value(
            "aios_llm_duration_seconds_count",
            {"provider": "obs-primary", "capability": "direct"},
        )

    @pytest.mark.asyncio
    async def test_workflow_engine_wiring(self) -> None:
        """Workflow lifecycle should increment aios_workflow_runs_total."""
        engine = WorkflowEngine()

        def ok(task: Task) -> TaskResult:
            return TaskResult(success=True, output="ok")

        engine.register_executor("obs-type", ok)
        workflow = Workflow.create(name="Observed")
        workflow.add_task(Task.create("Obs", "obs-type"))

        result = await engine.execute_workflow(workflow)
        assert result.status == TaskStatus.COMPLETED
        assert (
            obs_metrics.get_metric_value("aios_workflow_runs_total", {"status": "started"}) >= 1.0
        )
        assert (
            obs_metrics.get_metric_value("aios_workflow_runs_total", {"status": "completed"}) >= 1.0
        )

        # Cancelling a workflow should record the cancelled outcome
        engine.cancel_workflow(engine.list_workflows()[0].id)
        assert (
            obs_metrics.get_metric_value("aios_workflow_runs_total", {"status": "cancelled"}) >= 1.0
        )

    @pytest.mark.asyncio
    async def test_agent_task_wiring(self) -> None:
        """Agent task execution should increment aios_agent_tasks_total."""
        ceo = AICEO()
        task = Task.create(
            name="Obs task",
            task_type="code_generate",
            required_capability="code_generate",
        )
        plan = TaskPlan(plan_id="obs-plan", overview="obs", tasks=[task])
        assignments = {
            task.id: AgentAssignment(
                task_id=task.id,
                agent_id="agent-developer",
                agent_name="Developer",
                capability="code_generate",
            )
        }

        results = await ceo._execute_direct(plan, assignments, {})
        assert len(results) == 1

        assert (
            obs_metrics.get_metric_value(
                "aios_agent_tasks_total",
                {"agent": "agent-developer", "status": "started"},
            )
            >= 1.0
        )
        assert (
            obs_metrics.get_metric_value(
                "aios_agent_tasks_total",
                {"agent": "agent-developer", "status": "completed"},
            )
            >= 1.0
        )
