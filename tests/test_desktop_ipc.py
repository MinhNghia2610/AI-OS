"""Tests for the AIOS Desktop IPC package (aios/desktop/).

Tests cover:
- DesktopMessage serialization round-trip
- DesktopMessageType enum values
- DesktopIPCProtocol handler registration and dispatch
- HELLO/HELLO_ACK handshake
- Malformed JSON error handling
- Desktop event publishing via EventBus
- DesktopEvent, DesktopStats, DesktopSession dataclasses
- Desktop notification and stats broadcasting
- Theme change event publishing
"""

from __future__ import annotations

import json

import pytest

from aios.desktop.ipc import (
    DesktopEvent,
    DesktopIPCProtocol,
    DesktopMessage,
    DesktopMessageType,
    DesktopSession,
    DesktopStats,
)
from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory, EventTypes

# ── Helpers ──────────────────────────────────────────────────────────


def make_hello_msg(
    session_id: str = "test-session-1",
    display_w: int = 1920,
    display_h: int = 1080,
) -> DesktopMessage:
    """Create a standard HELLO message for testing."""
    return DesktopMessage(
        type=DesktopMessageType.HELLO,
        payload={
            "session_id": session_id,
            "display": {
                "width": display_w,
                "height": display_h,
                "scale": 1.0,
                "refresh_rate": 120,
            },
            "capabilities": ["system_stats", "notifications"],
        },
        id="req-1",
    )


# ── Tests: DesktopMessageType ────────────────────────────────────────


class TestDesktopMessageType:
    """Enum values must match the IPC protocol specification."""

    def test_session_types(self) -> None:
        assert DesktopMessageType.HELLO.value == "hello"
        assert DesktopMessageType.HELLO_ACK.value == "hello_ack"
        assert DesktopMessageType.GOODBYE.value == "goodbye"

    def test_system_types(self) -> None:
        assert DesktopMessageType.SYSTEM_STATS.value == "system.stats"
        assert DesktopMessageType.SYSTEM_ALERT.value == "system.alert"
        assert DesktopMessageType.SYSTEM_NOTIFICATION.value == "system.notification"

    def test_ai_types(self) -> None:
        assert DesktopMessageType.AI_QUERY.value == "ai.query"
        assert DesktopMessageType.AI_RESPONSE.value == "ai.response"
        assert DesktopMessageType.AI_STATUS.value == "ai.status"
        assert DesktopMessageType.AI_SUGGESTION.value == "ai.suggestion"

    def test_desktop_types(self) -> None:
        assert DesktopMessageType.DESKTOP_APP_LAUNCH.value == "desktop.app_launch"
        assert DesktopMessageType.DESKTOP_WINDOW_FOCUS.value == "desktop.window_focus"
        assert DesktopMessageType.DESKTOP_WINDOW_CLOSE.value == "desktop.window_close"
        assert DesktopMessageType.DESKTOP_INPUT_EVENT.value == "desktop.input_event"
        assert DesktopMessageType.DESKTOP_WORKSPACE_CHANGE.value == "desktop.workspace_change"
        assert DesktopMessageType.DESKTOP_THEME_CHANGE.value == "desktop.theme_change"

    def test_all_members_unique(self) -> None:
        """All enum values must be unique (no duplicates)."""
        values = [m.value for m in DesktopMessageType]
        assert len(values) == len(set(values)), "Duplicate DesktopMessageType values detected"


# ── Tests: DesktopMessage ────────────────────────────────────────────


