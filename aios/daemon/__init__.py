"""AIOS daemon package — background process for the core platform."""

from aios.daemon.client import DaemonClientError, send_command, send_command_sync
from aios.daemon.server import DaemonServer

__all__ = [
    "DaemonClientError",
    "DaemonServer",
    "send_command",
    "send_command_sync",
]
