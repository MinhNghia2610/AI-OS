"""Tests for KnowledgeBase — document indexing and search."""

from __future__ import annotations

import tempfile

import pytest

from aios.memory.embeddings import (
    NgramEmbeddingProvider,
    SentenceTransformerEmbeddingProvider,
    get_provider_for_config,
)
from aios.memory.embeddings import compute_embedding as _compute_embedding
from aios.memory.embeddings import cosine_similarity as _cosine_similarity
from aios.memory.knowledge_base import KnowledgeBase


@pytest.fixture
def kb() -> KnowledgeBase:
    tmp = tempfile.mktemp(suffix="_kb.db")
    return KnowledgeBase(db_path=tmp)


class TestEmbedding:
    """Embedding computation and similarity (backward-compatible module-level functions)."""

    def test_embedding_dimension(self) -> None:
        vec = _compute_embedding("hello world")
        assert len(vec) == 64

    def test_embedding_normalized(self) -> None:
        vec = _compute_embedding("test")
        norm = sum(v * v for v in vec) ** 0.5
        assert abs(norm - 1.0) < 0.01  # Approximately unit length

    def test_similar_texts_higher_similarity(self) -> None:
        v1 = _compute_embedding("python programming language")
        v2 = _compute_embedding("python coding language")
        v3 = _compute_embedding("quantum physics theory")
        sim_similar = _cosine_similarity(v1, v2)
        sim_different = _cosine_similarity(v1, v3)
        assert sim_similar > sim_different

    def test_cosine_similarity_identical(self) -> None:
        v = _compute_embedding("same text")
        sim = _cosine_similarity(v, v)
        assert abs(sim - 1.0) < 0.001

    def test_cosine_similarity_zero_vector(self) -> None:
        sim = _cosine_similarity([0.0] * 64, [1.0] * 64)
        assert sim == 0.0


class TestEmbeddingProviders:
    """Tests for the new EmbeddingProvider abstraction."""

    def test_ngram_provider_default_dimension(self) -> None:
        provider = NgramEmbeddingProvider()
        assert provider.dimension == 64

    def test_ngram_provider_embedding(self) -> None:
        provider = NgramEmbeddingProvider()
        vec = provider.compute_embedding("hello world")
        assert len(vec) == 64
        # Should be normalized
        norm = sum(v * v for v in vec) ** 0.5
        assert abs(norm - 1.0) < 0.01

    def test_ngram_provider_cosine_similarity(self) -> None:
        provider = NgramEmbeddingProvider()
        v1 = provider.compute_embedding("python programming")
        v2 = provider.compute_embedding("python coding")
        v3 = provider.compute_embedding("quantum physics")
        assert provider.cosine_similarity(v1, v2) > provider.cosine_similarity(v1, v3)

    def test_ngram_and_module_level_agree(self) -> None:
        """The new provider and old module-level function should produce identical results."""
        provider = NgramEmbeddingProvider()
        text = "testing consistency between implementations"
        vec_provider = provider.compute_embedding(text)
        vec_module = _compute_embedding(text)
        assert vec_provider == vec_module
        assert provider.cosine_similarity(vec_provider, vec_module) > 0.999

    def test_get_provider_for_config_default(self) -> None:
        provider = get_provider_for_config({})
        assert isinstance(provider, NgramEmbeddingProvider)

    def test_get_provider_for_config_explicit_ngram(self) -> None:
        provider = get_provider_for_config({"provider": "ngram"})
        assert isinstance(provider, NgramEmbeddingProvider)

    def test_get_provider_for_config_sentence_transformers(self) -> None:
        """Test that sentence_transformers config works when installed."""
        provider = get_provider_for_config({"provider": "sentence_transformers"})
        assert isinstance(provider, SentenceTransformerEmbeddingProvider)


class TestSentenceTransformerProvider:
    """Tests for SentenceTransformerEmbeddingProvider (skipped if not installed)."""

    @pytest.mark.skipif(
        not __import__("importlib").util.find_spec("sentence_transformers"),
        reason="sentence-transformers is not installed",
    )
    def test_load_and_embed(self) -> None:
        provider = SentenceTransformerEmbeddingProvider(model_name="all-MiniLM-L6-v2")
        vec = provider.compute_embedding("Hello world")
        assert len(vec) == 384
        # Should be normalized
        norm = sum(v * v for v in vec) ** 0.5
        assert abs(norm - 1.0) < 0.01

    @pytest.mark.skipif(
        not __import__("importlib").util.find_spec("sentence_transformers"),
        reason="sentence-transformers is not installed",
    )
    def test_semantic_similarity(self) -> None:
        provider = SentenceTransformerEmbeddingProvider(model_name="all-MiniLM-L6-v2")
        v1 = provider.compute_embedding("Python is a programming language")
        v2 = provider.compute_embedding("Python is used for coding")
        v3 = provider.compute_embedding("Quantum mechanics studies particles")
        # Similar texts should have higher similarity than unrelated texts
        sim_similar = provider.cosine_similarity(v1, v2)
        sim_diff = provider.cosine_similarity(v1, v3)
        assert sim_similar > sim_diff


