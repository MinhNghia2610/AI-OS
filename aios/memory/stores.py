"""Memory storage backends.

Provides two default backends:
- InMemoryStore: Ephemeral, LRU-evicted, thread-safe dict.
- SQLiteStore: Persistent, file-based, with TTL cleanup.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path

from aios.memory.base import MemoryEntry, MemoryStore, MemoryTier, SearchResult

logger = logging.getLogger("aios.memory.stores")


class InMemoryStore(MemoryStore):
    """Ephemeral in-memory store with LRU eviction.

    Thread-safe. Supports optional TTL expiration and
    capacity-based LRU eviction. Ideal for Session Memory.
    """

    def __init__(self, capacity: int = 1000) -> None:
        self._lock = threading.Lock()
        self._capacity = capacity
        # OrderedDict for LRU: most recently accessed items at the end
        self._entries: OrderedDict[str, MemoryEntry] = OrderedDict()

    async def store(self, entry: MemoryEntry) -> None:
        with self._lock:
            self._entries[entry.key] = entry
            self._entries.move_to_end(entry.key)
            self._evict_lru()

    async def get(self, key: str) -> MemoryEntry | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.is_expired():
                del self._entries[key]
                return None
            # Move to end (most recently used)
            self._entries.move_to_end(key)
            return entry

    async def delete(self, key: str) -> bool:
        with self._lock:
            if key in self._entries:
                del self._entries[key]
                return True
            return False

    async def search(
        self,
        query: str,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Simple keyword search — checks if query appears in content."""
        query_lower = query.lower()
        results: list[SearchResult] = []

        with self._lock:
            expired_keys: list[str] = []
            for key, entry in self._entries.items():
                if entry.is_expired():
                    expired_keys.append(key)
                    continue

                # Search content as string
                content_str = json.dumps(entry.content).lower()
                if query_lower in content_str:
                    score = _calculate_relevance(query_lower, content_str)
                    results.append(SearchResult(entry=entry, score=score))

            for key in expired_keys:
                del self._entries[key]

        # Sort by score descending
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    async def list_keys(self) -> list[str]:
        with self._lock:
            self._remove_expired()
            return list(self._entries.keys())

    async def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    async def count(self) -> int:
        with self._lock:
            self._remove_expired()
            return len(self._entries)

    def _evict_lru(self) -> None:
        """Evict the least recently used entries when over capacity."""
        while len(self._entries) > self._capacity:
            self._entries.popitem(last=False)

    def _remove_expired(self) -> None:
        """Remove all expired entries."""
        now = time.time()
        expired = [
            key
            for key, entry in self._entries.items()
            if entry.ttl is not None and (now - entry.timestamp.timestamp()) > entry.ttl.seconds
        ]
        for key in expired:
            del self._entries[key]


