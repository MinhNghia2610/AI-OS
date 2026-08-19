"""LLM Registry — manages multiple LLM providers with automatic failover.

The registry allows AIOS agents to use LLMs without knowing which
provider is backing them. Providers can be:

- Configured by name (e.g., ``"primary"``, ``"fallback"``)
- Routed by model name pattern
- Automatically failed over on errors
- Health-checked periodically
"""

from __future__ import annotations

import logging
import time as time_module
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from aios.llm.base import (
    CompletionChunk,
    CompletionRequest,
    CompletionResponse,
    LLMProvider,
    ProviderConfig,
)
from aios.llm.providers import OllamaProvider as OllamaProvider
from aios.llm.providers import OpenAIProvider as OpenAIProvider
from aios.observability.metrics import observe_llm_call

logger = logging.getLogger("aios.llm.registry")

# Provider class registry
_PROVIDER_CLASSES: dict[str, type[LLMProvider]] = {
    "openai": OpenAIProvider,
    "ollama": OllamaProvider,
}


def register_provider_type(name: str, provider_cls: type[LLMProvider]) -> None:
    """Register a custom provider type for use with the registry.

    Args:
        name: Provider type name (e.g., "anthropic", "google").
        provider_cls: The provider class (must be a subclass of LLMProvider).
    """
    if not issubclass(provider_cls, LLMProvider):
        msg = f"{provider_cls.__name__} must be a subclass of LLMProvider"
        raise TypeError(msg)
    _PROVIDER_CLASSES[name] = provider_cls
    logger.info("Registered provider type: %s", name)


