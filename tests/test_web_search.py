"""Tests for the web search tool and ResearchAgent's real search integration.

Tests cover:
- SearchResult and SearchResponse data models
- web_search() function with mocked backends
- httpx fallback HTML parsing
- DuckDuckGo library backend (mocked)
- Error handling (empty query, failed search, missing deps)
- ResearchAgent integration with real search
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.agents.base import AgentContext
from aios.agents.specialized import ResearchAgent
from aios.tools.web_search import (
    SearchResponse,
    SearchResult,
    _parse_lite_html,
    web_search,
)

# ── Data Model Tests ────────────────────────────────────────────────


class TestSearchResult:
    def test_default_values(self) -> None:
        r = SearchResult(title="Test", href="https://example.com", body="Body")
        assert r.title == "Test"
        assert r.href == "https://example.com"
        assert r.body == "Body"
        assert r.source == "duckduckgo"


class TestSearchResponse:
    def test_empty_response(self) -> None:
        resp = SearchResponse(query="test")
        assert resp.query == "test"
        assert resp.results == []
        assert resp.total == 0
        assert resp.error is None

    def test_to_dict(self) -> None:
        resp = SearchResponse(
            query="python",
            results=[
                SearchResult(title="Py", href="https://python.org", body="Python lang"),
            ],
            total=1,
        )
        d = resp.to_dict()
        assert d["query"] == "python"
        assert d["total"] == 1
        assert d["results"][0]["title"] == "Py"

    def test_to_formatted_string_with_results(self) -> None:
        resp = SearchResponse(
            query="test",
            results=[
                SearchResult(title="Result 1", href="https://example.com/1", body="First result"),
                SearchResult(title="Result 2", href="https://example.com/2", body="Second result"),
            ],
            total=2,
        )
        formatted = resp.to_formatted_string()
        assert "Search Results: test" in formatted
        assert "Result 1" in formatted
        assert "https://example.com/1" in formatted
        assert "First result" in formatted

    def test_to_formatted_string_with_error(self) -> None:
        resp = SearchResponse(query="test", error="Failed")
        formatted = resp.to_formatted_string()
        assert "Search failed: Failed" in formatted

    def test_to_formatted_string_no_results(self) -> None:
        resp = SearchResponse(query="nonexistent")
        formatted = resp.to_formatted_string()
        assert "No results found" in formatted

    def test_to_formatted_string_empty(self) -> None:
        """Empty query with no results should show no results message."""
        resp = SearchResponse(query="")
        result = resp.to_formatted_string()
        assert "No results found" in result


# ── web_search() Tests ─────────────────────────────────────────────


class TestWebSearch:
    @pytest.mark.asyncio
    async def test_empty_query(self) -> None:
        """web_search() should return an error for empty queries."""
        response = await web_search("")
        assert response.error is not None
        assert "empty" in response.error.lower()

    @pytest.mark.asyncio
    async def test_empty_query_whitespace(self) -> None:
        """web_search() should handle whitespace-only queries."""
        response = await web_search("   ")
        assert response.error is not None

    @pytest.mark.asyncio
    async def test_httpx_fallback_success(self) -> None:
        """Test the httpx fallback with mocked HTML response."""
        mock_html = """
        <html><body>
        <a rel="nofollow" href="https://example.com/1">Result One</a><br>
        <td>This is the first result snippet</td>
        <a rel="nofollow" href="https://example.com/2">Result Two</a><br>
        <td>This is the second result snippet</td>
        </body></html>
        """

        mock_response = MagicMock()
        mock_response.text = mock_html
        mock_response.raise_for_status = MagicMock()

        # Mock httpx.AsyncClient used inside _search_httpx_fallback
        # httpx is imported inside the function, so we patch the global httpx module
        # client.get() must return an awaitable (since code does `await client.get(...)`)
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("aios.tools.web_search._DUCKDUCKGO_AVAILABLE", False):
            with patch("httpx.AsyncClient", return_value=mock_client):
                response = await web_search("test query", max_results=5)

        assert response.error is None
        assert len(response.results) == 2
        assert response.results[0].title == "Result One"
        assert response.results[0].href == "https://example.com/1"
        assert response.results[0].body == "This is the first result snippet"

    @pytest.mark.asyncio
    async def test_httpx_fallback_http_error(self) -> None:
        """httpx fallback should handle HTTP errors gracefully."""
        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = Exception("HTTP 500")

        mock_client = MagicMock()
        mock_client.get.return_value = mock_response
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("aios.tools.web_search._DUCKDUCKGO_AVAILABLE", False):
            with patch("httpx.AsyncClient", return_value=mock_client):
                response = await web_search("test")

        assert response.error is not None

    @pytest.mark.asyncio
    async def test_prefer_httpx_uses_fallback(self) -> None:
        """prefer_httpx=True should use the httpx fallback instead of duckduckgo."""
        mock_response = MagicMock()
        mock_response.text = "<html></html>"
        mock_response.raise_for_status = MagicMock()

        mock_client = MagicMock()
        mock_client.get.return_value = mock_response
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("aios.tools.web_search._DUCKDUCKGO_AVAILABLE", True):
            with patch("httpx.AsyncClient", return_value=mock_client):
                response = await web_search("test", prefer_httpx=True)

        # Should have used httpx (empty results from empty HTML)
        assert response.source == "httpx_fallback"

    @pytest.mark.asyncio
    async def test_duckduckgo_no_results(self) -> None:
        """DuckDuckGo backend should return empty results list."""

        # Create a proper async generator for AsyncDDGS.text()
        async def empty_gen():
            return  # Empty generator, yields nothing
            yield  # pragma: no cover

        # Use MagicMock (not AsyncMock) so .text() returns the generator directly
        mock_ddgs = MagicMock()
        mock_ddgs.text.return_value = empty_gen()
        mock_ddgs.__aenter__ = AsyncMock(return_value=mock_ddgs)
        mock_ddgs.__aexit__ = AsyncMock(return_value=None)

        with patch("aios.tools.web_search._DUCKDUCKGO_AVAILABLE", True):
            with patch("aios.tools.web_search.AsyncDDGS", return_value=mock_ddgs):
                response = await web_search("nonexistent_query_xkcd_2345", max_results=5)

        assert response.error is None
        assert len(response.results) == 0


# ── _parse_lite_html Tests ─────────────────────────────────────────


class TestParseLiteHtml:
    def test_parse_basic_results(self) -> None:
        """Parse a simple DuckDuckGo Lite HTML response."""
        html = """
        <html><body>
        <a rel="nofollow" href="https://example.com/1">First Result</a><br>
        <td>Description of first result with more text</td>
        <a rel="nofollow" href="https://example.com/2">Second Result</a><br>
        <td>Description of second result</td>
        </body></html>
        """

        results = _parse_lite_html(html, max_results=10)
        assert len(results) == 2
        assert results[0].title == "First Result"
        assert results[0].href == "https://example.com/1"
        assert results[0].body == "Description of first result with more text"

    def test_parse_with_max_results(self) -> None:
        """max_results should limit the number of results."""
        html = """
        <a rel="nofollow" href="https://a.com/1">A</a>
        <td>Desc A</td>
        <a rel="nofollow" href="https://b.com/2">B</a>
        <td>Desc B</td>
        <a rel="nofollow" href="https://c.com/3">C</a>
        <td>Desc C</td>
        """
        results = _parse_lite_html(html, max_results=2)
        assert len(results) == 2

    def test_parse_empty_html(self) -> None:
        """Empty HTML should produce no results."""
        results = _parse_lite_html("", max_results=10)
        assert len(results) == 0

    def test_parse_no_links(self) -> None:
        """HTML without result links should produce no results."""
        html = "<html><body><p>No results here</p></body></html>"
        results = _parse_lite_html(html, max_results=10)
        assert len(results) == 0

    def test_parse_malformed_html(self) -> None:
        """Malformed HTML should be handled gracefully."""
        html = '<a rel="nofollow" href="https://example.com">Title</a>'
        # Missing <td> snippet, so the result won't be complete
        results = _parse_lite_html(html, max_results=10)
        assert len(results) == 0  # No snippet means incomplete result


# ── ResearchAgent Integration Tests ─────────────────────────────────


class TestResearchAgentWebSearch:
    @pytest.mark.asyncio
    async def test_execute_web_search_with_mocked_search(self) -> None:
        """ResearchAgent.execute() for web_search should call the real search."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t1",
            user_id="u1",
            session_id="s1",
            params={"capability": "web_search", "query": "Python async programming"},
        )

        # Mock the web_search function to avoid actual HTTP calls
        mock_response = SearchResponse(
            query="Python async programming",
            results=[
                SearchResult(
                    title="Async Python Docs",
                    href="https://docs.python.org/3/library/asyncio.html",
                    body="Documentation for asyncio module",
                ),
            ],
            total=1,
        )

        with patch("aios.agents.specialized.web_search", return_value=mock_response):
            result = await agent.execute(context)

        assert result.success is True
        assert "Async Python Docs" in result.summary or "Python async" in result.summary
        assert "web_search" in result.artifacts.get("capability", "")

    @pytest.mark.asyncio
    async def test_execute_fact_check(self) -> None:
        """ResearchAgent fact_check should use real search."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t2",
            user_id="u1",
            session_id="s1",
            params={"capability": "fact_check", "query": "Is Python interpreted?"},
        )

        mock_response = SearchResponse(
            query="Is Python interpreted?",
            results=[
                SearchResult(
                    title="Python Docs",
                    href="https://python.org",
                    body="Python is an interpreted language",
                ),
            ],
            total=1,
        )

        with patch("aios.agents.specialized.web_search", return_value=mock_response):
            result = await agent.execute(context)

        assert result.success is True

    @pytest.mark.asyncio
    async def test_execute_technology_research(self) -> None:
        """ResearchAgent technology_research should use real search."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t3",
            user_id="u1",
            session_id="s1",
            params={"capability": "technology_research", "query": "Rust vs Go 2026"},
        )

        mock_response = SearchResponse(
            query="Rust vs Go 2026",
            results=[
                SearchResult(
                    title="Rust vs Go Comparison",
                    href="https://example.com/rust-vs-go",
                    body="Detailed comparison of Rust and Go programming languages",
                ),
            ],
            total=1,
        )

        with patch("aios.agents.specialized.web_search", return_value=mock_response):
            result = await agent.execute(context)

        assert result.success is True

    @pytest.mark.asyncio
    async def test_execute_document_analysis_still_stub(self) -> None:
        """document_analysis capability should still use the sync stub."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t4",
            user_id="u1",
            session_id="s1",
            params={"capability": "document_analysis", "query": "Some document text"},
        )

        result = await agent.execute(context)

        assert result.success is True
        assert "Document Analysis" in result.artifacts.get("output", "")

    @pytest.mark.asyncio
    async def test_execute_fallback_no_capability(self) -> None:
        """ResearchAgent should default to web_search when no capability specified."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t5",
            user_id="u1",
            session_id="s1",
            params={"query": "test query"},
        )

        mock_response = SearchResponse(
            query="test query",
            results=[],
            total=0,
        )

        with patch("aios.agents.specialized.web_search", return_value=mock_response):
            result = await agent.execute(context)

        # Should use web_search (the default capability)
        assert result.success is True

    @pytest.mark.asyncio
    async def test_execute_stream_with_real_search(self) -> None:
        """execute_stream should work with the real search backend."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t6",
            user_id="u1",
            session_id="s1",
            params={"capability": "web_search", "query": "test query"},
        )

        mock_response = SearchResponse(
            query="test query",
            results=[
                SearchResult(title="Test", href="https://test.com", body="Test body"),
            ],
            total=1,
        )

        with patch("aios.agents.specialized.web_search", return_value=mock_response):
            chunks: list[str] = []
            async for chunk in agent.execute_stream(context):
                chunks.append(chunk)

        assert len(chunks) >= 1
        full_text = "".join(chunks)
        assert "Test" in full_text

    @pytest.mark.asyncio
    async def test_execute_handles_search_error(self) -> None:
        """ResearchAgent should handle search errors gracefully."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t7",
            user_id="u1",
            session_id="s1",
            params={"capability": "web_search", "query": "test"},
        )

        with patch(
            "aios.agents.specialized.web_search",
            side_effect=Exception("Network error"),
        ):
            result = await agent.execute(context)

        assert result.success is False
        assert "Error" in result.summary or "error" in result.summary.lower()

    @pytest.mark.asyncio
    async def test_execute_handles_empty_query(self) -> None:
        """ResearchAgent should handle empty search queries."""
        agent = ResearchAgent()
        context = AgentContext(
            task_id="t8",
            user_id="u1",
            session_id="s1",
            params={"capability": "web_search", "query": ""},
        )

        result = await agent.execute(context)

        assert result.success is True  # Returns empty results, not an error
