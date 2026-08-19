"""Prometheus metrics for AIOS (ADR-011 — Metrics pillar).

Provides a process-local Prometheus registry with the core AIOS metrics,
a FastAPI middleware that records HTTP traffic, and a ``/metrics`` router
that can be mounted on any server (JARVIS, Cloud, daemon, ...).

Metrics are scraped in real time by Prometheus, satisfying the ADR-011
requirement: *"Metrics must be exposed in Prometheus-compatible format."*
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from starlette.middleware.base import BaseHTTPMiddleware

# Process-local registry so AIOS metrics never collide with metrics
# collected by other prometheus_client users in the same process.
_REGISTRY = CollectorRegistry()

# ── Core metrics ───────────────────────────────────────────────────

_http_requests_total = Counter(
    "aios_http_requests_total",
    "Total HTTP requests handled",
    ("method", "route", "status"),
    registry=_REGISTRY,
)
_http_request_duration_seconds = Histogram(
    "aios_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ("method", "route"),
    registry=_REGISTRY,
)
_http_requests_in_flight = Gauge(
    "aios_http_requests_in_flight",
    "HTTP requests currently being processed",
    ("method",),
    registry=_REGISTRY,
)
_events_published_total = Counter(
    "aios_events_published_total",
    "Events published to the event bus",
    ("event_type",),
    registry=_REGISTRY,
)
_llm_calls_total = Counter(
    "aios_llm_calls_total",
    "LLM completion calls made",
    ("provider", "capability"),
    registry=_REGISTRY,
)
# LLM completions span milliseconds to minutes (streaming, slow models),
# so use buckets sized for LLM latency rather than the HTTP-oriented default
# histogram (which caps at 10s and would collapse slow calls into +Inf).
_LLM_DURATION_BUCKETS: tuple[float, ...] = (
    0.01,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
    120.0,
    300.0,
)

_llm_duration_seconds = Histogram(
    "aios_llm_duration_seconds",
    "LLM call duration in seconds",
    ("provider", "capability"),
    buckets=_LLM_DURATION_BUCKETS,
    registry=_REGISTRY,
)
_workflow_runs_total = Counter(
    "aios_workflow_runs_total",
    "Workflow runs by outcome",
    ("status",),
    registry=_REGISTRY,
)
_agent_tasks_total = Counter(
    "aios_agent_tasks_total",
    "Agent tasks executed by outcome",
    ("agent", "status"),
    registry=_REGISTRY,
)
_uptime_seconds = Gauge(
    "aios_uptime_seconds",
    "Process uptime in seconds",
    registry=_REGISTRY,
)

_START_TIME = time.monotonic()


# ── Observation helpers ────────────────────────────────────────────


def observe_uptime() -> None:
    """Update the process uptime gauge."""
    _uptime_seconds.set(time.monotonic() - _START_TIME)


def observe_event(event_type: str) -> None:
    """Record an event bus publication (wired into ``EventBus.publish``)."""
    _events_published_total.labels(event_type=event_type).inc()


def observe_llm_call(provider: str, capability: str, duration_seconds: float) -> None:
    """Record an LLM completion call and its duration."""
    _llm_calls_total.labels(provider=provider, capability=capability).inc()
    _llm_duration_seconds.labels(provider=provider, capability=capability).observe(duration_seconds)


def observe_workflow_run(status: str) -> None:
    """Record a workflow run outcome (started/completed/failed/cancelled)."""
    _workflow_runs_total.labels(status=status).inc()


def observe_agent_task(agent: str, status: str) -> None:
    """Record an agent task outcome."""
    _agent_tasks_total.labels(agent=agent, status=status).inc()


# ── HTTP middleware ────────────────────────────────────────────────


def _route_label(request: Request) -> str:
    """Best-effort route pattern for a request (limits label cardinality).

    Falls back to the raw URL path when the route has not been resolved
    (e.g. for mounted static files).
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return request.url.path


class MetricsMiddleware(BaseHTTPMiddleware):
    """Record HTTP request metrics for every request (ADR-011)."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        method = request.method
        _http_requests_in_flight.labels(method=method).inc()
        started = time.perf_counter()
        status_code = "500"
        try:
            response = await call_next(request)
            status_code = str(response.status_code)
            return response
        except Exception:
            status_code = "500"
            raise
        finally:
            _http_requests_in_flight.labels(method=method).dec()
            route = _route_label(request)
            duration = time.perf_counter() - started
            _http_requests_total.labels(method=method, route=route, status=status_code).inc()
            _http_request_duration_seconds.labels(method=method, route=route).observe(duration)


# ── Scrape endpoint ────────────────────────────────────────────────


def metrics_response() -> Response:
    """Return the Prometheus exposition format for the AIOS registry."""
    observe_uptime()
    return Response(content=generate_latest(_REGISTRY), media_type=CONTENT_TYPE_LATEST)


def create_metrics_router() -> APIRouter:
    """Create a FastAPI router exposing ``GET /metrics`` (Prometheus scrape)."""
    router = APIRouter(tags=["observability"])

    @router.get("/metrics")
    async def metrics_endpoint() -> Response:
        """Prometheus scrape endpoint (ADR-011 — Metrics pillar)."""
        return metrics_response()

    return router


# ── Introspection (tests / dashboards) ─────────────────────────────


def get_metric_value(name: str, label_values: dict[str, str] | None = None) -> float:
    """Return the summed current value of a metric from the AIOS registry.

    Args:
        name: Metric family name (e.g. ``aios_http_requests_total``).
        label_values: Optional exact label filter.

    Returns:
        Sum of matching sample values (0.0 when the metric has no samples).
    """
    total = 0.0
    # Match on ``sample.name`` rather than ``metric.name``: for counters
    # prometheus_client strips the ``_total`` suffix from the family name.
    for metric in _REGISTRY.collect():
        for sample in metric.samples:
            if sample.name != name:
                continue
            if label_values is None or all(
                sample.labels.get(key) == value for key, value in label_values.items()
            ):
                total += sample.value
    return total
