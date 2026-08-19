"""Tests for the daemon IPC client (daemon/client.py).

Uses a temporary Unix socket server to simulate the daemon for
success-path tests, and monkeypatching for error-path tests
to avoid zombie server tasks.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aios.daemon.client import DaemonClientError, send_command, send_command_sync

# ── Helper ───────────────────────────────────────────────────────────


async def _echo_server(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    """Echo server that responds to any valid request."""
    try:
        data = await reader.read(4096)
        request = json.loads(data.decode())
        response = {
            "status": "ok",
            "data": {
                "echoed_command": request.get("command"),
                "echoed_args": request.get("args"),
            },
        }
        writer.write(json.dumps(response).encode())
        await writer.drain()
    except Exception:
        writer.write(json.dumps({"status": "error", "error": "server error"}).encode())
        await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def temp_socket_path() -> Generator[str, None, None]:
    """Provide a temporary Unix socket path that is automatically cleaned up."""
    with tempfile.TemporaryDirectory() as tmp:
        socket_path = os.path.join(tmp, "aiosd.sock")
        yield socket_path


@pytest.fixture
def nonexistent_socket() -> str:
    """Provide a path to a socket that doesn't exist."""
    return "/tmp/aiosd-nonexistent.sock"


@pytest.fixture
async def running_server(temp_socket_path: str) -> AsyncGenerator[str, None]:
    """Start a mock echo daemon and yield its socket path."""
    server = await asyncio.start_unix_server(_echo_server, path=temp_socket_path)
    os.chmod(temp_socket_path, 0o777)
    await asyncio.sleep(0.05)
    try:
        yield temp_socket_path
    finally:
        server.close()
        await server.wait_closed()
        Path(temp_socket_path).unlink(missing_ok=True)


# ── Tests ────────────────────────────────────────────────────────────


class TestDaemonClientError:
    """Tests for the exception class."""

    def test_exception_raise(self) -> None:
        """DaemonClientError should be raiseable with a message."""
        error = DaemonClientError("test error")
        assert str(error) == "test error"
        assert isinstance(error, Exception)


class TestSendCommandSocketNotFound:
    """Tests when the daemon socket doesn't exist."""

    @pytest.mark.asyncio
    async def test_socket_not_found(self, nonexistent_socket: str) -> None:
        """send_command should raise DaemonClientError when socket doesn't exist."""
        with pytest.raises(DaemonClientError, match="not found"):
            await send_command(nonexistent_socket, "ping")

    @pytest.mark.asyncio
    async def test_error_message_includes_socket_path(self, nonexistent_socket: str) -> None:
        """Error message should include the socket path."""
        with pytest.raises(DaemonClientError) as exc_info:
            await send_command(nonexistent_socket, "ping")
        assert nonexistent_socket in str(exc_info.value)


class TestSendCommandConnectionRefused:
    """Tests when connection is refused (socket exists but no server)."""

    @pytest.mark.asyncio
    async def test_connection_refused(self, temp_socket_path: str) -> None:
        """send_command should raise DaemonClientError when connection refused.

        Error messages vary by platform:
        - Linux: "Connection refused"
        - macOS: "Socket operation on non-socket"
        """
        Path(temp_socket_path).touch()
        with pytest.raises(DaemonClientError):
            await send_command(temp_socket_path, "ping")


class TestSendCommandSuccess:
    """Tests for successful communication with the daemon."""

    @pytest.mark.asyncio
    async def test_send_ping(self, running_server: str) -> None:
        """send_command should successfully ping the daemon."""
        response = await send_command(running_server, "ping")
        assert response["status"] == "ok"

    @pytest.mark.asyncio
    async def test_send_command_and_args(self, running_server: str) -> None:
        """send_command should send the correct command and args."""
        response = await send_command(
            running_server,
            "config",
            args={"key": "logging.level", "value": "debug"},
        )
        data = response["data"]
        assert data["echoed_command"] == "config"
        assert data["echoed_args"] == {"key": "logging.level", "value": "debug"}

    @pytest.mark.asyncio
    async def test_send_without_args(self, running_server: str) -> None:
        """send_command should send empty dict when no args provided."""
        response = await send_command(running_server, "ping", args=None)
        assert response["data"]["echoed_args"] == {}

    @pytest.mark.asyncio
    async def test_invalid_json_response(self, temp_socket_path: str) -> None:
        """send_command should let JSON decode errors propagate."""

        async def _bad_server(
            reader: asyncio.StreamReader,
            writer: asyncio.StreamWriter,
        ) -> None:
            _ = await reader.read(4096)
            writer.write(b"not-valid-json")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_unix_server(_bad_server, path=temp_socket_path)
        os.chmod(temp_socket_path, 0o777)
        await asyncio.sleep(0.05)
        try:
            with pytest.raises(json.JSONDecodeError):
                await send_command(temp_socket_path, "ping")
        finally:
            server.close()
            await server.wait_closed()
            Path(temp_socket_path).unlink(missing_ok=True)

    @pytest.mark.asyncio
    async def test_concurrent_requests(self, running_server: str) -> None:
        """Multiple concurrent send_command calls should work."""

        async def send_ping() -> dict:
            return await send_command(running_server, "ping")

        results = await asyncio.gather(send_ping(), send_ping(), send_ping())
        assert len(results) == 3
        for r in results:
            assert r["status"] == "ok"


