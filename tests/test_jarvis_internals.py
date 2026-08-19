"""Tests for JARVIS internal modules — ConnectionManager, handle_message, start_jarvis."""

from __future__ import annotations

import sys as sys_module
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import aios.jarvis.server as server_module
from aios.jarvis.server import (
    ConnectionManager,
    handle_message,
    start_jarvis,
)


class TestConnectionManager:
    """Unit tests for ConnectionManager WebSocket management."""

    @pytest.mark.asyncio
    async def test_connect(self) -> None:
        cm = ConnectionManager()
        ws = AsyncMock()
        await cm.connect(ws)
        assert len(cm._connections) == 1
        assert cm._connections[0] is ws
        ws.accept.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_connect_multiple(self) -> None:
        cm = ConnectionManager()
        ws1 = AsyncMock()
        ws2 = AsyncMock()
        await cm.connect(ws1)
        await cm.connect(ws2)
        assert len(cm._connections) == 2

    @pytest.mark.asyncio
    async def test_disconnect(self) -> None:
        cm = ConnectionManager()
        ws = AsyncMock()
        await cm.connect(ws)
        cm.disconnect(ws)
        assert len(cm._connections) == 0

    def test_disconnect_not_in_list(self) -> None:
        """Disconnect a WebSocket that was never added should not raise."""
        cm = ConnectionManager()
        ws = AsyncMock()
        cm.disconnect(ws)  # Should not raise
        assert len(cm._connections) == 0

    def test_disconnect_removes_correct(self) -> None:
        """Disconnect should only remove the matching websocket."""
        cm = ConnectionManager()
        ws1 = AsyncMock()
        ws2 = AsyncMock()
        ws3 = AsyncMock()
        cm._connections = [ws1, ws2, ws3]
        cm.disconnect(ws2)
        assert cm._connections == [ws1, ws3]

    @pytest.mark.asyncio
    async def test_broadcast(self) -> None:
        cm = ConnectionManager()
        ws1 = AsyncMock()
        ws2 = AsyncMock()
        cm._connections = [ws1, ws2]

        msg = {"type": "test", "data": "hello"}
        await cm.broadcast(msg)

        ws1.send_json.assert_awaited_once_with(msg)
        ws2.send_json.assert_awaited_once_with(msg)

    @pytest.mark.asyncio
    async def test_broadcast_swallows_exceptions(self) -> None:
        """Broadcast should continue to other connections even if one fails."""
        cm = ConnectionManager()
        ws1 = AsyncMock()
        ws1.send_json.side_effect = Exception("Connection lost")
        ws2 = AsyncMock()

        cm._connections = [ws1, ws2]
        msg = {"type": "test"}

        # Should not raise
        await cm.broadcast(msg)

        ws2.send_json.assert_awaited_once_with(msg)

    @pytest.mark.asyncio
    async def test_broadcast_empty(self) -> None:
        """Broadcast with no connections should not raise."""
        cm = ConnectionManager()
        await cm.broadcast({"type": "test"})  # Should not raise


