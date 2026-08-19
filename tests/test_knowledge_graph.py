"""Tests for KnowledgeGraph — entity and relationship management."""

from __future__ import annotations

import tempfile

import pytest

from aios.memory.knowledge_graph import KnowledgeGraph


@pytest.fixture
def graph() -> KnowledgeGraph:
    tmp = tempfile.mktemp(suffix="_graph.db")
    return KnowledgeGraph(db_path=tmp)


class TestKnowledgeGraphEntities:
    """Entity management operations."""

    @pytest.mark.asyncio
    async def test_add_entity(self, graph: KnowledgeGraph) -> None:
        entity_id = await graph.add_entity(
            name="Python",
            entity_type="language",
            description="A programming language",
            properties={"paradigm": "multi-paradigm"},
        )
        assert entity_id is not None
        assert len(entity_id) == 16
        assert await graph.count_entities() == 1

    @pytest.mark.asyncio
    async def test_add_duplicate_entity(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        with pytest.raises(ValueError, match="already exists"):
            await graph.add_entity("Python", "language")

    @pytest.mark.asyncio
    async def test_get_entity(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language", "A language")
        entity = await graph.get_entity("Python")
        assert entity is not None
        assert entity["name"] == "Python"
        assert entity["entity_type"] == "language"
        assert entity["description"] == "A language"

    @pytest.mark.asyncio
    async def test_get_nonexistent_entity(self, graph: KnowledgeGraph) -> None:
        entity = await graph.get_entity("nonexistent")
        assert entity is None

    @pytest.mark.asyncio
    async def test_delete_entity(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        assert await graph.delete_entity("Python") is True
        assert await graph.get_entity("Python") is None

    @pytest.mark.asyncio
    async def test_list_entities(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        await graph.add_entity("FastAPI", "framework")
        entities = await graph.list_entities()
        assert len(entities) == 2

    @pytest.mark.asyncio
    async def test_list_entities_filtered(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        await graph.add_entity("FastAPI", "framework")
        langs = await graph.list_entities(entity_type="language")
        assert len(langs) == 1
        assert langs[0]["name"] == "Python"


class TestKnowledgeGraphRelationships:
    """Relationship management operations."""

    @pytest.mark.asyncio
    async def test_add_relationship(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        await graph.add_entity("FastAPI", "framework")
        rel_id = await graph.add_relationship(
            source="Python",
            target="FastAPI",
            rel_type="used_by",
            weight=0.9,
        )
        assert rel_id is not None
        assert await graph.count_relationships() == 1

    @pytest.mark.asyncio
    async def test_add_relationship_nonexistent_source(self, graph: KnowledgeGraph) -> None:
        with pytest.raises(ValueError, match="does not exist"):
            await graph.add_relationship("Ghost", "Python", "related_to")

    @pytest.mark.asyncio
    async def test_add_relationship_nonexistent_target(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        with pytest.raises(ValueError, match="does not exist"):
            await graph.add_relationship("Python", "Ghost", "related_to")

    @pytest.mark.asyncio
    async def test_get_neighbors(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        await graph.add_entity("FastAPI", "framework")
        await graph.add_entity("Django", "framework")
        await graph.add_relationship("Python", "FastAPI", "used_by")
        await graph.add_relationship("Python", "Django", "used_by")

        neighbors = await graph.get_neighbors("Python")
        assert len(neighbors) == 2
        names = [n["name"] for n in neighbors]
        assert "FastAPI" in names
        assert "Django" in names

    @pytest.mark.asyncio
    async def test_get_neighbors_with_type_filter(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language")
        await graph.add_entity("FastAPI", "framework")
        await graph.add_entity("Bob", "person")
        await graph.add_relationship("Python", "FastAPI", "used_by")
        await graph.add_relationship("Python", "Bob", "learned_by")

        neighbors = await graph.get_neighbors("Python", rel_type="used_by")
        assert len(neighbors) == 1
        assert neighbors[0]["name"] == "FastAPI"

    @pytest.mark.asyncio
    async def test_find_path(self, graph: KnowledgeGraph) -> None:
        # Build a small graph:
        # A -> B -> C
        await graph.add_entity("A", "node")
        await graph.add_entity("B", "node")
        await graph.add_entity("C", "node")
        await graph.add_relationship("A", "B", "connects_to")
        await graph.add_relationship("B", "C", "connects_to")

        paths = await graph.find_path("A", "C", max_depth=3)
        assert len(paths) >= 1
        # Path should be A -> B -> C
        assert len(paths[0]) == 3
        assert paths[0][0]["name"] == "A"
        assert paths[0][-1]["name"] == "C"

    @pytest.mark.asyncio
    async def test_find_path_no_path(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("A", "node")
        await graph.add_entity("Z", "node")
        paths = await graph.find_path("A", "Z", max_depth=3)
        assert len(paths) == 0


class TestKnowledgeGraphSearch:
    """Entity search."""

    @pytest.mark.asyncio
    async def test_search_entities(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("Python", "language", "A programming language")
        await graph.add_entity("JavaScript", "language", "Another language")
        results = await graph.search_entities("Python")
        assert len(results) >= 1
        assert results[0].entry.key == "entity:Python"


class TestKnowledgeGraphLifecycle:
    """Clear and counts."""

    @pytest.mark.asyncio
    async def test_clear(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("A", "node")
        await graph.add_entity("B", "node")
        await graph.add_relationship("A", "B", "related")
        await graph.clear()
        assert await graph.count_entities() == 0
        assert await graph.count_relationships() == 0

    @pytest.mark.asyncio
    async def test_delete_entity_removes_relationships(self, graph: KnowledgeGraph) -> None:
        await graph.add_entity("A", "node")
        await graph.add_entity("B", "node")
        await graph.add_relationship("A", "B", "related")
        assert await graph.count_relationships() == 1
        await graph.delete_entity("A")
        # Relationships involving A should be deleted
        assert await graph.count_relationships() == 0
