"""Desktop Widget System for JARVIS — Reactive UI widgets with event bus integration.

Provides:
- Widget base class with reactive state and auto-refresh
- Pre-built widgets: Clock, System Monitor, Agent Status, Quick Actions, Notifications
- Widget registry for managing active widgets
- Event bus integration for real-time updates
- Layout management with configurable grid positions
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Timer
from typing import Any

logger = logging.getLogger(__name__)


# ── Widget Types & States ──────────────────────────────────────────────


class WidgetSize(StrEnum):
    """Size presets for desktop widgets."""

    SMALL = "small"  # 1x1 grid cell
    MEDIUM = "medium"  # 2x1 grid cells
    LARGE = "large"  # 2x2 grid cells
    WIDE = "wide"  # 3x1 grid cells


class WidgetPosition:
    """Position of a widget in the desktop grid."""

    def __init__(self, x: int = 0, y: int = 0, width: int = 1, height: int = 1) -> None:
        self.x = x
        self.y = y
        self.width = width
        self.height = height

    def to_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}

    @classmethod
    def from_dict(cls, data: dict[str, int]) -> WidgetPosition:
        return cls(
            x=data.get("x", 0),
            y=data.get("y", 0),
            width=data.get("width", 1),
            height=data.get("height", 1),
        )


@dataclass
class WidgetState:
    """Reactive state container for a widget."""

    visible: bool = True
    refresh_interval: float = 5.0  # seconds
    last_refresh: float = 0.0
    error: str | None = None
    loading: bool = False
    data: dict[str, Any] = field(default_factory=dict)


# ── Widget Base Class ──────────────────────────────────────────────────


class DesktopWidget:
    """Base class for all desktop widgets.

    Features:
    - Reactive state management with auto-notify
    - Configurable refresh intervals
    - Event bus subscription for real-time updates
    - JSON-serializable for persistence
    - Built-in error handling and loading states
    """

    def __init__(
        self,
        widget_id: str,
        title: str = "",
        size: WidgetSize = WidgetSize.MEDIUM,
        position: WidgetPosition | None = None,
    ) -> None:
        self._id = widget_id
        self._title = title or widget_id
        self._size = size
        self._position = position or WidgetPosition()
        self._state = WidgetState()
        self._on_change: list[Callable[[], None]] = []
        self._refresh_timer: Timer | None = None
        self._subscriptions: list[dict[str, Any]] = []
        self._event_bus: Any = None

    # ── Properties ──────────────────────────────────────────────────

    @property
    def widget_id(self) -> str:
        return self._id

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        self._title = value
        self._notify()

    @property
    def size(self) -> WidgetSize:
        return self._size

    @size.setter
    def size(self, value: WidgetSize) -> None:
        self._size = value
        self._notify()

    @property
    def position(self) -> WidgetPosition:
        return self._position

    @position.setter
    def position(self, value: WidgetPosition) -> None:
        self._position = value
        self._notify()

    @property
    def visible(self) -> bool:
        return self._state.visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._state.visible = value
        self._notify()

    @property
    def data(self) -> dict[str, Any]:
        return self._state.data

    @property
    def error(self) -> str | None:
        return self._state.error

    @property
    def loading(self) -> bool:
        return self._state.loading

    @property
    def refresh_interval(self) -> float:
        return self._state.refresh_interval

    @refresh_interval.setter
    def refresh_interval(self, value: float) -> None:
        self._state.refresh_interval = value
        if self._refresh_timer:
            self._stop_refresh()
            self._start_refresh()

    # ── State Management ────────────────────────────────────────────

    def set_data(self, data: dict[str, Any]) -> None:
        """Update widget data and notify listeners."""
        self._state.data = data
        self._state.last_refresh = time.time()
        self._state.loading = False
        self._state.error = None
        self._notify()

    def set_error(self, error: str) -> None:
        """Set widget to error state."""
        self._state.error = error
        self._state.loading = False
        self._notify()

    def set_loading(self, loading: bool = True) -> None:
        """Set widget to loading state."""
        self._state.loading = loading
        self._notify()

    # ── Change Listeners ────────────────────────────────────────────

    def on_change(self, callback: Callable[[], None]) -> None:
        """Register a callback for state changes."""
        self._on_change.append(callback)

    def _notify(self) -> None:
        """Notify all change listeners."""
        for callback in self._on_change:
            try:
                callback()
            except Exception as e:
                logger.warning("Widget change callback error: %s", e)

    # ── Refresh Cycle ───────────────────────────────────────────────

    def refresh(self) -> dict[str, Any] | None:
        """Refresh widget data. Override in subclasses.

        Returns:
            New data dict, or None if no update needed.
        """
        return None

    def _start_refresh(self) -> None:
        """Start periodic refresh timer."""
        if self._state.refresh_interval <= 0:
            return

        def _do_refresh() -> None:
            try:
                data = self.refresh()
                if data is not None:
                    self.set_data(data)
            except Exception as e:
                self.set_error(str(e))
            if self._state.visible:
                self._refresh_timer = Timer(self._state.refresh_interval, _do_refresh)
                self._refresh_timer.daemon = True
                self._refresh_timer.start()

        self._refresh_timer = Timer(0.1, _do_refresh)
        self._refresh_timer.daemon = True
        self._refresh_timer.start()

    def _stop_refresh(self) -> None:
        """Stop periodic refresh timer."""
        if self._refresh_timer:
            self._refresh_timer.cancel()
            self._refresh_timer = None

    # ── Event Bus Integration ───────────────────────────────────────

    def connect_event_bus(self, event_bus: Any) -> None:
        """Connect widget to the event bus for real-time updates.

        Args:
            event_bus: EventBus instance to subscribe to.
        """
        self._event_bus = event_bus
        for sub in self._subscriptions:
            event_bus.subscribe(sub["type"], sub["handler"])

    def disconnect_event_bus(self) -> None:
        """Disconnect from event bus."""
        if self._event_bus:
            for sub in self._subscriptions:
                self._event_bus.unsubscribe(sub["type"], sub["handler"])
            self._event_bus = None

    def _subscribe(self, event_type: str, handler: Callable[[Any], None]) -> None:
        """Register an event subscription (will be activated on connect)."""
        self._subscriptions.append({"type": event_type, "handler": handler})

    # ── Serialization ───────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Serialize widget configuration to dict."""
        return {
            "id": self._id,
            "title": self._title,
            "size": self._size.value,
            "position": self._position.to_dict(),
            "visible": self._state.visible,
            "refresh_interval": self._state.refresh_interval,
            "data": self._state.data,
            "type": self.__class__.__name__,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DesktopWidget:
        """Deserialize widget from dict.

        Uses DesktopWidget.__init__ directly to avoid kwargs conflicts
        with subclasses that override __init__ with different defaults.
        """
        position = WidgetPosition.from_dict(data.get("position", {}))
        widget = cls.__new__(cls)
        DesktopWidget.__init__(
            widget,
            widget_id=data.get("id", ""),
            title=data.get("title", ""),
            size=WidgetSize(data.get("size", "medium")),
            position=position,
        )
        widget._state.visible = data.get("visible", True)
        widget._state.refresh_interval = data.get("refresh_interval", 5.0)
        widget._state.data = data.get("data", {})
        return widget

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} '{self._id}' [{self._size}]>"