class TestDesktopMessage:
    """DesktopMessage serialization round-trip."""

    def test_to_json_and_from_json_roundtrip(self) -> None:
        """to_json() output should be parseable by from_json()."""
        original = DesktopMessage(
            type=DesktopMessageType.HELLO,
            payload={"key": "value", "number": 42},
            id="msg-123",
            timestamp=1000000.0,
        )
        json_str = original.to_json()
        parsed = DesktopMessage.from_json(json_str)

        assert parsed.type == original.type
        assert parsed.payload == original.payload
        assert parsed.id == original.id
        assert parsed.timestamp == original.timestamp

    def test_to_json_is_valid_json(self) -> None:
        """to_json() should produce valid JSON."""
        msg = DesktopMessage(
            type=DesktopMessageType.SYSTEM_STATS,
            payload={"cpu": 50.0},
        )
        json_str = msg.to_json()
        obj = json.loads(json_str)
        assert obj["type"] == "system.stats"
        assert obj["payload"]["cpu"] == 50.0

    def test_from_json_system_stats(self) -> None:
        """from_json() should correctly parse a system.stats message."""
        raw = json.dumps(
            {
                "type": "system.stats",
                "payload": {
                    "cpu_percent": 45.2,
                    "memory_percent": 67.8,
                    "gpu_percent": 12.0,
                },
                "id": "stats-1",
                "timestamp": 2000000.0,
            }
        )
        msg = DesktopMessage.from_json(raw)
        assert msg.type == DesktopMessageType.SYSTEM_STATS
        assert msg.payload["cpu_percent"] == 45.2
        assert msg.payload["memory_percent"] == 67.8
        assert msg.id == "stats-1"

    def test_from_json_invalid_type_raises(self) -> None:
        """from_json() should raise ValueError for unknown message types."""
        raw = json.dumps({"type": "nonexistent_type", "payload": {}})
        with pytest.raises((ValueError, KeyError)):
            DesktopMessage.from_json(raw)

    def test_from_json_missing_type_raises(self) -> None:
        """from_json() should raise KeyError when type field is missing."""
        raw = json.dumps({"payload": {}})
        with pytest.raises(KeyError):
            DesktopMessage.from_json(raw)

    def test_default_timestamp_is_set(self) -> None:
        """A new DesktopMessage without timestamp should default to 0.0."""
        msg = DesktopMessage(type=DesktopMessageType.GOODBYE)
        assert msg.timestamp == 0.0

    def test_default_id_is_empty(self) -> None:
        """A new DesktopMessage without id should default to empty string."""
        msg = DesktopMessage(type=DesktopMessageType.GOODBYE)
        assert msg.id == ""


# ── Tests: DesktopStats ──────────────────────────────────────────────


class TestDesktopStats:
    """DesktopStats dataclass defaults and fields."""

    def test_default_values(self) -> None:
        stats = DesktopStats()
        assert stats.cpu_percent == 0.0
        assert stats.memory_percent == 0.0
        assert stats.gpu_percent == 0.0
        assert stats.disk_percent == 0.0
        assert stats.processes == 0
        assert stats.battery_percent == -1.0  # Desktop default

    def test_custom_values(self) -> None:
        stats = DesktopStats(
            cpu_percent=75.5,
            memory_percent=80.2,
            processes=142,
            battery_percent=95.0,
        )
        assert stats.cpu_percent == 75.5
        assert stats.memory_percent == 80.2
        assert stats.processes == 142
        assert stats.battery_percent == 95.0


# ── Tests: DesktopEvent ──────────────────────────────────────────────


class TestDesktopEvent:
    """DesktopEvent dataclass defaults and fields."""

    def test_default_values(self) -> None:
        event = DesktopEvent(event_type="app_launch")
        assert event.app_id == ""
        assert event.window_title == ""
        assert event.workspace == 0
        assert event.metadata == {}

    def test_full_event(self) -> None:
        event = DesktopEvent(
            event_type="window_focus",
            app_id="org.mozilla.firefox",
            window_title="Firefox",
            workspace=2,
            metadata={"url": "https://aios.org"},
        )
        assert event.app_id == "org.mozilla.firefox"
        assert event.window_title == "Firefox"
        assert event.workspace == 2
        assert event.metadata["url"] == "https://aios.org"


# ── Tests: DesktopSession ────────────────────────────────────────────


class TestDesktopSession:
    """DesktopSession dataclass fields."""

    def test_session_creation(self) -> None:
        session = DesktopSession(
            session_id="test-123",
            connected_at=1000.0,
            display_info={"width": 1920, "height": 1080},
            capabilities=["stats", "notifications"],
            writer=None,
        )
        assert session.session_id == "test-123"
        assert session.display_info["width"] == 1920
        assert session.writer is None

    def test_session_without_writer(self) -> None:
        """Writer should default to None when not provided."""
        session = DesktopSession(
            session_id="test-456",
            connected_at=2000.0,
            display_info={},
            capabilities=[],
        )
        assert session.writer is None


# ── Tests: DesktopIPCProtocol ────────────────────────────────────────


