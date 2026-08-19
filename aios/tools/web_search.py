"""Web Search Tool — searches the web and returns structured results.

Provides real web search capability for AIOS agents. Uses the
``duckduckgo_search`` library as the primary backend, with an
``httpx``-based fallback for environments where the library is
not installed.

No API key required for either backend — DuckDuckGo is free.

Usage:
    from aios.tools.web_search import web_search

    results = await web_search("latest AI frameworks 2026")
    for r in results:
        print(f"{r['title']}: {r['href']}")
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("aios.tools.web_search")

try:
    from duckduckgo_search import AsyncDDGS

    _DUCKDUCKGO_AVAILABLE = True
except ImportError:
    _DUCKDUCKGO_AVAILABLE = False
    AsyncDDGS = None


@dataclass
class SearchResult:
    """A single web search result.

    Attributes:
        title: The page title.
        href: The page URL.
        body: A text snippet from the page.
        source: Which search backend was used.
    """

    title: str
    href: str
    body: str
    source: str = "duckduckgo"


@dataclass
class SearchResponse:
    """The full response from a web search.

    Attributes:
        query: The original search query.
        results: List of search results.
        total: Number of results returned.
        source: Which search backend was used.
        error: Error message if the search failed.
    """

    query: str
    results: list[SearchResult] = field(default_factory=list)
    total: int = 0
    source: str = "duckduckgo"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dict."""
        return {
            "query": self.query,
            "results": [
                {
                    "title": r.title,
                    "href": r.href,
                    "body": r.body,
                    "source": r.source,
                }
                for r in self.results
            ],
            "total": self.total,
            "source": self.source,
            "error": self.error,
        }

    def to_formatted_string(self, max_results: int = 5) -> str:
        """Format results as a human-readable string.

        Args:
            max_results: Maximum number of results to include.

        Returns:
            A formatted markdown-like string of search results.
        """
        if self.error:
            return f"Search failed: {self.error}"

        if not self.results:
            return f"No results found for: {self.query}"

        lines = [f"## Search Results: {self.query}", ""]
        for i, result in enumerate(self.results[:max_results], 1):
            lines.append(f"### {i}. {result.title}")
            lines.append(f"**URL:** {result.href}")
            lines.append(f"**Snippet:** {result.body}")
            lines.append("")

        lines.append(f"*Found {self.total} results (showing top {min(max_results, self.total)})*")
        return "\n".join(lines)


async def _search_duckduckgo(query: str, max_results: int = 10) -> SearchResponse:
    """Search using the duckduckgo_search library.

    Uses AsyncDDGS for async, non-blocking search. The library
    handles all the scraping complexity internally.

    Args:
        query: The search query.
        max_results: Maximum number of results.

    Returns:
        SearchResponse with results.
    """
    if not _DUCKDUCKGO_AVAILABLE:
        return SearchResponse(
            query=query,
            error="duckduckgo_search library is not"
            "installed. Install with: pip install duckduckgo-search",
        )

    try:
        async with AsyncDDGS() as ddgs:
            try:
                async with asyncio.timeout(10.0):
                    raw_results = [r async for r in ddgs.text(query, max_results=max_results)]
            except TimeoutError:
                logger.warning("DuckDuckGo search timed out for query: %s", query)
                return SearchResponse(
                    query=query,
                    error="DuckDuckGo search timed out after 10 seconds",
                    source="duckduckgo",
                )
    except Exception as e:
        logger.warning("DuckDuckGo search failed: %s", e)
        return SearchResponse(
            query=query,
            error=f"DuckDuckGo search failed: {e}",
            source="duckduckgo",
        )

    results = [
        SearchResult(
            title=r.get("title", ""),
            href=r.get("href", ""),
            body=r.get("body", ""),
            source="duckduckgo",
        )
        for r in raw_results
    ]

    return SearchResponse(
        query=query,
        results=results,
        total=len(results),
        source="duckduckgo",
    )