# ── Pre-built Widgets ──────────────────────────────────────────────────


class ClockWidget(DesktopWidget):
    """Displays current date and time with live updates."""

    def __init__(self, widget_id: str = "clock", **kwargs: Any) -> None:
        super().__init__(widget_id, title="Clock", size=WidgetSize.SMALL, **kwargs)
        self._state.refresh_interval = 1.0  # Update every second

    def refresh(self) -> dict[str, Any]:
        from datetime import datetime

        now = datetime.now()
        return {
            "time": now.strftime("%H:%M:%S"),
            "date": now.strftime("%A, %B %d, %Y"),
            "iso": now.isoformat(),
            "timestamp": now.timestamp(),
        }


class SystemMonitorWidget(DesktopWidget):
    """Real-time system resource monitoring widget."""

    def __init__(self, widget_id: str = "system_monitor", **kwargs: Any) -> None:
        super().__init__(widget_id, title="System Monitor", size=WidgetSize.MEDIUM, **kwargs)
        self._state.refresh_interval = 2.0

        # Subscribe to system events if connected to event bus
        self._subscribe("monitor.cpu", self._handle_cpu_event)
        self._subscribe("monitor.memory", self._handle_memory_event)

    def _handle_cpu_event(self, event: Any) -> None:
        payload = event.payload if hasattr(event, "payload") else event
        current = self._state.data.get("cpu", {})
        current.update(payload if isinstance(payload, dict) else {})
        self._state.data["cpu"] = current
        self._notify()

    def _handle_memory_event(self, event: Any) -> None:
        payload = event.payload if hasattr(event, "payload") else event
        current = self._state.data.get("memory", {})
        current.update(payload if isinstance(payload, dict) else {})
        self._state.data["memory"] = current
        self._notify()

    def refresh(self) -> dict[str, Any]:
        import platform

        data: dict[str, Any] = {
            "platform": f"{platform.system()} {platform.release()}",
            "hostname": platform.node(),
            "python_version": platform.python_version(),
        }

        # CPU (cross-platform)
        try:
            if platform.system() == "Linux":
                with open("/proc/stat") as f:
                    cpu_parts = f.readline().strip().split()
                if len(cpu_parts) >= 5:
                    idle = int(cpu_parts[4])
                    total = sum(int(v) for v in cpu_parts[1:])
                    if hasattr(self, "_last_idle"):
                        d_idle = idle - self._last_idle
                        d_total = total - self._last_total
                        data["cpu_percent"] = (
                            round(100.0 * (1.0 - d_idle / d_total), 1) if d_total > 0 else 0.0
                        )
                    else:
                        data["cpu_percent"] = 0.0
                    self._last_idle: int = idle
                    self._last_total: int = total
            else:
                try:
                    import psutil

                    data["cpu_percent"] = round(psutil.cpu_percent(interval=0.1), 1)
                except ImportError:
                    data["cpu_percent"] = 0.0
        except (FileNotFoundError, ImportError):
            data["cpu_percent"] = 0.0

        # Memory
        try:
            if platform.system() == "Linux":
                with open("/proc/meminfo") as f:
                    meminfo = {}
                    for line in f:
                        parts = line.split(":")
                        if len(parts) == 2:
                            meminfo[parts[0].strip()] = parts[1].strip()
                total_kb = int(meminfo.get("MemTotal", "0").split()[0])
                available_kb = int(meminfo.get("MemAvailable", "0").split()[0])
                if total_kb > 0:
                    data["memory_percent"] = round((1 - available_kb / total_kb) * 100, 1)
                    data["memory_total_gb"] = round(total_kb / (1024 * 1024), 1)
                    data["memory_used_gb"] = round((total_kb - available_kb) / (1024 * 1024), 1)
            else:
                try:
                    import psutil

                    mem = psutil.virtual_memory()
                    data["memory_percent"] = round(mem.percent, 1)
                    data["memory_total_gb"] = round(mem.total / (1024**3), 1)
                    data["memory_used_gb"] = round(mem.used / (1024**3), 1)
                except ImportError:
                    pass
        except (FileNotFoundError, ImportError):
            pass

        # Disk
        try:
            import shutil

            usage = shutil.disk_usage("/")
            data["disk_percent"] = round((usage.used / usage.total) * 100, 1)
            data["disk_total_gb"] = round(usage.total / (1024**3), 1)
            data["disk_free_gb"] = round(usage.free / (1024**3), 1)
        except (FileNotFoundError, PermissionError):
            pass

        return data


