"""Tests for the LLM Provider abstraction layer.

Tests cover:
- LLMProvider base class and data models
- OpenAI provider (with mocked SDK)
- Ollama provider (with mocked HTTPX)
- LLMRegistry multi-provider management
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.llm import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    LLMProvider,
    LLMRegistry,
    Message,
    ModelCapability,
    ProviderCapabilities,
    ProviderConfig,
    TokenUsage,
)
from aios.llm.registry import register_provider_type

# ── Data Model Tests ────────────────────────────────────────────────


class TestDataModels:
    def test_message(self) -> None:
        msg = Message(role="user", content="Hello")
        assert msg.role == "user"
        assert msg.content == "Hello"
        assert isinstance(hash(msg), int)  # Frozen dataclass

    def test_token_usage(self) -> None:
        usage = TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30)
        assert usage.prompt_tokens == 10
        assert usage.completion_tokens == 20
        assert usage.total_tokens == 30

    def test_completion_request_defaults(self) -> None:
        req = CompletionRequest(
            model="gpt-4o",
            messages=[Message(role="user", content="Hi")],
        )
        assert req.temperature == 0.7
        assert req.max_tokens == 4096
        assert req.stream is False

    def test_completion_response(self) -> None:
        resp = CompletionResponse(
            content="Hello world",
            model="gpt-4o",
            usage=TokenUsage(total_tokens=5),
            finish_reason="stop",
        )
        assert resp.content == "Hello world"
        assert resp.finish_reason == "stop"

    def test_completion_chunk(self) -> None:
        chunk = CompletionChunk(content="Hello", done=True)
        assert chunk.content == "Hello"
        assert chunk.done is True

    def test_provider_capabilities_defaults(self) -> None:
        caps = ProviderCapabilities()
        assert caps.supports_streaming is True
        assert caps.supports_embeddings is False
        assert caps.max_context_length == 8192

    def test_provider_config(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")
        assert config.provider_type == "ollama"
        assert config.model == "llama3.2"
        assert config.api_key is None

    def test_model_capability_tags(self) -> None:
        assert ModelCapability.LIGHT == "capability-light"
        assert ModelCapability.BALANCED == "capability-balanced"
        assert ModelCapability.HEAVY == "capability-heavy"


# ── Mock Provider for Testing ───────────────────────────────────────


class MockProvider(LLMProvider):
    """A mock LLM provider for testing the registry."""

    CAPABILITIES = ProviderCapabilities(
        supports_streaming=True,
        supports_embeddings=True,
        max_context_length=4096,
    )

    def __init__(self, config: ProviderConfig) -> None:
        super().__init__(config)
        self.complete_count = 0
        self.stream_count = 0
        self.embed_count = 0

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self.CAPABILITIES

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.complete_count += 1
        return CompletionResponse(
            content=f"Mock response for: {request.messages[0].content}",
            model=request.model,
            usage=TokenUsage(total_tokens=10),
        )

    async def complete_stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        self.stream_count += 1
        yield CompletionChunk(content="Mock ", done=False)
        yield CompletionChunk(content="stream ", done=False)
        yield CompletionChunk(content="done", done=True)

    async def embed(self, text: str) -> list[float]:
        self.embed_count += 1
        return [0.1, 0.2, 0.3]

    def count_tokens(self, text: str) -> int:
        return len(text) // 4 + 1


class FailingProvider(LLMProvider):
    """A provider that always fails, for testing failover."""

    CAPABILITIES = ProviderCapabilities()

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self.CAPABILITIES

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        msg = "Intentional failure for testing"
        raise RuntimeError(msg)

    async def complete_stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        msg = "Stream failure"
        raise RuntimeError(msg)

    async def embed(self, text: str) -> list[float]:
        msg = "Embedding failure"
        raise RuntimeError(msg)

    def count_tokens(self, text: str) -> int:
        return 0


# ── LLM Registry Tests ──────────────────────────────────────────────


class TestLLMRegistry:
    def test_create_empty(self) -> None:
        registry = LLMRegistry()
        assert registry.count == 0
        assert registry.provider_names == []

    def test_add_provider(self) -> None:
        registry = LLMRegistry()
        config = ProviderConfig(provider_type="openai", model="gpt-4o")

        # Register mock provider type for testing
        register_provider_type("test_type", MockProvider)
        config.provider_type = "test_type"

        provider = registry.add_provider("primary", config)
        assert isinstance(provider, MockProvider)
        assert registry.count == 1
        assert "primary" in registry.provider_names

    def test_add_unknown_provider_type(self) -> None:
        registry = LLMRegistry()
        config = ProviderConfig(provider_type="nonexistent", model="x")

        with pytest.raises(ValueError, match="Unknown provider type"):
            registry.add_provider("bad", config)

    def test_get_provider(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))

        provider = registry.get_provider("test")
        assert isinstance(provider, MockProvider)

    def test_get_nonexistent_provider(self) -> None:
        registry = LLMRegistry()
        with pytest.raises(KeyError, match="not found"):
            registry.get_provider("nope")

    def test_remove_provider(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))
        registry.remove_provider("test")
        assert registry.count == 0

    def test_get_all_providers(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("a", ProviderConfig(provider_type="test_type", model="m1"))
        registry.add_provider("b", ProviderConfig(provider_type="test_type", model="m2"))
        providers = registry.get_all_providers()
        assert len(providers) == 2
        assert "a" in providers
        assert "b" in providers

    @pytest.mark.asyncio
    async def test_complete(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))

        response = await registry.complete(
            "test",
            CompletionRequest(
                model="m",
                messages=[Message(role="user", content="Hello")],
            ),
        )
        assert "Mock response" in response.content

    @pytest.mark.asyncio
    async def test_complete_with_failover_first_succeeds(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        register_provider_type("fail_type", FailingProvider)

        registry.add_provider("primary", ProviderConfig(provider_type="test_type", model="m"))
        registry.add_provider("fallback", ProviderConfig(provider_type="fail_type", model="m"))

        response = await registry.complete_with_failover(
            CompletionRequest(
                model="m",
                messages=[Message(role="user", content="Hi")],
            ),
        )
        assert "Mock response" in response.content

    @pytest.mark.asyncio
    async def test_complete_with_failover_fallback(self) -> None:
        registry = LLMRegistry()
        register_provider_type("fail_type", FailingProvider)
        register_provider_type("test_type", MockProvider)

        registry.add_provider("first", ProviderConfig(provider_type="fail_type", model="m"))
        registry.add_provider("second", ProviderConfig(provider_type="test_type", model="m"))

        # Preferred fails, fallback should succeed
        response = await registry.complete_with_failover(
            CompletionRequest(
                model="m",
                messages=[Message(role="user", content="Hi")],
            ),
            preferred_provider="first",
        )
        assert "Mock response" in response.content

    @pytest.mark.asyncio
    async def test_complete_with_failover_all_fail(self) -> None:
        registry = LLMRegistry()
        register_provider_type("fail_type", FailingProvider)

        registry.add_provider("a", ProviderConfig(provider_type="fail_type", model="m"))
        registry.add_provider("b", ProviderConfig(provider_type="fail_type", model="m"))

        with pytest.raises(RuntimeError, match="All .* providers failed"):
            await registry.complete_with_failover(
                CompletionRequest(
                    model="m",
                    messages=[Message(role="user", content="Hi")],
                ),
            )

    @pytest.mark.asyncio
    async def test_complete_stream(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))

        chunks: list[CompletionChunk] = []
        async for chunk in registry.complete_stream(
            "test",
            CompletionRequest(
                model="m",
                messages=[Message(role="user", content="Hi")],
            ),
        ):
            chunks.append(chunk)

        assert len(chunks) == 3
        assert chunks[0].content == "Mock "
        assert chunks[-1].done is True

    @pytest.mark.asyncio
    async def test_embed(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))

        embedding = await registry.embed("test", "Hello world")
        assert embedding == [0.1, 0.2, 0.3]

    @pytest.mark.asyncio
    async def test_health_check(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))

        healthy = await registry.health_check("test")
        assert healthy is True

    @pytest.mark.asyncio
    async def test_health_check_nonexistent(self) -> None:
        registry = LLMRegistry()
        healthy = await registry.health_check("nope")
        assert healthy is False

    @pytest.mark.asyncio
    async def test_health_check_all(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        register_provider_type("fail_type", FailingProvider)

        registry.add_provider("good", ProviderConfig(provider_type="test_type", model="m"))
        registry.add_provider("bad", ProviderConfig(provider_type="fail_type", model="m"))

        results = await registry.health_check_all()
        assert results["good"] is True
        assert results["bad"] is False

    def test_count_tokens(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider("test", ProviderConfig(provider_type="test_type", model="m"))

        count = registry.count_tokens("test", "Hello world")
        assert count == 3  # 12 chars // 4 + 1 = 3

    def test_from_config_dict(self) -> None:
        config_dict = {
            "default_provider": "openai",
            "providers": {
                "openai": {
                    "provider_type": "openai",
                    "model": "gpt-4o",
                },
                "ollama": {
                    "provider_type": "ollama",
                    "model": "llama3.2",
                    "api_base": "http://localhost:11434",
                },
            },
        }

        registry = LLMRegistry.from_config_dict(config_dict)
        assert registry.count == 2
        assert "openai" in registry.provider_names
        assert "ollama" in registry.provider_names

        openai_provider = registry.get_provider("openai")
        assert openai_provider.config.model == "gpt-4o"
        assert openai_provider.config.provider_type == "openai"

        # Verify default_provider is wired through for failover
        assert registry._default_provider == "openai"  # type: ignore[attr-defined]

    def test_from_config_dict_parses_capability_models(self) -> None:
        """ADR-008: capability_models in config are parsed into ProviderConfig."""
        config_dict = {
            "default_provider": "openai",
            "providers": {
                "openai": {
                    "provider_type": "openai",
                    "model": "gpt-4o",
                    "capability_models": {
                        "capability-light": "gpt-4o-mini",
                        "capability-heavy": "o1",
                    },
                },
            },
        }

        registry = LLMRegistry.from_config_dict(config_dict)
        provider = registry.get_provider("openai")
        assert provider.config.capability_models == {
            "capability-light": "gpt-4o-mini",
            "capability-heavy": "o1",
        }
        # resolve_model uses the configured capability mapping
        assert provider.resolve_model("capability-light") == "gpt-4o-mini"
        assert provider.resolve_model("capability-heavy") == "o1"
        assert provider.resolve_model("capability-balanced") == "gpt-4o"  # falls back to model

    # ── Capability-based selection (ADR-008) ────────────────────────

    def test_resolve_model_configured_capability(self) -> None:
        config = ProviderConfig(
            provider_type="test_type",
            model="default-model",
            capability_models={"capability-light": "light-model", "capability-heavy": "big-model"},
        )
        provider = MockProvider(config)
        assert provider.resolve_model("capability-light") == "light-model"
        assert provider.resolve_model("capability-heavy") == "big-model"
        assert provider.resolve_model("capability-balanced") == "default-model"  # no mapping
        assert provider.resolve_model(None) == "default-model"

    def test_resolve_model_config_overrides_provider_defaults(self) -> None:
        """ADR-008: config capability_models takes precedence over provider defaults."""
        config = ProviderConfig(
            provider_type="test_type",
            model="default-model",
            capability_models={"capability-light": "configured-light"},
        )
        provider = MockProvider(config)
        provider.DEFAULT_CAPABILITY_MODELS = {
            "capability-light": "default-light",
            "capability-heavy": "default-heavy",
        }
        # Configured mapping wins over the provider default
        assert provider.resolve_model("capability-light") == "configured-light"
        # Unconfigured capability falls through to the provider default
        assert provider.resolve_model("capability-heavy") == "default-heavy"
        # Unknown capability falls back to the provider's model
        assert provider.resolve_model("capability-unknown") == "default-model"

    @pytest.mark.asyncio
    async def test_complete_for_capability(self) -> None:
        """Capability tag is resolved to the provider's configured model."""
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider(
            "test",
            ProviderConfig(
                provider_type="test_type",
                model="m",
                capability_models={"capability-light": "light-model"},
            ),
        )

        response = await registry.complete_for_capability(
            "capability-light",
            CompletionRequest(messages=[Message(role="user", content="Hi")]),
        )
        assert response.model == "light-model"  # resolved through capability map

    @pytest.mark.asyncio
    async def test_complete_for_capability_failover(self) -> None:
        """Capability-based completion fails over across providers."""
        registry = LLMRegistry()
        register_provider_type("fail_type", FailingProvider)
        register_provider_type("test_type", MockProvider)

        registry.add_provider(
            "first",
            ProviderConfig(provider_type="fail_type", model="m"),
        )
        registry.add_provider(
            "second",
            ProviderConfig(
                provider_type="test_type",
                model="m",
                capability_models={"capability-heavy": "big-model"},
            ),
        )

        response = await registry.complete_for_capability(
            "capability-heavy",
            CompletionRequest(messages=[Message(role="user", content="Hi")]),
            preferred_provider="first",
        )
        assert "Mock response" in response.content
        assert response.model == "big-model"

    @pytest.mark.asyncio
    async def test_complete_for_capability_all_fail(self) -> None:
        registry = LLMRegistry()
        register_provider_type("fail_type", FailingProvider)
        registry.add_provider("a", ProviderConfig(provider_type="fail_type", model="m"))

        with pytest.raises(RuntimeError, match="capability"):
            await registry.complete_for_capability(
                "capability-light",
                CompletionRequest(messages=[Message(role="user", content="Hi")]),
            )

    @pytest.mark.asyncio
    async def test_complete_stream_for_capability(self) -> None:
        registry = LLMRegistry()
        register_provider_type("test_type", MockProvider)
        registry.add_provider(
            "test",
            ProviderConfig(
                provider_type="test_type",
                model="m",
                capability_models={"capability-light": "light-model"},
            ),
        )

        chunks: list[CompletionChunk] = []
        async for chunk in registry.complete_stream_for_capability(
            "capability-light",
            CompletionRequest(messages=[Message(role="user", content="Hi")]),
        ):
            chunks.append(chunk)

        assert len(chunks) == 3
        assert chunks[-1].done is True


