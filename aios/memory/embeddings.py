"""Embedding providers for the AIOS Knowledge Base.

Provides multiple embedding strategies:
- NgramEmbeddingProvider: Default, character n-gram hashing (zero external deps)
- SentenceTransformerEmbeddingProvider: ML-based via sentence-transformers (optional)
"""

from __future__ import annotations

import hashlib
import logging
import math
from abc import ABC, abstractmethod
from typing import Any

logger = logging.getLogger("aios.memory.embeddings")

# Default embedding dimension for the n-gram provider (64 dims)
NGRAM_EMBEDDING_DIM = 64


class EmbeddingProvider(ABC):
    """Abstract base class for embedding providers.

    All embedding providers must implement ``compute_embedding``
    and expose the vector ``dimension``.
    """

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Return the dimension of the embedding vectors produced by this provider."""

    @abstractmethod
    def compute_embedding(self, text: str) -> list[float]:
        """Compute an embedding vector for the given text.

        Args:
            text: Input text to embed.

        Returns:
            A list of floats representing the embedding vector.
        """

    def cosine_similarity(self, a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two vectors.

        Args:
            a: First embedding vector.
            b: Second embedding vector.

        Returns:
            Cosine similarity in [0.0, 1.0].
        """
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(y * y for y in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


class NgramEmbeddingProvider(EmbeddingProvider):
    """Character n-gram hashing embedding provider.

    Produces fixed-dimension vectors using MD5-hashed character
    2-grams and 3-grams. Deterministic, fast, and requires zero
    external dependencies. This is the default provider.
    """

    @property
    def dimension(self) -> int:
        return NGRAM_EMBEDDING_DIM

    def compute_embedding(self, text: str) -> list[float]:
        """Compute embedding via character n-gram frequency hashing.

        Args:
            text: Input text to embed.

        Returns:
            A unit-normalized vector of dimension NGRAM_EMBEDDING_DIM.
        """
        vector = [0.0] * self.dimension
        text_lower = text.lower()

        # Character n-grams (2-grams and 3-grams)
        for n in (2, 3):
            for i in range(len(text_lower) - n + 1):
                ngram = text_lower[i : i + n]
                idx = int(hashlib.md5(ngram.encode()).hexdigest(), 16) % self.dimension
                vector[idx] += 1.0

        # Normalize to unit vector
        norm = math.sqrt(sum(v * v for v in vector))
        if norm > 0:
            vector = [v / norm for v in vector]

        return vector


class SentenceTransformerEmbeddingProvider(EmbeddingProvider):
    """ML-based embedding provider using sentence-transformers.

    Provides high-quality, semantically meaningful embeddings using
    a locally-run transformer model. Requires the ``sentence-transformers``
    package (``pip install aios[embeddings]``).

    The default model is ``all-MiniLM-L6-v2`` (384 dimensions), which
    offers an excellent quality-to-speed trade-off for most use cases.
    """

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        """Initialize the provider.

        The model is loaded lazily on the first ``compute_embedding()``
        call to avoid blocking startup.

        Args:
            model_name: Name of a sentence-transformers model.
                See https://huggingface.co/sentence-transformers for options.
                Common choices:
                - ``all-MiniLM-L6-v2`` (384 dims, fast, good quality)
                - ``all-mpnet-base-v2`` (768 dims, slower, best quality)
        """
        self._model_name = model_name
        self._model: Any = None
        self._dim: int | None = None

    @property
    def dimension(self) -> int:
        if self._dim is None:
            model = self._get_model()
            self._dim = model.get_sentence_embedding_dimension()
        return self._dim if self._dim is not None else 0

    def compute_embedding(self, text: str) -> list[float]:
        """Compute embedding using the sentence-transformer model.

        The result is L2-normalized so cosine similarity is equivalent
        to a simple dot product.

        Args:
            text: Input text to embed.

        Returns:
            A unit-normalized embedding vector (dimension depends on model).
        """
        model = self._get_model()
        embedding = model.encode(text, normalize_embeddings=True)
        if hasattr(embedding, "tolist"):
            return embedding.tolist()  # type: ignore[no-any-return]
        return list(embedding)

    def _get_model(self) -> Any:
        """Lazy-load the sentence-transformer model."""
        if self._model is not None:
            return self._model

        try:
            from sentence_transformers import SentenceTransformer  # noqa: PLC0415
        except ImportError as exc:
            msg = (
                "sentence-transformers is not installed. "
                "Install it with: pip install aios[embeddings]"
            )
            raise ImportError(msg) from exc

        self._model = SentenceTransformer(self._model_name)
        self._dim = self._model.get_sentence_embedding_dimension()
        logger.info(
            "Loaded sentence-transformers model: %s (dim=%d)",
            self._model_name,
            self._dim,
        )
        return self._model


# ── Default instance for backward compatibility ─────────────────────────

_default_provider: EmbeddingProvider = NgramEmbeddingProvider()


def compute_embedding(text: str) -> list[float]:
    """Compute an embedding using the default (n-gram) provider.

    This module-level function exists for backward compatibility with
    the Planner and any other code that imports ``_compute_embedding``
    from ``aios.memory.knowledge_base`` (which now re-exports this).

    Args:
        text: Input text to embed.

    Returns:
        Embedding vector.
    """
    return _default_provider.compute_embedding(text)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity using the default provider.

    This module-level function exists for backward compatibility.

    Args:
        a: First vector.
        b: Second vector.

    Returns:
        Cosine similarity.
    """
    return _default_provider.cosine_similarity(a, b)


def get_provider_for_config(config: dict[str, Any] | None = None) -> EmbeddingProvider:
    """Create an embedding provider based on configuration.

    Args:
        config: Optional config dict with keys:
            - ``provider``: ``"ngram"`` (default) or ``"sentence_transformers"``
            - ``model_name``: Model name (for sentence_transformers)

    Returns:
        A configured EmbeddingProvider instance.

    Raises:
        ImportError: If sentence_transformers is selected but not installed.
    """
    config = config or {}
    provider_type = config.get("provider", "ngram")

    if provider_type == "sentence_transformers":
        model_name = config.get("model_name", "all-MiniLM-L6-v2")
        return SentenceTransformerEmbeddingProvider(model_name=model_name)

    # Default: ngram
    return NgramEmbeddingProvider()
