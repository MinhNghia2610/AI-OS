"""Tests for MemoryRouter — cross-tier query routing."""

from __future__ import annotations

import tempfile

import pytest

from aios.memory.base import MemoryTier
from aios.memory.knowledge_base import KnowledgeBase
from aios.memory.knowledge_graph import KnowledgeGraph
from aios.memory.project import ProjectMemory
from aios.memory.router import MemoryRouter
from aios.memory.session import SessionMemory
from aios.memory.user import UserMemory


@pytest.fixture
def router() -> MemoryRouter:
    tmp_dir = tempfile.mktemp()

    session = SessionMemory(capacity=100)

    user_db = tempfile.mktemp(suffix="_user.db")
    user = UserMemory(db_path=user_db)

    project = ProjectMemory(project_dir=tmp_dir)

    kb_db = tempfile.mktemp(suffix="_kb.db")
    kb = KnowledgeBase(db_path=kb_db)

    graph_db = tempfile.mktemp(suffix="_graph.db")
    graph = KnowledgeGraph(db_path=graph_db)

    return MemoryRouter(
        session=session,
        user=user,
        project=project,
        knowledge_base=kb,
        knowledge_graph=graph,
    )


class TestMemoryRouter:
    """Cross-tier query operations."""

    @pytest.mark.asyncio
    async def test_store_and_query_session(self, router: MemoryRouter) -> None:
        await router.store("test:key", "session data", tier=MemoryTier.SESSION)
        result = await router.query("session data", tiers=[MemoryTier.SESSION])
        assert result.total_count >= 1
        assert result.top is not None
        assert result.top.content == "session data"

    @pytest.mark.asyncio
    async def test_store_and_query_user(self, router: MemoryRouter) -> None:
        await router.store("pref", {"key": "theme", "value": "dark"}, tier=MemoryTier.USER)
        result = await router.query("theme", tiers=[MemoryTier.USER])
        assert result.total_count >= 1

    @pytest.mark.asyncio
    async def test_store_and_query_project(self, router: MemoryRouter) -> None:
        await router.store("decision:arch", "use sqlite", tier=MemoryTier.PROJECT)
        result = await router.query("sqlite", tiers=[MemoryTier.PROJECT])
        assert result.total_count >= 1

    @pytest.mark.asyncio
    async def test_query_all_tiers(self, router: MemoryRouter) -> None:
        # Store data in multiple tiers
        await router.store("k1", "hello world", tier=MemoryTier.SESSION)
        await router.store("k2", "hello user", tier=MemoryTier.USER)

        result = await router.query("hello", tiers=[MemoryTier.SESSION, MemoryTier.USER])
        assert result.total_count >= 2

    @pytest.mark.asyncio
    async def test_query_empty(self, router: MemoryRouter) -> None:
        result = await router.query("nonexistent")
        assert result.total_count == 0
        assert result.top is None

    @pytest.mark.asyncio
    async def test_tiers_queried_tracked(self, router: MemoryRouter) -> None:
        result = await router.query("test", tiers=[MemoryTier.SESSION])
        assert MemoryTier.SESSION in result.tiers_queried

    @pytest.mark.asyncio
    async def test_deduplication(self, router: MemoryRouter) -> None:
        """Same key in multiple tiers should be deduplicated."""
        await router.store("same", "data", tier=MemoryTier.SESSION)
        # Store with same key in user memory
        await router._user.store("same", "data")
        result = await router.query("data", tiers=[MemoryTier.SESSION, MemoryTier.USER])
        # Should only appear once after dedup
        keys = [r.entry.key for r in result.results]
        assert keys.count("same") == 1


class TestMemoryRouterKnowledge:
    """Knowledge-specific queries."""

    @pytest.mark.asyncio
    async def test_query_knowledge_base(self, router: MemoryRouter) -> None:
        await router._knowledge_base.index_document(
            "python", "Python programming language", source="test"
        )
        results = await router.query_knowledge("python", hybrid=True)
        assert len(results) >= 1
        assert "python" in results[0].entry.key.lower()

    @pytest.mark.asyncio
    async def test_query_graph(self, router: MemoryRouter) -> None:
        await router._knowledge_graph.add_entity("Python", "language", "A programming language")
        result = await router.query_graph("Python")
        assert result["entity"] is not None
        assert result["entity"]["name"] == "Python"


class TestMemoryRouterLearning:
    """Learning from sessions."""

    @pytest.mark.asyncio
    async def test_learn_from_session(self, router: MemoryRouter) -> None:
        await router.learn_from_session({"commands_run": 5, "files": ["a.py", "b.py"]})
        # Should be stored in user memory
        entry = await router._user.get("learning:from_session")
        assert entry is not None
        assert entry.content["commands_run"] == 5


class TestMemoryRouterInvalidTier:
    """Error handling for unsupported tiers."""

    @pytest.mark.asyncio
    async def test_unsupported_tier_raises(self, router: MemoryRouter) -> None:
        with pytest.raises(ValueError, match="Direct storage not supported"):
            await router.store("k", "v", tier=MemoryTier.KNOWLEDGE_GRAPH)