async def _search_httpx_fallback(query: str, max_results: int = 10) -> SearchResponse:
    """Fallback search using httpx directly against DuckDuckGo's HTML endpoint.

    This is a simpler, less feature-rich implementation for environments
    where the duckduckgo_search library is not installed.

    Args:
        query: The search query.
        max_results: Maximum number of results.

    Returns:
        SearchResponse with results.
    """
    try:
        import httpx  # noqa: PLC0415
    except ImportError:
        return SearchResponse(
            query=query,
            error="Neither duckduckgo_search nor httpx is available. "
            "Install one with: pip install duckduckgo-search",
        )

    try:
        url = "https://lite.duckduckgo.com/lite/"
        params = {"q": query}

        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            html = response.text

        # Parse the DuckDuckGo Lite HTML (simple table-based format)
        results = _parse_lite_html(html, max_results)

        return SearchResponse(
            query=query,
            results=results,
            total=len(results),
            source="httpx_fallback",
        )

    except Exception as e:
        logger.warning("HTTPX fallback search failed: %s", e)
        return SearchResponse(
            query=query,
            error=f"Web search failed: {e}",
            source="httpx_fallback",
        )


def _parse_lite_html(html: str, max_results: int) -> list[SearchResult]:
    """Parse DuckDuckGo Lite HTML results.

    The Lite version returns a simple HTML table with rows containing
    the result title, URL, and snippet wrapped in <td> tags.

    This is intentionally simple and focuses on extracting the main
    search results without depending on HTML parsing libraries.

    Args:
        html: The raw HTML from DuckDuckGo Lite.
        max_results: Maximum number of results to extract.

    Returns:
        List of SearchResult.
    """
    results: list[SearchResult] = []
    current_title = ""
    current_href = ""
    current_body = ""
    in_result = False
    result_count = 0

    for line in html.split("\n"):
        line_stripped = line.strip()
        if result_count >= max_results:
            break

        # Find result links: <a rel="nofollow" href="...">title</a>
        if 'rel="nofollow"' in line_stripped and 'href="' in line_stripped:
            # Extract href
            href_start = line_stripped.index('href="') + 6
            href_end = line_stripped.index('"', href_start)
            current_href = line_stripped[href_start:href_end]

            # Extract title (text between > and </a>)
            if ">" in line_stripped and "</a>" in line_stripped:
                title_start = line_stripped.index(">") + 1
                title_end = line_stripped.index("</a>")
                current_title = line_stripped[title_start:title_end]
                in_result = True

        # Find result snippets in <td> tags (DuckDuckGo Lite wraps snippets in <td>)
        elif in_result and "<td" in line_stripped:
            # Extract text between > and </td>
            td_content = line_stripped
            if ">" in td_content and "</td>" in td_content:
                td_start = td_content.index(">") + 1
                td_end = td_content.index("</td>")
                body = td_content[td_start:td_end].strip()
                if body:
                    current_body = body

            if current_title and current_href and current_body:
                results.append(
                    SearchResult(
                        title=current_title,
                        href=current_href,
                        body=current_body,
                        source="httpx_fallback",
                    )
                )
                result_count += 1

            current_title = ""
            current_href = ""
            current_body = ""
            in_result = False

    return results


async def web_search(
    query: str,
    max_results: int = 10,
    prefer_httpx: bool = False,
) -> SearchResponse:
    """Search the web and return structured results.

    Uses the ``duckduckgo_search`` library by default, with an
    ``httpx``-based DuckDuckGo Lite fallback.

    No API key is required. Results include title, URL, and snippet
    for each result.

    Args:
        query: The search query string.
        max_results: Maximum number of results to return (default: 10).
        prefer_httpx: If True, use the httpx fallback directly.

    Returns:
        A SearchResponse with results, or an error message.

    Examples:
        >>> response = await web_search("Python async programming")
        >>> for r in response.results:
        ...     print(r.title, r.href)
    """
    if not query or not query.strip():
        return SearchResponse(
            query=query,
            error="Search query cannot be empty",
        )

    query = query.strip()

    # Use httpx fallback if preferred or if duckduckgo library isn't available
    if prefer_httpx or not _DUCKDUCKGO_AVAILABLE:
        return await _search_httpx_fallback(query, max_results)

    # Default: use duckduckgo_search library
    return await _search_duckduckgo(query, max_results)
