"""AIOS event system — core event types, schemas, and validation.

Defines the fundamental event structures used across the entire
AIOS platform, following the event schema defined in ADR-003.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class EventPriority(StrEnum):
    """Priority levels for event processing."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DeliveryGuarantee(StrEnum):
    """Delivery guarantees for event subscriptions."""

    AT_MOST_ONCE = "at_most_once"  # Fire and forget
    AT_LEAST_ONCE = "at_least_once"  # Retry until acknowledged
    EXACTLY_ONCE = "exactly_once"  # Deduplicated delivery


class EventCategory(StrEnum):
    """Categories of system events."""

    USER = "user"
    AGENT = "agent"
    WORKFLOW = "workflow"
    SYSTEM = "system"
    MEMORY = "memory"
    PLUGIN = "plugin"
    ERROR = "error"


@dataclass
class EventMetadata:
    """Metadata associated with every event."""

    priority: EventPriority = EventPriority.MEDIUM
    ttl_seconds: int | None = None  # Time-to-live (None = no expiry)
    max_retries: int = 0  # Max delivery retries (0 = no retry)
    auth_user_id: str = ""
    auth_session_id: str = ""
    auth_permissions: list[str] = field(default_factory=list)

    @classmethod
    def system(cls) -> EventMetadata:
        """Create metadata for system-generated events."""
        return cls(
            priority=EventPriority.HIGH,
            auth_user_id="system",
            auth_session_id="system",
        )


