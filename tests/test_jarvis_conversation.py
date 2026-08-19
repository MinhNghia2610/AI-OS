"""Tests for JARVIS conversation system — memory, multi-turn dialogue, and proactive suggestions."""

from __future__ import annotations

import uuid

import pytest

from aios.jarvis.server import ConversationManager


@pytest.fixture
def conv() -> ConversationManager:
    """Create a fresh ConversationManager with unique session ID for each test.

    Uses a unique session ID to prevent test isolation issues from the
    global _session_memory singleton.
    """
    return ConversationManager(session_id=f"test-{uuid.uuid4().hex[:8]}")


class TestConversationManager:
    """Tests for the ConversationManager class."""

    def test_init(self, conv):
        """Verify initialization."""
        assert conv.session_id.startswith("test-")
        assert conv.turn_count == 0
        assert conv._last_context is None

    def test_session_id_auto_generated(self):
        """Verify session ID is auto-generated when not provided."""
        conv = ConversationManager()
        assert conv.session_id is not None
        assert len(conv.session_id) > 0

    @pytest.mark.asyncio
    async def test_add_turn(self, conv):
        """Verify adding a conversation turn stores it correctly."""
        response = {
            "success": True,
            "summary": "Completed task",
            "request_type": "development",
            "task_count": 2,
            "completed_count": 2,
            "agents_used": ["agent-dev"],
        }

        key = await conv.add_turn("Create a Python function", response)
        assert key is not None
        assert conv.turn_count == 1
        assert "turn:1" in key

    @pytest.mark.asyncio
    async def test_add_multiple_turns(self, conv):
        """Verify multiple turns are tracked correctly."""
        response1 = {
            "success": True,
            "summary": "Generated code",
            "request_type": "development",
        }
        response2 = {
            "success": True,
            "summary": "Researched topic",
            "request_type": "research",
        }

        await conv.add_turn("Create a function", response1)
        assert conv.turn_count == 1

        await conv.add_turn("Research Python", response2)
        assert conv.turn_count == 2

        # Get context and verify multiple turns
        context = await conv.get_context(turns=5)
        assert len(context["recent_turns"]) == 2
        assert context["turn_count"] == 2
        assert context["has_context"] is True

    @pytest.mark.asyncio
    async def test_get_context_empty(self, conv):
        """Verify context works with no turns."""
        context = await conv.get_context(turns=5)
        assert context["turn_count"] == 0
        assert context["has_context"] is False
        assert len(context["recent_turns"]) == 0
        assert len(context["suggestions"]) > 0  # Default suggestions

    @pytest.mark.asyncio
    async def test_context_limited_turns(self, conv):
        """Verify context limits returned turns."""
        for i in range(10):
            await conv.add_turn(
                f"Command {i}",
                {"success": True, "summary": f"Result {i}", "request_type": "general"},
            )

        context = await conv.get_context(turns=3)
        assert len(context["recent_turns"]) == 3

    def test_detect_follow_up_continuation(self, conv):
        """Verify continuation words are detected as follow-ups."""
        conv._turn_count = 1  # Simulate having previous turns

        assert conv._detect_follow_up("continue") is True
        assert conv._detect_follow_up("tell me more") is True
        assert conv._detect_follow_up("expand on that") is True

    def test_detect_follow_up_subject_ref(self, conv):
        """Verify subject references are detected as follow-ups."""
        conv._turn_count = 1

        assert conv._detect_follow_up("it looks good") is True
        assert conv._detect_follow_up("that is interesting") is True
        assert conv._detect_follow_up("tell me more about this") is True

    def test_detect_follow_up_first_turn(self, conv):
        """Verify first turn is never a follow-up."""
        assert conv._detect_follow_up("continue") is False
        assert conv._detect_follow_up("tell me more") is False

    def test_detect_follow_up_new_request(self, conv):
        """Verify standalone new requests are NOT detected as follow-ups."""
        conv._turn_count = 2
        # "add authentication" is a complete, standalone request — not a follow-up
        assert conv._detect_follow_up("add authentication") is False
        assert conv._detect_follow_up("Create a Python function") is False
        assert conv._detect_follow_up("Show system status") is False

    def test_enrich_request_first_turn(self, conv):
        """Verify first request is not enriched."""
        enriched = conv.enrich_request("Create a function")
        assert enriched["is_follow_up"] is False
        assert enriched["enriched_message"] == "Create a function"

    def test_enrich_request_follow_up(self, conv):
        """Verify follow-up requests are enriched with context."""
        # Simulate previous turn
        conv._last_context = {
            "turn": 1,
            "user_message": "Create a Python function",
            "response_summary": {
                "success": True,
                "summary": "Created function",
                "request_type": "development",
            },
            "request_type": "development",
            "success": True,
        }
        conv._turn_count = 1

        enriched = conv.enrich_request("make it async")
        assert enriched["is_follow_up"] is True
        assert enriched["referenced_turn"] == 1

    def test_enrich_request_subject_reference(self, conv):
        """Verify subject references are resolved."""
        conv._last_context = {
            "turn": 1,
            "user_message": "Create a web server",
            "response_summary": {
                "success": True,
                "summary": "Created server",
                "request_type": "development",
            },
            "request_type": "development",
            "success": True,
        }
        conv._turn_count = 1

        enriched = conv.enrich_request("make it faster")
        assert enriched["is_follow_up"] is True
        # The message should include context from previous turn
        assert "previous topic" in enriched["enriched_message"].lower()

    def test_enrich_request_standalone_not_enriched(self, conv):
        """Verify standalone new requests are not marked as follow-ups."""
        conv._last_context = {
            "turn": 1,
            "user_message": "Create a web server",
            "response_summary": {
                "success": True,
                "summary": "Created server",
                "request_type": "development",
            },
            "request_type": "development",
            "success": True,
        }
        conv._turn_count = 1

        # "add authentication" is a new, standalone request
        enriched = conv.enrich_request("add authentication")
        assert enriched["is_follow_up"] is False
        # Should still carry conversation context for reference
        assert enriched["conversation_context"]["previous_turns"] == 1

    def test_generate_suggestions_empty(self, conv):
        """Verify default suggestions are returned when no history."""
        suggestions = conv._generate_suggestions([])
        assert len(suggestions) >= 3
        assert any("Terminal" in s["label"] for s in suggestions)
        assert any("system status" in s["label"].lower() for s in suggestions)

    def test_generate_suggestions_development(self, conv):
        """Verify development-specific suggestions."""
        turns = [
            {
                "user": "Create a Python app",
                "response": {
                    "success": True,
                    "summary": "Created app",
                    "request_type": "development",
                },
            }
        ]
        suggestions = conv._generate_suggestions(turns)
        assert len(suggestions) > 0
        # Should include development suggestions
        dev_labels = [s["label"] for s in suggestions]
        assert any(
            "Continue" in label or "Review" in label or "tests" in label.lower()
            for label in dev_labels
        )

    def test_generate_suggestions_research(self, conv):
        """Verify research-specific suggestions."""
        turns = [
            {
                "user": "Research AI frameworks",
                "response": {
                    "success": True,
                    "summary": "Found results",
                    "request_type": "research",
                },
            }
        ]
        suggestions = conv._generate_suggestions(turns)
        assert len(suggestions) > 0
        research_labels = [s["label"] for s in suggestions]
        assert any(
            "Read" in label or "Summarize" in label or "alternatives" in label.lower()
            for label in research_labels
        )

    def test_generate_suggestions_limited(self, conv):
        """Verify suggestions count doesn't exceed the max."""
        turns = [
            {
                "user": "Test",
                "response": {"success": True, "summary": "Ok", "request_type": "development"},
            }
        ]
        suggestions = conv._generate_suggestions(turns)
        assert len(suggestions) <= 7

    @pytest.mark.asyncio
    async def test_get_conversation_summary_empty(self, conv):
        """Verify empty summary works with unique session."""
        summary = await conv.get_conversation_summary()
        assert summary["total_turns"] == 0
        assert summary["success_rate"] == 0

    @pytest.mark.asyncio
    async def test_get_conversation_summary_with_turns(self, conv):
        """Verify summary with turns."""
        for i in range(5):
            await conv.add_turn(
                f"Command {i}",
                {"success": True, "summary": f"Result {i}", "request_type": "development"},
            )

        summary = await conv.get_conversation_summary()
        assert summary["total_turns"] == 5
        assert summary["successes"] == 5
        assert summary["success_rate"] == 100.0
        assert summary["by_type"].get("development", 0) == 5

    @pytest.mark.asyncio
    async def test_clear_conversation(self, conv):
        """Verify clearing conversation works."""
        await conv.add_turn("Test", {"success": True, "summary": "Test", "request_type": "general"})
        assert conv.turn_count == 1

        await conv.clear()
        assert conv.turn_count == 0
        assert conv._last_context is None

    def test_extract_response_summary(self, conv):
        """Verify response summary extraction."""
        response = {
            "success": True,
            "summary": "Done",
            "request_type": "research",
            "task_count": 3,
            "completed_count": 2,
            "agents_used": ["agent-1", "agent-2"],
            "extra_field": "ignored",
        }
        summary = conv._extract_response_summary(response)
        assert summary["success"] is True
        assert summary["summary"] == "Done"
        assert summary["request_type"] == "research"
        assert "extra_field" not in summary

    @pytest.mark.asyncio
    async def test_conversation_continuation_chain(self, conv):
        """Verify a full multi-turn conversation flow with continuation phrases."""
        # Turn 1: Initial request
        await conv.add_turn(
            "Create a Python web server",
            {"success": True, "summary": "Created server", "request_type": "development"},
        )
        assert conv.turn_count == 1

        # Turn 2: Follow-up using a continuation word ("also")
        enriched = conv.enrich_request("also add authentication")
        assert enriched["is_follow_up"] is True, (
            "'also' is a continuation word — should detect as follow-up"
        )
        await conv.add_turn(
            "also add authentication",
            {"success": True, "summary": "Added auth", "request_type": "development"},
        )
        assert conv.turn_count == 2

        # Turn 3: Another follow-up using subject reference ("it")
        enriched = conv.enrich_request("make it faster")
        assert enriched["is_follow_up"] is True
        await conv.add_turn(
            "make it faster",
            {"success": True, "summary": "Optimized", "request_type": "development"},
        )
        assert conv.turn_count == 3

        # Turn 4: Standalone new request (NOT a follow-up)
        enriched = conv.enrich_request("Show system status")
        assert enriched["is_follow_up"] is False
        await conv.add_turn(
            "Show system status",
            {"success": True, "summary": "Displayed status", "request_type": "general"},
        )
        assert conv.turn_count == 4

        # Verify context chain for the full flow
        context = await conv.get_context(turns=5)
        assert len(context["recent_turns"]) == 4
        recent_turns = context["recent_turns"]
        assert recent_turns[0]["is_follow_up"] is False  # Turn 1: initial
        assert recent_turns[1]["is_follow_up"] is True  # Turn 2: continuation
        assert recent_turns[2]["is_follow_up"] is True  # Turn 3: subject ref
        assert recent_turns[3]["is_follow_up"] is False  # Turn 4: new request
