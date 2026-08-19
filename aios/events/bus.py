"""Event Bus — publish/subscribe messaging for the AIOS platform.

Provides:
- In-memory pub/sub for low-latency intra-process communication
- SQLite-backed event persistence for replay and audit
- At-least-once delivery with retry support
- Pattern-based subscription (wildcards, prefixes)
- Thread-safe operations
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from aios.events.event import AIOSEvent, DeliveryGuarantee, EventCategory
from aios.observability.metrics import observe_event

logger = logging.getLogger("aios.events.bus")

# Type alias for event handlers
EventHandler = Callable[[AIOSEvent], None]


class EventBusError(Exception):
    """Raised when an event bus operation fails."""


class EventBus:
    """Core event bus with pub/sub, persistence, and delivery guarantees.

    Thread-safe. Supports async and sync event publishing,
    pattern-based subscriptions, and optional SQLite persistence.

    This is the central nervous system of AIOS — all inter-component
    communication flows through this bus.
    """

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path: str | None = db_path
        self._lock = threading.Lock()
        # Subscribers: event_type_pattern -> list of (handler, guarantee)
        self._subscribers: dict[str, list[tuple[EventHandler, DeliveryGuarantee]]] = defaultdict(
            list
        )
        # History for replay (held in-memory, also persisted if db_path provided)
        self._history: list[AIOSEvent] = []
        self._max_history = 10000
        self._db_path = db_path
        self._running = False

        if db_path:
            self._init_db()

    # ── Initialization ──────────────────────────────────────────────

    def _init_db(self) -> None:
        """Initialize the SQLite event store."""
        assert self._db_path is not None
        path = Path(self._db_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    category TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    trace_id TEXT,
                    parent_event_id TEXT,
                    metadata TEXT NOT NULL DEFAULT '{}'
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_event_type
                ON events(type)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_event_trace
                ON events(trace_id)
            """)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        db_path = self._db_path
        assert db_path is not None
        conn = sqlite3.connect(str(Path(db_path).expanduser().resolve()))
        conn.row_factory = sqlite3.Row
        return conn

    # ── Subscription ────────────────────────────────────────────────

    def subscribe(
        self,
        event_type: str,
        handler: EventHandler,
        guarantee: DeliveryGuarantee = DeliveryGuarantee.AT_LEAST_ONCE,
    ) -> None:
        """Subscribe to events matching a type pattern.

        Supports:
        - Exact match: 'task.completed'
        - Wildcard: 'task.*' (matches task.completed, task.failed, etc.)
        - Prefix: 'workflow.' (matches workflow.created, workflow.started, etc.)

        Args:
            event_type: Type pattern to subscribe to.
            handler: Callback function receiving the event.
            guarantee: Delivery guarantee level.
        """
        with self._lock:
            self._subscribers[event_type].append((handler, guarantee))
            logger.debug("Subscribed to '%s' (total: %d)", event_type, len(self._subscribers))

    def unsubscribe(self, event_type: str, handler: EventHandler) -> bool:
        """Remove a specific subscription.

        Args:
            event_type: The type pattern to unsubscribe from.
            handler: The handler to remove.

        Returns:
            True if the handler was removed, False if not found.
        """
        with self._lock:
            handlers = self._subscribers.get(event_type, [])
            new_handlers = [(h, g) for h, g in handlers if h is not handler]
            if len(new_handlers) == len(handlers):
                return False
            if new_handlers:
                self._subscribers[event_type] = new_handlers
            else:
                del self._subscribers[event_type]
            return True

    def unsubscribe_all(self, event_type: str) -> None:
        """Remove all subscriptions for a type pattern."""
        with self._lock:
            self._subscribers.pop(event_type, None)

    # ── Publishing ──────────────────────────────────────────────────

    async def publish(self, event: AIOSEvent) -> int:
        """Publish an event to all matching subscribers.

        Args:
            event: The event to publish.

        Returns:
            The number of subscribers that received the event.
        """
        observe_event(event.type)
        self._store_event(event)
        self._add_to_history(event)
        return self._dispatch(event)

    def publish_sync(self, event: AIOSEvent) -> int:
        """Synchronous version of publish for non-async contexts."""
        observe_event(event.type)
        self._store_event(event)
        self._add_to_history(event)
        return self._dispatch(event)

    def _dispatch(self, event: AIOSEvent) -> int:
        """Dispatch an event to all matching subscribers."""
        count = 0
        with self._lock:
            for pattern, handlers in list(self._subscribers.items()):
                if self._matches_pattern(event.type, pattern):
                    for handler, guarantee in handlers:
                        try:
                            handler(event)
                            count += 1
                        except Exception as e:
                            logger.error(
                                "Handler error for event %s: %s",
                                event.id,
                                e,
                            )
                            if guarantee == DeliveryGuarantee.AT_LEAST_ONCE:
                                self._schedule_retry(event, handler)
        return count

    def _matches_pattern(self, event_type: str, pattern: str) -> bool:
        """Check if an event type matches a pattern.

        Supports:
        - Exact: 'task.completed' matches 'task.completed'
        - Wildcard: 'task.*' matches 'task.completed', 'task.failed'
        - Prefix: 'workflow.' matches 'workflow.created', 'workflow.started'
        - Global: '*' matches everything
        """
        if pattern == "*":
            return True
        if pattern.endswith("*"):
            prefix = pattern[:-1]
            return event_type.startswith(prefix)
        # Prefix matching: pattern doesn't end with * but is a prefix
        # (e.g., 'workflow.' matches 'workflow.created')
        if not pattern.endswith("*") and event_type.startswith(pattern):
            return True
        return event_type == pattern

    def _schedule_retry(self, event: AIOSEvent, handler: EventHandler) -> None:
        """Schedule a retry for failed event delivery.

        Safely handles sync contexts where no event loop is running.
        """
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._retry_delivery(event, handler))
        except RuntimeError:
            # No event loop running — retry not possible
            pass

    async def _retry_delivery(
        self, event: AIOSEvent, handler: EventHandler, max_retries: int = 3
    ) -> None:
        """Retry delivery with exponential backoff."""
        for attempt in range(max_retries):
            await asyncio.sleep(2**attempt)  # Exponential backoff
            try:
                handler(event)
                logger.info("Retry %d succeeded for event %s", attempt + 1, event.id)
                return
            except Exception as e:
                logger.warning("Retry %d failed for event %s: %s", attempt + 1, event.id, e)
        logger.error("All %d retries exhausted for event %s", max_retries, event.id)

    # ── Persistence ─────────────────────────────────────────────────

    def _store_event(self, event: AIOSEvent) -> None:
        """Persist an event to the SQLite store if configured."""
        if not self._db_path:
            return
        try:
            with self._lock:
                with self._connect() as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO events
                            (id, type, source, category, payload,
                             timestamp, version, trace_id,
                             parent_event_id, metadata)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            event.id,
                            event.type,
                            event.source,
                            event.category.value,
                            json.dumps(event.payload),
                            event.timestamp.isoformat(),
                            event.version,
                            event.trace_id,
                            event.parent_event_id,
                            json.dumps(event.metadata.__dict__),
                        ),
                    )
                    conn.commit()
        except Exception as e:
            logger.warning("Failed to persist event %s: %s", event.id, e)

    def _add_to_history(self, event: AIOSEvent) -> None:
        """Add event to in-memory history (with LRU eviction)."""
        with self._lock:
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history :]

    # ── Query & Replay ──────────────────────────────────────────────

    def get_history(
        self,
        event_type: str | None = None,
        limit: int = 100,
    ) -> list[AIOSEvent]:
        """Get recent event history, optionally filtered by type.

        Args:
            event_type: Optional type filter.
            limit: Maximum events to return.

        Returns:
            List of recent events (newest first).
        """
        with self._lock:
            events = list(self._history)
        events.reverse()
        if event_type:
            events = [e for e in events if e.type == event_type]
        return events[:limit]

    def get_persisted_events(
        self,
        event_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Query persisted events from the SQLite store.

        Args:
            event_type: Optional type filter.
            limit: Maximum events to return.

        Returns:
            List of event dicts (newest first).
        """
        if not self._db_path:
            return []
        with self._connect() as conn:
            if event_type:
                rows = conn.execute(
                    "SELECT * FROM events WHERE type = ? ORDER BY timestamp DESC LIMIT ?",
                    (event_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM events ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(row) for row in rows]

    def replay(
        self,
        event_type: str | None = None,
        limit: int = 100,
    ) -> int:
        """Replay persisted events through the bus.

        Args:
            event_type: Optional type filter for replay.
            limit: Maximum events to replay.

        Returns:
            Number of events replayed.
        """
        if not self._db_path:
            return 0
        events = self.get_persisted_events(event_type=event_type, limit=limit)
        count = 0
        for event_data in events:
            # Create a lightweight event from persisted data
            event = AIOSEvent(
                id=event_data["id"],
                type=event_data["type"],
                source=event_data["source"],
                category=EventCategory(event_data["category"]),
                payload=json.loads(event_data["payload"]),
                timestamp=datetime.fromisoformat(event_data["timestamp"]),
                version=event_data["version"],
                trace_id=event_data["trace_id"],
                parent_event_id=event_data["parent_event_id"],
            )
            self._dispatch(event)
            count += 1
        logger.info("Replayed %d events", count)
        return count

    # ── Stats & Management ──────────────────────────────────────────

    @property
    def subscriber_count(self) -> int:
        """Total number of registered subscriber handlers."""
        with self._lock:
            return sum(len(handlers) for handlers in self._subscribers.values())

    @property
    def history_count(self) -> int:
        """Number of events in the in-memory history."""
        with self._lock:
            return len(self._history)

    @property
    def persisted_count(self) -> int:
        """Number of persisted events in SQLite store."""
        if not self._db_path:
            return 0
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) as cnt FROM events").fetchone()
            return row["cnt"] if row else 0

    def clear_history(self) -> None:
        """Clear in-memory event history."""
        with self._lock:
            self._history.clear()

    def clear_persisted(self) -> None:
        """Clear all persisted events from the SQLite store."""
        if not self._db_path:
            return
        with self._lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM events")
                conn.commit()
