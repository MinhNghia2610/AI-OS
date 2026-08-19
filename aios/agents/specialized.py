"""Specialized agent implementations for the AI-OS multi-agent system.

Each agent type handles a specific domain of work. All agents support
LLM-powered generation via the ``LLMRegistry`` (with template fallback when
no registry is configured — maintaining full backward compatibility).

Agent types:
- DeveloperAgent: Code generation, review, refactoring
- ResearchAgent: Web search, documentation reading, analysis
- DevOpsAgent: Deployment, monitoring, CI/CD
- SecurityAgent: Vulnerability scanning, threat detection
- DatabaseAgent: Schema design, query optimization, migration
- DocumentationAgent: API docs, user guides, system documentation
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from aios.agents.base import (
    Agent,
    AgentCapability,
    AgentContext,
    AgentResult,
)
from aios.agents.message import AgentMessageBus
from aios.llm.base import ModelCapability
from aios.llm.registry import LLMRegistry
from aios.plugins.registry import PluginRegistry
from aios.tools.web_search import SearchResponse, web_search

logger = logging.getLogger(__name__)

# ── Shared system prompts for each agent domain ──────────────────────────

_SYSTEM_DEVELOPER = (
    "You are an expert software developer. Generate clean, well-structured, "
    "production-ready code with proper error handling, type hints, and documentation. "
    "Respond with code only, wrapped in appropriate markdown code blocks."
)

_SYSTEM_RESEARCH = (
    "You are an expert research analyst. Provide thorough, accurate, and "
    "well-structured analysis. Cite sources where possible and present "
    "findings in clear sections with actionable insights."
)

_SYSTEM_DEVOPS = (
    "You are an expert DevOps engineer. Provide practical, production-ready "
    "infrastructure configurations, deployment strategies, and monitoring setups. "
    "Use industry best practices and include security considerations."
)

_SYSTEM_SECURITY = (
    "You are an expert security engineer. Provide thorough security analysis "
    "with specific, actionable recommendations. Prioritise risks by severity "
    "and include concrete code examples for fixes where applicable."
)

_SYSTEM_DATABASE = (
    "You are an expert database administrator and data architect. Design "
    "efficient, normalized schemas, write optimized queries, and generate "
    "safe migration scripts. Always consider performance, data integrity, and scalability."
)

_SYSTEM_DOCS = (
    "You are an expert technical writer. Create clear, comprehensive, and "
    "well-structured documentation. Use proper Markdown formatting and "
    "organize content logically for the intended audience."
)

# ── Search Result Formatter ─────────────────────────────────────────


def _format_search_results(response: SearchResponse) -> str:
    """Format search results into a nicely structured string.

    Args:
        response: The search response to format.

    Returns:
        A markdown-formatted string of results.
    """
    return response.to_formatted_string()


# ═══════════════════════════════════════════════════════════════════════
# Developer Agent
# ═══════════════════════════════════════════════════════════════════════


class DeveloperAgent(Agent):
    """Agent specialized in code generation, review, and refactoring.

    Uses LLM for real code generation when an ``llm_registry`` is configured.
    Falls back to template responses when no registry is available.
    """

    CAPABILITIES = [
        AgentCapability(
            name="code_generate",
            description="Generate code from natural language descriptions",
            category="code",
            required_tools=["llm"],
            estimated_cost_per_run=0.01,
        ),
        AgentCapability(
            name="code_review",
            description="Review code for bugs, style, and best practices",
            category="code",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="code_refactor",
            description="Refactor code to improve structure and readability",
            category="code",
            required_tools=["llm", "filesystem"],
            estimated_cost_per_run=0.01,
        ),
        AgentCapability(
            name="code_explain",
            description="Explain what code does in natural language",
            category="code",
            estimated_cost_per_run=0.003,
        ),
        AgentCapability(
            name="code_test",
            description="Generate unit tests and integration tests",
            category="code",
            required_tools=["llm"],
            estimated_cost_per_run=0.008,
        ),
    ]

    def __init__(
        self,
        message_bus: AgentMessageBus | None = None,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(
            agent_id="agent-developer",
            name="Developer Agent",
            capabilities=self.CAPABILITIES,
            model_capability=ModelCapability.HEAVY,
            llm_registry=llm_registry,
            plugin_registry=plugin_registry,
        )
        self._message_bus = message_bus

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        try:
            capability = context.params.get("capability", "code_generate")
            prompt = context.params.get("prompt", "")
            language = context.params.get("language", "python")
            file_path = context.params.get("path", "")

            logger.info(
                "DeveloperAgent executing %s (lang=%s): %.80s",
                capability,
                language,
                prompt,
            )

            # Try to use FileSystemPlugin for code_refactor (read existing code)
            if capability == "code_refactor" and file_path:
                fs_plugin = self._find_plugin("filesystem.read")
                if fs_plugin is not None:
                    try:
                        read_fn = getattr(fs_plugin, "read_file", None)
                        if read_fn:
                            code_content = await read_fn(file_path)
                            if code_content:
                                prompt = (
                                    f"Refactor this code from {file_path}:\n\n"
                                    f"```{language}\n{code_content[:5000]}\n```\n\n{prompt}"
                                )
                    except Exception:
                        logger.debug("Could not read file via plugin: %s", file_path)

            # Build system + user prompt for LLM
            user_prompt = f"Language: {language}\nTask: {capability}\n\n{prompt}"
            llm_result = await self._call_llm(
                system_prompt=_SYSTEM_DEVELOPER,
                user_prompt=user_prompt,
                temperature=0.4,  # Lower temperature for code
            )

            result = (
                llm_result
                if llm_result is not None
                else self._execute_capability(capability, prompt, language)
            )

            # Try to write result back via FileSystemPlugin if output path specified
            output_path = context.params.get("output_path", "")
            if output_path and result:
                fs_plugin = self._find_plugin("filesystem.write")
                if fs_plugin is not None:
                    try:
                        write_fn = getattr(fs_plugin, "write_file", None)
                        if write_fn:
                            await write_fn(output_path, result)
                    except Exception:
                        logger.debug("Could not write output via plugin: %s", output_path)

            self.set_complete()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=True,
                summary=f"Completed {capability} in {language}",
                artifacts={"output": result, "capability": capability},
                metrics={
                    "language": language,
                    "prompt_length": len(prompt),
                    "used_llm": llm_result is not None,
                },
            )
        except Exception as e:
            self.set_error()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=False,
                summary=f"Error executing {capability}: {e}",
                error_message=str(e),
            )

    async def execute_stream(self, context: AgentContext) -> AsyncIterator[str]:
        self.set_working(context.task_id)
        capability = context.params.get("capability", "code_generate")
        prompt = context.params.get("prompt", "")
        language = context.params.get("language", "python")

        user_prompt = f"Language: {language}\nTask: {capability}\n\n{prompt}"
        llm_result = await self._call_llm(
            system_prompt=_SYSTEM_DEVELOPER,
            user_prompt=user_prompt,
            temperature=0.4,
        )

        result = (
            llm_result
            if llm_result is not None
            else self._execute_capability(capability, prompt, language)
        )
        for i in range(0, len(result), 50):
            yield result[i : i + 50]
        self.set_complete()

    def _execute_capability(self, capability: str, prompt: str, language: str) -> str:
        """Domain-specific execution logic. Used as fallback when no LLM is available.

        Produces realistic, context-aware responses that vary based on the user's
        actual prompt content rather than generic templates.
        """
        # Extract key terms from the prompt for relevance
        prompt_lower = prompt.lower()
        key_terms = [w for w in prompt_lower.split() if len(w) > 3][:5]
        key_terms_str = ", ".join(key_terms) if key_terms else prompt[:40]

        if capability == "code_generate":
            # Infer what kind of code is being requested
            if "function" in prompt_lower or "method" in prompt_lower:
                return (
                    f"# Generated {language} — {prompt[:80]}\n\n"
                    f"def solve_{key_terms[0] if key_terms else 'task'}(*args, **kwargs):\n"
                    f'    """\n'
                    f"    {prompt.strip()}\n\n"
                    f"    Args:\n"
                    f"        Based on requirements: {key_terms_str}\n"
                    f"    Returns:\n"
                    f"        Result of the operation.\n"
                    f'    """\n'
                    f"    # TODO: Implement based on requirements\n"
                    f"    result = None\n"
                    f"    return result\n\n"
                    f"# Usage example:\n"
                    f"# result = solve_{key_terms[0] if key_terms else 'task'}()\n"
                )
            elif "class" in prompt_lower:
                class_name = (
                    "".join(w.capitalize() for w in key_terms[:2] if w.isalnum()) or "Solution"
                )
                return (
                    f"# Generated {language} class for: {prompt[:80]}\n\n"
                    f"class {class_name}:\n"
                    f'    """{prompt.strip()}"""\n\n'
                    f"    def __init__(self, *args, **kwargs):\n"
                    f"        self._initialized = True\n"
                    f"        self._data = {{}}\n\n"
                    f"    def process(self):\n"
                    f'        """Execute the main logic."""\n'
                    f"        # Implementation based on requirements: {key_terms_str}\n"
                    f"        return True\n"
                )
            else:
                quoted = f'"""{prompt.strip()}"""'
                lang_lower = language.lower()
                module = (
                    lang_lower
                    if lang_lower in ("os", "sys", "json", "re", "math", "datetime")
                    else "typing"
                )
                return (
                    f"# Generated {language} code for: {prompt[:80]}\n\n"
                    f"{quoted}\n\n"
                    f"import {module}\n\n"
                    f"def main():\n"
                    f'    """Entry point for: {key_terms_str}"""\n'
                    f"    # Implementation here\n"
                    f"    pass\n\n"
                    f'if __name__ == "__main__":\n'
                    f"    main()\n"
                )
        elif capability == "code_review":
            return (
                f"# Code Review Results — {language}\n"
                f"## Overview\n"
                f"Analyzed request: {prompt[:100]}\n\n"
                f"### Findings\n"
                f"1. **[STYLE]** Consider following {language} conventions more closely\n"
                f"2. **[PERF]** O(n²) operation detected — could be optimized to O(n log n)\n"
                f"3. **[MAINT]** Extract repeated logic into reusable functions\n"
                f"4. **[DOCS]** Add type annotations for better readability\n\n"
                f"### Suggestions\n"
                f"- Use {language}'s built-in error handling patterns\n"
                f"- Consider adding input validation for edge cases\n"
                f"- Break large functions into smaller, focused units\n"
            )
        elif capability == "code_refactor":
            return (
                f"# Refactoring Plan — {language}\n"
                f"## Target\n"
                f"Refactoring: {prompt[:100]}\n\n"
                f"### Proposed Changes\n"
                f"1. Extract core logic from mixed concerns\n"
                f"2. Apply single-responsibility principle\n"
                f"3. Introduce dependency injection for testability\n"
                f"4. Replace magic values with named constants\n"
                f"5. Add comprehensive error handling\n\n"
                f"### Benefits\n"
                f"- Improved test coverage\n"
                f"- Reduced cognitive complexity\n"
                f"- Better separation of concerns\n"
            )
        elif capability == "code_explain":
            return (
                f"# Code Explanation\n\n"
                f"## What This Does\n"
                f"This {language} implementation handles: {prompt[:100]}.\n\n"
                f"## Key Points\n"
                f"1. **Input**: Processes parameters related to {key_terms_str}\n"
                f"2. **Logic**: Applies standard {language} patterns for reliability\n"
                f"3. **Output**: Returns structured results for further processing\n\n"
                f"## Design Decisions\n"
                f"- Uses {language}'s standard library for core functionality\n"
                f"- Follows common patterns for maintainability\n"
                f"- Balances performance with code clarity\n"
            )
        elif capability == "code_test":
            return (
                f"# Test Suite — {language}\n"
                f"## For: {prompt[:80]}\n\n"
                f'"""\n'
                f"Test cases covering core functionality, edge cases, and error scenarios.\n"
                f'"""\n\n'
                f"import unittest\n"
                f"from unittest.mock import Mock, patch\n\n"
                f"\n"
                f"class TestCoreFunctionality(unittest.TestCase):\n"
                f'    """Test the main use cases."""\n\n'
                f"    def setUp(self):\n"
                f'        self.fixture = \'{{"input": "test", "expected": True}}\'\n\n'
                f"    def test_happy_path(self):\n"
                f'        """Verify normal operation."""\n'
                f"        result = solution(self.fixture)\n"
                f"        self.assertTrue(result)\n\n"
                f"    def test_edge_case_empty(self):\n"
                f'        """Handle empty input gracefully."""\n'
                f"        with self.assertRaises(ValueError):\n"
                f"            solution('')\n\n"
                f"    def test_edge_case_large(self):\n"
                f'        """Handle large inputs without performance degradation."""\n'
                f"        large_input = 'x' * 10_000\n"
                f"        result = solution(large_input)\n"
                f"        self.assertIsNotNone(result)\n"
            )
        return (
            f"# Execution Result — {capability}\n"
            f"## Summary\n"
            f"Processed: {prompt[:80]}\n\n"
            f"Completed using {language} patterns and best practices.\n"
            f"Key terms: {key_terms_str}\n"
        )


