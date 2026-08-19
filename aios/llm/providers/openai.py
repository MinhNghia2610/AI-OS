"""OpenAI LLM Provider — cloud-based LLM inference via the OpenAI API.

Requires an API key set via ``AIOS_LLM__PROVIDERS__OPENAI__API_KEY``
environment variable or the ``llm.providers.openai.api_key`` config key.

Supports:
- Chat completions (including streaming)
- Text embeddings
- Tool/function calling
- Vision (gpt-4o, gpt-4-vision-preview)
- Structured output / JSON mode
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from aios.llm.base import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    LLMProvider,
    ProviderCapabilities,
    ProviderConfig,
    TokenUsage,
)

logger = logging.getLogger("aios.llm.providers.openai")

try:
    from openai import APIError as OpenAIAPIError
    from openai import AsyncOpenAI
    from openai import RateLimitError as OpenAIRateLimitError

    _OPENAI_AVAILABLE = True
except ImportError:
    _OPENAI_AVAILABLE = False
    AsyncOpenAI = None  # type: ignore
    OpenAIAPIError = Exception  # type: ignore
    OpenAIRateLimitError = Exception  # type: ignore


# Mapping from our canonical model names to OpenAI model IDs
_MODEL_MAP: dict[str, str] = {
    "gpt-4o": "gpt-4o",
    "gpt-4o-mini": "gpt-4o-mini",
    "gpt-4-turbo": "gpt-4-turbo",
    "gpt-4": "gpt-4",
    "gpt-3.5-turbo": "gpt-3.5-turbo",
    "o1": "o1",
    "o1-mini": "o1-mini",
    "text-embedding-3-small": "text-embedding-3-small",
    "text-embedding-3-large": "text-embedding-3-large",
    "text-embedding-ada-002": "text-embedding-ada-002",
}


class OpenAIProvider(LLMProvider):
    """OpenAI-compatible LLM provider.

    Wraps the openai Python SDK. Supports any OpenAI-compatible API
    (including Azure OpenAI and local proxies) via the ``api_base`` config.
    """

    # ADR-008: default capability-tag → concrete model mappings.
    # Override via ``capability_models`` in the provider config.
    DEFAULT_CAPABILITY_MODELS: dict[str, str] = {
        "capability-light": "gpt-4o-mini",
        "capability-balanced": "gpt-4o",
        "capability-heavy": "gpt-4o",
    }

    CAPABILITIES = ProviderCapabilities(
        supports_streaming=True,
        supports_embeddings=True,
        supports_tools=True,
        supports_vision=True,
        supports_structured_output=True,
        max_context_length=128_000,
        models=tuple(_MODEL_MAP.keys()),
    )

    def __init__(self, config: ProviderConfig) -> None:
        super().__init__(config)
        self._client: Any = None  # Lazily initialized

    def _ensure_client(self) -> Any:
        """Lazily create the AsyncOpenAI client."""
        if self._client is not None:
            return self._client

        if not _OPENAI_AVAILABLE:
            msg = "OpenAI provider is not available. Install it with: pip install aios[openai]"
            raise ImportError(msg)

        kwargs: dict[str, Any] = {}
        if self._config.api_key:
            kwargs["api_key"] = self._config.api_key
        if self._config.api_base:
            kwargs["base_url"] = self._config.api_base

        self._client = AsyncOpenAI(**kwargs)
        return self._client

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self.CAPABILITIES

    def _resolve_model(self, request: CompletionRequest) -> str:
        """Resolve the model name to use for this request.

        Uses the provider's configured model by default, which ensures
        the model routing is controlled by configuration rather than
        by caller-supplied placeholder names (e.g., ``code-model-default``).

        If the request carries a capability tag (ADR-008), it is resolved
        through the provider's capability mapping first. Any other concrete
        model ID is passed through as-is (the registry may have already
        resolved a capability to a concrete model).
        """
        # Capability-tag resolution (ADR-008)
        request_model = request.model or ""
        if request_model in ("capability-light", "capability-balanced", "capability-heavy"):
            return self.resolve_model(request_model)
        # Pass through concrete model IDs (including custom capability-resolved
        # models not in _MODEL_MAP — OpenAI accepts arbitrary model IDs).
        if request_model:
            return request_model
        return self._config.model

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        """Send a non-streaming completion to OpenAI."""
        client = self._ensure_client()
        openai_model = self._resolve_model(request)

        kwargs = self._build_request_kwargs(request, openai_model)
        kwargs["stream"] = False

        try:
            response = await client.chat.completions.create(**kwargs)
            choice = response.choices[0]

            # Handle tool calls: when content is None (model returned a tool call),
            # provide a clear indicator rather than silently returning empty string
            content: str = choice.message.content or ""
            if not content and (choice.message.tool_calls or choice.finish_reason == "tool_calls"):
                n_tools = len(choice.message.tool_calls) if choice.message.tool_calls else 0
                content = f"[tool_call: {n_tools} tool(s)]"

            return CompletionResponse(
                content=content,
                model=response.model,
                usage=TokenUsage(
                    prompt_tokens=response.usage.prompt_tokens if response.usage else 0,
                    completion_tokens=response.usage.completion_tokens if response.usage else 0,
                    total_tokens=response.usage.total_tokens if response.usage else 0,
                ),
                finish_reason=choice.finish_reason,
                raw=response.model_dump() if hasattr(response, "model_dump") else None,
            )
        except OpenAIRateLimitError as e:
            logger.warning("OpenAI rate limit hit: %s", e)
            raise
        except OpenAIAPIError as e:
            logger.error("OpenAI API error: %s", e)
            raise

    async def complete_stream(
        self,
        request: CompletionRequest,
    ) -> AsyncIterator[CompletionChunk]:
        """Stream a completion from OpenAI, yielding chunks as they arrive."""
        client = self._ensure_client()
        openai_model = self._resolve_model(request)

        kwargs = self._build_request_kwargs(request, openai_model)
        kwargs["stream"] = True
        kwargs["stream_options"] = {"include_usage": True}

        try:
            stream = await client.chat.completions.create(**kwargs)

            async for chunk in stream:
                delta = chunk.choices[0].delta if chunk.choices else None
                content = delta.content or "" if delta else ""

                finish_reason = None
                usage = None
                done = False

                if chunk.choices:
                    finish_reason = chunk.choices[0].finish_reason
                    done = finish_reason is not None

                if chunk.usage:
                    usage = TokenUsage(
                        prompt_tokens=chunk.usage.prompt_tokens or 0,
                        completion_tokens=chunk.usage.completion_tokens or 0,
                        total_tokens=chunk.usage.total_tokens or 0,
                    )
                    done = True

                yield CompletionChunk(
                    content=content,
                    done=done,
                    finish_reason=finish_reason,
                    usage=usage,
                )

        except OpenAIRateLimitError as e:
            logger.warning("OpenAI rate limit during stream: %s", e)
            raise
        except OpenAIAPIError as e:
            logger.error("OpenAI API error during stream: %s", e)
            raise

    async def embed(self, text: str) -> list[float]:
        """Generate an embedding vector via OpenAI's embeddings API.

        Uses ``text-embedding-3-small`` by default for a good
        quality-to-cost ratio.
        """
        client = self._ensure_client()

        model = "text-embedding-3-small"
        try:
            response = await client.embeddings.create(
                model=model,
                input=text,
            )
            embedding: list[float] = response.data[0].embedding
            return embedding
        except OpenAIAPIError as e:
            logger.error("OpenAI embedding error: %s", e)
            raise

    def count_tokens(self, text: str) -> int:
        """Estimate token count using a simple heuristic (no tiktoken dependency).

        For precise token counts, install tiktoken. This is a reasonable
        approximation: ~4 characters per token for English text.
        """
        try:
            import tiktoken  # noqa: PLC0415

            enc = tiktoken.get_encoding("cl100k_base")
            return len(enc.encode(text))
        except ImportError:
            # Fallback: ~4 chars per token
            return len(text) // 4 + 1

    # ── Helpers ─────────────────────────────────────────────────────

    def _build_request_kwargs(
        self,
        request: CompletionRequest,
        model: str,
    ) -> dict[str, Any]:
        """Build the keyword arguments for the OpenAI API call."""
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "top_p": request.top_p,
        }

        if request.stop:
            kwargs["stop"] = request.stop
        if request.frequency_penalty != 0.0:
            kwargs["frequency_penalty"] = request.frequency_penalty
        if request.presence_penalty != 0.0:
            kwargs["presence_penalty"] = request.presence_penalty
        if request.tools:
            kwargs["tools"] = request.tools

        # Merge any extra provider-specific options
        kwargs.update(self._config.extra.get("api_kwargs", {}))

        return kwargs
