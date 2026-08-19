"""Tests for core memory abstractions.

Covers MemoryEntry, MemoryTier, TTL expiration,
and the abstract MemoryStore interface.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from aios.memory.base import (
    MemoryEntry,
    MemoryMetadata,
    MemoryTier,
    SearchResult,
    TTLValue,
)


class TestMemoryTier:
    """MemoryTier enum should have expected values."""

    def test_enum_values(self) -> None:
        assert MemoryTier.SESSION.value == "session"
        assert MemoryTier.USER.value == "user"
        assert MemoryTier.PROJECT.value == "project"
        assert MemoryTier.COMPANY.value == "company"
        assert MemoryTier.LONG_TERM.value == "long_term"
        assert MemoryTier.KNOWLEDGE_GRAPH.value == "knowledge_graph"

    def test_ordering(self) -> None:
        """Tiers should be ordered fastest-first (as defined)."""
        tiers = list(MemoryTier)
        assert tiers[0] == MemoryTier.SESSION
        assert tiers[-1] == MemoryTier.KNOWLEDGE_GRAPH


class TestTTLValue:
    """TTLValue should have sensible defaults."""

    def test_default_ttl(self) -> None:
        ttl = TTLValue()
        assert ttl.seconds == 3600

    def test_custom_ttl(self) -> None:
        ttl = TTLValue(seconds=60)
        assert ttl.seconds == 60


class TestMemoryMetadata:
    """MemoryMetadata should have sensible defaults."""

    def test_default_metadata(self) -> None:
        meta = MemoryMetadata()
        assert meta.source == ""
        assert meta.agent_id == ""
        assert meta.importance == 0.5
        assert meta.tags == []
        assert meta.extra == {}

    def test_custom_metadata(self) -> None:
        meta = MemoryMetadata(
            source="user:input",
            agent_id="agent-1",
            importance=0.9,
            tags=["important", "code"],
            extra={"key": "value"},
        )
        assert meta.source == "user:input"
        assert meta.importance == 0.9
        assert "important" in meta.tags


class TestMemoryEntry:
    """MemoryEntry creation and expiration."""

    def test_create_entry(self) -> None:
        entry = MemoryEntry.create(
            key="test:greeting",
            content="hello world",
            tier=MemoryTier.SESSION,
            source="test",
            importance=0.8,
            tags=["greeting"],
        )
        assert entry.key == "test:greeting"
        assert entry.content == "hello world"
        assert entry.tier == MemoryTier.SESSION
        assert len(entry.id) == 16
        assert entry.metadata.source == "test"
        assert entry.metadata.importance == 0.8
        assert entry.metadata.tags == ["greeting"]
        assert entry.ttl is None

    def test_create_with_ttl(self) -> None:
        entry = MemoryEntry.create(
            key="ephemeral",
            content="will expire",
            tier=MemoryTier.SESSION,
            ttl_seconds=10,
        )
        assert entry.ttl is not None
        assert entry.ttl.seconds == 10

    def test_create_without_ttl(self) -> None:
        entry = MemoryEntry.create(
            key="permanent",
            content="persists",
            tier=MemoryTier.PROJECT,
        )
        assert entry.ttl is None

    def test_is_expired_no_ttl(self) -> None:
        entry = MemoryEntry.create(
            key="permanent",
            content="data",
            tier=MemoryTier.USER,
        )
        assert entry.is_expired() is False

    def test_is_expired_with_future_ttl(self) -> None:
        entry = MemoryEntry.create(
            key="recent",
            content="data",
            tier=MemoryTier.SESSION,
            ttl_seconds=3600,
        )
        assert entry.is_expired() is False

    def test_is_expired_with_past_ttl(self) -> None:
        """Entry with a TTL that has passed should be expired."""
        entry = MemoryEntry(
            id="test",
            key="old",
            content="data",
            tier=MemoryTier.SESSION,
            timestamp=datetime(2020, 1, 1, tzinfo=UTC),
            ttl=TTLValue(seconds=1),
        )
        assert entry.is_expired() is True

    def test_entry_auto_id(self) -> None:
        """Each entry should have a unique ID."""
        e1 = MemoryEntry.create(key="a", content=1, tier=MemoryTier.SESSION)
        e2 = MemoryEntry.create(key="b", content=2, tier=MemoryTier.SESSION)
        assert e1.id != e2.id

    def test_entry_with_dict_content(self) -> None:
        entry = MemoryEntry.create(
            key="settings",
            content={"theme": "dark", "language": "python"},
            tier=MemoryTier.USER,
            tags=["preference"],
        )
        assert entry.content["theme"] == "dark"
        assert "preference" in entry.metadata.tags


class TestSearchResult:
    """SearchResult dataclass."""

    def test_defaults(self) -> None:
        entry = MemoryEntry.create(key="k", content="v", tier=MemoryTier.SESSION)
        result = SearchResult(entry=entry)
        assert result.score == 1.0
        assert result.tier is None

    def test_custom(self) -> None:
        entry = MemoryEntry.create(key="k", content="v", tier=MemoryTier.SESSION)
        result = SearchResult(entry=entry, score=0.75, tier=MemoryTier.USER)
        assert result.score == 0.75
        assert result.tier == MemoryTier.USER


class TestMemoryStoreConvenience:
    """MemoryStore convenience methods (store_dict, get_dict)."""

    @pytest.mark.asyncio
    async def test_store_and_get_dict(self) -> None:
        from aios.memory.stores import InMemoryStore

        store = InMemoryStore(capacity=100)
        entry = await store.store_dict(
            key="test:data",
            data={"name": "test", "value": 42},
            tier=MemoryTier.SESSION,
            source="convenience-test",
        )
        assert entry.key == "test:data"
        assert entry.content["name"] == "test"

        retrieved = await store.get_dict("test:data")
        assert retrieved is not None
        assert retrieved["name"] == "test"

    @pytest.mark.asyncio
    async def test_get_dict_nonexistent(self) -> None:
        from aios.memory.stores import InMemoryStore

        store = InMemoryStore()
        result = await store.get_dict("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_get_dict_non_dict_content(self) -> None:
        from aios.memory.stores import InMemoryStore

        store = InMemoryStore()
        entry = MemoryEntry.create(key="text", content="hello", tier=MemoryTier.SESSION)
        await store.store(entry)
        result = await store.get_dict("text")
        assert result is not None
        assert result["value"] == "hello"