# ── OpenAI Provider Tests ───────────────────────────────────────────


class TestOpenAIProvider:
    @pytest.mark.asyncio
    async def test_complete(self) -> None:
        """Test complete() with mocked OpenAI SDK."""
        config = ProviderConfig(provider_type="openai", model="gpt-4o", api_key="sk-test")

        mock_chunk = MagicMock()
        mock_chunk.choices = [
            MagicMock(
                finish_reason="stop",
                message=MagicMock(content="Hello from OpenAI!"),
            )
        ]
        mock_chunk.usage = MagicMock(
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
        )
        mock_chunk.model = "gpt-4o"
        # For model_dump()
        mock_chunk.model_dump.return_value = {"id": "test"}

        mock_client = AsyncMock()
        mock_client.chat.completions.create.return_value = mock_chunk

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=mock_client,
            ):
                from aios.llm.providers.openai import OpenAIProvider

                provider = OpenAIProvider(config)
                response = await provider.complete(
                    CompletionRequest(
                        model="gpt-4o",
                        messages=[Message(role="user", content="Hi")],
                    )
                )

        assert "Hello from OpenAI" in response.content
        assert response.usage is not None
        assert response.usage.total_tokens == 15
        assert response.finish_reason == "stop"

    @pytest.mark.asyncio
    async def test_complete_missing_dependency(self) -> None:
        """Test that we get a clear error when openai SDK is not installed."""
        config = ProviderConfig(provider_type="openai", model="gpt-4o")

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", False):
            from aios.llm.providers.openai import OpenAIProvider

            provider = OpenAIProvider(config)
            with pytest.raises(ImportError, match="Install it with"):
                await provider.complete(
                    CompletionRequest(
                        model="gpt-4o",
                        messages=[Message(role="user", content="Hi")],
                    )
                )

    @pytest.mark.asyncio
    async def test_complete_stream(self) -> None:
        """Test streaming with mocked OpenAI SDK."""
        config = ProviderConfig(provider_type="openai", model="gpt-4o", api_key="sk-test")

        # Create mock stream chunks
        async def mock_stream():
            chunk1 = MagicMock()
            chunk1.choices = [
                MagicMock(
                    delta=MagicMock(content="Hello "),
                    finish_reason=None,
                )
            ]
            chunk1.usage = None
            yield chunk1

            chunk2 = MagicMock()
            chunk2.choices = [
                MagicMock(
                    delta=MagicMock(content="world"),
                    finish_reason="stop",
                )
            ]
            chunk2.usage = None
            yield chunk2

            chunk3 = MagicMock()
            chunk3.choices = []
            chunk3.usage = MagicMock(
                prompt_tokens=10,
                completion_tokens=2,
                total_tokens=12,
            )
            yield chunk3

        mock_client = AsyncMock()
        mock_client.chat.completions.create.return_value = mock_stream()

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=mock_client,
            ):
                from aios.llm.providers.openai import OpenAIProvider

                provider = OpenAIProvider(config)
                chunks: list[CompletionChunk] = []
                async for chunk in provider.complete_stream(
                    CompletionRequest(
                        model="gpt-4o",
                        messages=[Message(role="user", content="Hi")],
                    )
                ):
                    chunks.append(chunk)

        assert len(chunks) == 3
        assert chunks[0].content == "Hello "
        assert chunks[2].done is True
        assert chunks[2].usage is not None
        assert chunks[2].usage.total_tokens == 12

    @pytest.mark.asyncio
    async def test_embed(self) -> None:
        config = ProviderConfig(provider_type="openai", model="gpt-4o", api_key="sk-test")

        mock_response = MagicMock()
        mock_response.data = [MagicMock(embedding=[0.1, 0.2, 0.3])]

        mock_client = AsyncMock()
        mock_client.embeddings.create.return_value = mock_response

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=mock_client,
            ):
                from aios.llm.providers.openai import OpenAIProvider

                provider = OpenAIProvider(config)
                embedding = await provider.embed("Hello")

        assert embedding == [0.1, 0.2, 0.3]

    def test_count_tokens(self) -> None:
        config = ProviderConfig(provider_type="openai", model="gpt-4o")

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=MagicMock(),
            ):
                with patch.dict("sys.modules", {"tiktoken": None}):
                    from aios.llm.providers.openai import OpenAIProvider

                    provider = OpenAIProvider(config)
                    # Without tiktoken, uses heuristic: ~4 chars per token
                    count = provider.count_tokens("Hello world")
                    assert count == 3  # 11 // 4 + 1 = 3

    def test_capabilities(self) -> None:
        config = ProviderConfig(provider_type="openai", model="gpt-4o")

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=MagicMock(),
            ):
                from aios.llm.providers.openai import OpenAIProvider

                provider = OpenAIProvider(config)
                caps = provider.capabilities
                assert caps.supports_streaming is True
                assert caps.supports_embeddings is True
                assert caps.supports_tools is True
                assert caps.supports_vision is True

    def test_resolve_model_openai_defaults(self) -> None:
        """OpenAI provider maps capability tags to default models (ADR-008)."""
        config = ProviderConfig(provider_type="openai", model="gpt-4o")

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=MagicMock(),
            ):
                from aios.llm.providers.openai import OpenAIProvider

                provider = OpenAIProvider(config)
                assert provider.resolve_model("capability-light") == "gpt-4o-mini"
                assert provider.resolve_model("capability-heavy") == "gpt-4o"

    def test_openai_resolve_passes_through_custom_model(self) -> None:
        """OpenAI passes through concrete model IDs not in _MODEL_MAP (ADR-008).

        The registry resolves capability_models to a concrete model; the
        provider must not drop it back to config.model.
        """
        config = ProviderConfig(
            provider_type="openai",
            model="gpt-4o",
            capability_models={"capability-heavy": "o3-custom"},
        )

        with patch("aios.llm.providers.openai._OPENAI_AVAILABLE", True):
            with patch(
                "aios.llm.providers.openai.AsyncOpenAI",
                return_value=MagicMock(),
            ):
                from aios.llm.providers.openai import OpenAIProvider

                provider = OpenAIProvider(config)
                # Registry resolves the capability to a concrete custom model
                resolved = provider.resolve_model("capability-heavy")
                assert resolved == "o3-custom"
                # _resolve_model must pass the concrete model through unchanged
                req = CompletionRequest(
                    model=resolved,
                    messages=[Message(role="user", content="Hi")],
                )
                assert provider._resolve_model(req) == "o3-custom"
                # Empty model falls back to config.model
                req_empty = CompletionRequest(messages=[Message(role="user", content="Hi")])
                assert provider._resolve_model(req_empty) == "gpt-4o"