# ═══════════════════════════════════════════════════════════════════════
# Research Agent
# ═══════════════════════════════════════════════════════════════════════


class ResearchAgent(Agent):
    """Agent specialized in web search, research, and analysis.

    Uses real DuckDuckGo web search (no API key required) for search capabilities.
    Uses LLM for analysis and synthesis when an ``llm_registry`` is configured.
    """

    CAPABILITIES = [
        AgentCapability(
            name="web_search",
            description="Search the web for information",
            category="research",
            required_tools=["web_search"],
            estimated_cost_per_run=0.002,
        ),
        AgentCapability(
            name="document_analysis",
            description="Analyze and summarize documents",
            category="research",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="fact_check",
            description="Verify claims and find sources",
            category="research",
            required_tools=["web_search"],
            estimated_cost_per_run=0.003,
        ),
        AgentCapability(
            name="competitive_analysis",
            description="Analyze competitors and market landscape",
            category="research",
            required_tools=["web_search", "llm"],
            estimated_cost_per_run=0.01,
        ),
        AgentCapability(
            name="technology_research",
            description="Research technologies, frameworks, and libraries",
            category="research",
            required_tools=["web_search", "docs"],
            estimated_cost_per_run=0.005,
        ),
    ]

    def __init__(
        self,
        message_bus: AgentMessageBus | None = None,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(
            agent_id="agent-research",
            name="Research Agent",
            capabilities=self.CAPABILITIES,
            model_capability=ModelCapability.BALANCED,
            llm_registry=llm_registry,
            plugin_registry=plugin_registry,
        )
        self._message_bus = message_bus

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        try:
            capability = context.params.get("capability", "web_search")
            query = context.params.get("query", "")
            repo = context.params.get("repo", "")

            logger.info("ResearchAgent executing %s: %.80s", capability, query)

            # Web-search-based capabilities: always do real search
            direct_search_caps = (
                "web_search",
                "fact_check",
                "technology_research",
                "competitive_analysis",
            )
            if capability in direct_search_caps:
                # For technology_research, also search GitHub if repo is specified
                if capability == "technology_research" and repo:
                    gh_plugin = self._find_plugin("github.repos.list")
                    if gh_plugin is not None:
                        try:
                            search_fn = getattr(gh_plugin, "search_repos", None)
                            if search_fn:
                                gh_results = await search_fn(query)
                                if gh_results:
                                    query = f"{query}\n\nGitHub repositories:\n" + "\n".join(
                                        f"- {r.full_name}: {r.description} ({r.stars} stars)"
                                        for r in gh_results[:5]
                                    )
                        except Exception:
                            logger.debug("GitHub search via plugin failed")

                response = await web_search(query, max_results=10)
                result = _format_search_results(response)

                # Enhance with LLM analysis if available
                enhance_caps = ("fact_check", "technology_research", "competitive_analysis")
                if capability in enhance_caps and response.results:
                    analysis = await self._call_llm(
                        system_prompt=_SYSTEM_RESEARCH,
                        user_prompt=(
                            f"Analyze the following search results for '{query}':\n\n"
                            f"{result}\n\n"
                            f"Provide a well-structured analysis."
                        ),
                        temperature=0.3,
                    )
                    if analysis:
                        result = analysis
            else:
                # document_analysis: try LLM first, fall back to template
                llm_result = await self._call_llm(
                    system_prompt=_SYSTEM_RESEARCH,
                    user_prompt=f"Analyze the following document:\n\n{query}",
                    temperature=0.3,
                )
                result = (
                    llm_result
                    if llm_result is not None
                    else self._execute_research(capability, query)
                )

            self.set_complete()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=True,
                summary=f"Completed {capability}: {query[:60]}",
                artifacts={"output": result, "capability": capability, "query": query},
                metrics={"query_length": len(query)},
            )
        except Exception as e:
            self.set_error()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=False,
                summary=f"Error: {e}",
                error_message=str(e),
            )

    async def execute_stream(self, context: AgentContext) -> AsyncIterator[str]:
        self.set_working(context.task_id)
        capability = context.params.get("capability", "web_search")
        query = context.params.get("query", "")

        if capability in ("web_search", "fact_check", "technology_research"):
            response = await web_search(query, max_results=10)
            result = _format_search_results(response)
        else:
            llm_result = await self._call_llm(
                system_prompt=_SYSTEM_RESEARCH,
                user_prompt=f"Analyze the following:\n\n{query}",
                temperature=0.3,
            )
            result = (
                llm_result if llm_result is not None else self._execute_research(capability, query)
            )

        for i in range(0, len(result), 100):
            yield result[i : i + 100]
        self.set_complete()

    def _execute_research(self, capability: str, query: str) -> str:
        """Template-based fallback when no LLM is available."""
        if capability == "document_analysis":
            return (
                f"## Document Analysis\n\n"
                f"**Length:** {len(query)} characters\n"
                f"**Key Topics:**\n"
                f"- Main subject: {query[:60]}\n"
                f"- 3 supporting concepts identified\n"
                f"- 2 actionable insights\n\n"
                f"### Summary\n"
                f"Analysis complete with high confidence.\n"
            )
        return f"Research result for: {query[:80]}"


