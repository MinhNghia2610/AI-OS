"""Daemon IPC client — used by the CLI to communicate with aiosd."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any


class DaemonClientError(Exception):
    """Raised when communication with the daemon fails."""


async def send_command(
    socket_path: str,
    command: str,
    args: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Send a command to the daemon over the Unix socket.

    Args:
        socket_path: Path to the daemon Unix socket.
        command: Command to execute (e.g., 'ping', 'status').
        args: Optional arguments for the command.
        timeout: Connection timeout in seconds.

    Returns:
        Response dict from the daemon.

    Raises:
        DaemonClientError: If connection or communication fails.
        TimeoutError: If the daemon doesn't respond in time.
    """
    socket_path_obj = Path(socket_path)
    if not socket_path_obj.exists():
        msg = (
            f"Daemon socket not found at '{socket_path}'.\n"
            f"  Start the daemon with: [cyan]aios run --foreground[/cyan]"
        )
        raise DaemonClientError(msg)

    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(socket_path)),
            timeout=timeout,
        )

        request = json.dumps({"command": command, "args": args or {}})
        writer.write(request.encode())
        await writer.drain()

        response_data = await asyncio.wait_for(reader.read(4096), timeout=timeout)
        response = json.loads(response_data.decode())

        writer.close()
        await writer.wait_closed()

        return response  # type: ignore[no-any-return]

    except TimeoutError:
        msg = f"Daemon did not respond within {timeout}s"
        raise TimeoutError(msg) from None
    except ConnectionRefusedError:
        msg = f"Connection refused at '{socket_path}'.\n  The daemon may have stopped."
        raise DaemonClientError(msg) from None
    except OSError as e:
        msg = f"Failed to connect to daemon: {e}"
        raise DaemonClientError(msg) from e


def send_command_sync(
    socket_path: str,
    command: str,
    args: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Synchronous wrapper around send_command for CLI use.

    ⚠ Must only be called from synchronous contexts (CLI commands).
    For async contexts, use ``await send_command()`` directly.

    Args:
        socket_path: Path to the daemon Unix socket.
        command: Command to execute.
        args: Optional arguments.
        timeout: Connection timeout.

    Returns:
        Response dict from the daemon.
    """
    return asyncio.run(send_command(socket_path, command, args, timeout))