class AgentStatusWidget(DesktopWidget):
    """Displays status of AI agents with live updates."""

    def __init__(self, widget_id: str = "agent_status", **kwargs: Any) -> None:
        super().__init__(widget_id, title="Agent Status", size=WidgetSize.LARGE, **kwargs)
        self._state.refresh_interval = 5.0

        self._subscribe("agent.task.start", self._handle_agent_update)
        self._subscribe("agent.task.complete", self._handle_agent_update)
        self._subscribe("agent.task.fail", self._handle_agent_update)

    def _handle_agent_update(self, event: Any) -> None:
        """Real-time update when agents report activity."""
        payload = event.payload if hasattr(event, "payload") else {}
        if isinstance(payload, dict):
            agent_name = payload.get("agent", payload.get("name", "unknown"))
            current_agents = self._state.data.get("agents", {})
            if agent_name not in current_agents:
                current_agents[agent_name] = {
                    "tasks": 0,
                    "completed": 0,
                    "failed": 0,
                    "last_active": "",
                }
            agent = current_agents[agent_name]
            agent["tasks"] += 1
            event_type = event.type if hasattr(event, "type") else ""
            if "complete" in event_type:
                agent["completed"] += 1
            elif "fail" in event_type:
                agent["failed"] += 1
            agent["last_active"] = time.strftime("%H:%M:%S")
            self._state.data["agents"] = current_agents
            self._notify()

    def refresh(self) -> dict[str, Any]:
        # In production, this would query the agent registry
        return self._state.data or {"agents": {}}