class TestSendCommandTimeout:
    """Tests for timeout scenarios using monkeypatching."""

    @pytest.mark.asyncio
    async def test_timeout_on_connect(self, temp_socket_path: str) -> None:
        """send_command should raise TimeoutError when connection hangs."""
        mock_conn = AsyncMock(side_effect=asyncio.TimeoutError)
        Path(temp_socket_path).touch()
        with patch("aios.daemon.client.asyncio.open_unix_connection", mock_conn):
            with pytest.raises(TimeoutError):
                await send_command(temp_socket_path, "ping", timeout=0.1)

    @pytest.mark.asyncio
    async def test_timeout_is_configurable(self, temp_socket_path: str) -> None:
        """send_command should respect the timeout parameter."""
        mock_conn = AsyncMock(side_effect=asyncio.TimeoutError)
        Path(temp_socket_path).touch()
        with patch("aios.daemon.client.asyncio.open_unix_connection", mock_conn):
            with pytest.raises(TimeoutError):
                await send_command(temp_socket_path, "ping", timeout=0.001)

    @pytest.mark.asyncio
    async def test_timeout_on_read(self, temp_socket_path: str) -> None:
        """send_command should timeout when server never responds."""
        mock_reader = AsyncMock()
        mock_reader.read = AsyncMock(side_effect=asyncio.TimeoutError)
        mock_writer = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_writer.wait_closed = AsyncMock()
        mock_conn = AsyncMock(return_value=(mock_reader, mock_writer))
        Path(temp_socket_path).touch()
        with patch("aios.daemon.client.asyncio.open_unix_connection", mock_conn):
            with pytest.raises(TimeoutError):
                await send_command(temp_socket_path, "ping", timeout=0.1)


class TestSendCommandOSError:
    """Tests for OSError propagation."""

    @pytest.mark.asyncio
    async def test_socket_is_directory(self, temp_socket_path: str) -> None:
        """send_command should raise DaemonClientError when path is a directory."""
        Path(temp_socket_path).mkdir(parents=True)
        with pytest.raises(DaemonClientError, match="Failed to connect"):
            await send_command(temp_socket_path, "ping")


class TestSendCommandSync:
    """Tests for the synchronous wrapper.

    Note: Success-path tests use mocking because send_command_sync uses
    asyncio.run() internally, which creates a new event loop that blocks
    the thread. Real servers running in pytest's event loop can't accept
    connections while the new event loop is running.
    """

    def test_sync_socket_not_found(self, nonexistent_socket: str) -> None:
        """send_command_sync should raise DaemonClientError when socket missing."""
        with pytest.raises(DaemonClientError, match="not found"):
            send_command_sync(nonexistent_socket, "ping")

    def test_sync_success(self) -> None:
        """send_command_sync should delegate to send_command and return result."""
        expected = {"status": "ok", "data": {"message": "pong"}}
        with patch("aios.daemon.client.send_command", return_value=expected):
            response = send_command_sync("/tmp/test.sock", "ping")
            assert response == expected

    def test_sync_with_args(self) -> None:
        """send_command_sync should pass args to send_command."""
        expected = {"status": "ok", "data": {"echoed": "config"}}
        with patch("aios.daemon.client.send_command", return_value=expected) as mock:
            send_command_sync("/tmp/test.sock", "config", args={"k": "v"})
            # send_command is called with positional args matching the func signature
            mock.assert_called_once_with("/tmp/test.sock", "config", {"k": "v"}, 5.0)

    def test_sync_with_custom_timeout(self) -> None:
        """send_command_sync should pass custom timeout to send_command."""
        expected = {"status": "ok"}
        with patch("aios.daemon.client.send_command", return_value=expected) as mock:
            send_command_sync("/tmp/test.sock", "ping", timeout=2.0)
            mock.assert_called_once_with("/tmp/test.sock", "ping", None, 2.0)

    def test_sync_connection_refused(self, temp_socket_path: str) -> None:
        """send_command_sync should raise on refused connection."""
        Path(temp_socket_path).touch()
        with pytest.raises((DaemonClientError, OSError)):
            send_command_sync(temp_socket_path, "ping", timeout=0.5)
