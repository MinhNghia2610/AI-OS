"""Knowledge Graph — entity extraction and relationship mapping.

Provides:
- Entity management (create, read, update, delete)
- Relationship mapping between entities
- Graph traversal queries (neighbors, paths)
- Tag-based entity filtering
- Persistent storage via SQLite
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from aios.memory.base import MemoryEntry, MemoryTier, SearchResult

logger = logging.getLogger("aios.memory.knowledge_graph")


class KnowledgeGraph:
    """A simple entity-relationship knowledge graph.

    Stores entities (nodes) and relationships (edges) with
    support for typed connections, metadata, and graph traversal
    queries. Backed by SQLite.
    """

    def __init__(self, db_path: str = "~/.aios/memory/graph.db") -> None:
        self._db_path = str(Path(db_path).expanduser().resolve())
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS entities (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    entity_type TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    properties TEXT DEFAULT '{}',
                    created_at REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS relationships (
                    id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    rel_type TEXT NOT NULL,
                    properties TEXT DEFAULT '{}',
                    weight REAL DEFAULT 1.0,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (source_id) REFERENCES entities(id),
                    FOREIGN KEY (target_id) REFERENCES entities(id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_rel_source
                ON relationships(source_id)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_rel_target
                ON relationships(target_id)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_rel_type
                ON relationships(rel_type)
            """)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _make_id(self, name: str) -> str:
        return hashlib.md5(name.encode()).hexdigest()[:16]

    async def add_entity(
        self,
        name: str,
        entity_type: str = "concept",
        description: str = "",
        properties: dict[str, Any] | None = None,
    ) -> str:
        """Add an entity (node) to the knowledge graph.

        Args:
            name: Unique entity name.
            entity_type: Type of entity (e.g., 'concept', 'person', 'technology').
            description: Optional description.
            properties: Optional properties dict.

        Returns:
            The entity ID.

        Raises:
            ValueError: If an entity with the same name already exists.
        """
        entity_id = self._make_id(name)
        with self._lock:
            with self._connect() as conn:
                try:
                    conn.execute(
                        """
                        INSERT INTO entities (id, name, entity_type, description,
                                              properties, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            entity_id,
                            name,
                            entity_type,
                            description,
                            json.dumps(properties or {}),
                            time.time(),
                        ),
                    )
                    conn.commit()
                except sqlite3.IntegrityError:
                    msg = f"Entity '{name}' already exists"
                    raise ValueError(msg) from None

        logger.info("Added entity: %s (%s)", name, entity_type)
        return entity_id

    async def get_entity(self, name: str) -> dict[str, Any] | None:
        """Get an entity by name.

        Args:
            name: Entity name.

        Returns:
            Entity dict, or None if not found.
        """
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM entities WHERE name = ?", (name,)).fetchone()
                if row is None:
                    return None
                return self._row_to_entity(row)

    async def delete_entity(self, name: str) -> bool:
        """Delete an entity and all its relationships.

        Args:
            name: Entity name.

        Returns:
            True if deleted, False if not found.
        """
        entity_id = self._make_id(name)
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute("DELETE FROM entities WHERE id = ?", (entity_id,))
                # Also delete all relationships involving this entity
                conn.execute(
                    "DELETE FROM relationships WHERE source_id = ? OR target_id = ?",
                    (entity_id, entity_id),
                )
                conn.commit()
                return cursor.rowcount > 0

    async def add_relationship(
        self,
        source: str,
        target: str,
        rel_type: str = "related_to",
        properties: dict[str, Any] | None = None,
        weight: float = 1.0,
    ) -> str:
        """Add a relationship (edge) between two entities.

        Both entities must already exist.

        Args:
            source: Source entity name.
            target: Target entity name.
            rel_type: Relationship type.
            properties: Optional properties dict.
            weight: Relationship weight (default: 1.0).

        Returns:
            The relationship ID.

        Raises:
            ValueError: If either entity doesn't exist.
        """
        source_id = self._make_id(source)
        target_id = self._make_id(target)
        rel_id = hashlib.md5(f"{source_id}:{rel_type}:{target_id}".encode()).hexdigest()[:16]

        with self._lock:
            with self._connect() as conn:
                # Verify both entities exist
                source_exists = conn.execute(
                    "SELECT 1 FROM entities WHERE id = ?", (source_id,)
                ).fetchone()
                target_exists = conn.execute(
                    "SELECT 1 FROM entities WHERE id = ?", (target_id,)
                ).fetchone()

                if not source_exists:
                    msg = f"Entity '{source}' does not exist"
                    raise ValueError(msg)
                if not target_exists:
                    msg = f"Entity '{target}' does not exist"
                    raise ValueError(msg)

                try:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO relationships
                            (id, source_id, target_id, rel_type,
                             properties, weight, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rel_id,
                            source_id,
                            target_id,
                            rel_type,
                            json.dumps(properties or {}),
                            weight,
                            time.time(),
                        ),
                    )
                    conn.commit()
                except sqlite3.IntegrityError:
                    msg = f"Relationship '{rel_type}' between {source} and {target} exists"
                    raise ValueError(msg) from None

        return rel_id

    async def get_neighbors(
        self,
        entity_name: str,
        rel_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Get all entities connected to the given entity.

        Args:
            entity_name: The entity to find neighbors for.
            rel_type: Optional relationship type filter.

        Returns:
            List of neighboring entity dicts with relationship info.
        """
        entity_id = self._make_id(entity_name)
        neighbors: list[dict[str, Any]] = []

        with self._lock:
            with self._connect() as conn:
                if rel_type:
                    rows = conn.execute(
                        """
                        SELECT e.*, r.rel_type, r.weight as rel_weight
                        FROM relationships r
                        JOIN entities e ON e.id = r.target_id
                        WHERE r.source_id = ? AND r.rel_type = ?
                        UNION
                        SELECT e.*, r.rel_type, r.weight as rel_weight
                        FROM relationships r
                        JOIN entities e ON e.id = r.source_id
                        WHERE r.target_id = ? AND r.rel_type = ?
                        """,
                        (entity_id, rel_type, entity_id, rel_type),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT e.*, r.rel_type, r.weight as rel_weight
                        FROM relationships r
                        JOIN entities e ON e.id = r.target_id
                        WHERE r.source_id = ?
                        UNION
                        SELECT e.*, r.rel_type, r.weight as rel_weight
                        FROM relationships r
                        JOIN entities e ON e.id = r.source_id
                        WHERE r.target_id = ?
                        """,
                        (entity_id, entity_id),
                    ).fetchall()

                for row in rows:
                    entity = self._row_to_entity(row)
                    entity["relationship_type"] = row["rel_type"]
                    entity["relationship_weight"] = row["rel_weight"]
                    neighbors.append(entity)

        return neighbors

    async def find_path(
        self,
        source: str,
        target: str,
        max_depth: int = 4,
    ) -> list[list[dict[str, Any]]]:
        """Find paths between two entities (BFS).

        Args:
            source: Source entity name.
            target: Target entity name.
            max_depth: Maximum search depth.

        Returns:
            List of paths, where each path is a list of entity dicts.
        """
        source_id = self._make_id(source)
        target_id = self._make_id(target)
        paths: list[list[dict[str, Any]]] = []

        with self._lock:
            with self._connect() as conn:
                # BFS — use deque for O(1) popleft()
                visited: set[str] = {source_id}
                queue: deque[list[str]] = deque([[source_id]])

                while queue and len(paths) < 5:
                    current_path = queue.popleft()
                    current = current_path[-1]

                    if current == target_id:
                        # Found a path
                        full_path = []
                        for node_id in current_path:
                            row = conn.execute(
                                "SELECT * FROM entities WHERE id = ?",
                                (node_id,),
                            ).fetchone()
                            if row:
                                full_path.append(self._row_to_entity(row))
                        paths.append(full_path)
                        continue

                    if len(current_path) >= max_depth:
                        continue

                    # Explore neighbors
                    neighbors = conn.execute(
                        """
                        SELECT target_id FROM relationships WHERE source_id = ?
                        UNION
                        SELECT source_id FROM relationships WHERE target_id = ?
                        """,
                        (current, current),
                    ).fetchall()

                    for neighbor in neighbors:
                        nid = neighbor[0]
                        if nid not in visited:
                            visited.add(nid)
                            new_path = list(current_path) + [nid]
                            queue.append(new_path)  # O(1) append

        return paths

    async def search_entities(
        self,
        query: str,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Search entities by name or description.

        Args:
            query: Search query.
            limit: Maximum results.

        Returns:
            Ranked search results.
        """
        pattern = f"%{query.lower()}%"
        results: list[SearchResult] = []

        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM entities
                    WHERE LOWER(name) LIKE ?
                       OR LOWER(description) LIKE ?
                    LIMIT ?
                    """,
                    (pattern, pattern, limit),
                ).fetchall()

                for row in rows:
                    entity = self._row_to_entity(row)
                    entry = MemoryEntry(
                        id=entity["id"],
                        key=f"entity:{entity['name']}",
                        content=entity,
                        tier=MemoryTier.KNOWLEDGE_GRAPH,
                    )
                    results.append(SearchResult(entry=entry, score=1.0))

        return results

    async def list_entities(
        self,
        entity_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """List all entities, optionally filtered by type.

        Args:
            entity_type: Optional type filter.

        Returns:
            List of entity dicts.
        """
        with self._lock:
            with self._connect() as conn:
                if entity_type:
                    rows = conn.execute(
                        "SELECT * FROM entities WHERE entity_type = ? ORDER BY name",
                        (entity_type,),
                    ).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM entities ORDER BY name").fetchall()
                return [self._row_to_entity(row) for row in rows]

    async def count_entities(self) -> int:
        """Return the number of entities."""
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT COUNT(*) as cnt FROM entities").fetchone()
                return row["cnt"] if row else 0

    async def count_relationships(self) -> int:
        """Return the number of relationships."""
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT COUNT(*) as cnt FROM relationships").fetchone()
                return row["cnt"] if row else 0

    async def clear(self) -> None:
        """Remove all entities and relationships."""
        with self._lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM relationships")
                conn.execute("DELETE FROM entities")
                conn.commit()

    @staticmethod
    def _row_to_entity(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "entity_type": row["entity_type"],
            "description": row["description"],
            "properties": json.loads(row["properties"]),
            "created_at": row["created_at"],
        }