class TestDesktopIPCProtocolInit:
    """DesktopIPCProtocol initialization and handler registration."""

    def test_init_without_event_bus(self) -> None:
        """Should initialize without an event bus."""
        protocol = DesktopIPCProtocol(socket_path="/tmp/test-desktop.sock")
        assert protocol.socket_path == "/tmp/test-desktop.sock"
        assert protocol.event_bus is None
        assert protocol._sessions == {}

    def test_init_with_event_bus(self) -> None:
        """Should accept an optional event bus."""
        bus = EventBus(db_path=None)
        protocol = DesktopIPCProtocol(socket_path="/tmp/test-desktop.sock", event_bus=bus)
        assert protocol.event_bus is bus

    def test_default_handlers_registered(self) -> None:
        """Default handlers should be registered on init."""
        protocol = DesktopIPCProtocol()
        assert DesktopMessageType.HELLO in protocol._handlers
        assert DesktopMessageType.GOODBYE in protocol._handlers
        assert DesktopMessageType.DESKTOP_APP_LAUNCH in protocol._handlers
        assert DesktopMessageType.DESKTOP_WINDOW_FOCUS in protocol._handlers
        assert DesktopMessageType.DESKTOP_THEME_CHANGE in protocol._handlers

    def test_register_custom_handler(self) -> None:
        """Custom handlers should be addable for any message type."""
        protocol = DesktopIPCProtocol()

        async def custom_handler(msg: DesktopMessage) -> DesktopMessage | None:
            return DesktopMessage(type=DesktopMessageType.HELLO_ACK, id=msg.id)

        protocol.register_handler(DesktopMessageType.SYSTEM_STATS, custom_handler)
        assert len(protocol._handlers[DesktopMessageType.SYSTEM_STATS]) == 1

    def test_register_multiple_handlers(self) -> None:
        """Multiple handlers should be allowed for the same message type."""
        protocol = DesktopIPCProtocol()

        async def h1(msg: DesktopMessage) -> None:
            return None

        async def h2(msg: DesktopMessage) -> None:
            return None

        protocol.register_handler(DesktopMessageType.HELLO, h1)
        protocol.register_handler(DesktopMessageType.HELLO, h2)
        assert len(protocol._handlers[DesktopMessageType.HELLO]) == 3  # 1 default + 2 custom


# ── Tests: HELLO/HELLO_ACK Handshake ────────────────────────────────


class TestDesktopIPCHello:
    """HELLO handshake handling via DesktopIPCProtocol."""

    @pytest.mark.asyncio
    async def test_handle_hello_returns_ack(self) -> None:
        """_handle_hello should return a HELLO_ACK message."""
        protocol = DesktopIPCProtocol()
        msg = make_hello_msg(session_id="session-abc")

        response = await protocol._handle_hello(msg)

        assert response.type == DesktopMessageType.HELLO_ACK
        assert response.payload["session_id"] == "session-abc"
        assert "version" in response.payload
        assert "aios_version" in response.payload
        assert "capabilities" in response.payload

    @pytest.mark.asyncio
    async def test_hello_ack_has_capabilities(self) -> None:
        """HELLO_ACK should list server capabilities."""
        protocol = DesktopIPCProtocol()
        msg = make_hello_msg()

        response = await protocol._handle_hello(msg)
        caps = response.payload["capabilities"]
        assert "system_stats" in caps
        assert "notifications" in caps
        assert "ai_query" in caps
        assert "memory" in caps
        assert "config" in caps

    @pytest.mark.asyncio
    async def test_hello_ack_has_theme_config(self) -> None:
        """HELLO_ACK should include theme configuration."""
        protocol = DesktopIPCProtocol()
        msg = make_hello_msg()

        response = await protocol._handle_hello(msg)
        theme = response.payload["config"]["theme"]
        assert theme["mode"] == "dark"
        assert theme["primary_color"] == "#00f0ff"
        assert theme["corner_radius"] == 10
        assert theme["frame_rate"] == 120

    @pytest.mark.asyncio
    async def test_hello_ack_has_performance_config(self) -> None:
        """HELLO_ACK should include performance configuration."""
        protocol = DesktopIPCProtocol()
        msg = make_hello_msg()

        response = await protocol._handle_hello(msg)
        perf = response.payload["config"]["performance"]
        assert perf["target_frame_rate"] == 120
        assert perf["vsync"] is True
        assert perf["gpu_acceleration"] is True

    @pytest.mark.asyncio
    async def test_hello_ack_preserves_id(self) -> None:
        """HELLO_ACK should echo back the request ID."""
        protocol = DesktopIPCProtocol()
        msg = make_hello_msg()
        msg.id = "my-request-1"

        response = await protocol._handle_hello(msg)
        assert response.id == "my-request-1"

    @pytest.mark.asyncio
    async def test_hello_ack_default_session_id(self) -> None:
        """HELLO_ACK should generate a session_id when none is provided."""
        protocol = DesktopIPCProtocol()
        msg = DesktopMessage(
            type=DesktopMessageType.HELLO,
            payload={"display": {}, "capabilities": []},
        )

        response = await protocol._handle_hello(msg)
        assert "session_id" in response.payload
        assert response.payload["session_id"].startswith("desktop-")

    @pytest.mark.asyncio
    async def test_dispatch_hello_returns_ack(self) -> None:
        """Dispatching a HELLO message should return HELLO_ACK."""
        protocol = DesktopIPCProtocol()
        msg = make_hello_msg()

        response = await protocol._dispatch(msg, session=None)
        assert response is not None
        assert response.type == DesktopMessageType.HELLO_ACK

    @pytest.mark.asyncio
    async def test_create_session_from_hello(self) -> None:
        """_create_session should register a new session from HELLO data."""
        protocol = DesktopIPCProtocol()

        # Use a fake writer
        class FakeWriter:
            async def write(self, data: bytes) -> None:
                pass

            async def drain(self) -> None:
                pass

            def get_extra_info(self, name: str) -> str:
                return "fake_peer"

        msg = make_hello_msg(session_id="new-session-1")
        writer = FakeWriter()
        session = protocol._create_session(msg, writer)  # type: ignore[arg-type]

        assert session.session_id == "new-session-1"
        assert session.session_id in protocol._sessions
        assert session.display_info["width"] == 1920
        assert session.capabilities == ["system_stats", "notifications"]
        assert session.writer is writer


