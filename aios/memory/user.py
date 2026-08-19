"""User Memory — user preferences, habits, and cross-session learning.

Stores user-specific information such as:
- Preferences and settings
- Working style and habits
- Frequently used tools and commands
- Learning from past sessions

Backed by SQLite for persistent storage across sessions.
"""

from __future__ import annotations

from typing import Any

from aios.memory.base import MemoryEntry, MemoryTier, SearchResult
from aios.memory.stores import SQLiteStore


class UserMemory:
    """Persistent memory for user-specific context.

    Stores user preferences, habits, working style, and
    cross-session learnings. Data is privacy-controlled
    and can be shared selectively across projects.
    """

    def __init__(self, db_path: str = "~/.aios/memory/user.db") -> None:
        self._store = SQLiteStore(db_path=db_path)

    async def store(
        self,
        key: str,
        content: Any,
        *,
        importance: float = 0.5,
        source: str = "",
        tags: list[str] | None = None,
        **extra: Any,
    ) -> MemoryEntry:
        """Store a value in user memory.

        Args:
            key: Entry key (preferably namespaced, e.g., 'preference:theme').
            content: Data to store.
            importance: Importance score 0.0–1.0.
            source: Source identifier.
            tags: Optional tags.
            **extra: Additional metadata.

        Returns:
            The stored MemoryEntry.
        """
        entry = MemoryEntry.create(
            key=key,
            content=content,
            tier=MemoryTier.USER,
            source=source,
            importance=importance,
            tags=tags,
            **extra,
        )
        await self._store.store(entry)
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
        """Search user memory."""
        return await self._store.search(query, limit=limit)

    async def list_keys(self) -> list[str]:
        """List all keys in user memory."""
        return await self._store.list_keys()

    async def clear(self) -> None:
        """Clear all user memory."""
        await self._store.clear()

    async def count(self) -> int:
        """Return the number of entries."""
        return await self._store.count()

    async def get_by_tag(self, tag: str) -> list[MemoryEntry]:
        """Get all entries with a specific tag.

        Args:
            tag: The tag to filter by.

        Returns:
            List of matching entries.
        """
        return self._store.get_by_tag(tag)

    async def set_preference(
        self,
        key: str,
        value: Any,
    ) -> MemoryEntry:
        """Store a user preference.

        Args:
            key: Preference name (e.g., 'theme', 'language').
            value: Preference value.

        Returns:
            The stored MemoryEntry.
        """
        return await self.store(
            key=f"preference:{key}",
            content={"key": key, "value": value},
            importance=0.8,
            source="user:preference",
            tags=["preference"],
        )

    async def get_preference(self, key: str) -> Any | None:
        """Get a user preference value.

        Args:
            key: Preference name.

        Returns:
            The preference value, or None if not set.
        """
        entry = await self._store.get(f"preference:{key}")
        if entry is None:
            return None
        if isinstance(entry.content, dict):
            return entry.content.get("value")
        return entry.content

    async def get_all_preferences(self) -> dict[str, Any]:
        """Get all stored user preferences.

        Returns:
            Dict of preference key -> value.
        """
        entries = self._store.get_by_tag("preference")
        prefs: dict[str, Any] = {}
        for entry in entries:
            if isinstance(entry.content, dict):
                prefs[entry.content.get("key", entry.key)] = entry.content.get("value")
            else:
                prefs[entry.key] = entry.content
        return prefs

    async def learn_from_session(
        self,
        session_summary: dict[str, Any],
    ) -> MemoryEntry:
        """Learn from a completed session summary.

        Extracts patterns and preferences from session data
        and stores them for future reference.

        Args:
            session_summary: Summary data from a completed session.

        Returns:
            The stored learning entry.
        """
        return await self.store(
            key="learning:from_session",
            content=session_summary,
            importance=0.7,
            source="system:learner",
            tags=["learning", "session_summary"],
        )
