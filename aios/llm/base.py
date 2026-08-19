"""Base LLM Provider — abstract interface and data models.

All LLM providers (OpenAI, Ollama, Anthropic, etc.) implement
this interface so the rest of AIOS can be provider-agnostic.

Model selection is **capability-based** (ADR-008): callers request a
capability tag (e.g., ``capability-light``, ``capability-heavy``) rather
than a concrete model ID. Each provider maps capability tags to
concrete models at runtime via ``ProviderConfig.capability_models``.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

logger = logging.getLogger(__name__)

# ── Model Capabilities (ADR-008) ────────────────────────────────────


class ModelCapability(StrEnum):
    """Well-known capability tags for capability-based model selection.

    Callers request models by these tags rather than by concrete model
    IDs. Providers map each tag to a concrete model at runtime.
    """

    LIGHT = "capability-light"  # Fast, cheap, low-latency
    BALANCED = "capability-balanced"  # Default trade-off
    HEAVY = "capability-heavy"  # Most capable model


# ── Data Models ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class Message:
    """A single message in a conversation.

    Attributes:
        role: One of "system", "user", "assistant", or "tool".
        content: The message text content.
    """

    role: str
    content: str


@dataclass(frozen=True)
class TokenUsage:
    """Token usage statistics for a completion.

    Attributes:
        prompt_tokens: Number of tokens in the input prompt.
        completion_tokens: Number of tokens in the generated output.
        total_tokens: Sum of prompt and completion tokens.
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class CompletionRequest:
    """Request to generate a completion from an LLM.

    Attributes:
        model: The model identifier (e.g., "gpt-4o", "llama3.2").
            May be empty when using capability-based selection (ADR-008) —
            the registry/provider resolves a concrete model at runtime.
        messages: Conversation history forming the prompt.
        temperature: Sampling temperature (0.0 = deterministic, 1.0 = creative).
        max_tokens: Maximum tokens to generate in the response.
        stream: If True, use streaming response.
        tools: Optional tool definitions for function-calling models.
        stop: Optional sequence(s) at which to stop generation.
        top_p: Nucleus sampling parameter.
        frequency_penalty: Penalty for token frequency (-2.0 to 2.0).
        presence_penalty: Penalty for token presence (-2.0 to 2.0).
        metadata: Arbitrary extra metadata for provider-specific options.
    """

    model: str = ""
    messages: list[Message] = field(default_factory=list)
    temperature: float = 0.7
    max_tokens: int = 4096
    stream: bool = False
    tools: list[dict[str, Any]] | None = None
    stop: str | list[str] | None = None
    top_p: float = 1.0
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CompletionResponse:
    """Response from an LLM completion request.

    Attributes:
        content: The generated text content.
        model: Model used for generation.
        usage: Token usage statistics, if available.
        finish_reason: Why generation stopped ("stop", "length", "tool_calls", etc.).
        raw: Original provider response for advanced use.
    """

    content: str
    model: str
    usage: TokenUsage | None = None
    finish_reason: str | None = None
    raw: dict[str, Any] | None = None


@dataclass
class CompletionChunk:
    """A single chunk from a streaming completion.

    Attributes:
        content: Text fragment for this chunk.
        done: True if this is the final chunk.
        finish_reason: Why generation stopped (only on done=True).
        usage: Final token usage (only on done=True).
    """

    content: str
    done: bool = False
    finish_reason: str | None = None
    usage: TokenUsage | None = None


@dataclass(frozen=True)
class ProviderCapabilities:
    """Describes what a provider can do.

    Attributes:
        supports_streaming: Can stream responses token-by-token.
        supports_embeddings: Can generate text embeddings.
        supports_tools: Supports function/tool calling.
        supports_vision: Supports image inputs.
        supports_structured_output: Supports JSON mode / structured output.
        max_context_length: Maximum context window size in tokens.
        models: List of available model identifiers.
    """

    supports_streaming: bool = True
    supports_embeddings: bool = False
    supports_tools: bool = False
    supports_vision: bool = False
    supports_structured_output: bool = False
    max_context_length: int = 8192
    models: tuple[str, ...] = ()