# ── Tests: GOODBYE Handling ──────────────────────────────────────────


class TestDesktopIPCGreeting:
    """GOODBYE message handling."""

    @pytest.mark.asyncio
    async def test_handle_goodbye_returns_none(self) -> None:
        """_handle_goodbye should return None (no response needed)."""
        protocol = DesktopIPCProtocol()
        msg = DesktopMessage(
            type=DesktopMessageType.GOODBYE,
            payload={"reason": "shutdown"},
        )
        result = await protocol._handle_goodbye(msg)
        assert result is None


# ── Tests: Dispatch ──────────────────────────────────────────────────


class TestDesktopIPCDispatch:
    """Message dispatch and error handling."""

    @pytest.mark.asyncio
    async def test_dispatch_unregistered_type_returns_none(self) -> None:
        """Dispatching an unregistered message type should return None."""
        protocol = DesktopIPCProtocol()
        msg = DesktopMessage(
            type=DesktopMessageType.SYSTEM_ALERT,
            payload={"alert": "test"},
        )
        response = await protocol._dispatch(msg, session=None)
        assert response is None  # No handlers registered for SYSTEM_ALERT

    @pytest.mark.asyncio
    async def test_dispatch_returns_first_handler_response(self) -> None:
        """Dispatch should return the first non-None handler response.

        Uses SYSTEM_STATS which has no default handler, so the two
        registered test handlers (h1 skips, h2 responds) are the only ones.
        """
        protocol = DesktopIPCProtocol()

        async def h1(msg: DesktopMessage) -> None:
            return None  # Skip

        async def h2(msg: DesktopMessage) -> DesktopMessage:
            return DesktopMessage(
                type=DesktopMessageType.HELLO_ACK,
                payload={"source": "h2"},
                id=msg.id,
            )

        protocol.register_handler(DesktopMessageType.SYSTEM_STATS, h1)
        protocol.register_handler(DesktopMessageType.SYSTEM_STATS, h2)

        msg = DesktopMessage(
            type=DesktopMessageType.SYSTEM_STATS,
            payload={"cpu": 50},
        )
        response = await protocol._dispatch(msg, session=None)
        assert response is not None
        assert response.payload["source"] == "h2"

    @pytest.mark.asyncio
    async def test_dispatch_handler_error_returns_error_msg(self) -> None:
        """When a handler raises, dispatch should return an ERROR message.

        Uses SYSTEM_STATS which has no default handler, so the error
        from the broken handler propagates cleanly.
        """
        protocol = DesktopIPCProtocol()

        async def broken_handler(msg: DesktopMessage) -> DesktopMessage:
            raise RuntimeError("Something went wrong")

        protocol.register_handler(DesktopMessageType.SYSTEM_STATS, broken_handler)

        msg = DesktopMessage(
            type=DesktopMessageType.SYSTEM_STATS,
            payload={"cpu": 50},
        )
        response = await protocol._dispatch(msg, session=None)
        assert response is not None
        assert response.type == DesktopMessageType.ERROR
        assert "Something went wrong" in response.payload["error"]
        assert response.payload["original_type"] == DesktopMessageType.SYSTEM_STATS.value


