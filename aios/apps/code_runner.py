"""CodeRunner App — Execute and analyze code in any language.

Leverages the AI CEO's DeveloperAgent and SecurityAgent to
generate, execute, and review code. All operations run as
CEO background tasks so the CEO stays available for other requests.

Aligned with JARVIS: results are streamed back via the event bus
and can be displayed in the JARVIS web interface.
"""

from __future__ import annotations

import logging
from typing import Any

from aios.apps.base import AIOSApp, AppConfig, AppResult

logger = logging.getLogger("aios.apps.code_runner")


class CodeRunnerApp(AIOSApp):
    """AI-powered code runner and analyzer.

    Generates code from natural language descriptions, reviews
    code quality, identifies bugs, and suggests optimizations.
    Uses the CEO's DeveloperAgent and SecurityAgent for execution.
    """

    @property
    def config(self) -> AppConfig:
        return AppConfig(
            app_id=f"code-runner-{id(self)}",
            name="Code Runner",
            version="1.0.0",
            description="Execute, review, and analyze code with AI assistance",
            tags=["development", "code", "analysis"],
            timeout_seconds=300,
        )

    async def run(self, params: dict[str, Any]) -> AppResult:
        """Run the CodeRunner app.

        Args:
            params: Expected keys:
                - action: 'generate', 'review', 'refactor', 'explain', or 'test'
                - language: Target programming language
                - prompt: Description or code to process
                - path: Optional file path for refactoring

        Returns:
            AppResult with generated code, review, or analysis.
        """
        action = params.get("action", "generate")
        language = params.get("language", "python")
        prompt = params.get("prompt", "")
        path = params.get("path", "")

        if not prompt and not path:
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error="No prompt or path provided",
                summary="Please provide a prompt or file path",
            )

        # Build CEO request from the action type
        action_descriptions = {
            "generate": f"Write {language} code for: {prompt}",
            "review": f"Review this {language} code: {prompt}",
            "refactor": f"Refactor this {language} code{' from ' + path if path else ''}: {prompt}",
            "explain": f"Explain this {language} code: {prompt}",
            "test": f"Write tests in {language} for: {prompt}",
        }

        request = action_descriptions.get(action, prompt)

        # Submit to CEO (CEO keeps running for other requests)
        output = await self.query_ceo(request)

        success = output.get("success", False)
        summary = output.get("summary", "")
        output_text = output.get("artifacts", {}).get("output", summary)

        return AppResult(
            app_id=self._config.app_id,
            success=success,
            summary=f"Code {action} completed ({language})" if success else f"Code {action} failed",
            output={
                "action": action,
                "language": language,
                "result": output_text,
                "task_count": output.get("task_count", 0),
                "agents_used": output.get("agents_used", []),
            },
            error=output.get("error"),
            artifacts=output.get("artifacts", {}),
        )
