"""Core memory abstractions for the AIOS memory system.

Defines the base types, enums, and abstract interfaces
that all memory tiers and backends implement.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class MemoryTier(StrEnum):
    """The six tiers of the AIOS memory architecture.

    Ordered from fastest/least persistent to slowest/most persistent.
    """

    SESSION = "session"  # Ephemeral, current session
    USER = "user"  # Long-lived, current user
    PROJECT = "project"  # Project lifetime
    COMPANY = "company"  # Organization, permanent
    LONG_TERM = "long_term"  # Archival, massive
    KNOWLEDGE_GRAPH = "knowledge_graph"  # Relationships


@dataclass
class MemoryMetadata:
    """Metadata associated with a memory entry."""

    source: str = ""  # e.g., "agent:developer", "user:input"
    agent_id: str = ""  # Which agent stored this
    trace_id: str | None = None  # For distributed tracing
    importance: float = 0.5  # 0.0 (trivial) to 1.0 (critical)
    tags: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class TTLValue:
    """Time-to-live specification for ephemeral entries."""

    seconds: int = 3600  # Default: 1 hour


@dataclass
class MemoryEntry:
    """A single memory entry stored across any tier.

    Attributes:
        id: Unique identifier for the entry.
        key: Namespaced key for lookup (e.g., 'project:settings').
        content: The stored data — text, dict, or any JSON-serializable value.
        tier: Which memory tier this belongs to.
        timestamp: When the entry was created/last updated.
        ttl: Optional time-to-live (None = persistent).
        metadata: Associated metadata (source, importance, tags, etc.).
    """

    id: str
    key: str
    content: Any
    tier: MemoryTier
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    ttl: TTLValue | None = None
    metadata: MemoryMetadata = field(default_factory=MemoryMetadata)

    @classmethod
    def create(
        cls,
        key: str,
        content: Any,
        tier: MemoryTier,
        *,
        ttl_seconds: int | None = None,
        source: str = "",
        agent_id: str = "",
        importance: float = 0.5,
        tags: list[str] | None = None,
        **extra: Any,
    ) -> MemoryEntry:
        """Factory method for creating a new memory entry.

        Args:
            key: Namespaced key.
            content: The stored data.
            tier: Target memory tier.
            ttl_seconds: Optional TTL in seconds (None = persistent).
            source: Source identifier.
            agent_id: Agent that stored this.
            importance: Importance score 0.0–1.0.
            tags: Optional tags.
            **extra: Additional metadata fields.

        Returns:
            A new MemoryEntry with auto-generated ID and timestamp.
        """
        return cls(
            id=uuid.uuid4().hex[:16],
            key=key,
            content=content,
            tier=tier,
            ttl=TTLValue(seconds=ttl_seconds) if ttl_seconds is not None else None,
            metadata=MemoryMetadata(
                source=source,
                agent_id=agent_id,
                importance=importance,
                tags=tags or [],
                extra=extra,
            ),
        )

    def is_expired(self) -> bool:
        """Check if this entry has expired based on its TTL."""
        if self.ttl is None:
            return False
        age = (datetime.now(UTC) - self.timestamp).total_seconds()
        return age > self.ttl.seconds


@dataclass
class SearchResult:
    """A ranked search result from a memory query."""

    entry: MemoryEntry
    score: float = 1.0  # Relevance score (higher = more relevant)
    tier: MemoryTier | None = None  # Which tier this came from


class MemoryStore(ABC):
    """Abstract base class for all memory storage backends.

    Implementations must handle CRUD operations, expiration checks,
    and search across stored entries.
    """

    @abstractmethod
    async def store(self, entry: MemoryEntry) -> None:
        """Store a memory entry.

        If an entry with the same key already exists, it should be
        overwritten (upsert semantics).

        Args:
            entry: The memory entry to store.
        """

    @abstractmethod
    async def get(self, key: str) -> MemoryEntry | None:
        """Retrieve a memory entry by its key.

        Args:
            key: The entry key.

        Returns:
            The entry, or None if not found or expired.
        """

    @abstractmethod
    async def delete(self, key: str) -> bool:
        """Delete a memory entry by its key.

        Args:
            key: The entry key.

        Returns:
            True if an entry was deleted, False if not found.
        """

    @abstractmethod
    async def search(
        self,
        query: str,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Search memory entries by query string.

        Args:
            query: The search query.
            limit: Maximum number of results.

        Returns:
            Ranked list of search results.
        """

    @abstractmethod
    async def list_keys(self) -> list[str]:
        """List all stored keys (for debugging and administration).

        Returns:
            List of all keys currently stored.
        """

    @abstractmethod
    async def clear(self) -> None:
        """Remove all entries (destroy all data)."""

    @abstractmethod
    async def count(self) -> int:
        """Return the number of stored entries."""

    async def store_dict(
        self,
        key: str,
        data: dict[str, Any],
        tier: MemoryTier,
        **kwargs: Any,
    ) -> MemoryEntry:
        """Convenience: create and store a MemoryEntry from a dict.

        Args:
            key: Entry key.
            data: Dictionary content to store.
            tier: Target memory tier.
            **kwargs: Additional arguments passed to MemoryEntry.create().

        Returns:
            The stored entry.
        """
        entry = MemoryEntry.create(key=key, content=data, tier=tier, **kwargs)
        await self.store(entry)
        return entry

    async def get_dict(self, key: str) -> dict[str, Any] | None:
        """Convenience: retrieve an entry's content as a dict.

        Args:
            key: Entry key.

        Returns:
            The content dict, or None if not found.
        """
        entry = await self.get(key)
        if entry is None:
            return None
        if isinstance(entry.content, dict):
            return entry.content
        # For non-dict content, return a wrapper
        return {"value": entry.content}
