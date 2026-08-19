"""Project Memory — long-lived, project-specific context storage.

Stores project-level information such as:
- Codebase structure and metadata
- Decision history and rationale
- Project conventions and preferences
- Development history and notes

Backed by SQLite for persistent, file-based storage.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aios.memory.base import MemoryEntry, MemoryTier, SearchResult
from aios.memory.stores import SQLiteStore


class ProjectMemory:
    """Persistent memory for the current AIOS project.

    Stores project-scoped context that persists across sessions
    and is tied to a specific project directory.
    """

    def __init__(self, project_dir: str | None = None) -> None:
        if project_dir:
            db_path = str(Path(project_dir).expanduser().resolve() / ".aios" / "memory.db")
        else:
            db_path = "~/.aios/memory/project.db"

        self._store = SQLiteStore(db_path=db_path)
        self._initialized = False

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
        """Store a value in project memory.

        Args:
            key: Entry key (preferably namespaced, e.g., 'decision:auth').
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
            tier=MemoryTier.PROJECT,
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
        """Search project memory."""
        return await self._store.search(query, limit=limit)

    async def list_keys(self) -> list[str]:
        """List all keys in project memory."""
        return await self._store.list_keys()

    async def clear(self) -> None:
        """Clear all project memory."""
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

    async def record_decision(
        self,
        title: str,
        description: str,
        options: list[dict[str, Any]],
        chosen: str,
        rationale: str,
    ) -> MemoryEntry:
        """Record an architectural or design decision.

        Args:
            title: Short decision title.
            description: Detailed description.
            options: List of considered options with pros/cons.
            chosen: Which option was chosen.
            rationale: Why it was chosen.

        Returns:
            The stored MemoryEntry.
        """
        key = f"decision:{len(title.split()):03d}:{hash(title) % 100000}"
        return await self.store(
            key=key,
            content={
                "title": title,
                "description": description,
                "options": options,
                "chosen": chosen,
                "rationale": rationale,
            },
            importance=0.9,
            source="system:decision",
            tags=["decision", "architectural"],
        )

    async def get_decisions(self) -> list[MemoryEntry]:
        """Get all recorded decisions.

        Returns:
            List of decision entries.
        """
        return self._store.get_by_tag("decision")