@dataclass
class ProviderConfig:
    """Configuration for an LLM provider instance.

    Attributes:
        provider_type: Provider type identifier ("openai", "ollama", etc.).
        model: Default model to use.
        api_key: API key (None for local providers like Ollama).
        api_base: Base URL for the API.
        timeout_seconds: Request timeout.
        max_retries: Maximum retries on failure.
        temperature: Default sampling temperature.
        max_tokens: Default max generation tokens.
        extra: Provider-specific extra configuration.
    """

    provider_type: str = "openai"
    model: str = "gpt-4o"
    capability_models: dict[str, str] = field(default_factory=dict)
    api_key: str | None = None
    api_base: str | None = None
    timeout_seconds: int = 10
    max_retries: int = 3
    temperature: float = 0.7
    max_tokens: int = 4096
    extra: dict[str, Any] = field(default_factory=dict)


# ── Abstract Base Class ─────────────────────────────────────────────


class LLMProvider(ABC):
    """Abstract interface for all LLM providers.

    Every LLM provider (OpenAI, Ollama, Anthropic, Google, etc.)
    implements this interface so that AIOS agents can remain
    completely provider-agnostic.

    Subclasses must implement at minimum:
    - ``complete()``
    - ``complete_stream()``
    - ``embed()``
    - ``count_tokens()``
    - ``capabilities`` property
    """

    def __init__(self, config: ProviderConfig) -> None:
        self._config = config

    @property
    def config(self) -> ProviderConfig:
        """Returns the provider configuration."""
        return self._config

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Returns the capabilities of this provider."""
        ...

    def resolve_model(self, capability: str | None = None) -> str:
        """Map a capability tag to a concrete model ID for this provider.

        Resolution order (ADR-008):
        1. Explicit capability mapping in ``ProviderConfig.capability_models``
        2. Provider-specific default mapping (``DEFAULT_CAPABILITY_MODELS``)
        3. The provider's default ``model`` as a fallback

        Args:
            capability: The capability tag (e.g., ``capability-light``).
                If None or unknown, the provider's default model is used.

        Returns:
            A concrete model identifier usable with this provider.
        """
        if capability:
            configured = self._config.capability_models.get(capability)
            if configured:
                return configured
            defaults: dict[str, str] = getattr(self, "DEFAULT_CAPABILITY_MODELS", {})
            default_model = defaults.get(capability)
            if default_model:
                return default_model
        return self._config.model

    @abstractmethod
    async def complete(
        self,
        request: CompletionRequest,
    ) -> CompletionResponse:
        """Send a completion request and get a response.

        Args:
            request: The completion request parameters.

        Returns:
            A CompletionResponse with the generated text.
        """
        ...

    @abstractmethod
    async def complete_stream(
        self,
        request: CompletionRequest,
    ) -> AsyncIterator[CompletionChunk]:
        """Send a streaming completion request.

        Yields CompletionChunk objects as tokens are generated.
        The final chunk has ``done=True``.

        Args:
            request: The completion request (stream will be forced True).

        Yields:
            CompletionChunk objects as they arrive.
        """
        ...  # pragma: no cover
        # This yields, so we need to return to satisfy the type checker
        if False:
            yield CompletionChunk(content="")

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Generate an embedding vector for the given text.

        Args:
            text: Input text to embed.

        Returns:
            List of floats representing the embedding vector.
        """
        ...

    @abstractmethod
    def count_tokens(self, text: str) -> int:
        """Count the number of tokens in a string using the provider's tokenizer.

        Args:
            text: Input text.

        Returns:
            Token count.
        """
        ...

    async def health(self) -> bool:
        """Check if the provider is healthy and reachable.

        Returns True if the provider responds, False otherwise.
        """
        try:
            await self.complete(
                CompletionRequest(
                    model=self._config.model,
                    messages=[Message(role="user", content="ping")],
                    max_tokens=1,
                    temperature=0.0,
                )
            )
            return True
        except Exception as e:
            logger.debug("LLM health check failed for %s: %s", self._config.provider_type, e)
            return False
