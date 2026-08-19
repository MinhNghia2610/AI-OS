"""Tests for memory storage backends (InMemoryStore, SQLiteStore)."""

from __future__ import annotations

import tempfile

import pytest

from aios.memory.base import MemoryEntry, MemoryTier
from aios.memory.stores import InMemoryStore, SQLiteStore, _calculate_relevance

# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def in_memory_store() -> InMemoryStore:
    return InMemoryStore(capacity=100)


@pytest.fixture
def sqlite_store() -> SQLiteStore:
    tmp = tempfile.mktemp(suffix=".db")
    return SQLiteStore(db_path=tmp)


@pytest.fixture
def sample_entry() -> MemoryEntry:
    return MemoryEntry.create(
        key="test:hello",
        content={"message": "hello world", "language": "en"},
        tier=MemoryTier.SESSION,
        source="test",
        importance=0.8,
        tags=["greeting"],
    )


# ── Tests: _calculate_relevance ──────────────────────────────────────


class TestCalculateRelevance:
    """Relevance scoring helper."""

    def test_exact_match(self) -> None:
        score = _calculate_relevance("hello", "hello world")
        assert score >= 0.5

    def test_no_match(self) -> None:
        score = _calculate_relevance("xyz", "hello world")
        assert score == 0.0

    def test_partial_word_match(self) -> None:
        score = _calculate_relevance("hello world", "hello there world")
        assert score > 0.0

    def test_case_insensitive(self) -> None:
        score = _calculate_relevance("HELLO", "Hello World")
        assert score > 0.0


# ── Tests: InMemoryStore ─────────────────────────────────────────────


class TestInMemoryStoreBasic:
    """Basic CRUD operations."""

    @pytest.mark.asyncio
    async def test_store_and_get(
        self, in_memory_store: InMemoryStore, sample_entry: MemoryEntry
    ) -> None:
        await in_memory_store.store(sample_entry)
        retrieved = await in_memory_store.get("test:hello")
        assert retrieved is not None
        assert retrieved.key == "test:hello"
        assert retrieved.content["message"] == "hello world"

    @pytest.mark.asyncio
    async def test_get_nonexistent(self, in_memory_store: InMemoryStore) -> None:
        result = await in_memory_store.get("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_upsert(self, in_memory_store: InMemoryStore, sample_entry: MemoryEntry) -> None:
        await in_memory_store.store(sample_entry)
        updated = MemoryEntry.create(
            key="test:hello",
            content={"message": "updated"},
            tier=MemoryTier.SESSION,
        )
        await in_memory_store.store(updated)
        retrieved = await in_memory_store.get("test:hello")
        assert retrieved is not None
        assert retrieved.content["message"] == "updated"

    @pytest.mark.asyncio
    async def test_delete(self, in_memory_store: InMemoryStore, sample_entry: MemoryEntry) -> None:
        await in_memory_store.store(sample_entry)
        deleted = await in_memory_store.delete("test:hello")
        assert deleted is True
        assert await in_memory_store.get("test:hello") is None

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self, in_memory_store: InMemoryStore) -> None:
        deleted = await in_memory_store.delete("nonexistent")
        assert deleted is False

    @pytest.mark.asyncio
    async def test_count(self, in_memory_store: InMemoryStore, sample_entry: MemoryEntry) -> None:
        assert await in_memory_store.count() == 0
        await in_memory_store.store(sample_entry)
        assert await in_memory_store.count() == 1

    @pytest.mark.asyncio
    async def test_clear(self, in_memory_store: InMemoryStore, sample_entry: MemoryEntry) -> None:
        await in_memory_store.store(sample_entry)
        await in_memory_store.clear()
        assert await in_memory_store.count() == 0


class TestInMemoryStoreSearch:
    """InMemoryStore keyword search."""

    @pytest.mark.asyncio
    async def test_search_found(self, in_memory_store: InMemoryStore) -> None:
        e1 = MemoryEntry.create(key="a", content="hello world", tier=MemoryTier.SESSION)
        e2 = MemoryEntry.create(key="b", content="goodbye world", tier=MemoryTier.SESSION)
        await in_memory_store.store(e1)
        await in_memory_store.store(e2)
        results = await in_memory_store.search("hello")
        assert len(results) >= 1
        assert results[0].entry.key == "a"

    @pytest.mark.asyncio
    async def test_search_not_found(self, in_memory_store: InMemoryStore) -> None:
        e = MemoryEntry.create(key="x", content="data", tier=MemoryTier.SESSION)
        await in_memory_store.store(e)
        results = await in_memory_store.search("nonexistent")
        assert len(results) == 0


class TestInMemoryStoreLRU:
    """LRU eviction behavior."""

    @pytest.mark.asyncio
    async def test_lru_eviction(self) -> None:
        store = InMemoryStore(capacity=3)
        for i in range(5):
            entry = MemoryEntry.create(
                key=f"key:{i}", content=f"value {i}", tier=MemoryTier.SESSION
            )
            await store.store(entry)
        # Only the last 3 should remain
        assert await store.count() == 3
        assert await store.get("key:0") is None
        assert await store.get("key:4") is not None

    @pytest.mark.asyncio
    async def test_lru_recent_access_preserves(self) -> None:
        """Accessing an entry should protect it from eviction."""
        store = InMemoryStore(capacity=3)
        for i in range(3):
            entry = MemoryEntry.create(
                key=f"key:{i}", content=f"value {i}", tier=MemoryTier.SESSION
            )
            await store.store(entry)

        # Access key:0 (moves to end, most recently used)
        await store.get("key:0")

        # Add one more, should evict key:1 (least recently used)
        entry = MemoryEntry.create(key="key:3", content="new", tier=MemoryTier.SESSION)
        await store.store(entry)

        assert await store.get("key:0") is not None  # Recently accessed
        assert await store.get("key:1") is None  # Evicted
        assert await store.get("key:2") is not None
        assert await store.get("key:3") is not None


