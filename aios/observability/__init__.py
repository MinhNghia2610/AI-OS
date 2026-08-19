"""AIOS observability stack (ADR-011 — Observability by Default).

Implements three of the four pillars as first-class components:

- ``metrics`` — Prometheus-compatible metrics registry, HTTP middleware,
  and a ``/metrics`` scrape endpoint (Metrics pillar).
- ``tracing`` — OpenTelemetry SDK tracer setup, per-request span middleware,
  and trace-ID helpers for logs and events (Tracing pillar).
- ``audit`` — immutable, append-only JSONL audit ledger with PII redaction
  (Audit pillar).

The Logging pillar is provided by :mod:`aios.logging` (structlog JSON logs).
"""

from aios.observability import audit, metrics, tracing

__all__ = ["audit", "metrics", "tracing"]
