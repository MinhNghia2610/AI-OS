"""Memory Summarizer — condenses large contexts into summaries.

Provides simple heuristic-based summarization for memory content
without requiring an LLM. In future phases, this can be enhanced
to use AI models for smarter summarization.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("aios.memory.summarizer")


class MemorySummarizer:
    """Generates summaries of memory content.

    Currently uses simple heuristic-based approaches:
    - Extracts key terms via word frequency
    - Groups similar keys by prefix
    - Generates a structured summary from entry metadata

    In Phase 4+, this will be enhanced with LLM-based summarization.
    """

    def generate_key_summary(self, keys: list[str]) -> dict[str, Any]:
        """Generate a summary from a list of memory keys.

        Analyzes key patterns, prefixes, and content types
        to produce a structured summary.

        Args:
            keys: List of memory entry keys.

        Returns:
            Dict with summary statistics and groupings.
        """
        # Count by prefix (namespace)
        namespaces: dict[str, int] = {}
        for key in keys:
            if ":" in key:
                namespace = key.split(":")[0]
                namespaces[namespace] = namespaces.get(namespace, 0) + 1
            else:
                namespaces["other"] = namespaces.get("other", 0) + 1

        # Detect conversation vs. decision vs. other
        stats = {
            "total_entries": len(keys),
            "namespaces": namespaces,
            "conversation_count": sum(1 for k in keys if k.startswith("conversation:")),
            "decision_count": sum(1 for k in keys if k.startswith("decision:")),
            "preference_count": sum(1 for k in keys if k.startswith("preference:")),
            "other_count": sum(
                1
                for k in keys
                if not k.startswith("conversation:")
                and not k.startswith("decision:")
                and not k.startswith("preference:")
            ),
        }

        return stats

    def generate_content_summary(
        self,
        content: dict[str, Any] | str,
        max_length: int = 200,
    ) -> str:
        """Generate a text summary from memory content.

        Args:
            content: The content to summarize (dict or string).
            max_length: Maximum summary length.

        Returns:
            A concise text summary.
        """
        if isinstance(content, dict):
            # For dict content, extract key fields
            parts = []
            for key in ("title", "description", "message", "summary"):
                if key in content and content[key]:
                    parts.append(str(content[key]))
            text = " | ".join(parts) if parts else str(content)
        else:
            text = str(content)

        if len(text) <= max_length:
            return text

        # Truncate at sentence boundary
        truncated = text[:max_length]
        last_period = truncated.rfind(".")
        if last_period > max_length // 2:
            return text[: last_period + 1]
        return truncated + "..."
