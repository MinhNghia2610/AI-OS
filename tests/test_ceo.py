"""Tests for the AI CEO system (Phase 4)."""

from __future__ import annotations

import pytest

from aios.ceo.decision import DecisionEngine, DecisionLevel, DecisionRequest
from aios.ceo.orchestrator import AICEO
from aios.ceo.planner import Planner, RiskLevel
from aios.memory.knowledge_base import KnowledgeBase
from aios.workflow.base import Task

# ---------------------------------------------------------------------------
# Planner Tests
# ---------------------------------------------------------------------------


class TestPlanner:
    def test_analyze_simple_request(self):
        planner = Planner()
        analysis = planner.analyze_request("Create a Python function to sort a list")
        assert analysis["type"] == "development"
        assert "code_generate" in analysis["required_capabilities"]

    def test_analyze_research_request(self):
        planner = Planner()
        analysis = planner.analyze_request("Research the latest AI frameworks")
        assert analysis["type"] == "research"
        assert "web_search" in analysis["required_capabilities"]

    def test_analyze_deployment_request(self):
        planner = Planner()
        analysis = planner.analyze_request("Deploy the application to production server")
        assert analysis["type"] == "deployment"
        assert "deploy" in analysis["required_capabilities"]

    def test_analyze_security_request(self):
        planner = Planner()
        analysis = planner.analyze_request("Scan the codebase for security vulnerabilities")
        assert analysis["type"] == "security"
        assert "vulnerability_scan" in analysis["required_capabilities"]

    def test_analyze_database_request(self):
        planner = Planner()
        analysis = planner.analyze_request("Design a database schema for a blogging platform")
        assert analysis["type"] == "database"
        assert "schema_design" in analysis["required_capabilities"]

    def test_decompose_simple(self):
        planner = Planner()
        analysis = planner.analyze_request("Create a function")
        plan = planner.decompose(analysis)
        assert len(plan.tasks) >= 1
        assert plan.overview
        assert plan.risk_level in RiskLevel

    def test_decompose_complex(self):
        planner = Planner()
        analysis = planner.analyze_request("Create a web app with database and auth")
        plan = planner.decompose(analysis)
        assert len(plan.tasks) >= 1

    def test_risk_assessment(self):
        planner = Planner()
        analysis = planner.analyze_request("Deploy to production and migrate the database")
        plan = planner.decompose(analysis)
        assert plan.risk_level == RiskLevel.HIGH

    def test_alternatives_generated(self):
        planner = Planner()
        analysis = planner.analyze_request("Create a new feature")
        plan = planner.decompose(analysis)
        assert isinstance(plan.alternatives, list)

    def test_dependencies_computed(self):
        planner = Planner()
        analysis = planner.analyze_request("Build and deploy an application")
        plan = planner.decompose(analysis)
        assert isinstance(plan.dependencies, list)

    # ── Web Enrichment Tests ───────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_enrich_noop_without_knowledge_base(self):
        """enrich_from_web is a no-op when no Knowledge Base is configured."""
        planner = Planner()  # No KB
        await planner.enrich_from_web()  # Should not raise
        assert not planner._enriched

    @pytest.mark.asyncio
    async def test_enrich_from_web_caches_in_knowledge_base(self, planner_with_kb):
        """Web search results are stored in the Knowledge Base with correct keys."""
        planner, kb = planner_with_kb

        # Mock web_search to return synthetic results
        async def mock_web_search(query: str, max_results: int = 5):
            from aios.tools.web_search import SearchResponse, SearchResult

            return SearchResponse(
                query=query,
                results=[
                    SearchResult(
                        title=f"Result for {query}",
                        href="https://example.com",
                        body=(
                            f"This is web content about {query}. "
                            "It contains relevant terminology and phrases."
                        ),
                    )
                ],
                total=1,
                source="mock",
            )

        await planner.enrich_from_web(web_search_fn=mock_web_search)

        # Check that enrichment documents were created in KB
        type_doc = await kb.get_document("planner_type_development")
        assert type_doc is not None
        assert "web content" in type_doc["content"]

        cap_doc = await kb.get_document("planner_capability_code_generate")
        assert cap_doc is not None
        assert "web content" in cap_doc["content"]

    @pytest.mark.asyncio
    async def test_enrich_preserves_existing_cache(self, planner_with_kb):
        """Already-cached entries are not re-fetched from the web."""
        planner, kb = planner_with_kb
        call_count = 0

        # Pre-seed a document
        await kb.index_document(
            key="planner_type_development",
            content="Pre-seeded web content about development",
            title="Web enrichment: development",
        )

        async def mock_web_search(query: str, max_results: int = 5):
            nonlocal call_count
            call_count += 1
            from aios.tools.web_search import SearchResponse, SearchResult

            return SearchResponse(
                query=query,
                results=[
                    SearchResult(
                        title=f"Result for {query}",
                        href="https://example.com",
                        body="Fresh web content",
                    )
                ],
                total=1,
                source="mock",
            )

        await planner.enrich_from_web(web_search_fn=mock_web_search)

        # The pre-seeded 'development' was not re-fetched, but
        # other types/capabilities were fetched
        doc = await kb.get_document("planner_type_development")
        assert doc is not None
        assert "Pre-seeded" in doc["content"]  # Original content preserved
        assert "Fresh" not in doc["content"]

    @pytest.mark.asyncio
    async def test_enriched_embeddings_used_in_matching(self, planner_with_kb):
        """Enriched embeddings improve semantic matching quality."""
        planner, kb = planner_with_kb

        async def mock_web_search(query: str, max_results: int = 5):
            from aios.tools.web_search import SearchResponse, SearchResult

            return SearchResponse(
                query=query,
                results=[
                    SearchResult(
                        title=f"Result for {query}",
                        href="https://example.com",
                        body=(
                            f"{query} is an important concept. "
                            "It involves various aspects and techniques. "
                            "Many professionals work in this area. "
                            "The field continues to evolve and grow."
                        ),
                    )
                ],
                total=1,
                source="mock",
            )

        await planner.enrich_from_web(web_search_fn=mock_web_search)

        # After enrichment, the same keyword-based logic should still work
        analysis = planner.analyze_request("Build a new feature")
        assert analysis["type"] == "development"
        assert "code_generate" in analysis["required_capabilities"]

    @pytest.mark.asyncio
    async def test_enrich_fallback_on_web_search_failure(self):
        """If the web_search function returns errors, enrichment logs and continues."""
        planner = Planner(knowledge_base=KnowledgeBase(db_path=":memory:"))

        # Create a web_search that always fails
        async def failing_web_search(query: str, max_results: int = 5):
            from aios.tools.web_search import SearchResponse

            return SearchResponse(query=query, error="Network error")

        # Should not raise — enrichment gracefully handles failures
        await planner.enrich_from_web(web_search_fn=failing_web_search)

        # Should still work with static descriptions
        analysis = planner.analyze_request("Create a function")
        assert analysis["type"] == "development"

    @pytest.mark.asyncio
    async def test_enrich_does_not_break_existing_behavior(self, planner_with_kb):
        """All existing intent detection still works after enrichment."""
        planner, kb = planner_with_kb

        async def mock_web_search(query: str, max_results: int = 5):
            from aios.tools.web_search import SearchResponse, SearchResult

            return SearchResponse(
                query=query,
                results=[
                    SearchResult(
                        title=f"Result for {query}",
                        href="https://example.com",
                        body="General web content about this topic area.",
                    )
                ],
                total=1,
                source="mock",
            )

        await planner.enrich_from_web(web_search_fn=mock_web_search)

        # All the original detection patterns still hold
        assert (
            planner.analyze_request("Create a Python function to sort a list")["type"]
            == "development"
        )
        assert planner.analyze_request("Research the latest AI frameworks")["type"] == "research"
        assert (
            planner.analyze_request("Deploy the application to production server")["type"]
            == "deployment"
        )
        assert (
            planner.analyze_request("Scan the codebase for security vulnerabilities")["type"]
            == "security"
        )
        assert (
            planner.analyze_request("Design a database schema for a blogging platform")["type"]
            == "database"
        )


