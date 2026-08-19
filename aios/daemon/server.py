"""AIOS daemon server — background process running the core platform.

The daemon is the long-lived process that hosts the AI CEO, plugin system,
configuration manager, logging, event bus, and desktop IPC server.
The `aios` CLI communicates with the daemon via a Unix socket,
while the Rust desktop shell communicates via a dedicated IPC socket.

The daemon initializes all core services on startup and ensures
graceful shutdown of all components. The AI CEO runs continuously
and persists its state to SQLite, surviving application launches.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from pathlib import Path
from typing import Any

from aios.apps.base import AIOSApp
from aios.apps.cicd_pipeline import CICDPipeline
from aios.apps.code_review_bot import CodeReviewBot
from aios.apps.code_runner import CodeRunnerApp
from aios.apps.multi_repo_bot import MultiRepoReviewBot
from aios.apps.research_assistant import ResearchAssistantApp
from aios.ceo.orchestrator import AICEO
from aios.config.manager import load_config
from aios.events.bus import EventBus
from aios.logging.setup import get_logger

logger = logging.getLogger("aios.daemon")

# Built-in app registry: name -> class
_APP_REGISTRY: dict[str, type[AIOSApp]] = {
    "code-runner": CodeRunnerApp,
    "research-assistant": ResearchAssistantApp,
    "code-review-bot": CodeReviewBot,
    "multi-repo-bot": MultiRepoReviewBot,
    "cicd-pipeline": CICDPipeline,
}


def list_available_apps() -> list[dict[str, str]]:
    """List all registered applications with metadata."""
    return [
        {
            "id": name,
            "name": cls.__name__,
            "description": (cls.__doc__ or "").strip(),
        }
        for name, cls in _APP_REGISTRY.items()
    ]


class DaemonServer:
    """Unix socket daemon server.

    Hosts the AI CEO, plugin system, and IPC servers. The CEO
    runs continuously in the background with persistence enabled,
    allowing applications to be launched and managed independently.
    """

    def __init__(self, socket_path: str) -> None:
        self.socket_path = socket_path
        self._server: asyncio.AbstractServer | None = None
        self._desktop_ipc: Any | None = None
        self._running = False
        self._log = get_logger("aios.daemon")
        self._ceo: AICEO | None = None
        self._event_bus: EventBus | None = None

    async def start(self) -> None:
        """Start the daemon server and all core services."""
        socket_path = Path(self.socket_path)

        # Remove stale socket
        if socket_path.exists():
            socket_path.unlink()

        self._log.info("Starting AIOS daemon", socket_path=str(socket_path))

        def handle_signal() -> None:
            self._log.info("Received shutdown signal")
            asyncio.ensure_future(self.stop())

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, handle_signal)
            except NotImplementedError:
                pass

        # ── Initialize Core Services ──────────────────────────────
        config = load_config()

        # Event Bus (central nervous system)
        try:
            self._event_bus = EventBus(
                db_path=config.events.db_path,
            )
            self._log.info("Event bus initialized")
        except Exception as e:
            self._log.warning("Failed to initialize event bus: %s", e)

        # AI CEO (strategic brain)
        try:
            self._ceo = AICEO(event_bus=self._event_bus)
            await self._ceo.start()
            self._log.info(
                "AI CEO initialized (agents=%d, persistence=enabled)",
                self._ceo.get_agent_stats().get("total_agents", 0),
            )
        except Exception as e:
            self._log.warning("Failed to initialize AI CEO: %s", e)

        # ── Start IPC Servers ─────────────────────────────────────
        self._server = await asyncio.start_unix_server(
            self._handle_client,
            path=self.socket_path,
        )
        os.chmod(self.socket_path, 0o700)
        self._running = True

        # Start desktop IPC server
        try:
            from aios.desktop.ipc import DesktopIPCProtocol

            self._desktop_ipc = DesktopIPCProtocol(
                socket_path=config.desktop.ipc_socket,
            )
            asyncio.create_task(self._desktop_ipc.start())
            self._log.info("Desktop IPC server started")
        except ImportError:
            self._log.warning("Desktop IPC module not available (desktop shell disabled)")
        except Exception as e:
            self._log.warning("Failed to start desktop IPC: %s", e)

        self._log.info(
            "AIOS daemon ready",
            socket_path=str(socket_path),
        )

        async with self._server:
            await self._server.serve_forever()

    async def stop(self) -> None:
        """Gracefully stop the daemon and all core services."""
        self._log.info("Shutting down AIOS daemon")
        self._running = False

        # Stop AI CEO (persists state)
        if self._ceo is not None:
            try:
                await self._ceo.stop()
                self._log.info("AI CEO stopped")
            except Exception as e:
                self._log.warning("AI CEO stop error: %s", e)

        # Stop desktop IPC
        if self._desktop_ipc is not None:
            try:
                await self._desktop_ipc.stop()
            except Exception as e:
                self._log.warning("Desktop IPC stop error: %s", e)

        if self._server:
            self._server.close()
            await self._server.wait_closed()

        socket_path = Path(self.socket_path)
        if socket_path.exists():
            socket_path.unlink()

        self._log.info("AIOS daemon stopped")

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Handle an incoming IPC connection from the CLI."""
        peer = writer.get_extra_info("peername")
        self._log.debug("Client connected", peer=str(peer))

        try:
            data = await reader.read(4096)
            if not data:
                return

            request = json.loads(data.decode())
            self._log.debug("Request received", request=request)

            response = await self._process_request(request)
            writer.write(json.dumps(response).encode())
            await writer.drain()

        except json.JSONDecodeError:
            writer.write(
                json.dumps(
                    {
                        "status": "error",
                        "error": "Invalid JSON request",
                    }
                ).encode()
            )
            await writer.drain()
        except Exception as e:
            self._log.error("Error handling client", error=str(e))
            writer.write(
                json.dumps(
                    {
                        "status": "error",
                        "error": str(e),
                    }
                ).encode()
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def _process_request(self, request: dict[str, Any]) -> dict[str, Any]:
        """Process an IPC request from the CLI.

        Args:
            request: Dict with 'command' and optional 'args'.

        Returns:
            Dict with 'status' and 'data' or 'error'.
        """
        command = request.get("command", "")

        handlers = {
            "ping": self._handle_ping,
            "status": self._handle_status,
            "shutdown": self._handle_shutdown,
            "desktop": self._handle_desktop_status,
            "ceo_health": self._handle_ceo_health,
            "ceo_process": self._handle_ceo_process,
            "ceo_background": self._handle_ceo_background,
            "ceo_task_status": self._handle_ceo_task_status,
            "ceo_decision": self._handle_ceo_decision,
            "app_launch": self._handle_app_launch,
            "app_list": self._handle_app_list,
        }

        handler = handlers.get(command)
        if handler is None:
            return {"status": "error", "error": f"Unknown command: {command}"}

        return await handler(request.get("args", {}))

    async def _handle_ping(self, args: dict[str, Any]) -> dict[str, Any]:
        """Health check — returns daemon status."""
        return {
            "status": "ok",
            "data": {
                "running": self._running,
                "version": "0.1.0",
                "mode": "daemon",
                "desktop_ipc": self._desktop_ipc is not None,
            },
        }

    async def _handle_status(self, args: dict[str, Any]) -> dict[str, Any]:
        """Return detailed daemon status."""
        desktop_sessions = 0
        if self._desktop_ipc is not None:
            desktop_sessions = len(getattr(self._desktop_ipc, "_sessions", {}))

        return {
            "status": "ok",
            "data": {
                "running": self._running,
                "plugins_count": 0,
                "active_agents": 0,
                "desktop_sessions": desktop_sessions,
                "desktop_ipc_running": self._desktop_ipc is not None,
            },
        }

    async def _handle_desktop_status(self, args: dict[str, Any]) -> dict[str, Any]:
        """Return desktop IPC server status."""
        if self._desktop_ipc is None:
            return {
                "status": "error",
                "data": {"desktop_ipc": False, "sessions": []},
            }

        sessions = []
        for sid, session in getattr(self._desktop_ipc, "_sessions", {}).items():
            sessions.append(
                {
                    "session_id": sid,
                    "connected_at": session.connected_at,
                    "display_info": session.display_info,
                    "capabilities": session.capabilities,
                }
            )

        return {
            "status": "ok",
            "data": {
                "desktop_ipc": True,
                "socket_path": getattr(self._desktop_ipc, "socket_path", ""),
                "sessions": sessions,
                "session_count": len(sessions),
            },
        }

    async def _handle_shutdown(self, args: dict[str, Any]) -> dict[str, Any]:
        """Shut down the daemon."""
        asyncio.ensure_future(self.stop())
        return {"status": "ok", "data": {"message": "Shutting down"}}

    # ── CEO Commands ──────────────────────────────────────────────

    async def _handle_ceo_health(self, args: dict[str, Any]) -> dict[str, Any]:
        """Get AI CEO health status."""
        if self._ceo is None:
            return {"status": "error", "error": "CEO not initialized"}
        return {"status": "ok", "data": self._ceo.health()}

    async def _handle_ceo_process(self, args: dict[str, Any]) -> dict[str, Any]:
        """Process a request synchronously through the AI CEO."""
        if self._ceo is None:
            return {"status": "error", "error": "CEO not initialized"}
        request_text = args.get("request", "")
        if not request_text:
            return {"status": "error", "error": "No request provided"}
        result = await self._ceo.process_request(request_text, args.get("context"))
        return {"status": "ok", "data": result}

    async def _handle_ceo_background(self, args: dict[str, Any]) -> dict[str, Any]:
        """Submit a background request to the AI CEO."""
        if self._ceo is None:
            return {"status": "error", "error": "CEO not initialized"}
        request_text = args.get("request", "")
        if not request_text:
            return {"status": "error", "error": "No request provided"}
        task = await self._ceo.submit_background_request(request_text, args.get("context"))
        return {
            "status": "ok",
            "data": {
                "task_id": task.task_id,
                "status": task.status,
                "created_at": task.created_at,
            },
        }

    async def _handle_ceo_task_status(self, args: dict[str, Any]) -> dict[str, Any]:
        """Get the status of a background task."""
        if self._ceo is None:
            return {"status": "error", "error": "CEO not initialized"}
        task_id = args.get("task_id", "")
        if not task_id:
            # List all tasks
            tasks = await self._ceo.list_background_tasks(
                limit=args.get("limit", 20),
                include_completed=args.get("include_completed", True),
            )
            return {
                "status": "ok",
                "data": {
                    "tasks": [
                        {
                            "task_id": t.task_id,
                            "status": t.status,
                            "request": t.request[:100],
                            "created_at": t.created_at,
                            "completed_at": t.completed_at,
                            "progress": t.progress,
                            "error": t.error,
                        }
                        for t in tasks
                    ],
                    "count": len(tasks),
                },
            }
        task = await self._ceo.get_background_task(task_id)
        if task is None:
            return {"status": "error", "error": f"Task '{task_id}' not found"}
        return {
            "status": "ok",
            "data": {
                "task_id": task.task_id,
                "status": task.status,
                "request": task.request[:200],
                "created_at": task.created_at,
                "completed_at": task.completed_at,
                "progress": task.progress,
                "error": task.error,
                "result": task.result,
            },
        }

    async def _handle_ceo_decision(self, args: dict[str, Any]) -> dict[str, Any]:
        """Make a decision using the AI CEO's decision engine."""
        if self._ceo is None:
            return {"status": "error", "error": "CEO not initialized"}
        result = await self._ceo.make_decision(
            context=args.get("context", ""),
            options=args.get("options"),
        )
        return {"status": "ok", "data": result}

    # ── Application Commands ──────────────────────────────────────

    async def _handle_app_list(self, args: dict[str, Any]) -> dict[str, Any]:
        """List all available AIOS applications."""
        return {
            "status": "ok",
            "data": {
                "apps": list_available_apps(),
                "count": len(_APP_REGISTRY),
            },
        }

    async def _handle_app_launch(self, args: dict[str, Any]) -> dict[str, Any]:
        """Launch an AIOS application asynchronously.

        Instantiates the requested app class and runs it via
        the CEO's background task system. The CEO continues
        running independently during and after app execution.

        Args:
            app: Application ID (from _APP_REGISTRY).
            args: Application parameters.
        """
        if self._ceo is None:
            return {"status": "error", "error": "CEO not initialized"}

        app_name = args.get("app", "")
        app_params = args.get("params", {})

        if not app_name:
            return {"status": "error", "error": "No app specified"}

        # Look up app class in registry
        app_cls = _APP_REGISTRY.get(app_name)
        if app_cls is None:
            available = list(_APP_REGISTRY.keys())
            return {
                "status": "error",
                "error": f"Unknown app '{app_name}'. Available: {available}",
            }

        # Instantiate and launch the app via CEO background task
        try:
            app = app_cls(ceo=self._ceo, event_bus=self._event_bus)

            # Submit app launch as CEO background task
            request = f"Run {app_cls.__name__} with params: {json.dumps(app_params)}"
            task = await self._ceo.submit_background_request(request)

            # Also launch the actual app
            asyncio.create_task(self._run_app_in_background(app, app_params, task.task_id))

            self._log.info("App '%s' launched (task_id=%s)", app_name, task.task_id)

            return {
                "status": "ok",
                "data": {
                    "task_id": task.task_id,
                    "app": app_name,
                    "status": "launched",
                    "ceo_running": True,
                    "available_apps": list_available_apps(),
                },
            }

        except Exception as e:
            self._log.error("Failed to launch app '%s': %s", app_name, e)
            return {"status": "error", "error": f"Failed to launch app: {e}"}

    async def _run_app_in_background(
        self,
        app: AIOSApp,
        params: dict[str, Any],
        task_id: str,
    ) -> None:
        """Run an app in the background and report results.

        Uses the CEO's public update_background_task() API to safely
        report results back. The CEO retains ownership of the task state.
        app.launch() already publishes APP_LAUNCHED/APP_STOPPED/APP_ERROR
        events, so we don't duplicate those here.

        Args:
            app: The app instance.
            params: App parameters.
            task_id: The CEO background task ID for tracking.
        """
        try:
            result = await app.launch(params)
            self._log.info(
                "App '%s' completed (success=%s, duration=%.0fms)",
                app.config.name,
                result.success,
                result.duration_ms,
            )

            # Report result back to CEO via public API
            if self._ceo is not None:
                await self._ceo.update_background_task(
                    task_id=task_id,
                    status="completed" if result.success else "failed",
                    result={"output": result.output, "summary": result.summary},
                    error=result.error,
                )

        except Exception as e:
            self._log.exception("App '%s' failed: %s", app.config.name, e)

            # Report failure to CEO via public API (app.launch() already
            # publishes APP_ERROR internally, so we skip that event here)
            if self._ceo is not None:
                await self._ceo.update_background_task(
                    task_id=task_id,
                    status="failed",
                    error=str(e),
                )


def main() -> None:
    """Entry point for the daemon (`aiosd` command)."""
    from aios.logging.setup import configure_logging

    configure_logging(level="info", json_format=True, service_name="aiosd")

    config = load_config()
    server = DaemonServer(config.daemon.socket_path)

    try:
        asyncio.run(server.start())
    except KeyboardInterrupt:
        pass