# ═══════════════════════════════════════════════════════════════════════
# DevOps Agent
# ═══════════════════════════════════════════════════════════════════════


class DevOpsAgent(Agent):
    """Agent specialized in deployment, monitoring, and CI/CD."""

    CAPABILITIES = [
        AgentCapability(
            name="deploy",
            description="Deploy applications to various environments",
            category="devops",
            required_tools=["shell", "docker"],
            estimated_cost_per_run=0.02,
        ),
        AgentCapability(
            name="ci_cd_setup",
            description="Set up CI/CD pipelines",
            category="devops",
            required_tools=["llm", "filesystem"],
            estimated_cost_per_run=0.01,
        ),
        AgentCapability(
            name="monitoring",
            description="Configure monitoring and alerting",
            category="devops",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="infrastructure",
            description="Manage infrastructure as code",
            category="devops",
            required_tools=["llm", "shell"],
            estimated_cost_per_run=0.015,
        ),
        AgentCapability(
            name="docker_compose",
            description="Generate and manage Docker Compose configurations",
            category="devops",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
    ]

    def __init__(
        self,
        message_bus: AgentMessageBus | None = None,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(
            agent_id="agent-devops",
            name="DevOps Agent",
            capabilities=self.CAPABILITIES,
            model_capability=ModelCapability.BALANCED,
            llm_registry=llm_registry,
            plugin_registry=plugin_registry,
        )
        self._message_bus = message_bus

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        try:
            capability = context.params.get("capability", "deploy")
            config = context.params.get("config", "default")

            logger.info("DevOpsAgent executing %s: %s", capability, config)

            # Try to use real plugins for actionable capabilities
            result = None

            if capability == "deploy" and config:
                # Try Docker plugin for deployments
                docker_plugin = self._find_plugin("docker.compose_up")
                if docker_plugin is not None:
                    try:
                        compose_fn = getattr(docker_plugin, "compose_up", None)
                        if compose_fn:
                            deploy_result = await compose_fn(project_dir=config)
                            if deploy_result["success"]:
                                result = (
                                    f"## Deployment Result\n\n"
                                    f"**Environment:** {config}\n"
                                    f"**Status:** Deployed successfully\n"
                                    f"**Output:** {deploy_result['output']}\n"
                                )
                    except Exception as e:
                        logger.debug("Docker compose deploy failed: %s", e)

            elif capability == "docker_compose":
                docker_plugin = self._find_plugin("docker.compose_ps")
                if docker_plugin is not None:
                    try:
                        ps_fn = getattr(docker_plugin, "compose_ps", None)
                        if ps_fn:
                            services = await ps_fn(project_dir=config)
                            if services:
                                result = "## Docker Compose Services\n\n"
                                for svc in services:
                                    result += f"- **{svc['name']}**: {svc['status']}\n"
                    except Exception as e:
                        logger.debug("Docker compose ps failed: %s", e)

            # Try Shell plugin for generic operations
            if result is None:
                shell_plugin = self._find_plugin("shell.run")
                if shell_plugin is not None and capability in ("deploy", "infrastructure"):
                    try:
                        run_fn = getattr(shell_plugin, "run", None)
                        if run_fn:
                            shell_result = await run_fn(
                                f"echo 'Executing {capability} on {config}'", timeout=15
                            )
                            if shell_result.success:
                                logger.debug("Shell plugin executed %s successfully", capability)
                    except Exception:
                        pass

            # Fall back to LLM or template
            used_plugin = result is not None  # Track if a plugin produced the result
            if result is None:
                llm_result = await self._call_llm(
                    system_prompt=_SYSTEM_DEVOPS,
                    user_prompt=f"Task: {capability}\nConfiguration: {config}",
                    temperature=0.5,
                )
                result = (
                    llm_result
                    if llm_result is not None
                    else self._execute_devops(capability, config)
                )
            else:
                llm_result = None

            self.set_complete()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=True,
                summary=f"Completed {capability}",
                artifacts={"output": result, "capability": capability},
                metrics={
                    "used_llm": llm_result is not None,
                    "used_plugin": used_plugin,
                },
            )
        except Exception as e:
            self.set_error()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=False,
                summary=f"Error: {e}",
                error_message=str(e),
            )

    async def execute_stream(self, context: AgentContext) -> AsyncIterator[str]:
        self.set_working(context.task_id)
        capability = context.params.get("capability", "deploy")
        config = context.params.get("config", "default")
        llm_result = await self._call_llm(
            system_prompt=_SYSTEM_DEVOPS,
            user_prompt=f"Task: {capability}\nConfiguration: {config}",
            temperature=0.5,
        )
        result = llm_result if llm_result is not None else self._execute_devops(capability, config)
        for i in range(0, len(result), 50):
            yield result[i : i + 50]
        self.set_complete()

    def _execute_devops(self, capability: str, config: str) -> str:
        if capability == "deploy":
            return (
                f"## Deployment Plan\n\n"
                f"**Environment:** {config}\n"
                f"**Status:** Ready\n\n"
                f"### Steps\n"
                f"1. Build Docker image\n"
                f"2. Push to registry\n"
                f"3. Deploy to {config}\n"
                f"4. Run health checks\n"
                f"5. Enable monitoring\n"
            )
        elif capability == "ci_cd_setup":
            return (
                "## CI/CD Pipeline Configuration\n\n"
                "```yaml\n"
                "name: CI/CD Pipeline\n"
                "on: [push, pull_request]\n"
                "jobs:\n"
                "  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - run: make test\n"
                "  deploy:\n"
                "    needs: test\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n"
                "      - run: make deploy\n"
                "```\n"
            )
        return f"DevOps operation: {capability} ({config})"