class SQLiteStore(MemoryStore):
    """Persistent SQLite-backed store.

    Stores entries as JSON blobs in a local SQLite database.
    Supports TTL expiration cleanup, metadata queries, and
    simple text-based search. Ideal for Project and User Memory.
    """

    def __init__(self, db_path: str = "~/.aios/memory/memory.db") -> None:
        self._db_path = str(Path(db_path).expanduser().resolve())
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self) -> None:
        """Create the database and table if they don't exist."""
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memory_entries (
                    id TEXT PRIMARY KEY,
                    key TEXT UNIQUE NOT NULL,
                    content TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    timestamp REAL NOT NULL,
                    ttl_seconds REAL,
                    source TEXT DEFAULT '',
                    agent_id TEXT DEFAULT '',
                    importance REAL DEFAULT 0.5,
                    tags TEXT DEFAULT '[]',
                    extra TEXT DEFAULT '{}'
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_memory_key ON memory_entries(key)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_memory_tier ON memory_entries(tier)
            """)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        """Create a new database connection."""
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    async def store(self, entry: MemoryEntry) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO memory_entries
                        (id, key, content, tier, timestamp, ttl_seconds,
                         source, agent_id, importance, tags, extra)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.id,
                        entry.key,
                        json.dumps(entry.content),
                        entry.tier.value,
                        entry.timestamp.timestamp(),
                        entry.ttl.seconds if entry.ttl else None,
                        entry.metadata.source,
                        entry.metadata.agent_id,
                        entry.metadata.importance,
                        json.dumps(entry.metadata.tags),
                        json.dumps(entry.metadata.extra),
                    ),
                )
                conn.commit()

    async def get(self, key: str) -> MemoryEntry | None:
        with self._lock:
            with self._connect() as conn:
                self._remove_expired(conn)
                row = conn.execute("SELECT * FROM memory_entries WHERE key = ?", (key,)).fetchone()
                if row is None:
                    return None
                return self._row_to_entry(row)

    async def delete(self, key: str) -> bool:
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute("DELETE FROM memory_entries WHERE key = ?", (key,))
                conn.commit()
                return cursor.rowcount > 0

    async def search(
        self,
        query: str,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Search using SQL LIKE for text matching."""
        query_lower = query.lower()
        pattern = f"%{query_lower}%"
        results: list[SearchResult] = []

        with self._lock:
            with self._connect() as conn:
                self._remove_expired(conn)
                rows = conn.execute(
                    """
                    SELECT * FROM memory_entries
                    WHERE LOWER(content) LIKE ?
                       OR LOWER(key) LIKE ?
                    ORDER BY importance DESC
                    LIMIT ?
                    """,
                    (pattern, pattern, limit),
                ).fetchall()

                for row in rows:
                    entry = self._row_to_entry(row)
                    score = _calculate_relevance(query_lower, json.dumps(entry.content).lower())
                    results.append(SearchResult(entry=entry, score=score))

        results.sort(key=lambda r: r.score, reverse=True)
        return results

    async def list_keys(self) -> list[str]:
        with self._lock:
            with self._connect() as conn:
                self._remove_expired(conn)
                rows = conn.execute("SELECT key FROM memory_entries").fetchall()
                return [row["key"] for row in rows]

    async def clear(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM memory_entries")
                conn.commit()

    async def count(self) -> int:
        with self._lock:
            with self._connect() as conn:
                self._remove_expired(conn)
                row = conn.execute("SELECT COUNT(*) as cnt FROM memory_entries").fetchone()
                return row["cnt"] if row else 0

    def get_by_tier(self, tier: MemoryTier) -> list[MemoryEntry]:
        """Get all entries for a specific tier (non-async for internal use)."""
        with self._lock:
            with self._connect() as conn:
                self._remove_expired(conn)
                rows = conn.execute(
                    "SELECT * FROM memory_entries WHERE tier = ?",
                    (tier.value,),
                ).fetchall()
                return [self._row_to_entry(row) for row in rows]

    def get_by_tag(self, tag: str) -> list[MemoryEntry]:
        """Get all entries with a specific tag (non-async for internal use)."""
        with self._lock:
            with self._connect() as conn:
                self._remove_expired(conn)
                pattern = f'%"{tag}"%'
                rows = conn.execute(
                    "SELECT * FROM memory_entries WHERE tags LIKE ?",
                    (pattern,),
                ).fetchall()
                return [self._row_to_entry(row) for row in rows]

    def _remove_expired(self, conn: sqlite3.Connection) -> None:
        """Remove all expired entries."""
        now = time.time()
        conn.execute(
            "DELETE FROM memory_entries WHERE ttl_seconds IS NOT NULL "
            "AND (? - timestamp) > ttl_seconds",
            (now,),
        )
        conn.commit()

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> MemoryEntry:
        """Convert a SQLite row to a MemoryEntry."""
        from aios.memory.base import MemoryEntry, MemoryMetadata, TTLValue

        ttl = None
        if row["ttl_seconds"] is not None:
            ttl = TTLValue(seconds=int(row["ttl_seconds"]))

        return MemoryEntry(
            id=row["id"],
            key=row["key"],
            content=json.loads(row["content"]),
            tier=MemoryTier(row["tier"]),
            timestamp=datetime.fromtimestamp(row["timestamp"], tz=UTC),
            ttl=ttl,
            metadata=MemoryMetadata(
                source=row["source"] or "",
                agent_id=row["agent_id"] or "",
                importance=row["importance"],
                tags=json.loads(row["tags"]),
                extra=json.loads(row["extra"]),
            ),
        )


def _calculate_relevance(query: str, content: str) -> float:
    """Calculate a simple relevance score.

    Returns a score between 0.0 and 1.0 based on:
    - Exact phrase match (case-insensitive): +0.5
    - Word overlap ratio (case-insensitive): 0.0–0.5
    """
    query_lower = query.lower()
    content_lower = content.lower()

    score = 0.0
    if query_lower in content_lower:
        score += 0.5

    query_words = set(query_lower.split())
    content_words = set(content_lower.split())
    if query_words and content_words:
        overlap = len(query_words & content_words)
        total = len(query_words)
        score += 0.5 * (overlap / total)

    return min(score, 1.0)
