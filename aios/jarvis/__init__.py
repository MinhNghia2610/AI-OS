"""JARVIS — AI-OS Desktop Interface.

A Stark System-inspired web interface with TTS/STT, agent monitoring,
and real-time AI command execution, plus desktop widget system.
"""

from aios.jarvis.server import create_app, start_jarvis
from aios.jarvis.widgets import (
    AgentStatusWidget,
    ClockWidget,
    DesktopWidget,
    NotificationWidget,
    QuickActionsWidget,
    SystemMonitorWidget,
    WidgetPosition,
    WidgetRegistry,
    WidgetSize,
)

__all__ = [
    "create_app",
    "start_jarvis",
    # Widgets
    "AgentStatusWidget",
    "ClockWidget",
    "DesktopWidget",
    "NotificationWidget",
    "QuickActionsWidget",
    "SystemMonitorWidget",
    "WidgetPosition",
    "WidgetRegistry",
    "WidgetSize",
]