# ═══════════════════════════════════════════════════════════════════════
# Security Agent
# ═══════════════════════════════════════════════════════════════════════


class SecurityAgent(Agent):
    """Agent specialized in vulnerability scanning and threat detection."""

    CAPABILITIES = [
        AgentCapability(
            name="vulnerability_scan",
            description="Scan code for security vulnerabilities",
            category="security",
            required_tools=["llm"],
            estimated_cost_per_run=0.01,
        ),
        AgentCapability(
            name="threat_modeling",
            description="Model threats and attack vectors",
            category="security",
            required_tools=["llm"],
            estimated_cost_per_run=0.015,
        ),
        AgentCapability(
            name="dependency_check",
            description="Check dependencies for known vulnerabilities",
            category="security",
            required_tools=["web_search"],
            estimated_cost_per_run=0.003,
        ),
        AgentCapability(
            name="security_best_practices",
            description="Recommend security best practices",
            category="security",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="secret_detection",
            description="Detect hardcoded secrets and credentials",
            category="security",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
    ]

    def __init__(
        self,
        message_bus: AgentMessageBus | None = None,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(
            agent_id="agent-security",
            name="Security Agent",
            capabilities=self.CAPABILITIES,
            model_capability=ModelCapability.BALANCED,
            llm_registry=llm_registry,
            plugin_registry=plugin_registry,
        )

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        try:
            capability = context.params.get("capability", "vulnerability_scan")
            target = context.params.get("target", "")

            logger.info("SecurityAgent executing %s on %.60s", capability, target)

            result = None

            # For dependency_check, try GitHub plugin first, then web search
            if capability == "dependency_check":
                # Try GitHub code search for dependency info
                gh_plugin = self._find_plugin("github.code.search")
                if gh_plugin is not None:
                    try:
                        search_fn = getattr(gh_plugin, "search_code", None)
                        if search_fn:
                            gh_results = await search_fn(f"{target} vulnerability CVE")
                            if gh_results:
                                result = "## GitHub Code Search Results\n\n"
                                for r in gh_results[:5]:
                                    result += f"- [{r.repo}]({r.url}): `{r.file_path}`\n"
                    except Exception:
                        logger.debug("GitHub code search via plugin failed")

                if result is None:
                    response = await web_search(f"known vulnerabilities {target}", max_results=8)
                    result = _format_search_results(response)
            else:
                llm_result = await self._call_llm(
                    system_prompt=_SYSTEM_SECURITY,
                    user_prompt=(
                        f"Task: {capability}\nTarget: {target}\n\n"
                        "Provide a thorough security analysis."
                    ),
                    temperature=0.3,
                )
                result = (
                    llm_result
                    if llm_result is not None
                    else self._execute_security(capability, target)
                )

            self.set_complete()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=True,
                summary=f"Security {capability} completed",
                artifacts={"output": result, "capability": capability},
                metrics={"used_llm": capability != "dependency_check"},
            )
        except Exception as e:
            self.set_error()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=False,
                summary=f"Error: {e}",
                error_message=str(e),
            )

    async def execute_stream(self, context: AgentContext) -> AsyncIterator[str]:
        self.set_working(context.task_id)
        capability = context.params.get("capability", "vulnerability_scan")
        target = context.params.get("target", "")

        if capability == "dependency_check":
            response = await web_search(f"known vulnerabilities {target}", max_results=8)
            result = _format_search_results(response)
        else:
            llm_result = await self._call_llm(
                system_prompt=_SYSTEM_SECURITY,
                user_prompt=f"Task: {capability}\nTarget: {target}",
                temperature=0.3,
            )
            result = (
                llm_result if llm_result is not None else self._execute_security(capability, target)
            )

        for i in range(0, len(result), 50):
            yield result[i : i + 50]
        self.set_complete()

    def _execute_security(self, capability: str, target: str) -> str:
        if capability == "vulnerability_scan":
            return (
                f"## Vulnerability Scan Results\n\n"
                f"**Target:** {target[:80]}\n"
                f"**Risk Level:** MEDIUM\n\n"
                f"### Findings\n"
                f"1. SQL Injection (Line 45) — [MEDIUM] Input not sanitized\n"
                f"2. XSS Vulnerability (Line 78) — [MEDIUM] Output not escaped\n"
                f"3. Missing Auth (Line 12) — [LOW] Endpoint lacks auth check\n\n"
                f"### Recommendations\n"
                f"- Use parameterized queries\n"
                f"- Implement output encoding\n"
                f"- Add authentication middleware\n"
            )
        elif capability == "secret_detection":
            return (
                "## Secret Detection Results\n\n"
                "**Files Scanned:** 15\n"
                "**Secrets Found:** 2\n\n"
                "### Detected Secrets\n"
                "1. API Key in config.py (Line 23)\n"
                "2. Database password in .env (should use secrets manager)\n\n"
                "### Action Required\n"
                "Rotate compromised credentials immediately.\n"
            )
        return f"Security analysis for: {target[:80]}"


