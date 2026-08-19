"""Ollama LLM Provider — local LLM inference via Ollama's HTTP API.

Runs entirely on your machine with no API key required.
Connects to a local Ollama server (default: http://localhost:11434).

Supports:
- Chat completions (including streaming)
- Text embeddings
- All models available in the local Ollama installation
"""

from __future__ import annotations

import json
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

logger = logging.getLogger("aios.llm.providers.ollama")

try:
    import httpx

    _HTTPX_AVAILABLE = True
except ImportError:
    _HTTPX_AVAILABLE = False
    httpx: Any = None  # type: ignore[no-redef]


class OllamaProvider(LLMProvider):
    """Local LLM provider using Ollama's HTTP API.

    Connects to ``http://localhost:11434`` by default.
    Override via ``api_base`` in the provider config.

    Key advantages:
    - No API key required
    - Fully offline operation
    - No data leaves your machine
    - Supports a wide range of open-source models
    """

    # ADR-008: default capability-tag → concrete model mappings.
    # Override via ``capability_models`` in the provider config.
    DEFAULT_CAPABILITY_MODELS: dict[str, str] = {
        "capability-light": "llama3.2:3b",
        "capability-balanced": "llama3.2",
        "capability-heavy": "llama3.2:70b",
    }

    CAPABILITIES = ProviderCapabilities(
        supports_streaming=True,
        supports_embeddings=True,
        supports_tools=False,
        supports_vision=False,
        supports_structured_output=False,
        max_context_length=8192,
        models=("llama3.2", "llama3.1", "mistral", "phi3", "codellama", "mixtral"),
    )

    def __init__(self, config: ProviderConfig) -> None:
        super().__init__(config)
        self._base_url = (config.api_base or "http://localhost:11434").rstrip("/")
        self._client: httpx.AsyncClient | None = None

    def _ensure_client(self) -> httpx.AsyncClient:
        """Lazily create the HTTP client."""
        if self._client is not None:
            return self._client

        if not _HTTPX_AVAILABLE:
            msg = (
                "Ollama provider requires httpx. "
                "Install it with: pip install aios[ollama] or pip install httpx"
            )
            raise ImportError(msg)

        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._config.timeout_seconds,
        )
        return self._client

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self.CAPABILITIES

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        """Send a non-streaming completion to the local Ollama server."""
        client = self._ensure_client()

        payload = self._build_payload(request)

        try:
            response = await client.post("/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()

            return CompletionResponse(
                content=data.get("message", {}).get("content", ""),
                model=data.get("model", request.model),
                usage=TokenUsage(
                    prompt_tokens=data.get("prompt_eval_count", 0),
                    completion_tokens=data.get("eval_count", 0),
                    total_tokens=(data.get("prompt_eval_count", 0) or 0)
                    + (data.get("eval_count", 0) or 0),
                ),
                finish_reason=data.get("done_reason", "stop"),
                raw=data,
            )
        except httpx.RequestError as e:
            logger.error("Ollama request failed: %s", e)
            raise
        except httpx.HTTPStatusError as e:
            logger.error("Ollama HTTP error: %s", e)
            raise

    async def complete_stream(
        self,
        request: CompletionRequest,
    ) -> AsyncIterator[CompletionChunk]:
        """Stream a completion from Ollama, yielding chunks as they arrive.

        Ollama uses newline-delimited JSON (NDJSON) for streaming responses.
        """
        client = self._ensure_client()
        payload = self._build_payload(request)
        payload["stream"] = True

        try:
            async with client.stream("POST", "/api/chat", json=payload) as response:
                response.raise_for_status()

                full_content = ""
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    content = data.get("message", {}).get("content", "")
                    full_content += content
                    done = data.get("done", False)

                    usage = None
                    finish_reason = None
                    if done:
                        finish_reason = data.get("done_reason", "stop")
                        eval_count = data.get("eval_count", 0) or 0
                        prompt_count = data.get("prompt_eval_count", 0) or 0
                        usage = TokenUsage(
                            prompt_tokens=prompt_count,
                            completion_tokens=eval_count,
                            total_tokens=prompt_count + eval_count,
                        )

                    yield CompletionChunk(
                        content=content,
                        done=done,
                        finish_reason=finish_reason,
                        usage=usage,
                    )

        except httpx.RequestError as e:
            logger.error("Ollama stream request failed: %s", e)
            raise

    async def embed(self, text: str) -> list[float]:
        """Generate an embedding vector via Ollama's embeddings API.

        Uses the ``llama3.2`` model (or the configured model) for embeddings.
        """
        client = self._ensure_client()

        payload = {
            "model": self._config.model,
            "prompt": text,
        }

        try:
            response = await client.post("/api/embeddings", json=payload)
            response.raise_for_status()
            data = response.json()
            embedding: list[float] = data.get("embedding", [])
            return embedding
        except httpx.RequestError as e:
            logger.error("Ollama embedding request failed: %s", e)
            raise

    def count_tokens(self, text: str) -> int:
        """Estimate token count for Ollama models.

        Ollama doesn't provide a public tokenizer API, so we use
        a simple heuristic: ~4 characters per token.
        """
        return len(text) // 4 + 1

    async def health(self) -> bool:
        """Check if the Ollama server is reachable and responding."""
        client = self._ensure_client()
        try:
            response = await client.get("/api/tags")
            response.raise_for_status()
            data = response.json()
            # Check if our configured model is available
            models = [m.get("name", "") for m in data.get("models", [])]
            if self._config.model not in models:
                logger.warning(
                    "Ollama server is reachable but model '%s' is not installed. "
                    "Run: ollama pull %s",
                    self._config.model,
                    self._config.model,
                )
            return True
        except Exception as e:
            logger.debug("Ollama health check failed: %s", e)
            return False

    async def list_models(self) -> list[str]:
        """List all models available in the local Ollama installation."""
        client = self._ensure_client()
        try:
            response = await client.get("/api/tags")
            response.raise_for_status()
            data = response.json()
            return [m.get("name", "") for m in data.get("models", [])]
        except httpx.RequestError as e:
            logger.error("Failed to list Ollama models: %s", e)
            return []

    # ── Helpers ─────────────────────────────────────────────────────

    def _build_payload(self, request: CompletionRequest) -> dict[str, Any]:
        """Build the JSON payload for the Ollama /api/chat endpoint.

        Uses the provider's configured model by default, which ensures
        the model routing decisions are controlled by configuration,
        not by caller-supplied placeholder model names. Capability tags
        (ADR-008) are resolved via the provider's capability mapping.
        """
        request_model = request.model or ""
        if request_model in ("capability-light", "capability-balanced", "capability-heavy"):
            request_model = self.resolve_model(request_model)
        return {
            "model": request_model or self._config.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
                "top_p": request.top_p,
                "stop": request.stop,
                "frequency_penalty": request.frequency_penalty,
                "presence_penalty": request.presence_penalty,
            },
            "stream": request.stream,
        }