class NotificationWidget(DesktopWidget):
    """Displays recent notifications from the event bus."""

    def __init__(self, widget_id: str = "notifications", **kwargs: Any) -> None:
        super().__init__(widget_id, title="Notifications", size=WidgetSize.MEDIUM, **kwargs)
        self._state.refresh_interval = 0.5
        self._notifications: list[dict[str, Any]] = []
        self._max_notifications = 50

        # Subscribe to all system notifications
        self._subscribe("*", self._handle_event)

    def _handle_event(self, event: Any) -> None:
        """Capture events as notifications."""
        payload = event.payload if hasattr(event, "payload") else {}
        notification = {
            "id": event.id if hasattr(event, "id") else "",
            "type": event.type if hasattr(event, "type") else "unknown",
            "source": event.source if hasattr(event, "source") else "",
            "message": (
                payload.get("message", str(payload)) if isinstance(payload, dict) else str(payload)
            ),
            "timestamp": time.time(),
            "priority": payload.get("priority", "info") if isinstance(payload, dict) else "info",
        }
        self._notifications.append(notification)
        if len(self._notifications) > self._max_notifications:
            self._notifications = self._notifications[-self._max_notifications :]
        self._state.data["notifications"] = self._notifications[-20:]  # Last 20
        self._notify()

    def clear(self) -> None:
        """Clear all notifications."""
        self._notifications.clear()
        self._state.data["notifications"] = []
        self._notify()

    def refresh(self) -> dict[str, Any]:
        return self._state.data or {"notifications": []}


class QuickActionsWidget(DesktopWidget):
    """Provides quick action buttons for common tasks."""

    def __init__(self, widget_id: str = "quick_actions", **kwargs: Any) -> None:
        super().__init__(widget_id, title="Quick Actions", size=WidgetSize.WIDE, **kwargs)
        self._state.refresh_interval = 0
        self._actions: list[dict[str, Any]] = [
            {"id": "terminal", "label": "Open Terminal", "icon": "💻", "action": "open_terminal"},
            {"id": "browser", "label": "Web Search", "icon": "🌐", "action": "web_search"},
            {"id": "code", "label": "Generate Code", "icon": "⚡", "action": "generate_code"},
            {"id": "research", "label": "Research", "icon": "🔬", "action": "research"},
            {"id": "security", "label": "Security Scan", "icon": "🛡️", "action": "security_scan"},
            {"id": "notes", "label": "Quick Notes", "icon": "📝", "action": "quick_notes"},
        ]
        self.set_data({"actions": self._actions})

    def add_action(self, action_id: str, label: str, icon: str, action: str) -> None:
        """Add a custom action button."""
        self._actions.append({"id": action_id, "label": label, "icon": icon, "action": action})
        self.set_data({"actions": self._actions})

    def remove_action(self, action_id: str) -> bool:
        """Remove an action by ID."""
        before = len(self._actions)
        self._actions = [a for a in self._actions if a["id"] != action_id]
        if len(self._actions) < before:
            self.set_data({"actions": self._actions})
            return True
        return False


# ── Widget Registry ────────────────────────────────────────────────────