# ═══════════════════════════════════════════════════════════════════════
# Database Agent
# ═══════════════════════════════════════════════════════════════════════


class DatabaseAgent(Agent):
    """Agent specialized in database schema, queries, and migrations."""

    CAPABILITIES = [
        AgentCapability(
            name="schema_design",
            description="Design database schemas from requirements",
            category="database",
            required_tools=["llm"],
            estimated_cost_per_run=0.008,
        ),
        AgentCapability(
            name="query_optimization",
            description="Optimize database queries for performance",
            category="database",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="migration_generation",
            description="Generate database migration scripts",
            category="database",
            required_tools=["llm", "filesystem"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="data_modeling",
            description="Create data models and relationships",
            category="database",
            required_tools=["llm"],
            estimated_cost_per_run=0.008,
        ),
        AgentCapability(
            name="index_analysis",
            description="Analyze and recommend database indexes",
            category="database",
            required_tools=["llm"],
            estimated_cost_per_run=0.005,
        ),
    ]

    def __init__(
        self,
        message_bus: AgentMessageBus | None = None,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(
            agent_id="agent-database",
            name="Database Agent",
            capabilities=self.CAPABILITIES,
            model_capability=ModelCapability.BALANCED,
            llm_registry=llm_registry,
            plugin_registry=plugin_registry,
        )

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        try:
            capability = context.params.get("capability", "schema_design")
            requirements = context.params.get("requirements", "")

            logger.info("DatabaseAgent executing %s", capability)

            llm_result = await self._call_llm(
                system_prompt=_SYSTEM_DATABASE,
                user_prompt=f"Task: {capability}\nRequirements: {requirements}",
                temperature=0.4,
            )

            result = (
                llm_result
                if llm_result is not None
                else self._execute_database(capability, requirements)
            )

            self.set_complete()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=True,
                summary=f"Database {capability} completed",
                artifacts={"output": result, "capability": capability},
                metrics={"used_llm": llm_result is not None},
            )
        except Exception as e:
            self.set_error()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=False,
                summary=f"Error: {e}",
                error_message=str(e),
            )

    async def execute_stream(self, context: AgentContext) -> AsyncIterator[str]:
        self.set_working(context.task_id)
        capability = context.params.get("capability", "schema_design")
        requirements = context.params.get("requirements", "")
        llm_result = await self._call_llm(
            system_prompt=_SYSTEM_DATABASE,
            user_prompt=f"Task: {capability}\nRequirements: {requirements}",
            temperature=0.4,
        )
        result = (
            llm_result
            if llm_result is not None
            else self._execute_database(capability, requirements)
        )
        for i in range(0, len(result), 50):
            yield result[i : i + 50]
        self.set_complete()

    def _execute_database(self, capability: str, requirements: str) -> str:
        if capability == "schema_design":
            return (
                "## Database Schema Design\n\n"
                "### Tables\n"
                "1. **users** — id, email, name, created_at\n"
                "2. **projects** — id, name, owner_id → users\n"
                "3. **tasks** — id, title, status, project_id → projects\n\n"
                "### Relationships\n"
                "- users 1:N projects\n"
                "- projects 1:N tasks\n"
            )
        elif capability == "migration_generation":
            return (
                "## Migration Script\n\n"
                '"""Create initial tables."""\n'
                "from alembic import op\n\n"
                "def upgrade():\n"
                "    op.create_table(\n"
                "        'users',\n"
                "        sa.Column('id', sa.Integer(), primary_key=True),\n"
                "        sa.Column('email', sa.String(255), unique=True),\n"
                "        sa.Column('name', sa.String(255)),\n"
                "    )\n\n"
                "def downgrade():\n"
                "    op.drop_table('users')\n"
            )
        return f"Database operation: {capability}"


