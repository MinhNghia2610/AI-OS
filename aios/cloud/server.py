"""AIOS Server — Headless server mode for remote AIOS execution.

Supports:
- Multi-device session orchestration
- Session transfer between devices
- WebSocket streaming for real-time sync
- Integration with SyncEngine for state persistence
- Device-aware session management
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aios.ceo.orchestrator import AICEO

logger = logging.getLogger(__name__)


@dataclass
class ServerConfig:
    """Configuration for the AIOS Cloud server.

    Attributes:
        host: Bind address (default: 127.0.0.1 for security).
        port: Listen port.
        max_sessions: Maximum concurrent sessions.
        session_timeout_minutes: Session idle timeout in minutes.
        require_auth: Whether API key authentication is required.
        api_keys: List of valid API keys (if auth is required).
        enable_sync: Whether to enable sync engine integration.
        enable_websocket: Whether to enable WebSocket streaming.
        data_dir: Directory for server data storage.
    """

    host: str = "127.0.0.1"
    port: int = 8766
    max_sessions: int = 100
    session_timeout_minutes: int = 60
    require_auth: bool = True
    api_keys: list[str] = field(default_factory=list)
    enable_sync: bool = True
    enable_websocket: bool = True
    data_dir: str = "~/.aios/cloud"


@dataclass
class Session:
    """A client session connected to the AIOS server.

    Attributes:
        session_id: Unique session identifier.
        client_id: Client (device) identifier.
        user_id: User identifier.
        created_at: When the session was created.
        last_active: When the session was last active.
        metadata: Arbitrary metadata for the session.
        is_active: Whether the session is currently active.
        device_id: Device ID of the connected client.
        transfer_token: Token for session transfer between devices.
        state: Serialized session state for transfer.
    """

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    client_id: str = ""
    user_id: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_active: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = field(default_factory=dict)
    is_active: bool = True
    device_id: str = ""
    transfer_token: str = ""
    state: dict[str, Any] = field(default_factory=dict)


class AIOSServer:
    """Headless AIOS server for remote execution and multi-device orchestration.

    Manages client sessions across devices, processes requests through
    the AI CEO, and supports session transfer between devices for
    seamless multi-device experiences.

    Features:
    - Session creation, tracking, and timeout
    - Cross-device session transfer
    - WebSocket streaming support for real-time communication
    - Integration with SyncEngine for state persistence
    """

    def __init__(
        self,
        config: ServerConfig | None = None,
        ceo: AICEO | None = None,
    ) -> None:
        self._config = config or ServerConfig()
        self._ceo = ceo or AICEO()
        self._sessions: dict[str, Session] = {}
        self._device_sessions: dict[str, list[str]] = {}  # device_id -> [session_ids]
        self._is_running = False
        self._websocket_connections: dict[str, list[Any]] = {}
        self._start_time: float = 0.0

    # ── Server Lifecycle ──────────────────────────────────────────

    async def start(self) -> None:
        """Start the AIOS server."""
        self._is_running = True
        self._start_time = time.time()
        logger.info(
            "AIOS Server started on %s:%d (sessions=%d, ws=%s)",
            self._config.host,
            self._config.port,
            self._config.max_sessions,
            self._config.enable_websocket,
        )

    async def stop(self) -> None:
        """Stop the AIOS server."""
        self._is_running = False
        for session in list(self._sessions.values()):
            session.is_active = False
        self._device_sessions.clear()
        self._websocket_connections.clear()
        logger.info("AIOS Server stopped (%d sessions terminated)", len(self._sessions))
        self._sessions.clear()

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def uptime_seconds(self) -> float:
        """Get server uptime in seconds."""
        return time.time() - self._start_time if self._start_time > 0 else 0.0

    # ── Session Management ────────────────────────────────────────

    def create_session(
        self,
        client_id: str,
        user_id: str = "",
        metadata: dict[str, Any] | None = None,
        device_id: str = "",
    ) -> Session:
        """Create a new client session.

        Args:
            client_id: Client identifier.
            user_id: Optional user identifier.
            metadata: Optional session metadata.
            device_id: Optional device ID of the connected client.

        Returns:
            The created Session.
        """
        if len(self._sessions) >= self._config.max_sessions:
            self._cleanup_stale_sessions()

        session = Session(
            client_id=client_id,
            user_id=user_id,
            metadata=metadata or {},
            device_id=device_id,
        )
        self._sessions[session.session_id] = session

        # Track device sessions
        if device_id:
            if device_id not in self._device_sessions:
                self._device_sessions[device_id] = []
            self._device_sessions[device_id].append(session.session_id)

        logger.info(
            "Session created: %s (client=%s, device=%s)",
            session.session_id,
            client_id,
            device_id or "unknown",
        )
        return session

    def get_session(self, session_id: str) -> Session | None:
        """Get a session by ID.

        Updates last_active timestamp if the session is active.

        Args:
            session_id: Session ID to retrieve.

        Returns:
            The Session if found and active, None otherwise.
        """
        session = self._sessions.get(session_id)
        if session and session.is_active:
            session.last_active = datetime.now(UTC)
            return session
        return None

    def get_sessions_for_device(self, device_id: str) -> list[Session]:
        """Get all sessions for a specific device.

        Args:
            device_id: Device ID to query.

        Returns:
            List of active sessions for the device.
        """
        session_ids = self._device_sessions.get(device_id, [])
        return [
            self._sessions[sid]
            for sid in session_ids
            if sid in self._sessions and self._sessions[sid].is_active
        ]

    def end_session(self, session_id: str) -> bool:
        """End a client session.

        Args:
            session_id: Session ID to end.

        Returns:
            True if the session was found and ended.
        """
        session = self._sessions.get(session_id)
        if session:
            session.is_active = False

            # Remove from device tracking
            if session.device_id:
                device_sessions = self._device_sessions.get(session.device_id, [])
                if session_id in device_sessions:
                    device_sessions.remove(session_id)

            del self._sessions[session_id]
            logger.info("Session ended: %s", session_id)
            return True
        return False

    def _cleanup_stale_sessions(self) -> int:
        """Remove sessions that have timed out.

        Returns:
            Number of stale sessions cleaned up.
        """
        now = datetime.now(UTC)
        timeout_seconds = self._config.session_timeout_minutes * 60
        stale = [
            sid
            for sid, session in self._sessions.items()
            if (now - session.last_active).total_seconds() > timeout_seconds
        ]
        for sid in stale:
            self.end_session(sid)
        if stale:
            logger.info("Cleaned up %d stale sessions", len(stale))
        return len(stale)

    def get_active_sessions(self) -> list[Session]:
        """Get all active sessions.

        Returns:
            List of all currently active sessions.
        """
        self._cleanup_stale_sessions()
        return [s for s in self._sessions.values() if s.is_active]

    def get_session_count(self) -> int:
        """Get the number of active sessions."""
        return len(self.get_active_sessions())

    def get_active_device_count(self) -> int:
        """Get the number of unique devices with active sessions."""
        devices: set[str] = set()
        for session in self.get_active_sessions():
            if session.device_id:
                devices.add(session.device_id)
        return len(devices)

    # ── Session Transfer (Cross-Device) ───────────────────────────

    def prepare_session_transfer(self, session_id: str) -> dict[str, Any] | None:
        """Prepare a session for transfer to another device.

        Generates a transfer token and serializes the session state
        so it can be picked up by another device.

        Args:
            session_id: Session ID to transfer.

        Returns:
            Transfer state dict with token and session data, or None
            if the session was not found.
        """
        session = self.get_session(session_id)
        if session is None:
            return None

        # Generate transfer token
        transfer_token = uuid.uuid4().hex[:24]
        session.transfer_token = transfer_token

        # Capture session state for transfer
        transfer_state = {
            "session_id": session.session_id,
            "user_id": session.user_id,
            "metadata": session.metadata,
            "transfer_token": transfer_token,
            "original_device_id": session.device_id,
            "transferred_at": time.time(),
            "state": session.state,
        }

        logger.info(
            "Session transfer prepared: %s -> token=%s",
            session_id,
            transfer_token[:8],
        )
        return transfer_state

    def accept_session_transfer(
        self,
        transfer_token: str,
        target_device_id: str,
    ) -> Session | None:
        """Accept a transferred session on a new device.

        Finds the session by transfer token and updates its
        device_id to the new device.

        Args:
            transfer_token: Transfer token from prepare_session_transfer().
            target_device_id: Device ID of the receiving device.

        Returns:
            The transferred Session, or None if the token is invalid.
        """
        for session in self._sessions.values():
            if session.transfer_token == transfer_token and session.is_active:
                # Update device association
                old_device = session.device_id
                session.device_id = target_device_id
                session.transfer_token = ""  # Consume the token
                session.last_active = datetime.now(UTC)

                # Update device session tracking
                if old_device and old_device in self._device_sessions:
                    device_sessions = self._device_sessions[old_device]
                    if session.session_id in device_sessions:
                        device_sessions.remove(session.session_id)

                if target_device_id not in self._device_sessions:
                    self._device_sessions[target_device_id] = []
                self._device_sessions[target_device_id].append(session.session_id)

                logger.info(
                    "Session %s transferred from device %s to %s",
                    session.session_id,
                    old_device or "unknown",
                    target_device_id,
                )
                return session

        logger.warning("Invalid transfer token: %s", transfer_token[:8])
        return None

    # ── WebSocket Connection Tracking ─────────────────────────────

    def register_websocket(self, session_id: str, websocket: Any) -> None:
        """Register a WebSocket connection for a session.

        Args:
            session_id: Session ID.
            websocket: WebSocket connection object.
        """
        if session_id not in self._websocket_connections:
            self._websocket_connections[session_id] = []
        self._websocket_connections[session_id].append(websocket)

    def unregister_websocket(self, session_id: str, websocket: Any) -> None:
        """Unregister a WebSocket connection.

        Args:
            session_id: Session ID.
            websocket: WebSocket connection to remove.
        """
        connections = self._websocket_connections.get(session_id, [])
        if websocket in connections:
            connections.remove(websocket)

    async def broadcast_to_session(
        self,
        session_id: str,
        message: dict[str, Any],
    ) -> int:
        """Broadcast a message to all WebSocket connections for a session.

        Args:
            session_id: Target session ID.
            message: Message dict to broadcast.

        Returns:
            Number of connections the message was sent to.
        """
        connections = self._websocket_connections.get(session_id, [])
        sent = 0
        for ws in connections:
            try:
                await ws.send_json(message)
                sent += 1
            except AttributeError:
                try:
                    data = json.dumps(message)
                    await ws.send_text(data)
                    sent += 1
                except Exception:
                    pass
            except Exception as e:
                logger.debug("Failed to broadcast to session %s: %s", session_id, e)
        return sent

    async def broadcast_to_device(
        self,
        device_id: str,
        message: dict[str, Any],
    ) -> int:
        """Broadcast a message to all sessions for a device.

        Args:
            device_id: Target device ID.
            message: Message dict to broadcast.

        Returns:
            Number of sessions messaged.
        """
        sessions = self.get_sessions_for_device(device_id)
        total = 0
        for session in sessions:
            total += await self.broadcast_to_session(session.session_id, message)
        return total

    # ── Request Processing ────────────────────────────────────────

    async def process_request(
        self,
        request_text: str,
        session_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Process a request through the AI CEO.

        Args:
            request_text: User request text.
            session_id: Optional session ID for context.
            context: Optional additional context.

        Returns:
            The CEO's response dict.
        """
        context = context or {}

        if session_id:
            session = self.get_session(session_id)
            if session:
                context["session_id"] = session_id
                context["user_id"] = session.user_id
                context["device_id"] = session.device_id

        return await self._ceo.process_request(request_text, context)

    # ── Server Stats ──────────────────────────────────────────────

    def get_server_stats(self) -> dict[str, Any]:
        """Get server statistics.

        Returns:
            Dict with server status, session stats, and agent info.
        """
        active_sessions = self.get_active_sessions()
        return {
            "is_running": self._is_running,
            "uptime_seconds": self.uptime_seconds,
            "active_sessions": len(active_sessions),
            "active_devices": self.get_active_device_count(),
            "max_sessions": self._config.max_sessions,
            "websocket_connections": sum(
                len(conns) for conns in self._websocket_connections.values()
            ),
            "agents": self._ceo.get_agent_stats(),
        }

    def authenticate(self, api_key: str) -> bool:
        """Authenticate a client with an API key.

        Args:
            api_key: The API key to validate.

        Returns:
            True if authenticated (or auth is disabled).
        """
        if not self._config.require_auth:
            return True
        return api_key in self._config.api_keys

    def add_api_key(self, api_key: str) -> None:
        """Add an API key for authentication.

        Args:
            api_key: API key to add.
        """
        if api_key not in self._config.api_keys:
            self._config.api_keys.append(api_key)
            logger.info("Added API key")

    def remove_api_key(self, api_key: str) -> bool:
        """Remove an API key.

        Args:
            api_key: API key to remove.

        Returns:
            True if the key was found and removed.
        """
        if api_key in self._config.api_keys:
            self._config.api_keys.remove(api_key)
            logger.info("Removed API key")
            return True
        return False


async def start_server(
    host: str = "0.0.0.0",
    port: int = 8766,
    ceo: AICEO | None = None,
    require_auth: bool = True,
    api_keys: list[str] | None = None,
) -> AIOSServer:
    """Create and start an AIOS server.

    Args:
        host: Bind address.
        port: Listen port.
        ceo: Optional AI CEO instance.
        require_auth: Whether authentication is required.
        api_keys: Optional list of API keys.

    Returns:
        A running AIOSServer instance.
    """
    config = ServerConfig(
        host=host,
        port=port,
        require_auth=require_auth,
        api_keys=api_keys or [],
    )
    server = AIOSServer(config=config, ceo=ceo)
    await server.start()
    return server
