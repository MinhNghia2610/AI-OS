"""Tests for the daemon server handler methods.

These tests instantiate DaemonServer directly and call handler methods
without starting the full server, avoiding the need for serve_forever().

Targets:
  - _process_request: dispatch, unknown command
  - _handle_ping, _handle_status, _handle_shutdown
  - _handle_client: normal flow, JSON decode error, general error
"""

from __future__ import annotations

import json

import pytest

from aios.daemon.server import DaemonServer

# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def server() -> DaemonServer:
    """Provide a DaemonServer instance without starting it."""
    return DaemonServer(socket_path="/tmp/test_daemon_server.sock")


# ── Tests: _handle_ping ──────────────────────────────────────────────


class TestHandlePing:
    @pytest.mark.asyncio
    async def test_ping_returns_ok(self, server: DaemonServer) -> None:
        """Ping should return status ok with version info."""
        response = await server._handle_ping({})
        assert response["status"] == "ok"
        assert response["data"]["version"] == "0.1.0"
        assert response["data"]["mode"] == "daemon"
        # running should reflect current state
        assert response["data"]["running"] is False  # server not started


# ── Tests: _handle_status ────────────────────────────────────────────


class TestHandleStatus:
    @pytest.mark.asyncio
    async def test_status_returns_ok(self, server: DaemonServer) -> None:
        """Status should return daemon metrics."""
        response = await server._handle_status({})
        assert response["status"] == "ok"
        assert isinstance(response["data"]["plugins_count"], int)
        assert isinstance(response["data"]["active_agents"], int)


# ── Tests: _handle_shutdown ──────────────────────────────────────────


class TestHandleShutdown:
    @pytest.mark.asyncio
    async def test_shutdown_returns_ok(self, server: DaemonServer) -> None:
        """Shutdown should schedule stop and return ok."""
        response = await server._handle_shutdown({})
        assert response["status"] == "ok"
        assert response["data"]["message"] == "Shutting down"


# ── Tests: _process_request ──────────────────────────────────────────


class TestProcessRequest:
    @pytest.mark.asyncio
    async def test_ping_command(self, server: DaemonServer) -> None:
        """Process a ping command."""
        response = await server._process_request({"command": "ping"})
        assert response["status"] == "ok"

    @pytest.mark.asyncio
    async def test_status_command(self, server: DaemonServer) -> None:
        """Process a status command."""
        response = await server._process_request({"command": "status"})
        assert response["status"] == "ok"

    @pytest.mark.asyncio
    async def test_shutdown_command(self, server: DaemonServer) -> None:
        """Process a shutdown command."""
        response = await server._process_request({"command": "shutdown"})
        assert response["status"] == "ok"

    @pytest.mark.asyncio
    async def test_unknown_command(self, server: DaemonServer) -> None:
        """Unknown command should return error."""
        response = await server._process_request({"command": "unknown_cmd"})
        assert response["status"] == "error"
        assert "Unknown command" in response["error"]

    @pytest.mark.asyncio
    async def test_missing_command_key(self, server: DaemonServer) -> None:
        """Request without 'command' key should return error."""
        response = await server._process_request({"foo": "bar"})
        assert response["status"] == "error"

    @pytest.mark.asyncio
    async def test_ping_with_args(self, server: DaemonServer) -> None:
        """Ping with extra args should still work."""
        response = await server._process_request({"command": "ping", "args": {"extra": "data"}})
        assert response["status"] == "ok"


# ── Tests: _handle_client ────────────────────────────────────────────


class FakeReader:
    """Minimal StreamReader stand-in that returns pre-set data."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._read_count = 0

    async def read(self, n: int = -1) -> bytes:
        self._read_count += 1
        return self._data


class FakeWriter:
    """Minimal StreamWriter stand-in that captures writes."""

    def __init__(self) -> None:
        self.written: bytes | None = None
        self._closed = False

    def write(self, data: bytes) -> None:
        self.written = data

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        self._closed = True

    async def wait_closed(self) -> None:
        pass

    def get_extra_info(self, name: str) -> str:
        return "fake_peer"


class TestHandleClient:
    @pytest.mark.asyncio
    async def test_valid_request(self, server: DaemonServer) -> None:
        """Handle a valid ping request."""
        reader = FakeReader(json.dumps({"command": "ping"}).encode())
        writer = FakeWriter()
        await server._handle_client(reader, writer)
        assert writer.written is not None
        response = json.loads(writer.written.decode())
        assert response["status"] == "ok"

    @pytest.mark.asyncio
    async def test_invalid_json_request(self, server: DaemonServer) -> None:
        """Handle an invalid JSON request."""
        reader = FakeReader(b"not-json-at-all")
        writer = FakeWriter()
        await server._handle_client(reader, writer)
        assert writer.written is not None
        response = json.loads(writer.written.decode())
        assert response["status"] == "error"
        assert "Invalid JSON" in response["error"]

    @pytest.mark.asyncio
    async def test_empty_data(self, server: DaemonServer) -> None:
        """Empty data should return without writing a response."""
        reader = FakeReader(b"")
        writer = FakeWriter()
        await server._handle_client(reader, writer)
        # No response written for empty data
        assert writer.written is None

    @pytest.mark.asyncio
    async def test_request_causing_handler_error(self, server: DaemonServer) -> None:
        """A request that causes a handler error should return error response."""
        reader = FakeReader(json.dumps({"command": "ping"}).encode())
        writer = FakeWriter()

        # Force an error by causing _handle_ping to fail
        original = server._handle_ping

        async def broken_ping(args: dict) -> dict:
            msg = "Internal failure"
            raise RuntimeError(msg)

        server._handle_ping = broken_ping  # type: ignore[assignment]
        try:
            await server._handle_client(reader, writer)
            assert writer.written is not None
            response = json.loads(writer.written.decode())
            assert response["status"] == "error"
            assert "Internal failure" in response["error"]
        finally:
            server._handle_ping = original
