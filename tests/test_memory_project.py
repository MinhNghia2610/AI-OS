"""Tests for ProjectMemory — persistent project context."""

from __future__ import annotations

import tempfile

import pytest

from aios.memory.project import ProjectMemory


@pytest.fixture
def project_memory() -> ProjectMemory:
    tmp = tempfile.mkdtemp()
    return ProjectMemory(project_dir=tmp)


class TestProjectMemoryBasic:
    """Basic CRUD operations."""

    @pytest.mark.asyncio
    async def test_store_and_get(self, project_memory: ProjectMemory) -> None:
        entry = await project_memory.store("config:port", 8080, source="test")
        assert entry.key == "config:port"
        retrieved = await project_memory.get("config:port")
        assert retrieved is not None
        assert retrieved.content == 8080

    @pytest.mark.asyncio
    async def test_get_nonexistent(self, project_memory: ProjectMemory) -> None:
        result = await project_memory.get("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_count(self, project_memory: ProjectMemory) -> None:
        assert await project_memory.count() == 0
        await project_memory.store("a", 1)
        assert await project_memory.count() == 1

    @pytest.mark.asyncio
    async def test_delete(self, project_memory: ProjectMemory) -> None:
        await project_memory.store("temp", "data")
        assert await project_memory.delete("temp") is True
        assert await project_memory.get("temp") is None


class TestProjectMemoryDecisions:
    """Decision recording."""

    @pytest.mark.asyncio
    async def test_record_decision(self, project_memory: ProjectMemory) -> None:
        entry = await project_memory.record_decision(
            title="Use SQLite",
            description="Chose SQLite for local storage",
            options=[
                {"name": "SQLite", "pros": ["simple"], "cons": []},
                {"name": "PostgreSQL", "pros": ["powerful"], "cons": ["heavy"]},
            ],
            chosen="SQLite",
            rationale="Simple and file-based",
        )
        assert entry.metadata.importance == 0.9
        assert "decision" in entry.metadata.tags
        assert entry.content["title"] == "Use SQLite"
        assert entry.content["chosen"] == "SQLite"

    @pytest.mark.asyncio
    async def test_get_decisions(self, project_memory: ProjectMemory) -> None:
        await project_memory.record_decision("Decision 1", "desc", [], "a", "why a")
        await project_memory.record_decision("Decision 2", "desc", [], "b", "why b")
        decisions = await project_memory.get_decisions()
        assert len(decisions) == 2
        titles = [d.content["title"] for d in decisions]
        assert "Decision 1" in titles
        assert "Decision 2" in titles


class TestProjectMemoryTags:
    """Tag-based retrieval."""

    @pytest.mark.asyncio
    async def test_get_by_tag(self, project_memory: ProjectMemory) -> None:
        await project_memory.store("a", 1, tags=["config"])
        await project_memory.store("b", 2, tags=["config"])
        tagged = await project_memory.get_by_tag("config")
        assert len(tagged) == 2
