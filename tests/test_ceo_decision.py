"""Tests for the Decision Engine — option analysis, risk assessment, recommendations."""

from __future__ import annotations

import pytest

from aios.ceo.decision import (
    DecisionEngine,
    DecisionLevel,
    DecisionOption,
    DecisionRequest,
    DecisionResult,
)


class TestDecisionOption:
    """Unit tests for DecisionOption dataclass."""

    def test_default_values(self) -> None:
        opt = DecisionOption(name="Test", description="A test option")
        assert opt.name == "Test"
        assert opt.description == "A test option"
        assert opt.pros == []
        assert opt.cons == []
        assert opt.score == 0.0
        assert opt.risk_level == "low"

    def test_full_initialization(self) -> None:
        opt = DecisionOption(
            name="Deploy",
            description="Deploy to production",
            pros=["Fast", "Reliable"],
            cons=["Risky"],
            estimated_effort="low",
            risk_level="high",
            score=0.85,
            reasoning="Best option",
        )
        assert opt.name == "Deploy"
        assert len(opt.pros) == 2
        assert opt.score == 0.85


class TestDecisionRequest:
    """Unit tests for DecisionRequest dataclass."""

    def test_default_values(self) -> None:
        req = DecisionRequest(context="Test context")
        assert req.context == "Test context"
        assert req.options == []
        assert req.constraints == {}
        assert len(req.request_id) == 16

    def test_with_options(self) -> None:
        options = [DecisionOption(name="A", description="Option A")]
        req = DecisionRequest(context="Test", options=options)
        assert len(req.options) == 1


class TestDecisionResult:
    """Unit tests for DecisionResult dataclass."""

    def test_default_values(self) -> None:
        result = DecisionResult()
        assert result.recommendation == ""
        assert result.confidence == 0.0
        assert result.analysis == []
        assert result.risks == []
        assert result.requires_human_approval is False

    def test_with_values(self) -> None:
        result = DecisionResult(
            recommendation="Option A",
            selected_option="Option A",
            confidence=0.85,
            analysis=["Good choice"],
            decision_level=DecisionLevel.MODERATE,
            requires_human_approval=True,
        )
        assert result.recommendation == "Option A"
        assert result.confidence == 0.85


class TestDecisionEngine:
    """Unit tests for DecisionEngine — heuristic path (no LLM)."""

    @pytest.fixture
    def engine(self) -> DecisionEngine:
        return DecisionEngine(llm_registry=None)

    @pytest.mark.asyncio
    async def test_analyze_with_provided_options(self, engine: DecisionEngine) -> None:
        """Verify analyze returns a result with provided options."""
        options = [
            DecisionOption(
                name="Option A", description="First option", pros=["Good"], cons=["Bad"]
            ),
            DecisionOption(
                name="Option B", description="Second option", pros=["Better"], cons=["Worse"]
            ),
        ]
        request = DecisionRequest(context="Test decision", options=options)

        result = await engine.analyze(request)

        assert isinstance(result, DecisionResult)
        assert result.recommendation in ("Option A", "Option B")
        assert result.confidence > 0
        assert len(result.analysis) > 0
        assert result.decision_level == DecisionLevel.MODERATE

    @pytest.mark.asyncio
    async def test_analyze_without_options(self, engine: DecisionEngine) -> None:
        """Verify engine generates options when none provided."""
        request = DecisionRequest(context="Should we proceed?")

        result = await engine.analyze(request)

        assert isinstance(result, DecisionResult)
        assert result.recommendation
        assert len(result.alternatives) >= 2

    def test_determine_level_trivial(self, engine: DecisionEngine) -> None:
        request = DecisionRequest(context="Yes")
        assert engine._determine_level(request) == DecisionLevel.TRIVIAL

    def test_determine_level_strategic(self, engine: DecisionEngine) -> None:
        request = DecisionRequest(context="Should we deploy to production?")
        assert engine._determine_level(request) == DecisionLevel.STRATEGIC

    def test_determine_level_complex(self, engine: DecisionEngine) -> None:
        options = [DecisionOption(n, d) for n, d in [("A", ""), ("B", ""), ("C", ""), ("D", "")]]
        request = DecisionRequest(context="Complex decision", options=options)
        assert engine._determine_level(request) == DecisionLevel.COMPLEX

    def test_parse_json_list_direct(self, engine: DecisionEngine) -> None:
        result = engine._parse_json_list('[{"name": "A"}, {"name": "B"}]')
        assert result is not None
        assert len(result) == 2

    def test_parse_json_list_from_markdown(self, engine: DecisionEngine) -> None:
        result = engine._parse_json_list('```json\n[{"name": "A"}]\n```')
        assert result is not None
        assert len(result) == 1

    def test_parse_json_list_invalid(self, engine: DecisionEngine) -> None:
        result = engine._parse_json_list("not json")
        assert result is None

    def test_parse_json_list_empty(self, engine: DecisionEngine) -> None:
        result = engine._parse_json_list("")
        assert result is None

    def test_generate_options_short_context(self, engine: DecisionEngine) -> None:
        request = DecisionRequest(context="Simple choice")
        options = engine._generate_options(request)
        assert len(options) == 2
        assert options[0].name == "Proceed with default approach"

    def test_generate_options_long_context(self, engine: DecisionEngine) -> None:
        request = DecisionRequest(context="This is a much longer context with many words " * 5)
        options = engine._generate_options(request)
        assert len(options) >= 3

    def test_score_options(self, engine: DecisionEngine) -> None:
        options = [
            DecisionOption(
                name="A", description="", pros=["P1", "P2"], cons=["C1"], risk_level="low"
            ),
            DecisionOption(
                name="B",
                description="",
                pros=["P1"],
                cons=["C1", "C2", "C3"],
                risk_level="high",
            ),
        ]
        request = DecisionRequest(context="Test")
        scored = engine._score_options(options, request)
        assert scored[0].score > scored[1].score

    def test_assess_risks_high_risk(self, engine: DecisionEngine) -> None:
        ranked = [DecisionOption(name="Risky", description="", risk_level="high", score=0.9)]
        request = DecisionRequest(context="Test")
        risks = engine._assess_risks(ranked, request)
        assert any("[HIGH]" in r for r in risks)

    def test_assess_risks_empty(self, engine: DecisionEngine) -> None:
        risks = engine._assess_risks([], DecisionRequest(context="Test"))
        assert risks == []

    def test_calculate_confidence_no_options(self, engine: DecisionEngine) -> None:
        assert engine._calculate_confidence([], DecisionLevel.TRIVIAL) == 0.0

    def test_calculate_confidence_with_options(self, engine: DecisionEngine) -> None:
        ranked = [
            DecisionOption(name="A", description="", score=0.9),
            DecisionOption(name="B", description="", score=0.3),
        ]
        confidence = engine._calculate_confidence(ranked, DecisionLevel.SIMPLE)
        assert 0 < confidence <= 1.0

    def test_get_history_empty(self, engine: DecisionEngine) -> None:
        assert engine.get_history() == []

    @pytest.mark.asyncio
    async def test_clear_history(self, engine: DecisionEngine) -> None:
        await engine.analyze(DecisionRequest(context="Test"))
        assert len(engine.get_history()) == 1
        engine.clear_history()
        assert engine.get_history() == []