# ── Tests: Desktop Event Publishing via EventBus ─────────────────────


class TestDesktopIPCEventPublishing:
    """Desktop events should be published to the EventBus."""

    @pytest.mark.asyncio
    async def test_app_launch_publishes_to_event_bus(self) -> None:
        """_handle_app_launch should publish an event to the bus."""
        bus = EventBus(db_path=None)
        protocol = DesktopIPCProtocol(event_bus=bus)

        received_events: list[AIOSEvent] = []

        def handler(event: AIOSEvent) -> None:
            received_events.append(event)

        bus.subscribe("desktop.app_launch", handler)

        msg = DesktopMessage(
            type=DesktopMessageType.DESKTOP_APP_LAUNCH,
            payload={
                "app_id": "firefox",
                "title": "Mozilla Firefox",
                "workspace": 1,
                "metadata": {"url": "https://example.com"},
            },
        )

        await protocol._dispatch(msg, session=None)

        # Allow event bus to process
        assert len(received_events) == 1
        event = received_events[0]
        assert event.type == "desktop.app_launch"
        assert event.payload["app_id"] == "firefox"
        assert event.payload["window_title"] == "Mozilla Firefox"
        assert event.payload["workspace"] == 1
        assert event.category == EventCategory.USER

    @pytest.mark.asyncio
    async def test_window_focus_publishes_to_event_bus(self) -> None:
        """_handle_window_focus should publish an event to the bus."""
        bus = EventBus(db_path=None)
        protocol = DesktopIPCProtocol(event_bus=bus)

        received_events: list[AIOSEvent] = []

        def handler(event: AIOSEvent) -> None:
            received_events.append(event)

        bus.subscribe("desktop.window_focus", handler)

        msg = DesktopMessage(
            type=DesktopMessageType.DESKTOP_WINDOW_FOCUS,
            payload={
                "app_id": "alacritty",
                "title": "Terminal",
                "workspace": 0,
            },
        )

        await protocol._dispatch(msg, session=None)

        assert len(received_events) == 1
        event = received_events[0]
        assert event.type == "desktop.window_focus"
        assert event.payload["app_id"] == "alacritty"
        assert event.category == EventCategory.USER

    @pytest.mark.asyncio
    async def test_theme_change_publishes_to_event_bus(self) -> None:
        """_handle_theme_change should publish a DESKTOP_THEME_CHANGE event."""
        bus = EventBus(db_path=None)
        protocol = DesktopIPCProtocol(event_bus=bus)

        received_events: list[AIOSEvent] = []

        def handler(event: AIOSEvent) -> None:
            received_events.append(event)

        bus.subscribe(EventTypes.DESKTOP_THEME_CHANGE, handler)

        msg = DesktopMessage(
            type=DesktopMessageType.DESKTOP_THEME_CHANGE,
            payload={"theme": "light"},
        )

        await protocol._dispatch(msg, session=None)

        assert len(received_events) == 1
        event = received_events[0]
        assert event.type == EventTypes.DESKTOP_THEME_CHANGE
        assert event.payload["theme"] == "light"
        assert event.category == EventCategory.SYSTEM

    @pytest.mark.asyncio
    async def test_event_publishing_without_bus_does_not_crash(self) -> None:
        """Desktop event handlers should silently no-op when no event bus is set."""
        protocol = DesktopIPCProtocol()  # No event_bus

        msg = DesktopMessage(
            type=DesktopMessageType.DESKTOP_APP_LAUNCH,
            payload={"app_id": "test", "title": "Test"},
        )

        # Should not raise
        await protocol._dispatch(msg, session=None)

    @pytest.mark.asyncio
    async def test_window_focus_without_event_bus(self) -> None:
        """Window focus handler should work without an event bus."""
        protocol = DesktopIPCProtocol()

        msg = DesktopMessage(
            type=DesktopMessageType.DESKTOP_WINDOW_FOCUS,
            payload={"app_id": "test", "title": "Test"},
        )

        # Should not raise
        result = await protocol._dispatch(msg, session=None)
        assert result is None  # No response expected

    @pytest.mark.asyncio
    async def test_multiple_desktop_events_published(self) -> None:
        """Multiple desktop events should all be published correctly."""
        bus = EventBus(db_path=None)
        protocol = DesktopIPCProtocol(event_bus=bus)

        received: list[str] = []

        def handler(event: AIOSEvent) -> None:
            received.append(event.type)

        bus.subscribe("desktop.*", handler)

        msgs = [
            DesktopMessage(
                type=DesktopMessageType.DESKTOP_APP_LAUNCH,
                payload={"app_id": "a", "title": "A"},
            ),
            DesktopMessage(
                type=DesktopMessageType.DESKTOP_WINDOW_FOCUS,
                payload={"app_id": "b", "title": "B"},
            ),
            DesktopMessage(
                type=DesktopMessageType.DESKTOP_THEME_CHANGE,
                payload={"theme": "dark"},
            ),
        ]

        for msg in msgs:
            await protocol._dispatch(msg, session=None)

        assert len(received) == 3
        assert received[0] == "desktop.app_launch"
        assert received[1] == "desktop.window_focus"


