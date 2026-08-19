"""Tests for MemorySummarizer — content and key summarization."""

from __future__ import annotations

import pytest

from aios.memory.summarizer import MemorySummarizer


@pytest.fixture
def summarizer() -> MemorySummarizer:
    return MemorySummarizer()


class TestKeySummary:
    """Key-based summarization."""

    def test_empty_keys(self, summarizer: MemorySummarizer) -> None:
        summary = summarizer.generate_key_summary([])
        assert summary["total_entries"] == 0

    def test_conversation_keys(self, summarizer: MemorySummarizer) -> None:
        keys = [
            "conversation:user:123",
            "conversation:assistant:456",
            "decision:arch:789",
            "preference:theme",
        ]
        summary = summarizer.generate_key_summary(keys)
        assert summary["total_entries"] == 4
        assert summary["conversation_count"] == 2
        assert summary["decision_count"] == 1
        assert summary["preference_count"] == 1

    def test_namespace_grouping(self, summarizer: MemorySummarizer) -> None:
        keys = ["conversation:a", "conversation:b", "decision:c"]
        summary = summarizer.generate_key_summary(keys)
        assert "conversation" in summary["namespaces"]
        assert "decision" in summary["namespaces"]

    def test_keys_without_namespace(self, summarizer: MemorySummarizer) -> None:
        keys = ["simple_key", "another_key"]
        summary = summarizer.generate_key_summary(keys)
        assert summary["total_entries"] == 2


class TestContentSummary:
    """Content-based text summarization."""

    def test_short_text(self, summarizer: MemorySummarizer) -> None:
        summary = summarizer.generate_content_summary("Hello world")
        assert summary == "Hello world"

    def test_long_text_truncation(self, summarizer: MemorySummarizer) -> None:
        long_text = "This is a very long text. " * 50
        summary = summarizer.generate_content_summary(long_text, max_length=100)
        assert len(summary) <= 150  # Allow a bit of margin
        assert summary.endswith(".") or summary.endswith("...")

    def test_dict_content(self, summarizer: MemorySummarizer) -> None:
        content = {
            "title": "My Title",
            "description": "The description",
            "unrelated": "stuff",
        }
        summary = summarizer.generate_content_summary(content)
        assert "My Title" in summary
        assert "The description" in summary

    def test_empty_dict(self, summarizer: MemorySummarizer) -> None:
        summary = summarizer.generate_content_summary({})
        assert isinstance(summary, str)

    def test_dict_without_known_keys(self, summarizer: MemorySummarizer) -> None:
        content = {"custom_key": "custom_value"}
        summary = summarizer.generate_content_summary(content)
        # Should just stringify the dict
        assert "custom_key" in summary
