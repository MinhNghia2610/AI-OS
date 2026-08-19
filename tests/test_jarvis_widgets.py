"""Tests for JARVIS Desktop Widget System."""

from __future__ import annotations

import pytest

from aios.jarvis.widgets import (
    ClockWidget,
    DesktopWidget,
    NotificationWidget,
    QuickActionsWidget,
    SystemMonitorWidget,
    WidgetPosition,
    WidgetRegistry,
    WidgetSize,
)


class TestWidgetPosition:
    """Tests for WidgetPosition."""

    def test_default_position(self) -> None:
        pos = WidgetPosition()
        assert pos.x == 0
        assert pos.y == 0
        assert pos.width == 1
        assert pos.height == 1

    def test_custom_position(self) -> None:
        pos = WidgetPosition(x=2, y=3, width=2, height=2)
        assert pos.x == 2
        assert pos.y == 3
        assert pos.width == 2
        assert pos.height == 2

    def test_to_dict(self) -> None:
        pos = WidgetPosition(x=1, y=2, width=2, height=3)
        assert pos.to_dict() == {"x": 1, "y": 2, "width": 2, "height": 3}

    def test_from_dict(self) -> None:
        pos = WidgetPosition.from_dict({"x": 3, "y": 4, "width": 1, "height": 1})
        assert pos.x == 3
        assert pos.y == 4
        assert pos.width == 1
        assert pos.height == 1


class TestDesktopWidget:
    """Tests for base DesktopWidget."""

    def test_create_widget(self) -> None:
        widget = DesktopWidget("test", title="Test Widget")
        assert widget.widget_id == "test"
        assert widget.title == "Test Widget"
        assert widget.size == WidgetSize.MEDIUM
        assert widget.visible is True

    def test_set_data(self) -> None:
        widget = DesktopWidget("test")
        widget.set_data({"key": "value"})
        assert widget.data == {"key": "value"}
        assert widget.loading is False
        assert widget.error is None

    def test_set_error(self) -> None:
        widget = DesktopWidget("test")
        widget.set_error("Something went wrong")
        assert widget.error == "Something went wrong"
        assert widget.loading is False

    def test_set_loading(self) -> None:
        widget = DesktopWidget("test")
        widget.set_loading(True)
        assert widget.loading is True
        widget.set_loading(False)
        assert widget.loading is False

    def test_serialization_roundtrip(self) -> None:
        widget = DesktopWidget("test", title="Test", size=WidgetSize.LARGE)
        widget.set_data({"count": 42})
        data = widget.to_dict()
        restored = DesktopWidget.from_dict(data)
        assert restored.widget_id == "test"
        assert restored.title == "Test"
        assert restored.size == WidgetSize.LARGE
        assert restored.data == {"count": 42}


class TestClockWidget:
    """Tests for ClockWidget."""

    def test_create(self) -> None:
        widget = ClockWidget()
        assert widget.title == "Clock"
        assert widget.size == WidgetSize.SMALL
        assert widget.refresh_interval == 1.0

    def test_refresh(self) -> None:
        widget = ClockWidget()
        data = widget.refresh()
        assert "time" in data
        assert "date" in data
        assert "timestamp" in data
        assert ":" in data["time"]


class TestSystemMonitorWidget:
    """Tests for SystemMonitorWidget."""

    def test_create(self) -> None:
        widget = SystemMonitorWidget()
        assert widget.title == "System Monitor"
        assert widget.size == WidgetSize.MEDIUM

    def test_refresh_returns_dict(self) -> None:
        widget = SystemMonitorWidget()
        data = widget.refresh()
        assert isinstance(data, dict)
        assert "platform" in data
        assert "hostname" in data


class TestNotificationWidget:
    """Tests for NotificationWidget."""

    def test_create(self) -> None:
        widget = NotificationWidget()
        assert widget.title == "Notifications"

    def test_clear(self) -> None:
        widget = NotificationWidget()
        widget._notifications.append({"test": "data"})
        widget.clear()
        assert widget._notifications == []


class TestQuickActionsWidget:
    """Tests for QuickActionsWidget."""

    def test_create(self) -> None:
        widget = QuickActionsWidget()
        assert widget.title == "Quick Actions"
        assert len(widget._actions) > 0

    def test_add_action(self) -> None:
        widget = QuickActionsWidget()
        before = len(widget._actions)
        widget.add_action("custom", "Custom Action", "🔧", "custom_action")
        assert len(widget._actions) == before + 1

    def test_remove_action(self) -> None:
        widget = QuickActionsWidget()
        assert widget.remove_action("nonexistent") is False


class TestWidgetRegistry:
    """Tests for WidgetRegistry."""

    def test_register_and_get(self) -> None:
        registry = WidgetRegistry()
        widget = ClockWidget()
        registered = registry.register(widget)
        assert registered is widget
        assert registry.get("clock") is widget

    def test_register_duplicate(self) -> None:
        registry = WidgetRegistry()
        registry.register(ClockWidget())
        with pytest.raises(ValueError, match="already registered"):
            registry.register(ClockWidget())

    def test_unregister(self) -> None:
        registry = WidgetRegistry()
        registry.register(ClockWidget())
        assert registry.unregister("clock") is True
        assert registry.unregister("nonexistent") is False

    def test_get_by_type(self) -> None:
        registry = WidgetRegistry()
        registry.register(ClockWidget())
        registry.register(SystemMonitorWidget())
        clocks = registry.get_by_type(ClockWidget)
        assert len(clocks) == 1
        monitors = registry.get_by_type(SystemMonitorWidget)
        assert len(monitors) == 1

    def test_count(self) -> None:
        registry = WidgetRegistry()
        assert registry.count == 0
        registry.register(ClockWidget())
        assert registry.count == 1
        registry.register(SystemMonitorWidget())
        assert registry.count == 2

    def test_save_and_load_config(self) -> None:
        registry = WidgetRegistry()
        registry.register(ClockWidget())
        registry.register(SystemMonitorWidget())

        configs = registry.save_config()
        assert len(configs) == 2

        new_registry = WidgetRegistry()
        loaded = new_registry.load_config(configs)
        assert loaded == 2
        assert new_registry.get("clock") is not None
        assert new_registry.get("system_monitor") is not None

    def test_clear(self) -> None:
        registry = WidgetRegistry()
        registry.register(ClockWidget())
        registry.register(SystemMonitorWidget())
        registry.clear()
        assert registry.count == 0

    def test_show_hide_all(self) -> None:
        registry = WidgetRegistry()
        registry.register(ClockWidget())
        registry.register(SystemMonitorWidget())

        registry.hide_all()
        assert all(not w.visible for w in registry.get_all())

        registry.show_all()
        assert all(w.visible for w in registry.get_all())
