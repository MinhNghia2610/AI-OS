"""OpenTelemetry tracing for AIOS (ADR-011 — Tracing pillar).

Provides the OpenTelemetry SDK tracer setup, per-request span middleware,
and helpers for propagating the trace ID into structured logs and events.

Tracing is **opt-in** (ADR-011 compliance: *"No telemetry or data
collection without explicit user consent"*). It is enabled by passing an
``exporter`` / ``endpoint`` / ``console=True`` to :func:`setup_tracing`,
or by setting the ``AIOS_OTEL_ENDPOINT`` or ``AIOS_OTEL_CONSOLE``
environment variables. When disabled, all helpers are no-ops backed by
OpenTelemetry's default proxy tracer, so instrumentation code is safe to
call unconditionally.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any

import structlog
from fastapi import Request, Response
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.trace import ProxyTracerProvider
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)

_active = False
# Module-owned provider so ``setup_tracing`` can be called repeatedly (e.g.
# per test) — opentelemetry-api only allows the global provider to be set
# once per process, so we hand out tracers from our own provider directly.
_provider: TracerProvider | None = None


def setup_tracing(
    service_name: str = "aios",
    *,
    endpoint: str | None = None,
    console: bool = False,
    exporter: Any = None,
) -> bool:
    """Configure the OpenTelemetry SDK tracer provider (idempotent).

    Args:
        service_name: Service name reported as the ``service.name`` resource.
        endpoint: OTLP HTTP trace endpoint
            (e.g. ``http://localhost:4318/v1/traces``).
        console: If True, export finished spans to stdout.
        exporter: Optional span exporter override (e.g. an
            ``InMemorySpanExporter`` in tests).

    Returns:
        True if tracing was enabled; False when no exporter is configured
        (tracing stays disabled — opt-in only).
    """
    global _active, _provider
    if _active:
        return True

    endpoint = (
        endpoint
        or os.environ.get("AIOS_OTEL_ENDPOINT")
        or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    )
    console = console or os.environ.get("AIOS_OTEL_CONSOLE", "").lower() in {"1", "true", "yes"}

    if exporter is None and not endpoint and not console:
        return False

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # noqa: PLC0415
                OTLPSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        except ImportError:
            logger.warning(
                "opentelemetry-exporter-otlp-proto-http is not installed — "
                "falling back to the console exporter"
            )
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif console:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    _provider = provider
    # Best-effort global install: opentelemetry-api only honors the first
    # ``set_tracer_provider`` per process, so skip it once already installed.
    if isinstance(trace.get_tracer_provider(), ProxyTracerProvider):
        trace.set_tracer_provider(provider)
    _active = True
    logger.info("OpenTelemetry tracing enabled (service=%s)", service_name)
    return True


def shutdown_tracing() -> None:
    """Shut down the module-owned provider and disable tracing."""
    global _active, _provider
    _active = False
    if _provider is not None:
        try:
            _provider.shutdown()
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("Tracer provider shutdown failed: %s", exc)
        _provider = None


def tracing_active() -> bool:
    """Whether the OpenTelemetry SDK tracer is active."""
    return _active


def get_tracer(name: str) -> trace.Tracer:
    """Get a tracer by name (no-op tracer when tracing is disabled)."""
    if _provider is not None:
        return _provider.get_tracer(name)
    return trace.get_tracer(name)


def current_trace_id() -> str | None:
    """Return the current span's trace ID as 32-char hex, or None."""
    span = trace.get_current_span()
    span_context = span.get_span_context()
    if span_context.is_valid:
        return format(span_context.trace_id, "032x")
    return None


@contextmanager
def trace_span(
    name: str,
    attributes: dict[str, Any] | None = None,
) -> Iterator[trace.Span | None]:
    """Run a block inside a traced span (no-op when tracing is disabled).

    Args:
        name: Span name.
        attributes: Optional attributes to set on the span.
    """
    if not _active:
        yield None
        return
    tracer = get_tracer("aios")
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                span.set_attribute(key, value)
        yield span


class TracingMiddleware(BaseHTTPMiddleware):
    """Start a server span per HTTP request and bind ``trace_id`` to logs.

    When tracing is disabled the middleware is a transparent pass-through.
    When enabled, each request gets a ``SERVER`` span carrying HTTP
    attributes, and the trace ID is bound to structlog context vars so
    every log line emitted during the request is correlated with its trace.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if not _active:
            return await call_next(request)

        tracer = get_tracer("aios.http")
        span = tracer.start_span(
            f"{request.method} {request.url.path}",
            kind=trace.SpanKind.SERVER,
        )
        with trace.use_span(span, end_on_exit=True):
            span.set_attribute("http.request.method", request.method)
            span.set_attribute("url.path", request.url.path)
            if request.client is not None:
                span.set_attribute("client.address", request.client.host)

            trace_id = current_trace_id()
            if trace_id is not None:
                structlog.contextvars.bind_contextvars(trace_id=trace_id)

            try:
                response = await call_next(request)
                span.set_attribute("http.response.status_code", response.status_code)
                return response
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(trace.Status(trace.StatusCode.ERROR, description=str(exc)[:512]))
                raise
            finally:
                if trace_id is not None:
                    structlog.contextvars.unbind_contextvars("trace_id")