# ---------------------------------------------------------------------------
# AgentSelector Tests
# ---------------------------------------------------------------------------


class TestAgentSelector:
    def test_select_for_task(self, ceo):
        task = Task.create(name="Test Task", task_type="test", required_capability="code_generate")
        assignment = ceo._selector.select_for_task(task)
        assert assignment is not None
        assert assignment.capability == "code_generate"

    def test_select_all_for_workflow(self, ceo):
        tasks = [
            Task.create(name="T1", task_type="code", required_capability="code_generate"),
            Task.create(name="T2", task_type="research", required_capability="web_search"),
        ]
        assignments = ceo._selector.select_all_for_workflow(tasks)
        assert len(assignments) == 2

    def test_get_agent_stats(self, ceo):
        stats = ceo._selector.get_agent_stats()
        assert stats["total_agents"] >= 1

    def test_find_alternatives(self, ceo):
        alternatives = ceo._selector.find_alternatives("code_generate")
        assert len(alternatives) >= 1


# ---------------------------------------------------------------------------
# DecisionEngine Tests
# ---------------------------------------------------------------------------


class TestDecisionEngine:
    @pytest.mark.asyncio
    async def test_analyze_trivial(self):
        engine = DecisionEngine()
        request = DecisionRequest(context="Hello")
        result = await engine.analyze(request)
        assert result.decision_level == DecisionLevel.TRIVIAL
        assert result.confidence > 0

    @pytest.mark.asyncio
    async def test_analyze_strategic(self):
        engine = DecisionEngine()
        request = DecisionRequest(
            context="Should we deploy to production and delete the old database?"
        )
        result = await engine.analyze(request)
        assert result.decision_level == DecisionLevel.STRATEGIC

    @pytest.mark.asyncio
    async def test_analyze_with_options(self):
        engine = DecisionEngine()
        from aios.ceo.decision import DecisionOption

        options = [
            DecisionOption(
                name="Option A", description="First option", pros=["Fast"], cons=["Expensive"]
            ),
            DecisionOption(
                name="Option B", description="Second option", pros=["Cheap"], cons=["Slow"]
            ),
        ]
        request = DecisionRequest(context="Choose a deployment strategy", options=options)
        result = await engine.analyze(request)
        assert result.recommendation in ("Option A", "Option B")
        assert result.confidence > 0

    @pytest.mark.asyncio
    async def test_history(self):
        engine = DecisionEngine()
        request = DecisionRequest(context="Test decision")
        await engine.analyze(request)
        assert len(engine.get_history()) == 1
        engine.clear_history()
        assert len(engine.get_history()) == 0


