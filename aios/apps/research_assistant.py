"""Research Assistant App — Deep web research with AI analysis.

Performs comprehensive web research using the CEO's ResearchAgent
and SecurityAgent. Automatically searches, analyzes, and synthesizes
findings into structured reports.

Aligned with JARVIS: results can be streamed to the JARVIS dashboard
with source citations and confidence scoring.
"""

from __future__ import annotations

import logging
from typing import Any

from aios.apps.base import AIOSApp, AppConfig, AppResult

logger = logging.getLogger("aios.apps.research_assistant")


class ResearchAssistantApp(AIOSApp):
    """AI-powered research assistant.

    Searches the web, analyzes findings, and produces structured
    research reports with source citations. Supports multiple
    research modes from quick overviews to deep investigations.
    """

    @property
    def config(self) -> AppConfig:
        return AppConfig(
            app_id=f"research-assistant-{id(self)}",
            name="Research Assistant",
            version="1.0.0",
            description="Deep web research with AI-powered analysis and source tracking",
            tags=["research", "web", "analysis"],
            timeout_seconds=600,
            requires_network=True,
        )

    async def run(self, params: dict[str, Any]) -> AppResult:
        """Run the Research Assistant app.

        Args:
            params: Expected keys:
                - query: The research query or topic
                - depth: 'quick', 'standard', or 'deep' (default: 'standard')
                - include_code: Whether to search GitHub for code (default: False)

        Returns:
            AppResult with structured research report.
        """
        query = params.get("query", "")
        depth = params.get("depth", "standard")
        include_code = params.get("include_code", False)

        if not query:
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error="No research query provided",
                summary="Please provide a research query",
            )

        # Build research request based on depth
        if depth == "quick":
            request = (
                f"Research the following topic and provide a concise summary "
                f"with key points and sources: {query}"
            )
        elif depth == "deep":
            request = (
                f"Conduct a comprehensive deep research investigation into: {query}. "
                f"Include competitor analysis, technology evaluation, "
                f"market landscape, and future trends. Provide source citations."
            )
        else:
            request = (
                f"Research and analyze the following topic with balanced coverage "
                f"of different perspectives: {query}"
            )

        # Include GitHub code search if requested
        if include_code:
            request += (
                "\n\nAlso search GitHub for relevant repositories, "
                "code examples, and implementation patterns related to this topic."
            )

        # Submit to CEO
        output = await self.query_ceo(request)

        success = output.get("success", False)
        summary = output.get("summary", "")

        return AppResult(
            app_id=self._config.app_id,
            success=success,
            summary=(
                f"Research completed: {query[:60]}" if success else f"Research failed: {query[:60]}"
            ),
            output={
                "query": query,
                "depth": depth,
                "result": summary,
                "task_count": output.get("task_count", 0),
                "agents_used": output.get("agents_used", []),
                "request_type": output.get("request_type", ""),
            },
            error=output.get("error"),
        )
