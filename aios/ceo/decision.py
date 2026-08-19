"""Decision Engine — multi-option analysis, risk assessment, and recommendations.

Supports both:
- **LLM-powered analysis** when an ``LLMRegistry`` is configured (richer, context-aware)
- **Heuristic fallback** when no LLM is available (fast, rule-based)

The engine follows a multi-tier approach:
1. Level detection (rule-based)
2. Option generation (LLM -> heuristic)
3. Scoring & ranking (LLM -> heuristic)
4. Risk assessment (LLM -> heuristic)
5. Final recommendation with confidence
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from aios.llm.base import CompletionRequest, Message, ModelCapability
from aios.llm.registry import LLMRegistry

logger = logging.getLogger(__name__)


# -- Decision System Prompts ------------------------------------------------

_SYSTEM_OPTIONS = (
    "You are an expert strategic analyst. Given a decision context, generate "
    "2-4 distinct, realistic options. Each option must have a name, brief description, "
    "pros (2-3 benefits), cons (2-3 drawbacks), estimated effort (low/medium/high), "
    "and risk level (low/medium/high). "
    "Return ONLY valid JSON as a list of objects with keys: "
    "name, description, pros, cons, estimated_effort, risk_level. "
    "Be practical and specific to the context."
)

_SYSTEM_SCORE = (
    "You are an expert decision analyst. Given a set of options and a decision context, "
    "score each option on a scale of 0.0 to 1.0 based on: "
    "1) Suitability to the context, 2) Risk/reward balance, "
    "3) Implementation feasibility, 4) Long-term value. "
    "Return ONLY valid JSON as a list of objects with keys: "
    "name, score (float), reasoning (string explaining the score). "
    "Be objective and thorough."
)

_SYSTEM_RISKS = (
    "You are an expert risk analyst. Given a decision context and the top options, "
    "identify 2-4 concrete risks. For each risk provide: the risk description, "
    "its severity (low/medium/high), and a mitigation strategy. "
    "Return ONLY valid JSON as a list of objects with keys: "
    "risk, severity, mitigation. Be specific and actionable."
)


class DecisionLevel(StrEnum):
    """Complexity levels for decisions."""

    TRIVIAL = "trivial"  # L0 - auto-decide
    SIMPLE = "simple"  # L1 - rule-based, inform after
    MODERATE = "moderate"  # L2 - heuristic, approve before
    COMPLEX = "complex"  # L3 - multi-factor, present alternatives
    STRATEGIC = "strategic"  # L4 - deep analysis, human decides


@dataclass
class DecisionOption:
    """A single option being evaluated."""

    name: str
    description: str
    pros: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    estimated_effort: str = "medium"
    risk_level: str = "low"
    score: float = 0.0
    reasoning: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DecisionRequest:
    """Input to the Decision Engine."""

    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    context: str = ""
    options: list[DecisionOption] = field(default_factory=list)
    constraints: dict[str, Any] = field(default_factory=dict)
    preferences: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class DecisionResult:
    """Output from the Decision Engine."""

    request_id: str = ""
    recommendation: str = ""
    selected_option: str = ""
    confidence: float = 0.0
    analysis: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    risk_details: list[dict[str, str]] = field(default_factory=list)
    alternatives: list[DecisionOption] = field(default_factory=list)
    decision_level: DecisionLevel = DecisionLevel.SIMPLE
    requires_human_approval: bool = False
    used_llm: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class DecisionEngine:
    """The Decision Engine provides multi-option analysis and recommendations.

    Uses LLM-powered analysis when an ``LLMRegistry`` is configured, falling
    back to deterministic heuristics for speed when no LLM is available.

    Invoked by the AI CEO when complex decisions require evaluating
    multiple alternatives with risk assessment.
    """

    def __init__(
        self,
        llm_registry: LLMRegistry | None = None,
    ) -> None:
        self._llm_registry = llm_registry
        self._history: list[DecisionResult] = []

    # -- Public API -----------------------------------------------------------

    async def analyze(self, request: DecisionRequest) -> DecisionResult:
        """Analyze a decision request and produce a recommendation.

        Uses LLM-powered analysis when available, otherwise falls back
        to deterministic heuristic methods.

        Args:
            request: The decision request with context and optional options.

        Returns:
            A DecisionResult with recommendation, analysis, and risks.
        """
        level = self._determine_level(request)
        used_llm = self._llm_registry is not None

        # Generate or use provided options
        options: list[DecisionOption] = []
        if request.options:
            options = request.options
        elif used_llm:
            options = await self._llm_generate_options(request)
        else:
            options = self._generate_options(request)

        # Score and rank options
        if used_llm:
            scored_options = await self._llm_score_options(options, request)
        else:
            scored_options = self._score_options(options, request)

        ranked = sorted(scored_options, key=lambda o: o.score, reverse=True)

        # Generate analysis and assess risks
        if used_llm:
            analysis = await self._llm_generate_analysis(ranked, request)
            risks, risk_details = await self._llm_assess_risks(ranked, request)
        else:
            analysis = self._generate_analysis(ranked, request)
            risks = self._assess_risks(ranked, request)
            risk_details = []

        result = DecisionResult(
            request_id=request.request_id,
            recommendation=ranked[0].name if ranked else "No viable options",
            selected_option=ranked[0].name if ranked else "",
            confidence=self._calculate_confidence(ranked, level),
            analysis=analysis,
            risks=risks,
            risk_details=risk_details,
            alternatives=ranked,
            decision_level=level,
            requires_human_approval=level in (DecisionLevel.COMPLEX, DecisionLevel.STRATEGIC),
            used_llm=used_llm,
        )
        self._history.append(result)
        logger.info(
            "Decision %s: selected '%s' (confidence=%.2f, level=%s, llm=%s)",
            request.request_id,
            result.selected_option,
            result.confidence,
            level.value,
            used_llm,
        )
        return result

    def get_history(self, limit: int = 10) -> list[DecisionResult]:
        """Get recent decision history."""
        return self._history[-limit:]

    def clear_history(self) -> None:
        """Clear decision history."""
        self._history.clear()

    # -- LLM Helper ----------------------------------------------------------

    async def _call_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        capability: str = ModelCapability.LIGHT,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> str | None:
        """Call the LLM with system and user prompts.

        Model selection is **capability-based** (ADR-008): the decision
        engine requests a capability tag (default ``capability-light``)
        which is resolved to a concrete model by the chosen provider at
        runtime — no concrete model is referenced here.

        Uses the configured LLM registry. If no registry is available,
        returns None so the caller can fall back to heuristic logic.

        Args:
            system_prompt: System-level instruction for the model.
            user_prompt: The user's request / context.
            capability: Capability tag for model selection (ADR-008).
            temperature: Sampling temperature (low for structured output).
            max_tokens: Maximum tokens in response.

        Returns:
            The generated text, or None if no LLM is available.
        """
        if self._llm_registry is None:
            return None

        try:
            request = CompletionRequest(
                messages=[
                    Message(role="system", content=system_prompt),
                    Message(role="user", content=user_prompt),
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            response = await self._llm_registry.complete_for_capability(capability, request)
            return response.content
        except Exception as e:
            logger.warning("LLM decision call failed: %s - falling back to heuristic", e)
            return None

    def _parse_json_list(self, text: str) -> list[dict[str, Any]] | None:
        """Parse a JSON list from LLM output, handling common formatting issues.

        Args:
            text: Raw LLM output that should contain a JSON list.

        Returns:
            Parsed list of dicts, or None if parsing fails.
        """
        if not text:
            return None

        # Try direct parse first
        try:
            result = json.loads(text)
            if isinstance(result, list):
                return result
            return None
        except json.JSONDecodeError:
            pass

        # Try to extract JSON array from markdown code blocks
        match = re.search(r"```(?:json)?\s*(\[[\s\S]*?\])\s*```", text)
        if match:
            try:
                result = json.loads(match.group(1))
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                pass

        # Try to find the first [ ... ] in the text
        match = re.search(r"(\[[\s\S]*?\])", text)
        if match:
            try:
                result = json.loads(match.group(1))
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                pass

        return None

    # -- LLM-Powered Methods -------------------------------------------------

    async def _llm_generate_options(
        self,
        request: DecisionRequest,
    ) -> list[DecisionOption]:
        """Use LLM to generate context-aware decision options.

        Falls back to heuristic generation on failure.

        Args:
            request: The decision request.

        Returns:
            A list of DecisionOption instances.
        """
        # Build context with constraints and preferences
        context_parts = [f"Decision needed: {request.context}"]
        if request.constraints:
            context_parts.append(f"Constraints: {request.constraints}")
        if request.preferences:
            context_parts.append(f"Preferences: {request.preferences}")

        user_prompt = "\n".join(context_parts)
        result = await self._call_llm(
            system_prompt=_SYSTEM_OPTIONS,
            user_prompt=user_prompt,
            temperature=0.4,
        )

        parsed = self._parse_json_list(result) if result else None
        if parsed:
            options: list[DecisionOption] = []
            for item in parsed:
                options.append(
                    DecisionOption(
                        name=item.get("name", f"Option {len(options) + 1}"),
                        description=item.get("description", ""),
                        pros=item.get("pros", []),
                        cons=item.get("cons", []),
                        estimated_effort=item.get("estimated_effort", "medium"),
                        risk_level=item.get("risk_level", "low"),
                        score=0.5,
                    )
                )
            if options:
                logger.info(
                    "LLM generated %d options for decision '%s'",
                    len(options),
                    request.request_id[:8],
                )
                return options

        logger.info("LLM option generation failed - using heuristic fallback")
        return self._generate_options(request)

    async def _llm_score_options(
        self,
        options: list[DecisionOption],
        request: DecisionRequest,
    ) -> list[DecisionOption]:
        """Use LLM to score options with detailed reasoning.

        Falls back to heuristic scoring on failure.

        Args:
            options: The options to score.
            request: The original decision request.

        Returns:
            Scored options with reasoning.
        """
        options_text = json.dumps(
            [
                {
                    "name": o.name,
                    "description": o.description,
                    "pros": o.pros,
                    "cons": o.cons,
                    "effort": o.estimated_effort,
                    "risk": o.risk_level,
                }
                for o in options
            ],
            indent=2,
        )

        user_prompt = (
            f"Decision context: {request.context}\n\n"
            f"Options to evaluate:\n{options_text}\n\n"
            f"Constraints: {request.constraints or 'None'}\n"
            f"Preferences: {request.preferences or 'None'}\n"
        )

        result = await self._call_llm(
            system_prompt=_SYSTEM_SCORE,
            user_prompt=user_prompt,
            temperature=0.2,
        )

        parsed = self._parse_json_list(result) if result else None
        if parsed:
            # Build a lookup from the LLM response
            score_map: dict[str, tuple[float, str]] = {}
            for item in parsed:
                name = item.get("name", "")
                score = float(item.get("score", 0.5))
                reasoning = item.get("reasoning", "")
                score_map[name.lower()] = (max(0.0, min(1.0, score)), reasoning)

            for option in options:
                key = option.name.lower()
                if key in score_map:
                    option.score = score_map[key][0]
                    option.reasoning = score_map[key][1]
                else:
                    # Keep existing score if LLM didn't evaluate this option
                    option.reasoning = "No LLM score available"

            logger.info(
                "LLM scored %d options for decision '%s'",
                len(options),
                request.request_id[:8],
            )
            return options

        logger.info("LLM scoring failed - using heuristic fallback")
        return self._score_options(options, request)

    async def _llm_assess_risks(
        self,
        ranked: list[DecisionOption],
        request: DecisionRequest,
    ) -> tuple[list[str], list[dict[str, str]]]:
        """Use LLM to assess risks with detailed mitigations.

        Falls back to heuristic risk assessment on failure.

        Args:
            ranked: Ranked list of options (top-first).
            request: The original decision request.

        Returns:
            A tuple of (risk_list, risk_details).
        """
        top_options = ranked[:3]
        options_text = json.dumps(
            [
                {
                    "name": o.name,
                    "description": o.description,
                    "score": o.score,
                }
                for o in top_options
            ],
            indent=2,
        )

        user_prompt = (
            f"Decision context: {request.context}\n\n"
            f"Top options:\n{options_text}\n\n"
            f"Identify concrete risks, their severity, and mitigation strategies."
        )

        result = await self._call_llm(
            system_prompt=_SYSTEM_RISKS,
            user_prompt=user_prompt,
            temperature=0.3,
        )

        parsed = self._parse_json_list(result) if result else None
        if parsed:
            risk_details: list[dict[str, str]] = []
            risk_list: list[str] = []
            for item in parsed:
                risk = item.get("risk", "")
                severity = item.get("severity", "medium")
                mitigation = item.get("mitigation", "")
                risk_details.append(
                    {
                        "risk": risk,
                        "severity": severity,
                        "mitigation": mitigation,
                    }
                )
                risk_list.append(f"[{severity.upper()}] {risk}")
                if mitigation:
                    risk_list.append(f"  Mitigation: {mitigation}")

            if risk_list:
                logger.info(
                    "LLM identified %d risks for decision '%s'",
                    len(risk_details),
                    request.request_id[:8],
                )
                return risk_list, risk_details

        logger.info("LLM risk assessment failed - using heuristic fallback")
        heuristic_risks = self._assess_risks(ranked, request)
        return heuristic_risks, []

    async def _llm_generate_analysis(
        self,
        ranked: list[DecisionOption],
        request: DecisionRequest,
    ) -> list[str]:
        """Use LLM to generate detailed analysis text.

        Falls back to heuristic analysis on failure.

        Args:
            ranked: Ranked list of options.
            request: The original decision request.

        Returns:
            List of analysis lines.
        """
        options_text = json.dumps(
            [
                {
                    "name": o.name,
                    "description": o.description,
                    "score": round(o.score, 2),
                    "reasoning": o.reasoning,
                }
                for o in ranked[:3]
            ],
            indent=2,
        )

        user_prompt = (
            f"Decision context: {request.context}\n\n"
            f"Ranked options:\n{options_text}\n\n"
            f"Provide a concise analysis explaining the ranking, "
            f"key trade-offs, and why the top option is recommended."
        )

        result = await self._call_llm(
            system_prompt=(
                "You are an expert decision analyst. Provide a clear, concise "
                "analysis of the decision options. Focus on key trade-offs, "
                "risks, and the rationale for the recommended choice. "
                "Be specific and actionable."
            ),
            user_prompt=user_prompt,
            temperature=0.3,
        )

        if result and len(result) > 20:
            # Split into lines for the analysis list
            analysis = [line.strip() for line in result.strip().split("\n") if line.strip()]
            # Truncate very long lines
            analysis = [line[:200] if len(line) > 200 else line for line in analysis]
            analysis.insert(0, f"--- LLM Analysis for: {request.context[:80]} ---")
            logger.info(
                "LLM generated analysis for decision '%s' (%d lines)",
                request.request_id[:8],
                len(analysis),
            )
            return analysis

        logger.info("LLM analysis generation failed - using heuristic fallback")
        return self._generate_analysis(ranked, request)

    # -- Heuristic Methods (existing, improved) ------------------------------

    def _determine_level(self, request: DecisionRequest) -> DecisionLevel:
        """Determine decision complexity level using keyword analysis.

        This remains rule-based as it's fast and accurate for level detection.

        Args:
            request: The decision request.

        Returns:
            The appropriate DecisionLevel.
        """
        context = request.context.lower()
        if len(context.split()) < 5 and not request.options:
            return DecisionLevel.TRIVIAL
        if any(kw in context for kw in ["delete", "production", "deploy", "security", "critical"]):
            return DecisionLevel.STRATEGIC
        if len(request.options) > 3 or len(context.split()) > 50:
            return DecisionLevel.COMPLEX
        if request.options:
            return DecisionLevel.MODERATE
        return DecisionLevel.SIMPLE

    def _generate_options(self, request: DecisionRequest) -> list[DecisionOption]:
        """Generate plausible options when none are provided (heuristic).

        Args:
            request: The decision request.

        Returns:
            A list of generic but context-aware options.
        """
        context = request.context
        word_count = len(context.split())

        # Deeper options for more complex contexts
        if word_count > 20:
            return [
                DecisionOption(
                    name="Analyze with detailed investigation",
                    description=(
                        f"Conduct a thorough analysis of: {context[:80]}, "
                        "considering multiple approaches and gathering data"
                    ),
                    pros=[
                        "Comprehensive understanding",
                        "Better informed decision",
                        "Identifies hidden risks",
                    ],
                    cons=[
                        "Time-intensive",
                        "May delay action",
                        "Analysis paralysis risk",
                    ],
                    estimated_effort="high",
                    risk_level="low",
                    score=0.65,
                ),
                DecisionOption(
                    name="Quick decisive action",
                    description=(
                        f"Proceed with the most straightforward approach for: {context[:80]}"
                    ),
                    pros=[
                        "Fast resolution",
                        "Low overhead",
                        "Immediate results",
                    ],
                    cons=[
                        "May miss alternatives",
                        "Higher uncertainty",
                        "Less thorough",
                    ],
                    estimated_effort="low",
                    risk_level="medium",
                    score=0.55,
                ),
                DecisionOption(
                    name="Seek expert consultation",
                    description=(f"Consult domain experts or documentation for: {context[:80]}"),
                    pros=[
                        "Expert insights",
                        "Validated approach",
                        "Reduced blind spots",
                    ],
                    cons=[
                        "Dependency on others",
                        "Scheduling overhead",
                        "Potential bias",
                    ],
                    estimated_effort="medium",
                    risk_level="low",
                    score=0.5,
                ),
            ]

        return [
            DecisionOption(
                name="Proceed with default approach",
                description=f"Execute the standard workflow for: {context[:80]}",
                pros=["Proven approach", "Well-understood", "Low risk"],
                cons=["May not be optimal", "Limited innovation"],
                estimated_effort="medium",
                risk_level="low",
                score=0.7,
            ),
            DecisionOption(
                name="Research alternative approaches",
                description=f"Investigate and compare alternatives for: {context[:80]}",
                pros=["More options", "Better informed decision"],
                cons=["Time-consuming", "Analysis paralysis risk"],
                estimated_effort="medium",
                risk_level="low",
                score=0.5,
            ),
        ]

    def _score_options(
        self,
        options: list[DecisionOption],
        request: DecisionRequest,
    ) -> list[DecisionOption]:
        """Score each option against criteria from the request (heuristic).

        Args:
            options: The options to score.
            request: The original decision request.

        Returns:
            Scored options.
        """
        for option in options:
            score = 0.5  # Base score

            # Adjust for pros vs cons ratio
            pro_count = len(option.pros)
            con_count = len(option.cons)
            total = pro_count + con_count
            if total > 0:
                score += 0.2 * (pro_count / total - 0.5)

            # Adjust for risk level
            risk_map = {"low": 0.1, "medium": 0.0, "high": -0.1}
            score += risk_map.get(option.risk_level, 0.0)

            # Effort adjustment
            effort_map = {"low": 0.05, "medium": 0.0, "high": -0.05}
            score += effort_map.get(option.estimated_effort, 0.0)

            # Preference matching
            if request.preferences:
                for key, value in request.preferences.items():
                    str_key = str(key)
                    if str_key in option.name.lower() or str_key in option.description.lower():
                        score += 0.05

            option.score = max(0.0, min(1.0, score))
        return options

    def _generate_analysis(
        self,
        ranked: list[DecisionOption],
        request: DecisionRequest,
    ) -> list[str]:
        """Generate textual analysis of the options (heuristic).

        Args:
            ranked: Ranked list of options.
            request: The original decision request.

        Returns:
            List of analysis lines.
        """
        analysis = [
            f"Analyzed {len(ranked)} option(s) for: {request.context[:80]}",
        ]
        for i, option in enumerate(ranked[:3]):
            analysis.append(
                f"  {i + 1}. {option.name} (score: {option.score:.2f}) - "
                f"{len(option.pros)} pros, {len(option.cons)} cons"
            )
        return analysis

    def _assess_risks(
        self,
        ranked: list[DecisionOption],
        request: DecisionRequest,
    ) -> list[str]:
        """Identify risks for the top options (heuristic).

        Args:
            ranked: Ranked list of options.
            request: The original decision request.

        Returns:
            List of risk strings (backward compatible format).
        """
        risks: list[str] = []
        if not ranked:
            return risks
        top = ranked[0]
        if top.risk_level == "high":
            risks.append(f"[HIGH] High risk associated with '{top.name}'")
        if top.score < 0.5:
            risks.append(f"[MEDIUM] Low confidence in '{top.name}' - consider alternatives")
        if any(con for con in top.cons if "cost" in con.lower()):
            risks.append("[MEDIUM] Potential cost overruns detected")
        return risks

    def _calculate_confidence(
        self,
        ranked: list[DecisionOption],
        level: DecisionLevel,
    ) -> float:
        """Calculate confidence in the decision.

        Args:
            ranked: Ranked list of options.
            level: The decision complexity level.

        Returns:
            Confidence score between 0.0 and 1.0.
        """
        if not ranked:
            return 0.0
        top_score = ranked[0].score
        runner_up = ranked[1].score if len(ranked) > 1 else 0.0
        margin = top_score - runner_up

        base_confidence = top_score * 0.7 + margin * 0.3
        level_multiplier = {
            DecisionLevel.TRIVIAL: 1.0,
            DecisionLevel.SIMPLE: 0.9,
            DecisionLevel.MODERATE: 0.8,
            DecisionLevel.COMPLEX: 0.7,
            DecisionLevel.STRATEGIC: 0.6,
        }
        return min(1.0, base_confidence * level_multiplier.get(level, 0.8))