# ---------------------------------------------------------------------------
# AI CEO Integration Tests
# ---------------------------------------------------------------------------


class TestAICEO:
    @pytest.mark.asyncio
    async def test_process_simple_request(self, ceo):
        result = await ceo.process_request("Generate a Python function")
        assert result["success"]
        assert "summary" in result

    @pytest.mark.asyncio
    async def test_process_research_request(self, ceo):
        result = await ceo.process_request("Research AI frameworks")
        assert result["success"]

    @pytest.mark.asyncio
    async def test_process_complex_request(self, ceo):
        result = await ceo.process_request("Create a web app with database and deploy it")
        assert result["success"]

    def test_get_status(self, ceo):
        status = ceo.get_status()
        assert status.current_phase == "idle"

    def test_get_agent_stats(self, ceo):
        stats = ceo.get_agent_stats()
        assert stats["total_agents"] >= 1
        assert "available_agents" in stats

    @pytest.mark.asyncio
    async def test_make_decision(self, ceo):
        result = await ceo.make_decision("Should we use PostgreSQL or MongoDB?")
        assert "recommendation" in result
        assert "confidence" in result

    async def test_analyze_request(self, ceo):
        analysis = await ceo.analyze_request("Deploy to production")
        assert analysis["type"] == "deployment"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ceo():
    return AICEO()


@pytest.fixture
def planner_with_kb():
    """Create a Planner with a fresh in-memory Knowledge Base for testing."""
    kb = KnowledgeBase(db_path=":memory:")
    planner = Planner(knowledge_base=kb)
    return planner, kb