class WidgetRegistry:
    """Manages all active desktop widgets.

    Features:
    - Widget registration and lifecycle
    - Persistence of widget configuration
    - Event bus integration for all widgets
    - Batch operations (show/hide all, refresh all)
    """

    def __init__(self) -> None:
        self._widgets: dict[str, DesktopWidget] = {}
        self._event_bus: Any = None

    # ── Registration ────────────────────────────────────────────────

    def register(self, widget: DesktopWidget) -> DesktopWidget:
        """Register a widget with the registry.

        Args:
            widget: The widget to register.

        Returns:
            The registered widget.

        Raises:
            ValueError: If a widget with the same ID already exists.
        """
        if widget.widget_id in self._widgets:
            msg = f"Widget '{widget.widget_id}' already registered"
            raise ValueError(msg)

        self._widgets[widget.widget_id] = widget

        # Connect to event bus if available
        if self._event_bus:
            widget.connect_event_bus(self._event_bus)

        # Start refresh cycle
        if widget.visible:
            widget._start_refresh()

        logger.info("Registered widget: %s", widget)
        return widget

    def unregister(self, widget_id: str) -> bool:
        """Unregister a widget.

        Args:
            widget_id: ID of the widget to remove.

        Returns:
            True if the widget was found and removed.
        """
        widget = self._widgets.pop(widget_id, None)
        if widget:
            widget._stop_refresh()
            widget.disconnect_event_bus()
            logger.info("Unregistered widget: %s", widget_id)
            return True
        return False

    def get(self, widget_id: str) -> DesktopWidget | None:
        """Get a registered widget by ID."""
        return self._widgets.get(widget_id)

    def get_all(self) -> list[DesktopWidget]:
        """Get all registered widgets."""
        return list(self._widgets.values())

    def get_by_type(self, widget_class: type) -> list[DesktopWidget]:
        """Get all widgets of a specific class."""
        return [w for w in self._widgets.values() if isinstance(w, widget_class)]

    @property
    def count(self) -> int:
        return len(self._widgets)

    # ── Batch Operations ────────────────────────────────────────────

    def show_all(self) -> None:
        """Show all widgets."""
        for widget in self._widgets.values():
            widget.visible = True
            widget._start_refresh()

    def hide_all(self) -> None:
        """Hide all widgets."""
        for widget in self._widgets.values():
            widget.visible = False
            widget._stop_refresh()

    def refresh_all(self) -> None:
        """Refresh all widgets."""
        for widget in self._widgets.values():
            if widget.visible:
                try:
                    data = widget.refresh()
                    if data is not None:
                        widget.set_data(data)
                except Exception as e:
                    widget.set_error(str(e))

    # ── Event Bus ───────────────────────────────────────────────────

    def connect_event_bus(self, event_bus: Any) -> None:
        """Connect all widgets to the event bus.

        Args:
            event_bus: EventBus instance.
        """
        self._event_bus = event_bus
        for widget in self._widgets.values():
            widget.connect_event_bus(event_bus)

    def disconnect_event_bus(self) -> None:
        """Disconnect all widgets from the event bus."""
        for widget in self._widgets.values():
            widget.disconnect_event_bus()
        self._event_bus = None

    # ── Persistence ─────────────────────────────────────────────────

    def save_config(self) -> list[dict[str, Any]]:
        """Serialize all widget configurations.

        Returns:
            List of widget config dicts.
        """
        return [w.to_dict() for w in self._widgets.values()]

    def load_config(self, configs: list[dict[str, Any]]) -> int:
        """Load widget configurations from serialized data.

        Args:
            configs: List of widget config dicts.

        Returns:
            Number of widgets loaded.
        """
        count = 0
        for config in configs:
            widget_type = config.get("type", "DesktopWidget")
            widget_class = _WIDGET_CLASSES.get(widget_type, DesktopWidget)

            try:
                widget = widget_class.from_dict(config)
                if widget.widget_id not in self._widgets:
                    self.register(widget)
                    count += 1
            except Exception as e:
                logger.warning("Failed to load widget config: %s", e)
        return count

    def clear(self) -> None:
        """Unregister all widgets."""
        for widget_id in list(self._widgets.keys()):
            self.unregister(widget_id)


# Mapping of class names to widget classes for deserialization
_WIDGET_CLASSES: dict[str, type[DesktopWidget]] = {
    "ClockWidget": ClockWidget,
    "SystemMonitorWidget": SystemMonitorWidget,
    "AgentStatusWidget": AgentStatusWidget,
    "NotificationWidget": NotificationWidget,
    "QuickActionsWidget": QuickActionsWidget,
    "DesktopWidget": DesktopWidget,
}