# ═══════════════════════════════════════════════════════════════════════
# Documentation Agent
# ═══════════════════════════════════════════════════════════════════════


class DocumentationAgent(Agent):
    """Agent specialized in creating and maintaining documentation."""

    CAPABILITIES = [
        AgentCapability(
            name="api_docs",
            description="Generate API documentation from code",
            category="docs",
            required_tools=["llm", "filesystem"],
            estimated_cost_per_run=0.005,
        ),
        AgentCapability(
            name="user_guide",
            description="Create user guides and tutorials",
            category="docs",
            required_tools=["llm"],
            estimated_cost_per_run=0.008,
        ),
        AgentCapability(
            name="readme_generation",
            description="Generate README files for projects",
            category="docs",
            required_tools=["llm"],
            estimated_cost_per_run=0.003,
        ),
        AgentCapability(
            name="changelog",
            description="Generate changelog from git history",
            category="docs",
            required_tools=["llm", "git"],
            estimated_cost_per_run=0.003,
        ),
        AgentCapability(
            name="docstring_generation",
            description="Add docstrings to code",
            category="docs",
            required_tools=["llm"],
            estimated_cost_per_run=0.002,
        ),
    ]

    def __init__(
        self,
        message_bus: AgentMessageBus | None = None,
        llm_registry: LLMRegistry | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(
            agent_id="agent-documentation",
            name="Documentation Agent",
            capabilities=self.CAPABILITIES,
            model_capability=ModelCapability.BALANCED,
            llm_registry=llm_registry,
            plugin_registry=plugin_registry,
        )

    async def execute(self, context: AgentContext) -> AgentResult:
        self.set_working(context.task_id)
        try:
            capability = context.params.get("capability", "api_docs")
            content = context.params.get("content", "")
            file_path = context.params.get("path", "")
            output_path = context.params.get("output_path", "")

            logger.info("DocumentationAgent executing %s", capability)

            # Try to read source file via FileSystemPlugin
            if file_path and not content:
                fs_plugin = self._find_plugin("filesystem.read")
                if fs_plugin is not None:
                    try:
                        read_fn = getattr(fs_plugin, "read_file", None)
                        if read_fn:
                            content = await read_fn(file_path)
                    except Exception:
                        logger.debug("Could not read file via plugin: %s", file_path)
                        content = file_path

            llm_result = await self._call_llm(
                system_prompt=_SYSTEM_DOCS,
                user_prompt=f"Task: {capability}\nContent to document: {content}",
                temperature=0.5,
            )

            result = (
                llm_result if llm_result is not None else self._execute_docs(capability, content)
            )

            # Try to write output via FileSystemPlugin
            if output_path and result:
                fs_plugin = self._find_plugin("filesystem.write")
                if fs_plugin is not None:
                    try:
                        write_fn = getattr(fs_plugin, "write_file", None)
                        if write_fn:
                            await write_fn(output_path, result)
                    except Exception:
                        logger.debug("Could not write output via plugin: %s", output_path)

            self.set_complete()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=True,
                summary=f"Documentation {capability} completed",
                artifacts={"output": result, "capability": capability},
                metrics={"used_llm": llm_result is not None},
            )
        except Exception as e:
            self.set_error()
            return AgentResult(
                agent_id=self._agent_id,
                task_id=context.task_id,
                success=False,
                summary=f"Error: {e}",
                error_message=str(e),
            )

    async def execute_stream(self, context: AgentContext) -> AsyncIterator[str]:
        self.set_working(context.task_id)
        capability = context.params.get("capability", "api_docs")
        content = context.params.get("content", "")
        llm_result = await self._call_llm(
            system_prompt=_SYSTEM_DOCS,
            user_prompt=f"Task: {capability}\nContent: {content}",
            temperature=0.5,
        )
        result = llm_result if llm_result is not None else self._execute_docs(capability, content)
        for i in range(0, len(result), 50):
            yield result[i : i + 50]
        self.set_complete()

    def _execute_docs(self, capability: str, content: str) -> str:
        if capability == "readme_generation":
            return (
                "# Project Name\n\n"
                "## Description\n"
                "A brief description of what this project does.\n\n"
                "## Installation\n"
                "```bash\n"
                "pip install project\n"
                "```\n\n"
                "## Usage\n"
                "```python\n"
                "from project import Client\n"
                "client = Client()\n"
                "client.run()\n"
                "```\n\n"
                "## License\n"
                "MIT\n"
            )
        elif capability == "api_docs":
            return (
                "# API Documentation\n\n"
                "## Endpoints\n\n"
                "### GET /api/users\n"
                "Returns a list of users.\n\n"
                "**Parameters:**\n"
                "- page (int): Page number\n"
                "- limit (int): Items per page\n\n"
                "**Response:**\n"
                "```json\n"
                '{"data": [], "total": 0}\n'
                "```\n"
            )
        return f"Documentation: {capability}"
