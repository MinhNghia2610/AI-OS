"""Memory Router — routes queries across all memory tiers.

The Memory Router is the entry point for all memory queries.
It searches from fastest (Session) to slowest (Long-term) and
aggregates results with relevance scoring.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aios.memory.base import MemoryEntry, MemoryTier, SearchResult
from aios.memory.knowledge_base import KnowledgeBase
from aios.memory.knowledge_graph import KnowledgeGraph
from aios.memory.project import ProjectMemory
from aios.memory.session import SessionMemory
from aios.memory.user import UserMemory


@dataclass
class RouterResult:
    """Aggregated result from a cross-tier memory query."""

    query: str
    results: list[SearchResult] = field(default_factory=list)
    tiers_queried: list[MemoryTier] = field(default_factory=list)
    total_count: int = 0

    @property
    def top(self) -> MemoryEntry | None:
        """Get the highest-ranked result, if any."""
        if self.results:
            return self.results[0].entry
        return None


class MemoryRouter:
    """Routes queries across all memory tiers.

    Queries are processed in order from fastest (Session) to
    slowest (Knowledge Graph). Results are merged and ranked
    by relevance score.

    This is the primary interface for agents and system components
    that need to read from memory.
    """

    def __init__(
        self,
        session: SessionMemory | None = None,
        user: UserMemory | None = None,
        project: ProjectMemory | None = None,
        knowledge_base: KnowledgeBase | None = None,
        knowledge_graph: KnowledgeGraph | None = None,
    ) -> None:
        self._session = session or SessionMemory()
        self._user = user or UserMemory()
        self._project = project or ProjectMemory()
        self._knowledge_base = knowledge_base or KnowledgeBase()
        self._knowledge_graph = knowledge_graph or KnowledgeGraph()

    @property
    def session(self) -> SessionMemory:
        return self._session

    @property
    def user(self) -> UserMemory:
        return self._user

    @property
    def project(self) -> ProjectMemory:
        return self._project

    @property
    def knowledge_base(self) -> KnowledgeBase:
        return self._knowledge_base

    @property
    def knowledge_graph(self) -> KnowledgeGraph:
        return self._knowledge_graph

    async def query(
        self,
        query: str,
        limit: int = 10,
        tiers: list[MemoryTier] | None = None,
    ) -> RouterResult:
        """Query across specified or all memory tiers.

        Tiers are queried in order from fastest to slowest.
        Results are merged and ranked by relevance score.

        Args:
            query: The search query.
            limit: Maximum number of aggregated results.
            tiers: Specific tiers to query (defaults to all).

        Returns:
            RouterResult with merged and ranked results.
        """
        if tiers is None:
            tiers = [
                MemoryTier.SESSION,
                MemoryTier.USER,
                MemoryTier.PROJECT,
                # Knowledge base and graph are slower but richer
            ]

        result = RouterResult(query=query, tiers_queried=list(tiers))

        # Collect all results with tier attribution
        all_results: list[SearchResult] = []

        for tier in tiers:
            tier_results: list[SearchResult] = []

            if tier == MemoryTier.SESSION:
                tier_results = await self._session.search(query, limit=limit)

            elif tier == MemoryTier.USER:
                tier_results = await self._user.search(query, limit=limit)

            elif tier == MemoryTier.PROJECT:
                tier_results = await self._project.search(query, limit=limit)

            # Apply tier weight to each result
            for r in tier_results:
                r.tier = tier
                all_results.append(r)

        # Deduplicate by entry key
        seen: set[str] = set()
        unique_results: list[SearchResult] = []
        for r in all_results:
            if r.entry.key not in seen:
                seen.add(r.entry.key)
                unique_results.append(r)

        # Sort by score descending
        unique_results.sort(key=lambda r: r.score, reverse=True)

        result.results = unique_results[:limit]
        result.total_count = len(unique_results)
        return result

    async def store(
        self,
        key: str,
        content: Any,
        tier: MemoryTier,
        **kwargs: Any,
    ) -> MemoryEntry:
        """Store an entry in a specific tier.

        Args:
            key: Entry key.
            content: Data to store.
            tier: Target memory tier.
            **kwargs: Additional arguments (importance, source, tags, etc.).

        Returns:
            The stored MemoryEntry.

        Raises:
            ValueError: If the tier is not supported for direct storage.
        """
        if tier == MemoryTier.SESSION:
            return await self._session.store(key, content, **kwargs)
        elif tier == MemoryTier.USER:
            return await self._user.store(key, content, **kwargs)
        elif tier == MemoryTier.PROJECT:
            return await self._project.store(key, content, **kwargs)
        else:
            msg = f"Direct storage not supported for tier: {tier}"
            raise ValueError(msg)

    async def query_knowledge(
        self,
        query: str,
        limit: int = 10,
        hybrid: bool = True,
    ) -> list[SearchResult]:
        """Query the knowledge base with semantic/keyword search.

        Args:
            query: Search query.
            limit: Maximum results.
            hybrid: If True, use hybrid search. If False, use semantic.

        Returns:
            Ranked search results.
        """
        if hybrid:
            return await self._knowledge_base.search_hybrid(query, limit=limit)
        return await self._knowledge_base.search_semantic(query, limit=limit)

    async def query_graph(
        self,
        entity_name: str,
        max_depth: int = 4,
    ) -> dict[str, Any]:
        """Query the knowledge graph for an entity and its relationships.

        Args:
            entity_name: The entity to look up.
            max_depth: Maximum path search depth.

        Returns:
            Dict with entity details, neighbors, and paths.
        """
        entity = await self._knowledge_graph.get_entity(entity_name)
        if entity is None:
            return {"entity": None, "neighbors": [], "paths": []}

        neighbors = await self._knowledge_graph.get_neighbors(entity_name)
        return {
            "entity": entity,
            "neighbors": neighbors,
        }

    async def learn_from_session(
        self,
        session_data: dict[str, Any],
    ) -> None:
        """Extract learnings from a completed session.

        Stores useful patterns extracted from session data
        into user memory for future reference.

        Args:
            session_data: Summary data from a completed session.
        """
        await self._user.learn_from_session(session_data)