class TestKnowledgeBaseWithProvider:
    """KnowledgeBase using a custom embedding provider."""

    @pytest.mark.asyncio
    async def test_kb_with_ngram_provider(self) -> None:
        provider = NgramEmbeddingProvider()
        tmp = tempfile.mktemp(suffix="_kb_custom.db")
        kb = KnowledgeBase(db_path=tmp, embedding_provider=provider)

        await kb.index_document("doc1", "Python programming language", source="test")
        await kb.index_document("doc2", "Brewed morning coffee drink", source="test")

        results = await kb.search_semantic("programming code")
        assert len(results) >= 1
        assert results[0].entry.key == "doc1"

        # Verify the provider is accessible
        assert kb.embedding_provider is provider

    @pytest.mark.asyncio
    async def test_kb_with_default_provider_still_works(self) -> None:
        """Default KB (no provider passed) should still work exactly as before."""
        tmp = tempfile.mktemp(suffix="_kb_default.db")
        kb = KnowledgeBase(db_path=tmp)

        await kb.index_document("x", "test content", source="test")
        results = await kb.search_semantic("test")
        assert len(results) >= 1
        assert isinstance(kb.embedding_provider, NgramEmbeddingProvider)


class TestKnowledgeBaseIndex:
    """Document indexing operations."""

    @pytest.mark.asyncio
    async def test_index_document(self, kb: KnowledgeBase) -> None:
        doc_id = await kb.index_document(
            key="doc001",
            content="Python is a programming language",
            title="About Python",
            source="manual",
            tags=["programming", "python"],
        )
        assert doc_id is not None
        assert len(doc_id) == 16
        assert await kb.count() == 1

    @pytest.mark.asyncio
    async def test_index_multiple(self, kb: KnowledgeBase) -> None:
        await kb.index_document("doc1", "rust language", source="test")
        await kb.index_document("doc2", "javascript language", source="test")
        assert await kb.count() == 2

    @pytest.mark.asyncio
    async def test_reindex_updates(self, kb: KnowledgeBase) -> None:
        await kb.index_document("doc", "version 1", source="test")
        await kb.index_document("doc", "version 2", source="test")
        doc = await kb.get_document("doc")
        assert doc is not None
        assert doc["content"] == "version 2"


class TestKnowledgeBaseSearch:
    """Semantic and keyword search."""

    @pytest.mark.asyncio
    async def test_semantic_search(self, kb: KnowledgeBase) -> None:
        await kb.index_document("python", "Python is a programming language", source="test")
        await kb.index_document("coffee", "Coffee is a brewed drink", source="test")
        results = await kb.search_semantic("programming language")
        assert len(results) >= 1
        assert results[0].entry.key == "python"

    @pytest.mark.asyncio
    async def test_keyword_search(self, kb: KnowledgeBase) -> None:
        await kb.index_document("doc", "python programming", source="test")
        results = await kb.search_keyword("python")
        assert len(results) >= 1
        assert results[0].entry.key == "doc"

    @pytest.mark.asyncio
    async def test_keyword_search_no_results(self, kb: KnowledgeBase) -> None:
        await kb.index_document("doc", "python", source="test")
        results = await kb.search_keyword("rust")
        assert len(results) == 0

    @pytest.mark.asyncio
    async def test_hybrid_search(self, kb: KnowledgeBase) -> None:
        await kb.index_document("python", "Python programming language", source="test")
        await kb.index_document("java", "Java programming language", source="test")
        results = await kb.search_hybrid("python")
        assert len(results) >= 1
        # Python should rank higher than Java for query "python"
        assert results[0].entry.key == "python"


class TestKnowledgeBaseManagement:
    """Document management operations."""

    @pytest.mark.asyncio
    async def test_get_document(self, kb: KnowledgeBase) -> None:
        await kb.index_document("doc1", "content", title="Doc 1", source="test")
        doc = await kb.get_document("doc1")
        assert doc is not None
        assert doc["title"] == "Doc 1"
        assert doc["key"] == "doc1"
        assert doc["content"] == "content"

    @pytest.mark.asyncio
    async def test_get_document_not_found(self, kb: KnowledgeBase) -> None:
        doc = await kb.get_document("nonexistent")
        assert doc is None

    @pytest.mark.asyncio
    async def test_delete_document(self, kb: KnowledgeBase) -> None:
        await kb.index_document("doc1", "content", source="test")
        assert await kb.delete_document("doc1") is True
        assert await kb.get_document("doc1") is None

    @pytest.mark.asyncio
    async def test_list_documents(self, kb: KnowledgeBase) -> None:
        await kb.index_document("a", "content A", title="Doc A", source="test")
        await kb.index_document("b", "content B", title="Doc B", source="test")
        docs = await kb.list_documents()
        assert len(docs) == 2
        titles = [d["title"] for d in docs]
        assert "Doc A" in titles
        assert "Doc B" in titles

    @pytest.mark.asyncio
    async def test_clear(self, kb: KnowledgeBase) -> None:
        await kb.index_document("a", "content", source="test")
        await kb.clear()
        assert await kb.count() == 0
