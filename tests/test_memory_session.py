"""Tests for SessionMemory — ephemeral memory with LRU/TTL."""

from __future__ import annotations

import pytest

from aios.memory.session import SessionMemory


class TestSessionMemory:
    """Basic SessionMemory operations."""

    @pytest.mark.asyncio
    async def test_store_and_get(self) -> None:
        mem = SessionMemory(capacity=100)
        entry = await mem.store("greeting", "hello", source="test")
        assert entry.key == "greeting"
        assert entry.content == "hello"

        retrieved = await mem.get("greeting")
        assert retrieved is not None
        assert retrieved.content == "hello"

    @pytest.mark.asyncio
    async def test_get_nonexistent(self) -> None:
        mem = SessionMemory()
        result = await mem.get("nonexistent")
        assert result is None

    @pytest.mark.asyncio
    async def test_delete(self) -> None:
        mem = SessionMemory()
        await mem.store("temp", "data")
        assert await mem.delete("temp") is True
        assert await mem.get("temp") is None

    @pytest.mark.asyncio
    async def test_count(self) -> None:
        mem = SessionMemory()
        assert await mem.count() == 0
        await mem.store("a", 1)
        assert await mem.count() == 1

    @pytest.mark.asyncio
    async def test_clear(self) -> None:
        mem = SessionMemory()
        await mem.store("a", 1)
        await mem.store("b", 2)
        await mem.clear()
        assert await mem.count() == 0

    @pytest.mark.asyncio
    async def test_search(self) -> None:
        mem = SessionMemory()
        await mem.store("doc", "python code here", source="test")
        results = await mem.search("python")
        assert len(results) >= 1

    @pytest.mark.asyncio
    async def test_search_no_results(self) -> None:
        mem = SessionMemory()
        await mem.store("doc", "python code", source="test")
        results = await mem.search("rust")
        assert len(results) == 0


class TestSessionMemoryConversation:
    """Conversation storage."""

    @pytest.mark.asyncio
    async def test_store_conversation(self) -> None:
        mem = SessionMemory()
        entry = await mem.store_conversation("user", "hello")
        assert entry.metadata.source == "conversation:user"
        assert "conversation" in entry.metadata.tags

    @pytest.mark.asyncio
    async def test_get_recent_conversation(self) -> None:
        mem = SessionMemory()
        await mem.store_conversation("user", "message 1")
        await mem.store_conversation("assistant", "response 1")
        await mem.store_conversation("user", "message 2")

        recent = await mem.get_recent_conversation(limit=5)
        assert len(recent) >= 2  # At least 2 conversation entries
        for e in recent:
            assert "conversation" in e.metadata.tags


class TestSessionMemorySummarize:
    """Auto-summarization trigger."""

    @pytest.mark.asyncio
    async def test_summary_created_at_threshold(self) -> None:
        mem = SessionMemory(capacity=500, summarize_threshold=5)
        await mem.store("a", 1)
        await mem.store("b", 2)
        await mem.store("c", 3)
        await mem.store("d", 4)
        await mem.store("e", 5)  # Should trigger summary

        # A summary entry should exist
        summary = await mem.get("session:summary")
        assert summary is not None
        assert "summary" in summary.metadata.tags


class TestSessionMemoryTTL:
    """TTL-based expiration for session entries."""

    @pytest.mark.asyncio
    async def test_custom_ttl(self) -> None:
        mem = SessionMemory()
        entry = await mem.store("quick", "gone soon", ttl_seconds=0)
        assert entry.ttl is not None
        assert entry.ttl.seconds == 0
        # Should be expired immediately
        assert await mem.get("quick") is None

    @pytest.mark.asyncio
    async def test_no_expiration(self) -> None:
        mem = SessionMemory(default_ttl_seconds=3600)
        entry = await mem.store("persistent", "data")
        assert entry.ttl is not None
        assert entry.ttl.seconds == 3600
