"""Knowledge Base — document indexing with embedding and vector search.

Provides:
- Document indexing with text embeddings
- Vector similarity search (cosine similarity)
- Hybrid search (keyword + semantic)
- Configurable embedding providers (n-gram default, sentence-transformers optional)
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from aios.memory.base import MemoryEntry, MemoryMetadata, MemoryTier, SearchResult
from aios.memory.embeddings import (
    EmbeddingProvider,
    NgramEmbeddingProvider,
    get_provider_for_config,
)

logger = logging.getLogger("aios.memory.knowledge_base")


class KnowledgeBase:
    """Document store with embedding and vector search.

    Indexes documents with computed embeddings and supports
    both semantic (vector) and keyword-based search.

    Uses SQLite for persistent storage of documents and their
    embedding vectors. The embedding strategy is pluggable:
    - By default, uses fast character n-gram hashing (zero deps)
    - Optionally, use sentence-transformers for real ML embeddings

    Args:
        db_path: Path to the SQLite database file.
        embedding_provider: An EmbeddingProvider instance. If None,
            uses the default NgramEmbeddingProvider.
    """

    def __init__(
        self,
        db_path: str = "~/.aios/memory/knowledge.db",
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self._db_path = str(Path(db_path).expanduser().resolve())
        self._lock = threading.Lock()
        self._provider = embedding_provider or NgramEmbeddingProvider()
        self._init_db()

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any] | BaseModel | None = None,
    ) -> KnowledgeBase:
        """Create a KnowledgeBase from a configuration dict or Pydantic model.

        The config may contain:
        - ``db_path``: SQLite database path.
        - ``embedding``: A dict with ``provider`` and ``model_name`` keys
          (passed to :func:`get_provider_for_config`).

        Args:
            config: Configuration dict or Pydantic model (typically from
                ``MemoryKnowledgeBaseConfig``). Can also be a plain dict.

        Returns:
            A configured KnowledgeBase instance.

        Example:
            .. code-block:: python

                from aios.config.schema import MemoryKnowledgeBaseConfig

                cfg = MemoryKnowledgeBaseConfig(
                    embedding={"provider": "sentence_transformers"}
                )
                kb = KnowledgeBase.from_config(cfg)
        """
        if config is None:
            config = {}
        elif isinstance(config, BaseModel):
            config = config.model_dump()
        db_path = config.get("db_path", "~/.aios/memory/knowledge.db")
        embedding_config = config.get("embedding", {}) or {}
        provider = get_provider_for_config(embedding_config)
        return cls(db_path=db_path, embedding_provider=provider)

    @property
    def embedding_provider(self) -> EmbeddingProvider:
        """The embedding provider currently in use."""
        return self._provider

    def _init_db(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    key TEXT UNIQUE NOT NULL,
                    title TEXT DEFAULT '',
                    content TEXT NOT NULL,
                    source TEXT DEFAULT '',
                    embedding TEXT NOT NULL,
                    tags TEXT DEFAULT '[]',
                    created_at REAL NOT NULL,
                    metadata TEXT DEFAULT '{}'
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_doc_key ON documents(key)
            """)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    async def index_document(
        self,
        key: str,
        content: str,
        *,
        title: str = "",
        source: str = "",
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Index a document with its embedding.

        Args:
            key: Unique document key.
            content: Document text content.
            title: Optional document title.
            source: Optional source identifier.
            tags: Optional tags.
            metadata: Optional metadata dict.

        Returns:
            The document ID.
        """
        doc_id = hashlib.md5(key.encode()).hexdigest()[:16]
        embedding = self._provider.compute_embedding(content)

        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO documents
                        (id, key, title, content, source, embedding,
                         tags, created_at, metadata)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        key,
                        title,
                        content,
                        source,
                        json.dumps(embedding),
                        json.dumps(tags or []),
                        time.time(),
                        json.dumps(metadata or {}),
                    ),
                )
                conn.commit()

        logger.info("Indexed document: %s (%d chars)", key, len(content))
        return doc_id

    async def search_semantic(
        self,
        query: str,
        limit: int = 10,
        max_candidates: int = 200,
    ) -> list[SearchResult]:
        """Search documents by semantic similarity using embeddings.

        Uses a two-tier strategy for efficiency:
        1. Fast keyword pre-filtering (SQL LIKE) to narrow candidate pool
        2. Cosine similarity re-ranking on candidates only

        Falls back to a capped LIMIT scan when keyword pre-filtering
        returns no results, ensuring searches always return something
        without loading the entire database.

        Args:
            query: The search query.
            limit: Maximum results to return.
            max_candidates: Maximum documents to compare via cosine
                similarity. Higher values improve recall but reduce
                performance. Default 200 is a good trade-off.

        Returns:
            Ranked list of search results with relevance scores.
        """
        query_embedding = self._provider.compute_embedding(query)
        query_lower = query.lower()

        # Step 1: Fast keyword pre-filter to narrow candidate pool
        pattern = f"%{query_lower}%"
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM documents
                    WHERE LOWER(content) LIKE ?
                       OR LOWER(title) LIKE ?
                       OR LOWER(key) LIKE ?
                    LIMIT ?
                    """,
                    (pattern, pattern, pattern, max_candidates),
                ).fetchall()

        # Step 2: If keyword pre-filter found nothing, fall back to
        # capped scan (ordered by recency) so semantically related but
        # keyword-different documents can still be found (e.g., synonyms).
        # A larger cap here ensures we don't miss relevant documents.
        if not rows:
            scan_limit = max_candidates * 2
            with self._lock:
                with self._connect() as conn:
                    rows = conn.execute(
                        "SELECT * FROM documents ORDER BY created_at DESC LIMIT ?",
                        (scan_limit,),
                    ).fetchall()

        # Step 3: Score candidates by cosine similarity
        scored: list[tuple[float, MemoryEntry]] = []
        for row in rows:
            doc_embedding = json.loads(row["embedding"])
            score = self._provider.cosine_similarity(query_embedding, doc_embedding)

            entry = MemoryEntry(
                id=row["id"],
                key=row["key"],
                content={
                    "title": row["title"],
                    "content": row["content"],
                    "source": row["source"],
                    "tags": json.loads(row["tags"]),
                },
                tier=MemoryTier.KNOWLEDGE_GRAPH,
                metadata=MemoryMetadata(source=row["source"]),
            )
            scored.append((score, entry))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [SearchResult(entry=entry, score=score) for score, entry in scored[:limit]]

    async def search_keyword(
        self,
        query: str,
        limit: int = 10,
    ) -> list[SearchResult]:
        """Search documents by keyword (text matching).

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
                    SELECT * FROM documents
                    WHERE LOWER(content) LIKE ?
                       OR LOWER(title) LIKE ?
                       OR LOWER(key) LIKE ?
                    LIMIT ?
                    """,
                    (pattern, pattern, pattern, limit),
                ).fetchall()

                for row in rows:
                    entry = MemoryEntry(
                        id=row["id"],
                        key=row["key"],
                        content={
                            "title": row["title"],
                            "content": row["content"],
                            "source": row["source"],
                            "tags": json.loads(row["tags"]),
                        },
                        tier=MemoryTier.KNOWLEDGE_GRAPH,
                        metadata=MemoryMetadata(source=row["source"]),
                    )
                    results.append(SearchResult(entry=entry, score=1.0))

        return results

    async def search_hybrid(
        self,
        query: str,
        limit: int = 10,
        max_candidates: int = 200,
    ) -> list[SearchResult]:
        """Hybrid search — combines semantic and keyword results.

        Merges results from both semantic and keyword search
        with reciprocal rank fusion and deduplication.

        Args:
            query: Search query.
            limit: Maximum results.
            max_candidates: Maximum documents for semantic comparison.
                Passed through to :meth:`search_semantic`.

        Returns:
            Ranked, fused list of search results.
        """
        semantic_results = await self.search_semantic(
            query,
            limit=limit * 2,
            max_candidates=max_candidates,
        )
        keyword_results = await self.search_keyword(query, limit=limit * 2)

        # Reciprocal Rank Fusion
        # Interleave with weight from both sources
        all_results: list[tuple[float, SearchResult]] = []

        for rank, result in enumerate(semantic_results):
            score = 1.0 / (rank + 1)
            all_results.append((score, result))

        for rank, result in enumerate(keyword_results):
            score = 1.0 / (rank + 1)
            all_results.append((score, result))

        # Aggregate by key
        agg: dict[str, SearchResult] = {}
        total_weight: dict[str, float] = {}
        for score, result in all_results:
            if result.entry.key not in agg:
                agg[result.entry.key] = result
                total_weight[result.entry.key] = 0.0
            total_weight[result.entry.key] += score

        # Sort by aggregated weight
        sorted_results = sorted(
            agg.values(),
            key=lambda r: total_weight.get(r.entry.key, 0),
            reverse=True,
        )

        return sorted_results[:limit]

    async def get_document(self, key: str) -> dict[str, Any] | None:
        """Retrieve a document by its key.

        Args:
            key: Document key.

        Returns:
            Document dict, or None if not found.
        """
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM documents WHERE key = ?", (key,)).fetchone()
                if row is None:
                    return None
                return {
                    "id": row["id"],
                    "key": row["key"],
                    "title": row["title"],
                    "content": row["content"],
                    "source": row["source"],
                    "tags": json.loads(row["tags"]),
                    "created_at": row["created_at"],
                }

    async def delete_document(self, key: str) -> bool:
        """Delete a document by key.

        Args:
            key: Document key.

        Returns:
            True if deleted, False if not found.
        """
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute("DELETE FROM documents WHERE key = ?", (key,))
                conn.commit()
                return cursor.rowcount > 0

    async def list_documents(self) -> list[dict[str, Any]]:
        """List all indexed documents.

        Returns:
            List of document summaries (no content, no embedding).
        """
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, key, title, source, tags, created_at "
                    "FROM documents ORDER BY created_at DESC"
                ).fetchall()
                return [dict(row) for row in rows]

    async def count(self) -> int:
        """Return the number of indexed documents."""
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT COUNT(*) as cnt FROM documents").fetchone()
                return row["cnt"] if row else 0

    async def clear(self) -> None:
        """Remove all indexed documents."""
        with self._lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM documents")
                conn.commit()