class TestInMemoryStoreTTL:
    """TTL-based expiration."""

    @pytest.mark.asyncio
    async def test_ttl_expiration(self) -> None:
        store = InMemoryStore()
        # Create entry with 0-second TTL (immediately expired)
        entry = MemoryEntry.create(
            key="expired", content="gone", tier=MemoryTier.SESSION, ttl_seconds=0
        )
        await store.store(entry)
        # Should be expired already
        assert await store.get("expired") is None
        assert await store.count() == 0


# ── Tests: SQLiteStore ───────────────────────────────────────────────


class TestSQLiteStoreBasic:
    """Basic CRUD operations for SQLiteStore."""

    @pytest.mark.asyncio
    async def test_store_and_get(
        self, sqlite_store: SQLiteStore, sample_entry: MemoryEntry
    ) -> None:
        await sqlite_store.store(sample_entry)
        retrieved = await sqlite_store.get("test:hello")
        assert retrieved is not None
        assert retrieved.key == "test:hello"
        assert retrieved.content["message"] == "hello world"

    @pytest.mark.asyncio
    async def test_get_nonexistent(self, sqlite_store: SQLiteStore) -> None:
        result = await sqlite_store.get("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_upsert(self, sqlite_store: SQLiteStore) -> None:
        e1 = MemoryEntry.create(key="k", content="v1", tier=MemoryTier.USER)
        await sqlite_store.store(e1)
        e2 = MemoryEntry.create(key="k", content="v2", tier=MemoryTier.USER)
        await sqlite_store.store(e2)
        retrieved = await sqlite_store.get("k")
        assert retrieved is not None
        assert retrieved.content == "v2"

    @pytest.mark.asyncio
    async def test_delete(self, sqlite_store: SQLiteStore) -> None:
        entry = MemoryEntry.create(key="del", content="x", tier=MemoryTier.USER)
        await sqlite_store.store(entry)
        assert await sqlite_store.delete("del") is True
        assert await sqlite_store.get("del") is None

    @pytest.mark.asyncio
    async def test_count(self, sqlite_store: SQLiteStore) -> None:
        assert await sqlite_store.count() == 0
        e = MemoryEntry.create(key="a", content=1, tier=MemoryTier.USER)
        await sqlite_store.store(e)
        assert await sqlite_store.count() == 1

    @pytest.mark.asyncio
    async def test_clear(self, sqlite_store: SQLiteStore) -> None:
        e = MemoryEntry.create(key="a", content=1, tier=MemoryTier.USER)
        await sqlite_store.store(e)
        await sqlite_store.clear()
        assert await sqlite_store.count() == 0

    @pytest.mark.asyncio
    async def test_metadata_preserved(self, sqlite_store: SQLiteStore) -> None:
        entry = MemoryEntry.create(
            key="meta-test",
            content={"data": 42},
            tier=MemoryTier.PROJECT,
            source="test-agent",
            agent_id="agent-007",
            importance=0.95,
            tags=["critical", "test"],
            custom_field="extra",
        )
        await sqlite_store.store(entry)
        retrieved = await sqlite_store.get("meta-test")
        assert retrieved is not None
        assert retrieved.metadata.source == "test-agent"
        assert retrieved.metadata.agent_id == "agent-007"
        assert retrieved.metadata.importance == 0.95
        assert "critical" in retrieved.metadata.tags


class TestSQLiteStoreSearch:
    """SQLiteStore search."""

    @pytest.mark.asyncio
    async def test_search_found(self, sqlite_store: SQLiteStore) -> None:
        e1 = MemoryEntry.create(key="doc", content="python code", tier=MemoryTier.PROJECT)
        await sqlite_store.store(e1)
        results = await sqlite_store.search("python")
        assert len(results) >= 1
        assert results[0].entry.key == "doc"

    @pytest.mark.asyncio
    async def test_search_not_found(self, sqlite_store: SQLiteStore) -> None:
        e = MemoryEntry.create(key="d", content="data", tier=MemoryTier.USER)
        await sqlite_store.store(e)
        results = await sqlite_store.search("nonexistent")
        assert len(results) == 0


class TestSQLiteStoreExtra:
    """SQLiteStore extra methods (get_by_tier, get_by_tag)."""

    @pytest.mark.asyncio
    async def test_get_by_tier(self, sqlite_store: SQLiteStore) -> None:
        e1 = MemoryEntry.create(key="s1", content="x", tier=MemoryTier.SESSION)
        e2 = MemoryEntry.create(key="u1", content="y", tier=MemoryTier.USER)
        await sqlite_store.store(e1)
        await sqlite_store.store(e2)
        user_entries = sqlite_store.get_by_tier(MemoryTier.USER)
        assert len(user_entries) == 1
        assert user_entries[0].key == "u1"

    @pytest.mark.asyncio
    async def test_get_by_tag(self, sqlite_store: SQLiteStore) -> None:
        e1 = MemoryEntry.create(
            key="pref1", content="dark", tier=MemoryTier.USER, tags=["preference"]
        )
        e2 = MemoryEntry.create(
            key="pref2", content="en", tier=MemoryTier.USER, tags=["preference"]
        )
        await sqlite_store.store(e1)
        await sqlite_store.store(e2)
        tagged = sqlite_store.get_by_tag("preference")
        assert len(tagged) == 2
