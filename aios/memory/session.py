"""Session Memory — short-term, ephemeral context for the current session.

Features:
- LRU eviction with configurable capacity
- TTL-based expiration on entries
- Automatic summarization for long sessions
- Thread-safe operations
"""

from __future__ import annotations

import logging
from typing import Any

from aios.memory.base import MemoryEntry, MemoryTier, SearchResult
from aios.memory.stores import InMemoryStore
from aios.memory.summarizer import MemorySummarizer

logger = logging.getLogger("aios.memory.session")


class SessionMemory:
    """Ephemeral memory for the current AIOS session.

    Stores short-term context, conversation history, and
    working data. Automatically expires old entries and
    summarizes long sessions.
    """

    def __init__(
        self,
        capacity: int = 500,
        default_ttl_seconds: int = 3600,
        summarize_threshold: int = 200,
    ) -> None:
        self._store = InMemoryStore(capacity=capacity)
        self._default_ttl = default_ttl_seconds
        self._summarize_threshold = summarize_threshold
        self._summarizer = MemorySummarizer()
        self._entries_since_summary = 0
        self._is_summarizing = False
        self._conversation_counter = 0

    async def store(
        self,
        key: str,
        content: Any,
        *,
        ttl_seconds: int | None = None,
        importance: float = 0.5,
        source: str = "",
        tags: list[str] | None = None,
        **extra: Any,
    ) -> MemoryEntry:
        """Store a value in session memory.

        Args:
            key: Entry key.
            content: Data to store.
            ttl_seconds: Custom TTL (defaults to session default).
            importance: Importance score 0.0–1.0.
            source: Source identifier (e.g., 'user:input', 'agent:response').
            tags: Optional tags.
            **extra: Additional metadata.

        Returns:
            The stored MemoryEntry.
        """
        entry = MemoryEntry.create(
            key=key,
            content=content,
            tier=MemoryTier.SESSION,
            ttl_seconds=ttl_seconds if ttl_seconds is not None else self._default_ttl,
            source=source,
            importance=importance,
            tags=tags,
            **extra,
        )
        await self._store.store(entry)
        self._entries_since_summary += 1

        if self._entries_since_summary >= self._summarize_threshold:
            await self._maybe_summarize()

        return entry

    async def get(self, key: str) -> MemoryEntry | None:
        """Retrieve an entry by key."""
        return await self._store.get(key)

    async def delete(self, key: str) -> bool:
        """Delete an entry by key."""
        return await self._store.delete(key)

    async def search(
        self,
        query: str,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Search session memory."""
        return await self._store.search(query, limit=limit)

    async def list_keys(self) -> list[str]:
        """List all keys in session memory."""
        return await self._store.list_keys()

    async def clear(self) -> None:
        """Clear all session memory."""
        await self._store.clear()
        self._entries_since_summary = 0
        self._conversation_counter = 0

    async def count(self) -> int:
        """Return the number of entries."""
        return await self._store.count()

    async def store_conversation(
        self,
        role: str,
        message: str,
        **extra: Any,
    ) -> MemoryEntry:
        """Store a conversation turn.

        Args:
            role: 'user' or 'assistant'.
            message: The message content.
            **extra: Additional metadata.

        Returns:
            The stored MemoryEntry.
        """
        self._conversation_counter += 1
        key = f"conversation:{role}:{self._conversation_counter:08d}"
        return await self.store(
            key=key,
            content={"role": role, "message": message},
            importance=0.7,
            source=f"conversation:{role}",
            tags=["conversation", role],
            **extra,
        )

    async def get_recent_conversation(
        self,
        limit: int = 20,
    ) -> list[MemoryEntry]:
        """Get recent conversation turns.

        Args:
            limit: Max entries to return.

        Returns:
            List of recent conversation entries.
        """
        keys = await self.list_keys()
        conv_keys = [k for k in keys if k.startswith("conversation:")]
        # Get the most recent ones (session uses LRU, so last = most recent)
        conv_keys = conv_keys[-limit:]

        entries = []
        for key in conv_keys:
            entry = await self.get(key)
            if entry is not None:
                entries.append(entry)
        return entries

    async def _maybe_summarize(self) -> None:
        """Summarize session memory when threshold is reached.

        Creates a summary entry and resets the counter.
        Uses a flag to prevent recursive summarization.
        """
        if self._is_summarizing:
            return
        self._is_summarizing = True
        try:
            keys = await self.list_keys()
            summary = self._summarizer.generate_key_summary(keys)
            # Store directly via the underlying store to avoid recursion
            entry = MemoryEntry.create(
                key="session:summary",
                content=summary,
                tier=MemoryTier.SESSION,
                source="system:summarizer",
                importance=0.9,
                tags=["summary"],
            )
            await self._store.store(entry)
            self._entries_since_summary = 0
            logger.info("Session memory summarized (%d keys)", len(keys))
        finally:
            self._is_summarizing = False
