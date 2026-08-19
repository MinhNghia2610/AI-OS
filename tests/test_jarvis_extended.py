"""Extended tests for the JARVIS web interface (Phase 5)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aios.jarvis.server import create_app


class TestJarvisServerExtended:
    """Extended test coverage for jarvis server."""

    @pytest.fixture
    def client(self):
        app = create_app()
        return TestClient(app)

    def test_health_check(self, client):
        """Verify server responds to health checks."""
        response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "agents" in data
        assert isinstance(data["status"], dict)
        assert isinstance(data["agents"], dict)

    def test_agents_endpoint_structure(self, client):
        """Verify agent endpoint returns expected structure."""
        response = client.get("/api/agents")
        assert response.status_code == 200
        data = response.json()
        assert "agents" in data
        # Check that agent stats have expected fields
        stats = data["agents"]
        assert "total_agents" in stats
        assert "available_agents" in stats
        assert "busy_agents" in stats
        assert "by_category" in stats
        assert stats["total_agents"] >= 1

    def test_command_with_full_payload(self, client):
        """Verify command endpoint handles structured requests."""
        response = client.post(
            "/api/command",
            json={"command": "Generate a Python function"},
        )
        assert response.status_code == 200
        data = response.json()
        # Should either succeed or gracefully handle
        assert "success" in data

    def test_static_files_exist(self, client):
        """Verify all static files are served."""
        css = client.get("/static/style.css")
        assert css.status_code == 200
        assert css.headers["content-type"].startswith("text/css")

        js = client.get("/static/app.js")
        assert js.status_code == 200
        assert js.headers["content-type"].startswith("text/javascript")

    def test_routes_are_registered(self, client):
        """Verify all expected routes are registered."""
        routes = [r.path for r in client.app.routes]
        expected_routes = ["/", "/ws", "/api/status", "/api/agents", "/api/command"]
        for route in expected_routes:
            assert route in routes, f"Route {route} not found"

    def test_status_endpoint_returns_agents(self, client):
        """Verify status includes agent information."""
        response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        agents = data.get("agents", {})
        # Should have registered agents from AICEO
        assert agents.get("total_agents", 0) >= 1

    def test_invalid_method_returns_405(self, client):
        """Verify invalid HTTP methods return proper status codes."""
        response = client.put("/api/status")
        assert response.status_code == 405

    @pytest.mark.asyncio
    async def test_websocket_connection(self):
        """Verify WebSocket route is properly configured."""
        app = create_app()
        routes = [r.path for r in app.routes]
        assert "/ws" in routes

    def test_command_no_body(self, client):
        """Verify command endpoint handles missing body."""
        response = client.post("/api/command", json={})
        assert response.status_code == 200
        data = response.json()
        assert not data["success"]