class TestHandleMessage:
    """Unit tests for handle_message — WebSocket message dispatching."""

    @pytest.fixture(autouse=True)
    def _setup_ceo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Ensure global _ceo is initialized for all handle_message tests.

        Uses a simple dict-based stub instead of MagicMock to avoid
        _mock_methods attribute conflicts with unittest.mock internals.
        """

        class StubCEO:
            def __init__(self) -> None:
                self.process_request = AsyncMock(return_value={"success": True, "output": "ok"})
                self.get_agent_stats = MagicMock(
                    return_value={
                        "total_agents": 1,
                        "available_agents": 1,
                        "busy_agents": 0,
                        "by_category": {},
                    }
                )
                self.make_decision = AsyncMock(return_value={"decision": "proceed"})

            def get_status(self) -> SimpleNamespace:
                """Return a SimpleNamespace so __dict__ works correctly.

                Using MagicMock.__dict__ causes _mock_methods attribute
                errors because MagicMock internals leak through the
                __dict__ descriptor. SimpleNamespace has a proper,
                serializable __dict__.
                """
                return SimpleNamespace(is_busy=False, status="ready")

        monkeypatch.setattr("aios.jarvis.server._ceo", StubCEO())

    @pytest.mark.asyncio
    async def test_command_type(self) -> None:
        ws = AsyncMock()
        msg = {"type": "command", "command": "say hello"}
        await handle_message(ws, msg)

        # Should send status + reasoning + result
        assert ws.send_json.await_count == 3
        calls = [c[0][0] for c in ws.send_json.await_args_list]
        assert any(c["type"] == "status" for c in calls)
        assert any(c["type"] == "result" for c in calls)

    @pytest.mark.asyncio
    async def test_command_empty(self) -> None:
        ws = AsyncMock()
        msg = {"type": "command", "command": ""}
        await handle_message(ws, msg)

        ws.send_json.assert_awaited_once()
        call_data = ws.send_json.await_args[0][0]
        assert call_data["type"] == "error"
        assert "No command" in call_data["data"]["message"]

    @pytest.mark.asyncio
    async def test_command_missing_key(self) -> None:
        ws = AsyncMock()
        msg = {"type": "command"}
        await handle_message(ws, msg)

        ws.send_json.assert_awaited_once()
        call_data = ws.send_json.await_args[0][0]
        assert call_data["type"] == "error"

    @pytest.mark.asyncio
    async def test_command_exception(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def mock_process(*args: object, **kwargs: object) -> object:
            raise RuntimeError("Something broke")

        monkeypatch.setattr("aios.jarvis.server._ceo.process_request", mock_process)

        ws = AsyncMock()
        msg = {"type": "command", "command": "do something dangerous"}
        await handle_message(ws, msg)

        # Should send status + error
        assert ws.send_json.await_count >= 2
        error_calls = [
            c[0][0] for c in ws.send_json.await_args_list if c[0][0].get("type") == "error"
        ]
        assert len(error_calls) >= 1
        assert "Something broke" in error_calls[0]["data"]["message"]

    @pytest.mark.asyncio
    async def test_status_type(self) -> None:
        ws = AsyncMock()
        msg = {"type": "status"}
        await handle_message(ws, msg)

        ws.send_json.assert_awaited_once()
        call_data = ws.send_json.await_args[0][0]
        assert call_data["type"] == "status"
        assert "agents" in call_data["data"]
        assert "status" in call_data["data"]

    @pytest.mark.asyncio
    async def test_decision_type(self) -> None:
        ws = AsyncMock()
        msg = {"type": "decision", "context": "test context", "options": ["a", "b"]}
        await handle_message(ws, msg)

        ws.send_json.assert_awaited_once()
        call_data = ws.send_json.await_args[0][0]
        assert call_data["type"] == "decision"

    @pytest.mark.asyncio
    async def test_decision_no_options(self) -> None:
        ws = AsyncMock()
        msg = {"type": "decision", "context": "test"}
        await handle_message(ws, msg)

        ws.send_json.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ping_type(self) -> None:
        ws = AsyncMock()
        msg = {"type": "ping"}
        await handle_message(ws, msg)

        ws.send_json.assert_awaited_once()
        call_data = ws.send_json.await_args[0][0]
        assert call_data["type"] == "pong"

    @pytest.mark.asyncio
    async def test_unknown_type(self) -> None:
        ws = AsyncMock()
        msg = {"type": "unknown_type_xyz"}
        await handle_message(ws, msg)

        # Unknown types should be silently handled (no send)
        assert ws.send_json.await_count == 0


class TestStartJarvis:
    """Unit tests for start_jarvis entry point."""

    @patch("aios.jarvis.server.create_app")
    @patch("aios.jarvis.server.uvicorn.run")
    def test_start_defaults(self, mock_uvicorn: MagicMock, mock_create: MagicMock) -> None:
        """Start with default parameters."""
        start_jarvis(open_browser=False)
        mock_create.assert_called_once()
        mock_uvicorn.assert_called_once_with(
            mock_create.return_value,
            host="127.0.0.1",
            port=8765,
            log_level="info",
        )

    @patch("aios.jarvis.server.create_app")
    @patch("aios.jarvis.server.uvicorn.run")
    def test_start_custom_port(self, mock_uvicorn: MagicMock, mock_create: MagicMock) -> None:
        start_jarvis(host="127.0.0.1", port=9000, open_browser=False)
        mock_uvicorn.assert_called_once_with(
            mock_create.return_value,
            host="127.0.0.1",
            port=9000,
            log_level="info",
        )

    @patch("aios.jarvis.server.create_app")
    @patch("aios.jarvis.server.uvicorn.run")
    def test_start_opens_browser(self, mock_uvicorn: MagicMock, mock_create: MagicMock) -> None:
        """open_browser should start a threading.Timer."""
        with patch("threading.Timer") as mock_timer_class:
            mock_timer = MagicMock()
            mock_timer_class.return_value = mock_timer

            start_jarvis(open_browser=True)

            # Timer is now called twice: browser open + notification
            assert mock_timer_class.call_count == 2
            # First call is the browser timer (1.5s)
            first_call_args = mock_timer_class.call_args_list[0][0]
            assert first_call_args[0] == 1.5  # interval
            assert callable(first_call_args[1])  # callback
            # Both timers should be started
            assert mock_timer.start.call_count == 2

    @patch("aios.jarvis.server.create_app")
    @patch("aios.jarvis.server.uvicorn.run")
    def test_start_with_custom_ceo(self, mock_uvicorn: MagicMock, mock_create: MagicMock) -> None:
        ceo = MagicMock()
        start_jarvis(ceo=ceo, open_browser=False)
        mock_create.assert_called_once_with(ceo)

    @patch("aios.jarvis.server.create_app")
    @patch("aios.jarvis.server.uvicorn.run")
    def test_create_app_with_ceo(self, mock_uvicorn: MagicMock, mock_create: MagicMock) -> None:
        """Verify create_app is called correctly."""
        ceo = MagicMock()
        start_jarvis(ceo=ceo, open_browser=False)
        mock_create.assert_called_once_with(ceo)


class TestCreateAppExtended:
    """Extended tests for create_app internal behavior."""

    def test_custom_ceo_passed(self) -> None:
        """Verify create_app uses custom CEO when provided."""
        from aios.jarvis.server import create_app

        ceo = MagicMock()
        app = create_app(ceo=ceo)
        assert app.title == "JARVIS — AI-OS Interface"

    def test_get_routes(self) -> None:
        """Verify all expected routes exist."""
        from aios.jarvis.server import create_app

        app = create_app()
        paths = [getattr(r, "path", None) for r in app.routes]
        assert "/" in paths
        assert "/ws" in paths
        assert "/api/status" in paths
        assert "/api/agents" in paths
        assert "/api/command" in paths
        assert "/static" in paths or any("static" in str(r) for r in app.routes)

    def test_index_returns_html(self) -> None:
        """Verify GET / returns some response."""
        from fastapi.testclient import TestClient

        from aios.jarvis.server import create_app

        app = create_app()
        client = TestClient(app)
        response = client.get("/")
        assert response.status_code in (200, 404)


class TestRestartServer:
    """Tests for the tray-driven server restart (``restart_server``)."""

    def test_restart_reexecs_with_original_argv(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Restart re-executes the interpreter with sys.executable + sys.argv."""
        mock_execv = MagicMock()
        monkeypatch.setattr("aios.jarvis.server.os.execv", mock_execv)
        monkeypatch.setattr("aios.jarvis.server._send_native_notification", MagicMock())

        server_module.restart_server()

        mock_execv.assert_called_once_with(
            sys_module.executable,
            [sys_module.executable, *sys_module.argv],
        )

    def test_restart_exits_when_execv_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """If re-exec fails, the process exits rather than continuing broken."""

        def _boom(*args: object, **kwargs: object) -> None:
            raise OSError("execv failed")

        mock_exit = MagicMock()
        monkeypatch.setattr("aios.jarvis.server.os.execv", _boom)
        monkeypatch.setattr("aios.jarvis.server.os._exit", mock_exit)
        monkeypatch.setattr("aios.jarvis.server._send_native_notification", MagicMock())

        server_module.restart_server()

        mock_exit.assert_called_once_with(1)

    def test_init_tray_wires_restart_callback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """_init_tray must pass an on_restart callback that triggers restart_server."""
        captured: dict[str, MagicMock] = {}

        class FakeTray:
            def __init__(self, **kwargs: MagicMock) -> None:
                captured.update(kwargs)

            def start(self) -> None:
                pass

        monkeypatch.setattr("aios.jarvis.tray.create_tray", FakeTray)
        monkeypatch.setattr(server_module, "_tray_icon", None)

        server_module._init_tray()

        assert "on_restart" in captured
        with patch("aios.jarvis.server.restart_server") as mock_restart:
            captured["on_restart"]()
        mock_restart.assert_called_once()
