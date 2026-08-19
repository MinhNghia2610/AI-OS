"""AIOS Application base — interface for applications running within AIOS.

Applications are long-lived processes that use the AI CEO, plugins,
and JARVIS infrastructure. They are launched as CEO background tasks
and can be monitored via the CEO's task registry.

The CEO continues running independently after app launch — apps do
not block the CEO's request processing pipeline.
"""

from __future__ import annotations

import logging
import time as time_module
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from aios.ceo.orchestrator import AICEO
from aios.events.bus import EventBus
from aios.events.event import AIOSEvent, EventCategory, EventPriority, EventTypes

logger = logging.getLogger("aios.apps")


class AppState(StrEnum):
    """Lifecycle states for an AIOS application."""

    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class AppConfig:
    """Configuration for an AIOS application.

    Attributes:
        app_id: Unique identifier for the app instance.
        name: Human-readable app name.
        version: App version string.
        description: Brief description of what the app does.
        tags: Tags for categorization and discovery.
        timeout_seconds: Maximum execution time before auto-cancellation.
        requires_network: Whether the app needs network access.
    """

    app_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    name: str = "unnamed"
    version: str = "1.0.0"
    description: str = ""
    tags: list[str] = field(default_factory=list)
    timeout_seconds: int = 600
    requires_network: bool = False


@dataclass
class AppResult:
    """Result from an AIOS application execution.

    Attributes:
        app_id: The app instance ID.
        success: Whether the app completed successfully.
        summary: Human-readable summary of what was done.
        output: Structured output data from the app.
        error: Error message if the app failed.
        duration_ms: Execution duration in milliseconds.
        artifacts: Files or data produced by the app.
    """

    app_id: str
    success: bool
    summary: str = ""
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0
    artifacts: dict[str, Any] = field(default_factory=dict)


class AIOSApp(ABC):
    """Base class for all AIOS applications.

    Applications run as CEO background tasks. They have access to the
    AI CEO for orchestration and the Event Bus for communication.

    The CEO continues running after apps are launched — apps are
    fully independent processes that report results back through
    the CEO's background task registry.

    Usage:
        class MyApp(AIOSApp):
            @property
            def config(self) -> AppConfig:
                return AppConfig(name="My App", ...)

            async def run(self, params: dict) -> AppResult:
                # App logic here
                return AppResult(app_id=self._config.app_id, success=True)
    """

    def __init__(
        self,
        ceo: AICEO,
        event_bus: EventBus | None = None,
        config: AppConfig | None = None,
    ) -> None:
        self._ceo = ceo
        self._event_bus = event_bus
        self._config = config or self.default_config()
        self._state = AppState.CREATED
        self._start_time: float = 0.0

    @property
    @abstractmethod
    def config(self) -> AppConfig:
        """Get the app configuration."""
        ...

    def default_config(self) -> AppConfig:
        """Default configuration if none provided."""
        return AppConfig(
            name=self.__class__.__name__,
            description=self.__doc__ or "",
        )

    @property
    def state(self) -> AppState:
        return self._state

    @property
    def app_id(self) -> str:
        return self._config.app_id

    # ── Lifecycle ──────────────────────────────────────────────────

    async def launch(self, params: dict[str, Any] | None = None) -> AppResult:
        """Launch the application.

        Transitions state to RUNNING, calls run(), and transitions
        to COMPLETED or FAILED.

        Args:
            params: Application parameters.

        Returns:
            AppResult with execution outcome.
        """
        self._state = AppState.RUNNING
        self._start_time = time_module.time()

        self._publish_event(
            EventTypes.APP_LAUNCHED,
            {
                "app_id": self._config.app_id,
                "name": self._config.name,
                "params": params or {},
            },
        )
        logger.info("App '%s' launched (id=%s)", self._config.name, self._config.app_id)

        try:
            result = await self.run(params or {})

            self._state = AppState.COMPLETED if result.success else AppState.FAILED
            result.duration_ms = (time_module.time() - self._start_time) * 1000

            self._publish_event(
                EventTypes.APP_STOPPED if result.success else EventTypes.APP_ERROR,
                {
                    "app_id": self._config.app_id,
                    "success": result.success,
                    "duration_ms": result.duration_ms,
                    "error": result.error,
                },
            )
            logger.info(
                "App '%s' %s in %.0fms",
                self._config.name,
                "completed" if result.success else "failed",
                result.duration_ms,
            )
            return result

        except Exception as e:
            self._state = AppState.FAILED
            duration = (time_module.time() - self._start_time) * 1000
            self._publish_event(
                EventTypes.APP_ERROR,
                {
                    "app_id": self._config.app_id,
                    "error": str(e),
                },
            )
            logger.exception("App '%s' failed: %s", self._config.name, e)
            return AppResult(
                app_id=self._config.app_id,
                success=False,
                error=str(e),
                duration_ms=duration,
            )

    async def cancel(self) -> None:
        """Cancel the running application."""
        self._state = AppState.CANCELLED
        logger.info("App '%s' cancelled", self._config.name)

    @abstractmethod
    async def run(self, params: dict[str, Any]) -> AppResult:
        """Execute the application logic.

        Args:
            params: Application parameters.

        Returns:
            AppResult with execution outcome.
        """
        ...

    # ── Helpers ───────────────────────────────────────────────────

    async def query_ceo(self, request: str) -> dict[str, Any]:
        """Query the AI CEO from within the app.

        Args:
            request: Request text for the CEO.

        Returns:
            The CEO's response dict.
        """
        return await self._ceo.process_request(request)

    async def query_ceo_background(self, request: str) -> str:
        """Submit a background query to the AI CEO.

        Args:
            request: Request text for the CEO.

        Returns:
            The background task ID for tracking.
        """
        task = await self._ceo.submit_background_request(request)
        return task.task_id

    def _publish_event(self, event_type: str, payload: Any) -> None:
        """Publish an event to the event bus."""
        if self._event_bus is None:
            return
        try:
            event = AIOSEvent.create(
                event_type=event_type,
                source=f"app:{self._config.app_id}",
                category=EventCategory.SYSTEM,
                payload=payload,
                priority=EventPriority.LOW,
            )
            import asyncio

            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self._event_bus.publish(event))
            except RuntimeError:
                self._event_bus.publish_sync(event)
        except Exception:
            pass
