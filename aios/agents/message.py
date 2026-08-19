"""Agent Communication Protocol — structured message passing between agents."""

from __future__ import annotations

import asyncio
import enum
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


class MessageType(enum.Enum):
    """Types of messages in the agent communication protocol."""

    REQUEST = "request"
    RESPONSE = "response"
    STREAM_CHUNK = "stream_chunk"
    STREAM_END = "stream_end"
    CANCEL = "cancel"
    ERROR = "error"
    HEARTBEAT = "heartbeat"
    STATUS = "status"
    LOG = "log"


class MessagePriority(enum.Enum):
    """Priority levels for agent messages."""

    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


@dataclass
class AgentMessage:
    """A structured message between agents or between CEO and agents."""

    message_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    message_type: MessageType = MessageType.REQUEST
    priority: MessagePriority = MessagePriority.NORMAL
    source_id: str = ""
    target_id: str = ""
    correlation_id: str | None = None  # Links related messages
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    ttl_seconds: int | None = None  # Message expiry

    def is_expired(self) -> bool:
        if self.ttl_seconds is None:
            return False
        elapsed = (datetime.now(UTC) - self.timestamp).total_seconds()
        return elapsed > self.ttl_seconds

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "message_type": self.message_type.value,
            "priority": self.priority.value,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "correlation_id": self.correlation_id,
            "payload": self.payload,
            "timestamp": self.timestamp.isoformat(),
            "ttl_seconds": self.ttl_seconds,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AgentMessage:
        return cls(
            message_id=data.get("message_id", uuid.uuid4().hex[:16]),
            message_type=MessageType(data.get("message_type", "request")),
            priority=MessagePriority(data.get("priority", 1)),
            source_id=data.get("source_id", ""),
            target_id=data.get("target_id", ""),
            correlation_id=data.get("correlation_id"),
            payload=data.get("payload", {}),
            timestamp=datetime.fromisoformat(data["timestamp"])
            if "timestamp" in data
            else datetime.now(UTC),
            ttl_seconds=data.get("ttl_seconds"),
        )


class AgentMessageBus:
    """In-memory message bus for agent-to-agent and CEO-to-agent communication.

    Supports request/response and pub/sub patterns with timeout and cancellation.
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[AgentMessage], Any]]] = {}
        self._pending_requests: dict[str, asyncio.Future[AgentMessage]] = {}

    async def publish(self, message: AgentMessage) -> None:
        """Publish a message to all subscribers of the target."""
        if message.is_expired():
            logger.warning("Dropping expired message: %s", message.message_id)
            return

        # Deliver to target subscribers
        subscribers = self._subscribers.get(message.target_id, [])
        for handler in subscribers:
            try:
                await handler(message)
            except Exception:
                logger.exception("Handler error for message %s", message.message_id)

        # Also deliver to wildcard subscribers
        wildcard = self._subscribers.get("*", [])
        for handler in wildcard:
            try:
                await handler(message)
            except Exception:
                logger.exception("Wildcard handler error for %s", message.message_id)

        # Resolve pending requests only for response-type messages
        if message.correlation_id and message.correlation_id in self._pending_requests:
            if message.message_type in (
                MessageType.RESPONSE,
                MessageType.STREAM_END,
                MessageType.ERROR,
            ):
                future = self._pending_requests.pop(message.correlation_id)
                if not future.done():
                    future.set_result(message)

    def subscribe(self, target_id: str, handler: Callable[[AgentMessage], Any]) -> None:
        """Subscribe a handler to messages for a specific target."""
        if target_id not in self._subscribers:
            self._subscribers[target_id] = []
        self._subscribers[target_id].append(handler)

    def unsubscribe(self, target_id: str, handler: Callable[[AgentMessage], Any]) -> None:
        """Unsubscribe a handler from a target."""
        if target_id in self._subscribers:
            self._subscribers[target_id] = [
                h for h in self._subscribers[target_id] if h is not handler
            ]

    async def request(
        self,
        message: AgentMessage,
        timeout_seconds: float = 30.0,
    ) -> AgentMessage | None:
        """Send a request and wait for a response."""
        correlation_id = message.correlation_id or message.message_id
        message.correlation_id = correlation_id
        future: asyncio.Future[AgentMessage] = asyncio.Future()
        self._pending_requests[correlation_id] = future

        await self.publish(message)

        try:
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        except TimeoutError:
            self._pending_requests.pop(correlation_id, None)
            logger.warning("Request timed out: %s", message.message_id)
            return None

    def cancel_request(self, correlation_id: str) -> None:
        """Cancel a pending request."""
        if correlation_id in self._pending_requests:
            future = self._pending_requests.pop(correlation_id)
            if not future.done():
                future.cancel()
