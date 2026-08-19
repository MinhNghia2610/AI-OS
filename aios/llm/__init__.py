"""LLM Provider Abstraction — pluggable AI model backends.

Provides a unified interface for interacting with different LLM providers
(OpenAI, Ollama, Anthropic, etc.) and a registry for managing multiple
providers with automatic failover.

Model selection is **capability-based** (ADR-008): request models by
capability tag rather than concrete model IDs.

Usage:
    from aios.llm import LLMRegistry, CompletionRequest, Message, ModelCapability

    registry = LLMRegistry()
    response = await registry.complete_for_capability(
        ModelCapability.BALANCED,
        CompletionRequest(
            messages=[Message(role="user", content="Hello!")],
        ),
    )
"""

from aios.llm.base import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    LLMProvider,
    Message,
    ModelCapability,
    ProviderCapabilities,
    ProviderConfig,
    TokenUsage,
)
from aios.llm.registry import LLMRegistry

__all__ = [
    "CompletionChunk",
    "CompletionRequest",
    "CompletionResponse",
    "LLMProvider",
    "LLMRegistry",
    "Message",
    "ModelCapability",
    "ProviderCapabilities",
    "ProviderConfig",
    "TokenUsage",
]