@dataclass
class AIOSEvent:
    """A single event in the AIOS event-driven architecture.

    Every inter-component communication flows through events.
    Events are immutable, timestamped, and traceable.

    Attributes:
        id: Unique event identifier.
        type: Event type string (e.g., 'task.completed', 'agent.error').
        source: Source component (e.g., 'agent:developer', 'system:ceo').
        category: Event category for routing.
        payload: Arbitrary JSON-serializable data.
        timestamp: When the event was created.
        version: Event schema version.
        trace_id: Distributed tracing identifier.
        parent_event_id: Optional parent event for causal chains.
        metadata: Delivery and auth metadata.
    """

    id: str
    type: str
    source: str
    category: EventCategory
    payload: Any
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    version: int = 1
    trace_id: str | None = None
    parent_event_id: str | None = None
    metadata: EventMetadata = field(default_factory=EventMetadata)

    @classmethod
    def create(
        cls,
        event_type: str,
        source: str,
        category: EventCategory,
        payload: Any,
        *,
        trace_id: str | None = None,
        parent_event_id: str | None = None,
        priority: EventPriority = EventPriority.MEDIUM,
        ttl_seconds: int | None = None,
        max_retries: int = 0,
        **extra_meta: Any,
    ) -> AIOSEvent:
        """Factory method for creating a new event.

        Args:
            event_type: Event type string.
            source: Source component identifier.
            category: Event category.
            payload: Event payload data.
            trace_id: Distributed tracing ID.
            parent_event_id: Optional parent event ID.
            priority: Delivery priority.
            ttl_seconds: Optional time-to-live.
            max_retries: Maximum delivery retries.
            **extra_meta: Additional metadata fields.

        Returns:
            A new AIOSEvent with auto-generated ID and timestamp.
        """
        return cls(
            id=uuid.uuid4().hex[:24],
            type=event_type,
            source=source,
            category=category,
            payload=payload,
            trace_id=trace_id or uuid.uuid4().hex[:16],
            parent_event_id=parent_event_id,
            metadata=EventMetadata(
                priority=priority,
                ttl_seconds=ttl_seconds,
                max_retries=max_retries,
                **extra_meta,
            ),
        )

    @classmethod
    def system_event(
        cls,
        event_type: str,
        payload: Any,
        *,
        source: str = "system",
        **kwargs: Any,
    ) -> AIOSEvent:
        """Create a system-generated event with default metadata."""
        return cls.create(
            event_type=event_type,
            source=source,
            category=EventCategory.SYSTEM,
            payload=payload,
            priority=EventPriority.HIGH,
            **kwargs,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize event to a dict (JSON-compatible)."""
        return {
            "id": self.id,
            "type": self.type,
            "source": self.source,
            "category": self.category.value,
            "payload": self.payload,
            "timestamp": self.timestamp.isoformat(),
            "version": self.version,
            "trace_id": self.trace_id,
            "parent_event_id": self.parent_event_id,
            "metadata": {
                "priority": self.metadata.priority.value,
                "ttl_seconds": self.metadata.ttl_seconds,
                "max_retries": self.metadata.max_retries,
                "auth_user_id": self.metadata.auth_user_id,
                "auth_session_id": self.metadata.auth_session_id,
                "auth_permissions": self.metadata.auth_permissions,
            },
        }


# Pre-defined event types used across the system
class EventTypes:
    """Well-known event type constants."""

    # User events
    USER_REQUEST = "user.request"
    USER_APPROVE = "user.approve"
    USER_REJECT = "user.reject"
    USER_CANCEL = "user.cancel"
    USER_FEEDBACK = "user.feedback"

    # Agent events
    AGENT_TASK_START = "agent.task.start"
    AGENT_TASK_COMPLETE = "agent.task.complete"
    AGENT_TASK_FAIL = "agent.task.fail"
    AGENT_TASK_PROGRESS = "agent.task.progress"
    AGENT_ERROR = "agent.error"

    # Workflow events
    WORKFLOW_CREATED = "workflow.created"
    WORKFLOW_STARTED = "workflow.started"
    WORKFLOW_COMPLETED = "workflow.completed"
    WORKFLOW_FAILED = "workflow.failed"
    WORKFLOW_CANCELLED = "workflow.cancelled"
    WORKFLOW_PROGRESS = "workflow.progress"
    TASK_CREATED = "task.created"
    TASK_STARTED = "task.started"
    TASK_COMPLETED = "task.completed"
    TASK_FAILED = "task.failed"
    TASK_CANCELLED = "task.cancelled"
    TASK_BLOCKED = "task.blocked"
    TASK_UNBLOCKED = "task.unblocked"

    # System events
    SYSTEM_BOOT = "system.boot"
    SYSTEM_SHUTDOWN = "system.shutdown"
    SYSTEM_ERROR = "system.error"
    SYSTEM_HEARTBEAT = "system.heartbeat"

    # Memory events
    MEMORY_STORE = "memory.store"
    MEMORY_RECALL = "memory.recall"
    MEMORY_EVICT = "memory.evict"

    # Plugin events
    PLUGIN_LOADED = "plugin.loaded"
    PLUGIN_ERROR = "plugin.error"
    PLUGIN_UNLOADED = "plugin.unloaded"

    # System monitoring events
    MONITOR_CPU = "monitor.cpu"
    MONITOR_MEMORY = "monitor.memory"
    MONITOR_DISK = "monitor.disk"
    MONITOR_ALERT = "monitor.alert"
    MONITOR_SNAPSHOT = "monitor.snapshot"

    # Desktop events
    DESKTOP_THEME_CHANGE = "desktop.theme_change"
    DESKTOP_APP_LAUNCH = "desktop.app_launch"
    DESKTOP_WINDOW_FOCUS = "desktop.window_focus"
    DESKTOP_WORKSPACE_CHANGE = "desktop.workspace_change"

    # CEO events
    CEO_PLAN_CREATED = "ceo.plan.created"
    CEO_PLAN_STARTED = "ceo.plan.started"
    CEO_PLAN_COMPLETED = "ceo.plan.completed"
    CEO_PLAN_FAILED = "ceo.plan.failed"
    CEO_TASK_SUBMITTED = "ceo.task.submitted"
    CEO_TASK_PROGRESS = "ceo.task.progress"
    CEO_TASK_COMPLETED = "ceo.task.completed"
    CEO_TASK_FAILED = "ceo.task.failed"
    CEO_HEARTBEAT = "ceo.heartbeat"

    # Git / code review events
    GIT_COMMIT_DETECTED = "git.commit.detected"
    GIT_DIFF_ANALYZED = "git.diff.analyzed"
    GIT_REVIEW_RESULT = "git.review.result"
    GIT_POLL_STARTED = "git.poll.started"
    GIT_POLL_COMPLETED = "git.poll.completed"
    GIT_ERROR = "git.error"
    GIT_MULTIREPO_STATUS = "git.multirepo.status"
    GIT_MULTIREPO_REPO_ERROR = "git.multirepo.repo_error"

    # Application events
    APP_LAUNCHED = "app.launched"
    APP_STOPPED = "app.stopped"
    APP_ERROR = "app.error"
    APP_OUTPUT = "app.output"

    # CI/CD pipeline events
    PIPELINE_STARTED = "pipeline.started"
    PIPELINE_COMPLETED = "pipeline.completed"
    PIPELINE_FAILED = "pipeline.failed"
    PIPELINE_SKIPPED = "pipeline.skipped"
    PIPELINE_STAGE_STARTED = "pipeline.stage.started"
    PIPELINE_STAGE_COMPLETED = "pipeline.stage.completed"
    PIPELINE_STAGE_FAILED = "pipeline.stage.failed"