# ── Ollama Provider Tests ───────────────────────────────────────────


class TestOllamaProvider:
    @pytest.mark.asyncio
    async def test_complete(self) -> None:
        """Test complete() with mocked httpx."""
        config = ProviderConfig(
            provider_type="ollama",
            model="llama3.2",
            api_base="http://localhost:11434",
        )

        mock_response = MagicMock()
        mock_response.json.return_value = {
            "model": "llama3.2",
            "message": {"content": "Hello from Ollama!"},
            "prompt_eval_count": 10,
            "eval_count": 5,
            "done_reason": "stop",
        }
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                response = await provider.complete(
                    CompletionRequest(
                        model="llama3.2",
                        messages=[Message(role="user", content="Hi")],
                    )
                )

        assert "Hello from Ollama" in response.content
        assert response.usage is not None
        assert response.usage.total_tokens == 15
        assert response.finish_reason == "stop"

    @pytest.mark.asyncio
    async def test_complete_http_error(self) -> None:
        config = ProviderConfig(
            provider_type="ollama",
            model="llama3.2",
        )

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = Exception("HTTP 500")
        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                with pytest.raises(Exception):
                    await provider.complete(
                        CompletionRequest(
                            model="llama3.2",
                            messages=[Message(role="user", content="Hi")],
                        )
                    )

    @pytest.mark.asyncio
    async def test_complete_missing_dependency(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", False):
            from aios.llm.providers.ollama import OllamaProvider

            provider = OllamaProvider(config)
            with pytest.raises(ImportError, match="Install it with"):
                await provider.complete(
                    CompletionRequest(
                        model="llama3.2",
                        messages=[Message(role="user", content="Hi")],
                    )
                )

    @pytest.mark.asyncio
    async def test_complete_stream(self) -> None:
        """Test streaming by mocking the httpx streaming response."""
        config = ProviderConfig(
            provider_type="ollama",
            model="llama3.2",
        )

        # Mock the streaming response
        import json

        async def mock_aiter_lines():
            yield json.dumps({"message": {"content": "Hello "}, "done": False})
            yield json.dumps({"message": {"content": "world"}, "done": False})
            yield json.dumps(
                {
                    "message": {"content": "!"},
                    "done": True,
                    "done_reason": "stop",
                    "eval_count": 3,
                    "prompt_eval_count": 10,
                }
            )

        mock_stream_response = MagicMock()
        mock_stream_response.aiter_lines = mock_aiter_lines
        mock_stream_response.raise_for_status = MagicMock()

        # Mock the async context manager for client.stream()
        # Must use MagicMock (not AsyncMock) for stream() so it returns
        # the context manager directly rather than wrapping it in a coroutine
        mock_stream_cm = MagicMock()
        mock_stream_cm.__aenter__ = AsyncMock(return_value=mock_stream_response)
        mock_stream_cm.__aexit__ = AsyncMock(return_value=None)

        mock_client = AsyncMock()
        mock_client.stream = MagicMock(return_value=mock_stream_cm)

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                chunks: list[CompletionChunk] = []
                async for chunk in provider.complete_stream(
                    CompletionRequest(
                        model="llama3.2",
                        messages=[Message(role="user", content="Hi")],
                    )
                ):
                    chunks.append(chunk)

        assert len(chunks) == 3
        assert chunks[0].content == "Hello "
        assert chunks[2].done is True
        assert chunks[2].finish_reason == "stop"
        assert chunks[2].usage is not None
        assert chunks[2].usage.total_tokens == 13

    @pytest.mark.asyncio
    async def test_embed(self) -> None:
        config = ProviderConfig(
            provider_type="ollama",
            model="llama3.2",
        )

        mock_response = MagicMock()
        mock_response.json.return_value = {"embedding": [0.1, 0.2, 0.3]}
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                embedding = await provider.embed("Hello")

        assert embedding == [0.1, 0.2, 0.3]

    @pytest.mark.asyncio
    async def test_health_ok(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        mock_response = MagicMock()
        mock_response.json.return_value = {"models": [{"name": "llama3.2"}, {"name": "mistral"}]}
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                healthy = await provider.health()

        assert healthy is True

    @pytest.mark.asyncio
    async def test_health_fail(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        mock_client = AsyncMock()
        mock_client.get.side_effect = Exception("Connection refused")

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                healthy = await provider.health()

        assert healthy is False

    @pytest.mark.asyncio
    async def test_list_models(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        mock_response = MagicMock()
        mock_response.json.return_value = {"models": [{"name": "llama3.2"}, {"name": "mistral"}]}
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=mock_client,
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                models = await provider.list_models()

        assert "llama3.2" in models
        assert "mistral" in models

    def test_count_tokens(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=MagicMock(),
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                count = provider.count_tokens("Hello world")
                assert count == 3  # 12 // 4 + 1

    def test_capabilities(self) -> None:
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=MagicMock(),
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                caps = provider.capabilities
                assert caps.supports_streaming is True
                assert caps.supports_embeddings is True
                assert caps.supports_tools is False  # Ollama doesn't support tools yet

    def test_resolve_model_ollama_defaults(self) -> None:
        """Ollama provider maps capability tags to default models (ADR-008)."""
        config = ProviderConfig(provider_type="ollama", model="llama3.2")

        with patch("aios.llm.providers.ollama._HTTPX_AVAILABLE", True):
            with patch(
                "aios.llm.providers.ollama.httpx.AsyncClient",
                return_value=MagicMock(),
            ):
                from aios.llm.providers.ollama import OllamaProvider

                provider = OllamaProvider(config)
                assert provider.resolve_model("capability-light") == "llama3.2:3b"
                assert provider.resolve_model("capability-heavy") == "llama3.2:70b"


# ── register_provider_type Tests ────────────────────────────────────


class TestRegisterProviderType:
    def test_register_valid(self) -> None:
        """A valid LLMProvider subclass should be registered."""
        register_provider_type("mock_test", MockProvider)
        # Verify it can be used (we're testing no exception)

    def test_register_invalid(self) -> None:
        """A non-LLMProvider class should raise TypeError."""

        class NotAProvider:
            pass

        with pytest.raises(TypeError, match="must be a subclass"):
            register_provider_type("bad", NotAProvider)  # type: ignore[arg-type]