# ── Tests: Malformed JSON Handling ─────────────────────────────────


class TestDesktopIPCMalformedJson:
    """Error handling for malformed messages."""

    def test_from_json_nonsense_raises(self) -> None:
        """Completely invalid JSON should raise JSONDecodeError."""
        with pytest.raises(json.JSONDecodeError):
            DesktopMessage.from_json("this is not json at all {{{")

    def test_from_json_partial_nonsense_raises(self) -> None:
        """Malformed JSON with valid prefix should still raise."""
        with pytest.raises(json.JSONDecodeError):
            DesktopMessage.from_json('{"type": "hello", "payload": }')

    def test_from_json_empty_string_raises(self) -> None:
        """Empty string should raise JSONDecodeError."""
        with pytest.raises(json.JSONDecodeError):
            DesktopMessage.from_json("")


# ── Tests: Broadcast and Notifications ───────────────────────────────


class TestDesktopIPCBroadcast:
    """Broadcasting messages to connected sessions."""

    @pytest.mark.asyncio
    async def test_broadcast_to_no_sessions(self) -> None:
        """Broadcast with no sessions should not crash."""
        protocol = DesktopIPCProtocol()
        msg = DesktopMessage(
            type=DesktopMessageType.SYSTEM_ALERT,
            payload={"alert": "test"},
        )
        await protocol.broadcast(msg)  # Should not raise

    @pytest.mark.asyncio
    async def test_send_notification(self) -> None:
        """send_notification should create a properly structured message."""
        protocol = DesktopIPCProtocol()

        # We can't easily test the actual sending without a real connection,
        # but we can verify the method doesn't crash
        await protocol.send_notification(
            title="Test Title",
            body="Test body text",
            level="info",
        )

    @pytest.mark.asyncio
    async def test_send_notification_with_warning_level(self) -> None:
        """send_notification should accept various severity levels."""
        protocol = DesktopIPCProtocol()
        await protocol.send_notification(
            title="Warning",
            body="Something needs attention",
            level="warning",
        )
        await protocol.send_notification(
            title="Error",
            body="Something failed",
            level="error",
        )

    @pytest.mark.asyncio
    async def test_send_system_stats(self) -> None:
        """send_system_stats should create a properly structured message."""
        protocol = DesktopIPCProtocol()
        stats = DesktopStats(
            cpu_percent=45.2,
            memory_percent=67.8,
            gpu_percent=12.3,
            processes=142,
            uptime_hours=3.5,
        )
        await protocol.send_system_stats(stats)

    @pytest.mark.asyncio
    async def test_send_system_stats_default_timestamp(self) -> None:
        """send_system_stats should use current time when timestamp is 0."""
        protocol = DesktopIPCProtocol()
        stats = DesktopStats()  # timestamp defaults to 0.0
        await protocol.send_system_stats(stats)


# ── Tests: Theme Config ─────────────────────────────────────────────


class TestDesktopIPCTheme:
    """Theme configuration generation."""

    def test_get_theme_config(self) -> None:
        """_get_theme_config should return the default theme."""
        protocol = DesktopIPCProtocol()
        config = protocol._get_theme_config()
        assert config["mode"] == "dark"
        assert config["primary_color"] == "#00f0ff"
        assert config["blur_enabled"] is True
        assert config["frame_rate"] == 120

    def test_get_performance_config(self) -> None:
        """_get_performance_config should return performance defaults."""
        protocol = DesktopIPCProtocol()
        config = protocol._get_performance_config()
        assert config["target_frame_rate"] == 120
        assert config["vsync"] is True
        assert config["hardware_cursors"] is True
        assert config["buffer_count"] == 3