class LLMRegistry:
    """Manages multiple LLM providers with model-based routing.

    Supports:
    - Multiple named providers (e.g., primary, fallback)
    - Automatic failover to backup providers
    - Model-based provider selection
    - Provider health monitoring

    Usage:
        registry = LLMRegistry({
            "primary": ProviderConfig(provider_type="openai", model="gpt-4o"),
            "local": ProviderConfig(provider_type="ollama", model="llama3.2"),
        })

        # Use a specific provider by name
        response = await registry.complete(
            "primary",
            CompletionRequest(messages=[...]),
        )

        # ADR-008: capability-based routing (preferred — no concrete model IDs)
        response = await registry.complete_for_capability(
            ModelCapability.BALANCED,
            CompletionRequest(messages=[...]),
        )
    """

    def __init__(
        self,
        providers: dict[str, ProviderConfig] | None = None,
        default_provider: str | None = None,
    ) -> None:
        self._providers: dict[str, LLMProvider] = {}
        self._provider_order: list[str] = []
        self._default_provider: str | None = default_provider

        if providers:
            for name, config in providers.items():
                self.add_provider(name, config)

    @classmethod
    def from_config_dict(
        cls,
        config_dict: dict[str, Any],
    ) -> LLMRegistry:
        """Create a registry from a configuration dictionary.

        Expects format:
        {
            "default_provider": "openai",
            "providers": {
                "openai": {
                    "provider_type": "openai",
                    "model": "gpt-4o",
                    "api_key": "...",
                },
                "ollama": {
                    "provider_type": "ollama",
                    "model": "llama3.2",
                },
            }
        }

        Args:
            config_dict: Configuration dictionary.

        Returns:
            A configured LLMRegistry instance.
        """
        default_provider_value: str | None = config_dict.get("default_provider")
        providers_config = config_dict.get("providers", {})
        providers: dict[str, ProviderConfig] = {}

        for name, provider_cfg in providers_config.items():
            providers[name] = ProviderConfig(
                provider_type=provider_cfg.get("provider_type", "openai"),
                model=provider_cfg.get("model", "gpt-4o"),
                capability_models=provider_cfg.get("capability_models", {}),
                api_key=provider_cfg.get("api_key"),
                api_base=provider_cfg.get("api_base"),
                timeout_seconds=provider_cfg.get("timeout_seconds", 60),
                max_retries=provider_cfg.get("max_retries", 3),
                temperature=provider_cfg.get("temperature", 0.7),
                max_tokens=provider_cfg.get("max_tokens", 4096),
                extra=provider_cfg.get("extra", {}),
            )

        return cls(providers, default_provider=default_provider_value)

    # ── Provider Management ─────────────────────────────────────────

    def add_provider(self, name: str, config: ProviderConfig) -> LLMProvider:
        """Add a named provider to the registry.

        Args:
            name: Provider name (e.g., "primary", "fallback").
            config: Provider configuration.

        Returns:
            The created provider instance.

        Raises:
            ValueError: If the provider type is unknown.
        """
        provider_cls = _PROVIDER_CLASSES.get(config.provider_type)
        if provider_cls is None:
            msg = (
                f"Unknown provider type: '{config.provider_type}'. "
                f"Available: {list(_PROVIDER_CLASSES.keys())}"
            )
            raise ValueError(msg)

        provider = provider_cls(config)
        self._providers[name] = provider

        if name not in self._provider_order:
            self._provider_order.append(name)

        logger.info("Added provider '%s': %s (%s)", name, config.provider_type, config.model)
        return provider

    def remove_provider(self, name: str) -> None:
        """Remove a provider from the registry.

        Args:
            name: Provider name to remove.
        """
        self._providers.pop(name, None)
        if name in self._provider_order:
            self._provider_order.remove(name)

    def get_provider(self, name: str) -> LLMProvider:
        """Get a provider by name.

        Args:
            name: Provider name.

        Returns:
            The provider instance.

        Raises:
            KeyError: If the provider is not found.
        """
        if name not in self._providers:
            msg = f"Provider '{name}' not found. Available: {list(self._providers.keys())}"
            raise KeyError(msg)
        return self._providers[name]

    def get_all_providers(self) -> dict[str, LLMProvider]:
        """Get all registered providers."""
        return dict(self._providers)

    @property
    def provider_names(self) -> list[str]:
        """List of registered provider names in order."""
        return list(self._provider_order)

    @property
    def count(self) -> int:
        """Number of registered providers."""
        return len(self._providers)

    # ── Completion Methods ──────────────────────────────────────────

    async def complete(
        self,
        provider_name: str,
        request: CompletionRequest,
    ) -> CompletionResponse:
        """Send a completion request to a specific provider.

        Args:
            provider_name: Name of the provider to use.
            request: The completion request.

        Returns:
            The completion response.

        Raises:
            KeyError: If the provider is not found.
        """
        provider = self.get_provider(provider_name)
        started = time_module.perf_counter()
        try:
            return await provider.complete(request)
        finally:
            observe_llm_call(provider_name, "direct", time_module.perf_counter() - started)

    async def complete_for_capability(
        self,
        capability: str,
        request: CompletionRequest,
        preferred_provider: str | None = None,
        fallback_order: list[str] | None = None,
    ) -> CompletionResponse:
        """Send a completion using a capability tag (ADR-008).

        The capability tag (e.g., ``capability-light``, ``capability-heavy``)
        is resolved to a concrete model by each provider at runtime.
        Providers are tried in order with automatic failover.

        Args:
            capability: The capability tag to select a model for.
            request: The completion request. A copy is made with the
                ``model`` field set to the resolved model for the chosen
                provider; the caller's request is not mutated.
            preferred_provider: First provider to try (default: configured
                default provider, or the first registered provider).
            fallback_order: Ordered list of fallback providers.

        Returns:
            The first successful completion response.

        Raises:
            RuntimeError: If all providers fail.
        """
        if preferred_provider is None:
            preferred_provider = self._default_provider

        order = fallback_order or list(self._provider_order)
        if preferred_provider and preferred_provider in order:
            order.remove(preferred_provider)
            order.insert(0, preferred_provider)

        last_error: Exception | None = None
        for provider_name in order:
            try:
                provider = self.get_provider(provider_name)
                model = provider.resolve_model(capability)
                resolved_request = replace(request, model=model)
                started = time_module.perf_counter()
                try:
                    response = await provider.complete(resolved_request)
                finally:
                    observe_llm_call(
                        provider_name, capability, time_module.perf_counter() - started
                    )
                return response
            except Exception as e:
                logger.warning(
                    "Provider '%s' failed for capability '%s' (trying next): %s",
                    provider_name,
                    capability,
                    e,
                )
                last_error = e

        msg = (
            f"All {len(order)} providers failed to complete request for "
            f"capability '{capability}'. Last error: {last_error}"
        )
        raise RuntimeError(msg)

    async def complete_stream_for_capability(
        self,
        capability: str,
        request: CompletionRequest,
        preferred_provider: str | None = None,
    ) -> AsyncIterator[CompletionChunk]:
        """Stream a completion selected by capability tag (ADR-008).

        Args:
            capability: The capability tag to select a model for.
            request: The completion request.
            preferred_provider: Provider to use (default: configured
                default provider, or the first registered provider).

        Yields:
            CompletionChunks as they arrive.
        """
        provider_name = preferred_provider or self._default_provider
        if provider_name is None:
            if not self._provider_order:
                msg = "No LLM providers registered — cannot stream request"
                raise RuntimeError(msg)
            provider_name = self._provider_order[0]
        provider = self.get_provider(provider_name)
        model = provider.resolve_model(capability)
        resolved_request = replace(request, model=model)
        started = time_module.perf_counter()
        try:
            async for chunk in provider.complete_stream(resolved_request):
                yield chunk
        finally:
            observe_llm_call(provider_name, capability, time_module.perf_counter() - started)

    async def complete_with_failover(
        self,
        request: CompletionRequest,
        preferred_provider: str | None = None,
        fallback_order: list[str] | None = None,
    ) -> CompletionResponse:
        """Send a completion with automatic failover.

        Tries providers in order until one succeeds.

        Args:
            request: The completion request.
            preferred_provider: First provider to try (default: configured default_provider,
                or the first registered provider).
            fallback_order: Ordered list of fallback providers (default: all others).

        Returns:
            The first successful completion response.

        Raises:
            RuntimeError: If all providers fail.
        """
        # Use the configured default provider if none specified
        if preferred_provider is None:
            preferred_provider = self._default_provider

        order = fallback_order or list(self._provider_order)
        if preferred_provider and preferred_provider in order:
            order.remove(preferred_provider)
            order.insert(0, preferred_provider)

        last_error: Exception | None = None
        for provider_name in order:
            try:
                provider = self.get_provider(provider_name)
                started = time_module.perf_counter()
                try:
                    response = await provider.complete(request)
                finally:
                    observe_llm_call(provider_name, "direct", time_module.perf_counter() - started)
                return response
            except Exception as e:
                logger.warning(
                    "Provider '%s' failed (trying next): %s",
                    provider_name,
                    e,
                )
                last_error = e

        msg = f"All {len(order)} providers failed to complete the request. Last error: {last_error}"
        raise RuntimeError(msg)

    async def complete_stream(
        self,
        provider_name: str,
        request: CompletionRequest,
    ) -> AsyncIterator[CompletionChunk]:
        """Stream a completion from a specific provider.

        Args:
            provider_name: Name of the provider to use.
            request: The completion request.

        Yields:
            CompletionChunks as they arrive.
        """
        provider = self.get_provider(provider_name)
        started = time_module.perf_counter()
        try:
            async for chunk in provider.complete_stream(request):
                yield chunk
        finally:
            observe_llm_call(provider_name, "direct", time_module.perf_counter() - started)

    async def embed(
        self,
        provider_name: str,
        text: str,
    ) -> list[float]:
        """Generate an embedding using a specific provider.

        Args:
            provider_name: Name of the provider to use.
            text: Text to embed.

        Returns:
            Embedding vector.
        """
        provider = self.get_provider(provider_name)
        return await provider.embed(text)

    # ── Health & Management ─────────────────────────────────────────

    async def health_check(self, provider_name: str) -> bool:
        """Check if a specific provider is healthy.

        Args:
            provider_name: Provider name to check.

        Returns:
            True if healthy, False otherwise.
        """
        try:
            provider = self.get_provider(provider_name)
            return await provider.health()
        except KeyError:
            return False

    async def health_check_all(self) -> dict[str, bool]:
        """Check health of all registered providers.

        Returns:
            Dict mapping provider names to health status.
        """
        results: dict[str, bool] = {}
        for name in self._provider_order:
            results[name] = await self.health_check(name)
        return results

    def count_tokens(self, provider_name: str, text: str) -> int:
        """Count tokens for a given text using a provider's tokenizer.

        Args:
            provider_name: Provider whose tokenizer to use.
            text: Input text.

        Returns:
            Token count.
        """
        provider = self.get_provider(provider_name)
        return provider.count_tokens(text)
