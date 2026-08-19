"""Tests for the JARVIS web interface (Phase 5)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aios.jarvis.server import create_app

# ---------------------------------------------------------------------------
# Jarvis Server Tests
# ---------------------------------------------------------------------------


class TestJarvisServer:
    @pytest.fixture
    def client(self):
        app = create_app()
        return TestClient(app)

    def test_get_index(self, client):
        response = client.get("/")
        assert response.status_code in (200, 404)  # 404 if no template

    def test_get_api_status(self, client):
        response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "agents" in data

    def test_get_api_agents(self, client):
        response = client.get("/api/agents")
        assert response.status_code == 200
        data = response.json()
        assert "agents" in data

    def test_post_command_empty(self, client):
        response = client.post("/api/command", json={"command": ""})
        assert response.status_code == 200
        data = response.json()
        assert not data["success"]

    def test_post_command_missing(self, client):
        response = client.post("/api/command", json={})
        assert response.status_code == 200
        data = response.json()
        assert not data["success"]

    def test_websocket_endpoint_exists(self, client):
        """Verify the WebSocket endpoint is registered."""
        # Verify the route exists by checking the app routes
        routes = [r.path for r in client.app.routes]
        assert "/ws" in routes
        assert "/api/status" in routes
        assert "/api/agents" in routes
        assert "/api/command" in routes

    def test_static_files(self, client):
        response = client.get("/static/style.css")
        assert response.status_code == 200
        assert "text/css" in response.headers.get("content-type", "")

    def test_static_js(self, client):
        response = client.get("/static/app.js")
        assert response.status_code == 200
        assert "text/javascript" in response.headers.get("content-type", "")
