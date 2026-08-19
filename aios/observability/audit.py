"""Immutable audit ledger for AIOS (ADR-011 — Audit pillar).

An append-only JSONL ledger: entries are never modified or deleted once
written, and PII / secret fields are redacted at write time. This
satisfies the ADR-011 compliance requirement: *"Audit entries must be
immutable (append-only)"*.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

# Fields whose values are redacted before an entry is written.
_REDACTED_FIELDS = frozenset(
    {
        "password",
        "passphrase",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "private_key",
    }
)

_REDACTED_VALUE = "[REDACTED]"

_DEFAULT_PATH = "~/.aios/audit.jsonl"


def _redact(value: Any) -> Any:
    """Recursively redact sensitive fields from audit data."""
    if isinstance(value, dict):
        return {
            key: (_REDACTED_VALUE if key.lower() in _REDACTED_FIELDS else _redact(val))
            for key, val in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


class AuditLedger:
    """Append-only, immutable audit ledger.

    Args:
        path: Ledger file path. Defaults to ``~/.aios/audit.jsonl``, or the
            ``AIOS_AUDIT_PATH`` environment variable when set.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path or os.environ.get("AIOS_AUDIT_PATH") or _DEFAULT_PATH).expanduser()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = self._load_seq()

    @property
    def path(self) -> Path:
        """Path to the ledger file."""
        return self._path

    def _load_seq(self) -> int:
        """Recover the last sequence number from an existing ledger."""
        try:
            last = 0
            with self._path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        last = int(json.loads(line).get("seq", 0))
                    except (ValueError, json.JSONDecodeError):
                        continue
            return last
        except FileNotFoundError:
            return 0

    def record(
        self,
        action: str,
        *,
        actor: str = "system",
        trace_id: str | None = None,
        **details: Any,
    ) -> dict[str, Any]:
        """Append a single immutable audit entry and return it.

        Args:
            action: Action identifier (e.g. ``command.execute``).
            actor: Who performed the action (user / system / agent).
            trace_id: Optional distributed tracing ID for correlation.
            **details: Arbitrary JSON-serializable details (PII redacted).
        """
        with self._lock:
            self._seq += 1
            entry: dict[str, Any] = {
                "seq": self._seq,
                "id": uuid.uuid4().hex[:16],
                "timestamp": time.time(),
                "action": action,
                "actor": actor,
                "trace_id": trace_id,
            }
            entry.update(_redact(details))
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, default=str) + "\n")
            return entry

    def read(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Read entries in chronological order (oldest first).

        Args:
            limit: Optional maximum number of entries to return (newest kept).
        """
        entries: list[dict[str, Any]] = []
        try:
            with self._path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except FileNotFoundError:
            return []
        if limit is not None:
            return entries[-limit:]
        return entries

    def count(self) -> int:
        """Number of entries currently in the ledger."""
        return len(self.read())
