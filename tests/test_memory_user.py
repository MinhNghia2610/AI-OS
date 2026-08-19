"""Tests for UserMemory — persistent user preferences and learning."""

from __future__ import annotations

import tempfile

import pytest

from aios.memory.user import UserMemory


@pytest.fixture
def user_memory() -> UserMemory:
    tmp = tempfile.mktemp(suffix="_user.db")
    return UserMemory(db_path=tmp)


class TestUserMemoryBasic:
    """Basic CRUD operations."""

    @pytest.mark.asyncio
    async def test_store_and_get(self, user_memory: UserMemory) -> None:
        entry = await user_memory.store("name", "Alice", source="test")
        assert entry.key == "name"
        assert entry.content == "Alice"
        retrieved = await user_memory.get("name")
        assert retrieved is not None
        assert retrieved.content == "Alice"

    @pytest.mark.asyncio
    async def test_get_nonexistent(self, user_memory: UserMemory) -> None:
        result = await user_memory.get("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_count(self, user_memory: UserMemory) -> None:
        assert await user_memory.count() == 0
        await user_memory.store("a", 1)
        assert await user_memory.count() == 1


class TestUserMemoryPreferences:
    """Preference management."""

    @pytest.mark.asyncio
    async def test_set_preference(self, user_memory: UserMemory) -> None:
        entry = await user_memory.set_preference("theme", "dark")
        assert "preference" in entry.metadata.tags

    @pytest.mark.asyncio
    async def test_get_preference(self, user_memory: UserMemory) -> None:
        await user_memory.set_preference("theme", "dark")
        value = await user_memory.get_preference("theme")
        assert value == "dark"

    @pytest.mark.asyncio
    async def test_get_preference_not_set(self, user_memory: UserMemory) -> None:
        value = await user_memory.get_preference("nonexistent")
        assert value is None

    @pytest.mark.asyncio
    async def test_get_all_preferences(self, user_memory: UserMemory) -> None:
        await user_memory.set_preference("theme", "dark")
        await user_memory.set_preference("language", "python")
        prefs = await user_memory.get_all_preferences()
        assert prefs.get("theme") == "dark"
        assert prefs.get("language") == "python"


class TestUserMemoryLearning:
    """Learning from sessions."""

    @pytest.mark.asyncio
    async def test_learn_from_session(self, user_memory: UserMemory) -> None:
        entry = await user_memory.learn_from_session(
            {"commands_run": 10, "files_modified": ["a.py", "b.py"]}
        )
        assert entry.key == "learning:from_session"
        assert "learning" in entry.metadata.tags


class TestUserMemoryTags:
    """Tag-based retrieval."""

    @pytest.mark.asyncio
    async def test_get_by_tag(self, user_memory: UserMemory) -> None:
        await user_memory.store("a", 1, tags=["test"])
        await user_memory.store("b", 2, tags=["test"])
        await user_memory.store("c", 3, tags=["other"])
        tagged = await user_memory.get_by_tag("test")
        assert len(tagged) == 2
