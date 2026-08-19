"""JARVIS Web Server — FastAPI + WebSocket for real-time AI interactions.

Desktop-ready server with:
- System tray icon (background running)
- Native macOS notifications
- Persistent state across sessions
- Desktop app integration
"""

from __future__ import annotations

import json
import logging
import os
import platform as platform_module
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, cast

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from aios.ceo.orchestrator import AICEO
from aios.jarvis.security import (
    SecurityHeadersMiddleware,
    configure_security,
    validate_websocket_token,
)
from aios.jarvis.tls import (
    check_tls_ready,
    format_tls_url,
    format_ws_url,
    get_tls_config,
)
from aios.jarvis.tray import JarvisTrayIcon
from aios.llm.base import (
    CompletionRequest,
    ModelCapability,
)
from aios.llm.base import (
    Message as LLMMessage,
)
from aios.memory.session import SessionMemory
from aios.memory.user import UserMemory
from aios.observability.audit import AuditLedger
from aios.observability.metrics import MetricsMiddleware, create_metrics_router
from aios.observability.tracing import (
    TracingMiddleware,
    current_trace_id,
    setup_tracing,
    trace_span,
)

logger = logging.getLogger(__name__)

# Paths
HERE = Path(__file__).parent
TEMPLATES_DIR = HERE / "templates"
STATIC_DIR = HERE / "static"

# Global AI CEO instance
_ceo: AICEO | None = None

# ─── Conversation & Memory System ────────────────────────────────

_session_memory: SessionMemory | None = None
_user_memory: UserMemory | None = None


def _init_memory() -> None:
    """Initialize memory systems."""
    global _session_memory, _user_memory
    if _session_memory is None:
        _session_memory = SessionMemory(capacity=1000, default_ttl_seconds=7200)
    if _user_memory is None:
        _user_memory = UserMemory()


class ConversationManager:
    """Manages multi-turn conversation with memory and context.

    Features:
    - Session-based conversation history
    - Context carry-over between turns
    - Proactive suggestion generation
    - Automatic summarization of long conversations
    """

    # Patterns that indicate a follow-up or context-dependent request
    _CONTINUATION_PATTERNS = [
        "continue",
        "keep going",
        "more",
        "next",
        "and then",
        "expand",
        "elaborate",
        "explain further",
        "go on",
        "also",
        "additionally",
        "furthermore",
        "what else",
        "what about",
        "how about",
        "like",
        "for example",
        "specifically",
        "in more detail",
        "tell me more",
        "yes",
        "yeah",
        "sure",
        "ok",
        "okay",
    ]

    # Subject reference patterns ("it", "that", "this", "they", etc.)
    _SUBJECT_REFERENCES = ["it", "that", "this", "they", "them", "those"]

    def __init__(self, session_id: str | None = None) -> None:
        _init_memory()
        self._session_id = session_id or f"jarvis_{uuid_hex()[:12]}"
        self._turn_count = 0
        self._last_context: dict[str, Any] | None = None

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def turn_count(self) -> int:
        return self._turn_count

    async def add_turn(
        self,
        user_message: str,
        assistant_response: dict[str, Any],
    ) -> str:
        """Record a conversation turn with full context.

        Args:
            user_message: The user's input.
            assistant_response: The AI's response dict.

        Returns:
            The entry key for this turn.
        """
        assert _session_memory is not None

        self._turn_count += 1
        key = f"session:{self._session_id}:turn:{self._turn_count}"

        # Detect if this is a follow-up to the previous turn
        is_follow_up = self._detect_follow_up(user_message)

        # Store the full turn
        turn_data = {
            "turn": self._turn_count,
            "session_id": self._session_id,
            "user": user_message,
            "response": self._extract_response_summary(assistant_response),
            "is_follow_up": is_follow_up,
            "timestamp": time.time(),
            "has_context": self._turn_count > 1,
        }

        await _session_memory.store(
            key=key,
            content=turn_data,
            source="conversation:jarvis",
            importance=0.7,
            tags=["conversation", f"session:{self._session_id}"],
        )

        # Update last context for next turn
        self._last_context = {
            "turn": self._turn_count,
            "user_message": user_message,
            "response_summary": self._extract_response_summary(assistant_response),
            "request_type": assistant_response.get("request_type", ""),
            "success": assistant_response.get("success", False),
        }

        return key

    async def get_context(self, turns: int = 5) -> dict[str, Any]:
        """Get conversation context for the current session.

        Args:
            turns: Number of recent turns to include.

        Returns:
            Dict with conversation history, last context, and suggestions.
        """
        assert _session_memory is not None

        # Get recent conversation turns
        prefix = f"session:{self._session_id}:turn:"
        all_keys = await _session_memory.list_keys()
        conv_keys = sorted([k for k in all_keys if k.startswith(prefix)])
        recent_keys = conv_keys[-turns:]

        turns_data = []
        for key in recent_keys:
            entry = await _session_memory.get(key)
            if entry is not None and isinstance(entry.content, dict):
                turns_data.append(entry.content)

        # Generate proactive suggestions
        suggestions = self._generate_suggestions(turns_data)

        return {
            "session_id": self._session_id,
            "turn_count": self._turn_count,
            "recent_turns": turns_data,
            "has_context": len(turns_data) > 0,
            "last_context": self._last_context,
            "suggestions": suggestions,
        }

    def enrich_request(
        self,
        user_message: str,
    ) -> dict[str, Any]:
        """Enrich a user request with conversation context.

        Detects follow-ups, resolves ambiguous references,
        and attaches relevant conversation history.

        Args:
            user_message: The user's input.

        Returns:
            Enriched request context.
        """
        context = {
            "original_message": user_message,
            "is_follow_up": False,
            "referenced_turn": None,
            "enriched_message": user_message,
            "conversation_context": {},
        }

        if self._last_context is None:
            return context

        message_lower = user_message.lower().strip()

        # Detect follow-up (continuation words or subject references)
        is_continuation = any(
            message_lower.startswith(p) or message_lower == p for p in self._CONTINUATION_PATTERNS
        )
        has_subject_ref = any(
            word in self._SUBJECT_REFERENCES for word in message_lower.split()[:3]
        )

        if is_continuation or has_subject_ref:
            context["is_follow_up"] = True
            context["referenced_turn"] = self._last_context["turn"]

            # Build enriched message with context prepended
            last_user = self._last_context.get("user_message", "")
            self._last_context.get("response_summary", "")
            last_type = self._last_context.get("request_type", "")

            if is_continuation and not has_subject_ref:
                # Simple continuation: prepend context hint
                context["enriched_message"] = user_message
                context["_context_hint"] = f"Previous request: {last_user[:80]}"
            elif has_subject_ref:
                # Subject reference: resolve "it", "that", etc.
                context["enriched_message"] = (
                    f"Regarding the previous topic '{last_user[:60]}' ({last_type}): {user_message}"
                )

        # Attach recent context summary for reference
        context["conversation_context"] = {
            "previous_turns": self._turn_count,
            "last_request_type": self._last_context.get("request_type", ""),
            "last_success": self._last_context.get("success", False),
        }

        return context

    def _detect_follow_up(self, message: str) -> bool:
        """Check if a message is a follow-up to the previous turn."""
        if self._turn_count == 0:
            return False
        message_lower = message.lower().strip()
        return any(
            message_lower.startswith(p) or message_lower == p for p in self._CONTINUATION_PATTERNS
        ) or any(word in self._SUBJECT_REFERENCES for word in message_lower.split()[:3])

    def _generate_suggestions(
        self,
        turns: list[dict[str, Any]],
    ) -> list[dict[str, str]]:
        """Generate proactive, context-aware suggestions based on conversation history.

        Analyzes the actual content of recent conversation turns to produce
        relevant follow-up actions. Uses keyword and semantic analysis of
        the user's messages and JARVIS's responses to tailor suggestions.

        Falls back progressively:
        1. Analyze last turn's content for contextual suggestions
        2. Type-based suggestions based on detected request type
        3. General status and capability suggestions
        """
        if not turns:
            return [
                {"label": "💻 Open Terminal", "action": "Open the terminal"},
                {"label": "📊 Check system status", "action": "Check system status"},
                {"label": "🤖 Show available agents", "action": "Show available agents"},
                {"label": "🔬 Research something", "action": "Research the latest AI frameworks"},
                {"label": "📝 Generate documentation", "action": "Generate project documentation"},
            ]

        suggestions: list[dict[str, str]] = []
        last_turn = turns[-1]
        last_user = last_turn.get("user", "")
        last_response = last_turn.get("response", {})
        last_type = last_response.get("request_type", "")
        last_success = last_turn.get("success", last_response.get("success", False))

        user_lower = last_user.lower()

        # ── 1. Contextual suggestions based on actual conversation content ──

        # Code-related: detect languages, frameworks, and programming patterns
        code_languages = {
            "python",
            "javascript",
            "typescript",
            "java",
            "go",
            "rust",
            "cpp",
            "c++",
            "react",
            "node",
            "flask",
            "django",
            "html",
            "css",
        }
        mentioned_langs = [lang for lang in code_languages if lang in user_lower]

        if last_type == "development" or any(
            w in user_lower
            for w in ["code", "function", "class", "implement", "build", "create", "write"]
        ):
            lang_hint = f" in {mentioned_langs[0].capitalize()}" if mentioned_langs else ""
            suggestions.extend(
                [
                    {
                        "label": f"🧪 Write tests{lang_hint}",
                        "action": f"Write tests for: {last_user[:60]}",
                    },
                    {
                        "label": "🔍 Review code",
                        "action": f"Review the code I just wrote for: {last_user[:60]}",
                    },
                    {
                        "label": "📝 Document",
                        "action": f"Document what was created: {last_user[:60]}",
                    },
                    {
                        "label": "⚡ Optimize",
                        "action": f"Optimize and improve: {last_user[:60]}",
                    },
                ]
            )

        elif last_type == "research" or any(
            w in user_lower
            for w in ["research", "search", "find", "learn", "what is", "how does", "explain"]
        ):
            suggestions.extend(
                [
                    {
                        "label": "📖 Tell me more",
                        "action": f"Tell me more about: {last_user[:60]}",
                    },
                    {
                        "label": "🔗 Find alternatives",
                        "action": f"Find alternatives to: {last_user[:60]}",
                    },
                    {
                        "label": "📊 Deep dive",
                        "action": f"Do a deep dive analysis on: {last_user[:60]}",
                    },
                    {
                        "label": "📝 Summarize",
                        "action": f"Summarize the key points about: {last_user[:60]}",
                    },
                ]
            )

        elif last_type == "security" or any(
            w in user_lower
            for w in ["security", "vulnerability", "audit", "threat", "harden", "encrypt"]
        ):
            suggestions.extend(
                [
                    {
                        "label": "🔒 Full security audit",
                        "action": "Run a full security audit on the project",
                    },
                    {
                        "label": "🔍 Scan dependencies",
                        "action": "Check dependencies for known vulnerabilities",
                    },
                    {
                        "label": "🛡️ Apply fixes",
                        "action": "Apply recommended security fixes",
                    },
                    {
                        "label": "📋 Compliance check",
                        "action": "Check OWASP Top 10 compliance",
                    },
                ]
            )

        elif last_type == "database" or any(
            w in user_lower for w in ["database", "schema", "sql", "query", "table", "migration"]
        ):
            suggestions.extend(
                [
                    {
                        "label": "📊 Optimize queries",
                        "action": "Optimize database queries for performance",
                    },
                    {
                        "label": "📝 Generate migration",
                        "action": "Generate a database migration script",
                    },
                    {
                        "label": "🔍 Index analysis",
                        "action": "Analyze and recommend database indexes",
                    },
                ]
            )

        elif last_type == "documentation" or any(
            w in user_lower for w in ["document", "readme", "docs", "guide", "manual", "tutorial"]
        ):
            suggestions.extend(
                [
                    {"label": "📝 API docs", "action": "Generate API documentation"},
                    {"label": "📖 User guide", "action": "Create a user guide"},
                    {"label": "📋 Changelog", "action": "Generate a changelog"},
                ]
            )

        # ── 2. Failure-aware suggestions ──
        if not last_success:
            suggestions.insert(0, {"label": "🔄 Retry", "action": f"Try again: {last_user[:60]}"})

        # ── 3. Always include general system suggestions ──
        suggestions.append({"label": "📊 System status", "action": "Show system status"})
        suggestions.append({"label": "🤖 Agent overview", "action": "Show available agents"})
        suggestions.append({"label": "💡 Help", "action": "What can you help me with?"})

        return suggestions[:7]  # Max 7 suggestions

    async def get_conversation_summary(self) -> dict[str, Any]:
        """Get a summary of the entire conversation."""
        assert _session_memory is not None

        prefix = f"session:{self._session_id}:turn:"
        all_keys = await _session_memory.list_keys()
        conv_keys = sorted([k for k in all_keys if k.startswith(prefix)])

        # Count by request type
        types: dict[str, int] = {}
        successes = 0
        failures = 0

        for key in conv_keys:
            entry = await _session_memory.get(key)
            if entry is not None and isinstance(entry.content, dict):
                resp = entry.content.get("response", {})
                rtype = resp.get("request_type", "unknown")
                types[rtype] = types.get(rtype, 0) + 1
                if resp.get("success", False):
                    successes += 1
                else:
                    failures += 1

        return {
            "session_id": self._session_id,
            "total_turns": self._turn_count,
            "stored_turns": len(conv_keys),
            "by_type": types,
            "successes": successes,
            "failures": failures,
            "success_rate": round(successes / max(1, self._turn_count) * 100, 1),
        }

    async def clear(self) -> None:
        """Clear conversation history for this session."""
        assert _session_memory is not None
        prefix = f"session:{self._session_id}:turn:"
        all_keys = await _session_memory.list_keys()
        for key in all_keys:
            if key.startswith(prefix):
                await _session_memory.delete(key)
        self._turn_count = 0
        self._last_context = None

    @staticmethod
    def _extract_response_summary(response: dict[str, Any]) -> dict[str, Any]:
        """Extract a concise summary from a response dict."""
        return {
            "success": response.get("success", False),
            "summary": response.get("summary", ""),
            "request_type": response.get("request_type", "general"),
            "task_count": response.get("task_count", 0),
            "completed_count": response.get("completed_count", 0),
            "agents_used": response.get("agents_used", []),
        }


def uuid_hex(length: int = 16) -> str:
    """Generate a short hex UUID."""
    import uuid

    return uuid.uuid4().hex[:length]


# Global conversation managers keyed by session ID
_conversations: dict[str, ConversationManager] = {}

# ─── State persistence ───────────────────────────────────────────
_STATE_FILE = Path.home() / ".aios" / "jarvis_state.json"


def _load_state() -> dict[str, Any]:
    """Load persistent state from disk."""
    try:
        if _STATE_FILE.exists():
            raw = json.loads(_STATE_FILE.read_text())
            if not isinstance(raw, dict):
                return {}
            logger.info("Loaded persistent state (%d keys)", len(raw))
            return raw
    except Exception as e:
        logger.warning("Failed to load state: %s", e)
    return {}


def _save_state(state: dict[str, Any]) -> None:
    """Save persistent state to disk."""
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _STATE_FILE.write_text(json.dumps(state, indent=2, default=str))
    except Exception as e:
        logger.warning("Failed to save state: %s", e)


# ─── Desktop integration ─────────────────────────────────────────

# Global tray reference so it can be accessed server-wide

_tray_icon: JarvisTrayIcon | None = None


def _init_tray(tls_enabled: bool = False, port: int = 8765) -> None:
    """Initialize the system tray icon if available.

    Args:
        tls_enabled: Whether TLS/HTTPS is enabled (affects URL scheme).
        port: The port the server is running on.
    """
    global _tray_icon
    if _tray_icon is not None:
        return
    try:
        from aios.jarvis.tray import create_tray  # noqa: PLC0415

        scheme = "https" if tls_enabled else "http"
        dashboard_url = f"{scheme}://127.0.0.1:{port}"

        def _on_open() -> None:
            import webbrowser  # noqa: PLC0415

            webbrowser.open(dashboard_url)

        def _on_restart() -> None:
            restart_server()

        def _on_quit() -> None:
            logger.info("Quit from tray")
            os._exit(0)

        _tray_icon = create_tray(
            on_open=_on_open,
            on_restart=_on_restart,
            on_quit=_on_quit,
        )
        _tray_icon.start()
        logger.info("System tray icon initialized (URL: %s)", dashboard_url)
    except Exception as e:
        logger.debug("System tray not available: %s", e)


def _send_native_notification(title: str, message: str) -> None:
    """Send a native OS notification."""
    try:
        from aios.jarvis.tray import send_native_notification as _notify  # noqa: PLC0415

        _notify(title, message)
    except Exception as e:
        logger.debug("Native notification failed: %s", e)


def restart_server() -> None:
    """Restart the JARVIS server via process re-execution.

    ``uvicorn.run`` blocks the main thread, so there is no in-process
    restart hook. Re-executing the current interpreter with the original
    command-line arguments (``sys.executable`` + ``sys.argv``) gives a
    clean, true restart: the FastAPI app, memory, and tray state are all
    rebuilt from scratch, and CLI flags (e.g. ``--no-tray``) are preserved.

    This is the callback wired to the system tray's "Restart Server" menu
    item (see ``_init_tray``). If re-exec fails, the process exits rather
    than continuing in a potentially broken state.
    """
    logger.info("Restarting JARVIS server (re-exec)...")
    _send_native_notification("JARVIS", "Restarting server...")
    try:
        os.execv(sys.executable, [sys.executable, *sys.argv])
    except Exception as exc:  # pragma: no cover - execv rarely returns
        logger.exception("Server restart re-exec failed: %s", exc)
        os._exit(1)


class ConnectionManager:
    """Manages WebSocket connections for real-time updates.

    Thread-safe connection tracking with automatic cleanup
    of stale connections.
    """

    def __init__(self) -> None:
        self._connections: list[WebSocket] = []
        self._lock = threading.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        with self._lock:
            self._connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        with self._lock:
            if websocket in self._connections:
                self._connections.remove(websocket)

    async def broadcast(self, message: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        with self._lock:
            connections = list(self._connections)
        for conn in connections:
            try:
                await conn.send_json(message)
            except Exception as e:
                logger.debug("Broadcast to stale connection: %s", e)
                stale.append(conn)
        # Clean up stale connections outside the broadcast loop
        if stale:
            with self._lock:
                for conn in stale:
                    if conn in self._connections:
                        self._connections.remove(conn)


manager = ConnectionManager()

# ─── Observability (ADR-011) ───────────────────────────────────────

_audit: AuditLedger | None = None


def _audit_record(action: str, *, actor: str = "user", **details: Any) -> None:
    """Append an immutable audit entry (ADR-011 — Audit pillar)."""
    global _audit
    if _audit is None:
        _audit = AuditLedger()
    try:
        _audit.record(action, actor=actor, trace_id=current_trace_id(), **details)
    except Exception as exc:
        logger.debug("Audit record failed: %s", exc)


def create_app(ceo: AICEO | None = None) -> FastAPI:
    """Create the FastAPI application with Jarvis routes."""
    global _ceo
    _ceo = ceo or AICEO()

    # Load persistent state
    state = _load_state()
    state.get("last_agent_count", 0)

    # Initialize system tray (background thread) — will refresh with TLS in start_jarvis()
    _init_tray()

    app = FastAPI(
        title="JARVIS — AI-OS Interface",
        description="Stark System-inspired AI interface",
        version="1.0.0",
    )

    # TLS config placeholder — will be populated by start_jarvis()
    cast(Any, app)._tls_config = None

    # Ensure static/templates dirs exist
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

    # Mount static files
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # ── Security Configuration ──────────────────────────────────────

    # Apply security headers middleware always (even without auth)
    # This ensures X-Content-Type-Options, X-Frame-Options, CSP, etc.
    # are present on every response, regardless of auth mode.
    app.add_middleware(SecurityHeadersMiddleware)

    # ── Observability (ADR-011) ──────────────────────────────────────
    # Metrics + tracing middleware and the Prometheus scrape endpoint.
    app.add_middleware(TracingMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.include_router(create_metrics_router())

    # Configure auth later in start_jarvis(); for now store on app
    cast(Any, app)._auth_enabled = False
    cast(Any, app)._auth_token = ""

    # ── Desktop integration routes ──────────────────────────────────

    @app.get("/api/desktop")
    async def get_desktop_info() -> dict[str, Any]:
        """Get desktop environment info."""
        import sys as _sys

        return {
            "platform": platform_module.system(),
            "platform_release": platform_module.release(),
            "python_version": _sys.version.split()[0],
            "state_file": str(_STATE_FILE),
            "tray_active": _tray_icon is not None,
        }

    @app.post("/api/notify")
    async def send_notification(request: dict[str, Any]) -> dict[str, Any]:
        """Send a native OS notification."""
        title = request.get("title", "JARVIS")
        message = request.get("message", "")
        _send_native_notification(title, message)
        return {"sent": True}

    @app.post("/api/state")
    async def save_app_state(request: dict[str, Any]) -> dict[str, Any]:
        """Save application state persistently."""
        _save_state(request)
        return {"saved": True}

    # --- Routes ---

    @app.get("/", response_model=None)
    async def get_index() -> FileResponse | HTMLResponse:
        """Serve the main JARVIS interface."""
        index_path = TEMPLATES_DIR / "index.html"
        if not index_path.exists():
            return HTMLResponse("<h1>JARVIS Interface</h1><p>Loading...</p>")
        return FileResponse(str(index_path))

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        """WebSocket endpoint for real-time communication.

        Provides robust connection handling with:
        - Graceful disconnect detection
        - Ping/pong keepalive
        - Stale connection cleanup
        - Multi-turn conversation tracking
        - Proactive suggestions
        - Token-based authentication via ``?token=`` query parameter
        """
        # Validate WebSocket auth token
        try:
            auth_enabled = getattr(websocket.app, "_auth_enabled", False)
            auth_token = getattr(websocket.app, "_auth_token", "")
            if not validate_websocket_token(websocket, auth_token, enabled=auth_enabled):
                await websocket.close(code=4001, reason="Authentication required")
                return
        except Exception as e:
            logger.warning("WebSocket auth validation error: %s", e)
            await websocket.close(code=4001, reason="Authentication required")
            return

        await manager.connect(websocket)

        # Create a conversation session
        conv = ConversationManager()
        _conversations[conv.session_id] = conv

        # Send initial status with welcome context
        try:
            agent_stats = _ceo.get_agent_stats() if _ceo else {}
            ceo_status = _ceo.get_status() if _ceo else None
            welcome_suggestions = conv._generate_suggestions([])
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {
                        "message": "Connected to AIOS",
                        "agents": agent_stats,
                        "status": ceo_status.__dict__ if ceo_status else {},
                        "session_id": conv.session_id,
                        "suggestions": welcome_suggestions,
                    },
                }
            )
        except Exception as e:
            logger.warning(f"Failed to send initial status: {e}")
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {"message": "Connected to AIOS (limited mode)"},
                }
            )

        try:
            while True:
                try:
                    data = await websocket.receive_text()
                except WebSocketDisconnect:
                    break

                try:
                    msg = json.loads(data)
                    msg["_session_id"] = conv.session_id
                    await handle_message(websocket, msg, conv)
                except json.JSONDecodeError:
                    try:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "data": {"message": "Invalid JSON format"},
                            }
                        )
                    except Exception as e:
                        logger.debug("Failed to send JSON error to WebSocket: %s", e)
                        break
                except Exception as e:
                    logger.exception(f"Message handling error: {e}")
                    try:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "data": {"message": f"Internal error: {str(e)[:100]}"},
                            }
                        )
                    except Exception as e2:
                        logger.debug("Failed to send error to WebSocket: %s", e2)
                        break

        except WebSocketDisconnect:
            pass
        except Exception as e:
            logger.warning(f"WebSocket error: {e}")
        finally:
            manager.disconnect(websocket)
            # Keep conversation in memory for reconnection
            logger.info("WebSocket client disconnected (session: %s)", conv.session_id)

    @app.get("/api/status")
    async def get_status() -> dict[str, Any]:
        """Get the current JARVIS system status."""
        return {
            "status": _ceo.get_status().__dict__,
            "agents": _ceo.get_agent_stats(),
        }

    @app.get("/api/agents")
    async def get_agents() -> dict[str, Any]:
        """Get all registered agents."""
        stats = _ceo.get_agent_stats()
        return {"agents": stats}

    @app.get("/api/history")
    async def get_history(limit: int = 20) -> dict[str, Any]:
        """Get recent command history."""
        state = _load_state()
        history = state.get("command_history", [])
        return {"history": history[-limit:]}

    @app.get("/api/telemetry")
    async def get_telemetry() -> dict[str, Any]:
        """Get real system telemetry data: CPU, memory, disk, uptime."""
        telemetry: dict[str, Any] = {
            "cpu": 0.0,
            "memory": 0.0,
            "disk": 0.0,
            "uptime": "",
            "hostname": platform_module.node(),
            "platform": f"{platform_module.system()} {platform_module.release()}",
            "timestamp": time.time(),
        }

        # CPU (Linux /proc/stat)
        try:
            if platform_module.system() == "Linux":
                with open("/proc/stat") as f:
                    cpu_parts = f.readline().strip().split()
                if len(cpu_parts) >= 5:
                    idle = int(cpu_parts[4])
                    total = sum(int(v) for v in cpu_parts[1:])
                    _tm = cast(dict[str, int], getattr(get_telemetry, "_telemetry_cache", {}))
                    if "_last_idle" not in _tm:
                        _tm["_last_idle"] = idle
                        _tm["_last_total"] = total
                        cast(Any, get_telemetry)._telemetry_cache = _tm
                    else:
                        d_idle = idle - _tm["_last_idle"]
                        d_total = total - _tm["_last_total"]
                        if d_total > 0:
                            telemetry["cpu"] = round(100.0 * (1.0 - d_idle / d_total), 1)
                        _tm["_last_idle"] = idle
                        _tm["_last_total"] = total
                        cast(Any, get_telemetry)._telemetry_cache = _tm
            else:
                # macOS: use psutil if available
                import psutil  # noqa: PLC0415

                telemetry["cpu"] = round(psutil.cpu_percent(interval=0.1), 1)
        except (FileNotFoundError, ImportError):
            telemetry["cpu"] = 0.0

        # Memory
        try:
            if platform_module.system() == "Linux":
                with open("/proc/meminfo") as f:
                    meminfo = {}
                    for line in f:
                        parts = line.split(":")
                        if len(parts) == 2:
                            meminfo[parts[0].strip()] = parts[1].strip()
                total_kb = int(meminfo.get("MemTotal", "0").split()[0])
                available_kb = int(meminfo.get("MemAvailable", "0").split()[0])
                if total_kb > 0:
                    telemetry["memory"] = round((1 - available_kb / total_kb) * 100, 1)
            else:
                import psutil  # noqa: PLC0415

                mem = psutil.virtual_memory()
                telemetry["memory"] = round(mem.percent, 1)
        except (FileNotFoundError, ImportError):
            pass

        # Disk
        try:
            usage = shutil.disk_usage("/")
            telemetry["disk"] = round((usage.used / usage.total) * 100, 1)
        except (FileNotFoundError, PermissionError):
            pass

        # Uptime
        try:
            if platform_module.system() == "Linux":
                with open("/proc/uptime") as f:
                    seconds = float(f.read().split()[0])
            else:
                import datetime as dt_module

                import psutil  # noqa: PLC0415

                boot_time = dt_module.datetime.fromtimestamp(psutil.boot_time())
                seconds = (dt_module.datetime.now() - boot_time).total_seconds()  # noqa: PLC0415
            days, remainder = divmod(int(seconds), 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes = remainder // 60
            parts = []
            if days > 0:
                parts.append(f"{days}d")
            if hours > 0:
                parts.append(f"{hours}h")
            parts.append(f"{minutes}m")
            telemetry["uptime"] = " ".join(parts)
        except (FileNotFoundError, ImportError):
            telemetry["uptime"] = "Unknown"

        # Network interfaces
        try:
            net_info: list[dict[str, Any]] = []
            if platform_module.system() == "Linux":
                with open("/proc/net/dev") as f:
                    lines = f.readlines()[2:]  # Skip header
                    for net_line in lines:
                        net_parts = net_line.strip().split()
                        if len(net_parts) >= 10:
                            iface = net_parts[0].replace(":", "")
                            if iface == "lo":
                                continue
                            net_info.append(
                                {
                                    "name": iface,
                                    "rx_bytes": int(net_parts[1]),
                                    "tx_bytes": int(net_parts[9]),
                                    "rx_packets": int(net_parts[2]),
                                    "tx_packets": int(net_parts[10]),
                                }
                            )
            else:
                import psutil  # noqa: PLC0415

                net = psutil.net_io_counters(pernic=True)
                for iface, stats in net.items():
                    if iface == "lo":
                        continue
                    net_info.append(
                        {
                            "name": iface,
                            "rx_bytes": stats.bytes_recv,
                            "tx_bytes": stats.bytes_sent,
                            "rx_packets": stats.packets_recv,
                            "tx_packets": stats.packets_sent,
                        }
                    )
            telemetry["network"] = net_info
        except (FileNotFoundError, ImportError):
            telemetry["network"] = []

        return telemetry

    @app.get("/api/files")
    async def list_files(path: str = "~") -> dict[str, Any]:
        """List directory contents at the given path.

        Security: Restricted to the user's home directory and
        explicitly allowed safe paths only. Path traversal attempts
        are rejected. Symlinks within safe paths are resolved
        and checked against the allowed base.
        """
        try:
            # Resolve the requested path relative to user's home
            base = Path(path).expanduser().resolve()

            # Define safe base directory: user's home by default
            home_dir = Path.home().resolve()

            # Build allowed roots: home, project dir, and temp (for runtime files)
            allowed_roots: list[Path] = [home_dir]

            # Add current working directory if it's a subpath of home
            try:
                cwd = Path.cwd().resolve()
                allowed_roots.append(cwd)
            except OSError:
                pass

            # Allow /tmp for runtime operations
            try:
                tmp = Path("/tmp").resolve()
                allowed_roots.append(tmp)
            except OSError:
                pass

            # Verify the resolved path is within an allowed root
            # This prevents symlink-based path traversal
            is_allowed = any(
                base == root or str(base).startswith(str(root) + "/") for root in allowed_roots
            )

            if not is_allowed:
                return {
                    "error": "Access denied — path is outside allowed directories",
                    "allowed_roots": [str(r) for r in allowed_roots],
                    "path": str(base),
                }

            if not base.exists():
                return {"error": "Path does not exist", "path": str(base)}
            if not base.is_dir():
                return {"error": "Path is not a directory", "path": str(base)}

            entries = sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            items = []
            for entry in entries[:200]:
                try:
                    stat = entry.stat()
                    items.append(
                        {
                            "name": entry.name,
                            "path": str(entry),
                            "is_dir": entry.is_dir(),
                            "size": stat.st_size,
                            "modified": stat.st_mtime,
                        }
                    )
                except (PermissionError, OSError):
                    items.append(
                        {
                            "name": entry.name,
                            "path": str(entry),
                            "is_dir": entry.is_dir() if entry.exists() else False,
                            "size": 0,
                            "modified": 0,
                        }
                    )

            return {"path": str(base), "items": items, "count": len(items)}
        except PermissionError:
            return {"error": "Permission denied", "path": path}
        except Exception as e:
            return {"error": str(e), "path": path}

    @app.post("/api/command")
    async def execute_command(request: dict[str, Any]) -> dict[str, Any]:
        """Execute a text command through the AI CEO."""
        command = request.get("command", "")
        if not command:
            return {"success": False, "error": "No command provided"}

        # Execute in background thread
        try:
            with trace_span("ceo.process_request", {"request_type": "rest_command"}):
                result = await _ceo.process_request(command)
        except Exception as exc:
            _audit_record("command.failed", command=command[:120], error=str(exc)[:200])
            raise
        _audit_record("command.execute", command=command[:120], success=bool(result.get("success")))
        return result

    # ── Conversation & Suggestion API endpoints ────────────────────

    @app.get("/api/conversation")
    async def get_conversation_context(session_id: str = "") -> dict[str, Any]:
        """Get conversation context and suggestions.

        Returns conversation history, suggestions, and summary.
        """
        conv = _get_or_create_conversation(session_id)
        context_data = await conv.get_context(turns=10)
        summary = await conv.get_conversation_summary()
        return {
            "conversation": context_data,
            "summary": summary,
        }

    @app.get("/api/suggestions")
    async def get_suggestions(session_id: str = "") -> dict[str, Any]:
        """Get proactive suggestions based on conversation context."""
        conv = _get_or_create_conversation(session_id)
        context_data = await conv.get_context(turns=5)
        return {
            "suggestions": context_data["suggestions"],
            "session_id": conv.session_id,
            "turn_count": conv.turn_count,
        }

    @app.post("/api/conversation/clear")
    async def clear_conversation(request: dict[str, Any]) -> dict[str, Any]:
        """Clear conversation history for a session."""
        session_id = request.get("session_id", "")
        conv = _get_or_create_conversation(session_id)
        await conv.clear()
        return {"cleared": True, "session_id": conv.session_id}

    return app


def _get_or_create_conversation(session_id: str = "") -> ConversationManager:
    """Get or create a ConversationManager for the given session."""
    if session_id and session_id in _conversations:
        return _conversations[session_id]
    conv = ConversationManager(session_id=session_id if session_id else None)
    _conversations[conv.session_id] = conv
    return conv


async def handle_message(
    websocket: WebSocket,
    msg: dict[str, Any],
    conv: ConversationManager | None = None,
) -> None:
    """Handle incoming WebSocket messages with conversation context.

    Supports multi-turn dialogue by tracking conversation history
    and enriching requests with context from previous turns.
    """
    msg_type = msg.get("type", "")

    if msg_type == "command":
        command = msg.get("command", "")
        if not command:
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": "No command provided"},
                }
            )
            return

        if not _ceo:
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": "AI CEO not initialized — please restart the server"},
                }
            )
            return

        # Enrich command with conversation context (multi-turn support)
        if conv is not None:
            enriched = conv.enrich_request(command)
            active_command = enriched["enriched_message"]

            if enriched["is_follow_up"]:
                await websocket.send_json(
                    {
                        "type": "status",
                        "data": {
                            "message": (
                                f"Continuing from previous turn "
                                f"(turn {enriched['referenced_turn']})..."
                            ),
                            "phase": "context_aware",
                            "is_follow_up": True,
                            "referenced_turn": enriched["referenced_turn"],
                        },
                    }
                )
                # Send reasoning to show JARVIS is thinking
                await websocket.send_json(
                    {
                        "type": "status",
                        "data": {
                            "message": (
                                "Reasoning: Detected follow-up request — "
                                "enriching with context from previous turn."
                            ),
                            "phase": "reasoning",
                        },
                    }
                )
            else:
                await websocket.send_json(
                    {
                        "type": "status",
                        "data": {"message": f"Processing: {command[:60]}...", "phase": "analyzing"},
                    }
                )
        else:
            active_command = command
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {"message": f"Processing: {command[:60]}...", "phase": "analyzing"},
                }
            )

        try:
            # Send reasoning update to show JARVIS is working
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {
                        "message": (
                            "Reasoning: Analyzing request, planning tasks, and selecting agents..."
                        ),
                        "phase": "reasoning",
                    },
                }
            )

            with trace_span("ceo.process_request", {"request_type": "ws_command"}):
                result = await _ceo.process_request(active_command)

            # Record an immutable audit entry for the executed command
            _audit_record(
                "command.execute",
                command=command[:120],
                success=bool(result.get("success")),
            )

            # Send another reasoning update when execution is done
            if result.get("reasoning"):
                await websocket.send_json(
                    {
                        "type": "status",
                        "data": {
                            "message": f"Reasoning complete: {result['reasoning']}",
                            "phase": "reasoning_complete",
                        },
                    }
                )

            # Store conversation turn with full context
            if conv is not None:
                await conv.add_turn(command, result)
                # Get updated suggestions
                context_data = await conv.get_context(turns=3)
                result["_suggestions"] = context_data["suggestions"]
                result["_session_id"] = conv.session_id
                result["_turn_count"] = conv.turn_count
                result["_has_context"] = context_data["has_context"]

            # Send enriched result with suggestions and reasoning
            await websocket.send_json(
                {
                    "type": "result",
                    "data": result,
                }
            )

            # Save state with command history
            state = _load_state()
            history = state.get("command_history", [])
            history.append(
                {
                    "command": command[:100],
                    "timestamp": time.time(),
                    "session_id": conv.session_id if conv else "",
                }
            )
            state["command_history"] = history[-50:]
            _save_state(state)
        except Exception as e:
            logger.exception("Command execution failed")
            _audit_record("command.failed", command=command[:120], error=str(e)[:200])
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": str(e)},
                }
            )

    elif msg_type == "status":
        try:
            agent_stats = _ceo.get_agent_stats() if _ceo else {}
            ceo_status = _ceo.get_status() if _ceo else None
            response: dict[str, Any] = {
                "agents": agent_stats,
                "status": ceo_status.__dict__ if ceo_status else {},
            }
            # Include conversation context if available
            if conv is not None:
                context_data = await conv.get_context(turns=3)
                response["session_id"] = conv.session_id
                response["turn_count"] = conv.turn_count
                response["suggestions"] = context_data["suggestions"]
                response["has_context"] = context_data["has_context"]
            await websocket.send_json(
                {
                    "type": "status",
                    "data": response,
                }
            )
        except Exception as e:
            logger.warning(f"Status fetch error: {e}")
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {"message": "System initializing..."},
                }
            )

    elif msg_type == "decision":
        context_text = msg.get("context", "")
        options = msg.get("options")

        if not _ceo:
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": "AI CEO not initialized — please restart the server"},
                }
            )
            return

        try:
            decision_result = await _ceo.make_decision(context_text, options)
            await websocket.send_json(
                {
                    "type": "decision",
                    "data": decision_result,
                }
            )
        except Exception as e:
            logger.exception("Decision execution failed")
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": str(e)},
                }
            )

    elif msg_type == "get_context":
        """Request conversation context and suggestions."""
        if conv is not None:
            context_data = await conv.get_context(turns=10)
            summary = await conv.get_conversation_summary()
            await websocket.send_json(
                {
                    "type": "context",
                    "data": {
                        "conversation": context_data,
                        "summary": summary,
                    },
                }
            )

    elif msg_type == "clear_context":
        """Clear conversation history for this session."""
        if conv is not None:
            await conv.clear()
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {"message": "Conversation history cleared"},
                }
            )

    elif msg_type == "get_suggestions":
        """Get proactive suggestions based on context."""
        if conv is not None:
            context_data = await conv.get_context(turns=5)
            await websocket.send_json(
                {
                    "type": "suggestions",
                    "data": {
                        "suggestions": context_data["suggestions"],
                        "session_id": conv.session_id,
                        "turn_count": conv.turn_count,
                    },
                }
            )

    elif msg_type == "chat":
        """Handle a chat message with streaming LLM response.

        Unlike "command" which goes through the full multi-agent CEO pipeline,
        "chat" streams tokens directly from the LLM for fast, conversational
        responses. Supports multi-turn context via ConversationManager.
        """
        user_message = msg.get("message", "")
        if not user_message:
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": "No message provided"},
                }
            )
            return

        await _handle_chat_message(websocket, user_message, conv)

    elif msg_type == "get_history":
        """Get conversation history for display."""
        if conv is not None:
            context_data = await conv.get_context(turns=50)
            await websocket.send_json(
                {
                    "type": "history",
                    "data": {
                        "turns": context_data["recent_turns"],
                        "session_id": conv.session_id,
                        "turn_count": conv.turn_count,
                    },
                }
            )

    elif msg_type == "ping":
        await websocket.send_json({"type": "pong"})


async def _handle_chat_message(
    websocket: WebSocket,
    user_message: str,
    conv: ConversationManager | None = None,
) -> None:
    """Handle a chat message with streaming LLM response.

    Streams tokens from the LLM in real-time for a conversational feel.
    Uses the LLM registry directly (not the full CEO pipeline).
    Falls back to CEO processing if no LLM registry is available.
    """
    if conv is not None:
        # Show we're thinking
        await websocket.send_json(
            {
                "type": "status",
                "data": {"message": "JARVIS is thinking...", "phase": "chat"},
            }
        )

    # Try to get the LLM registry from the CEO
    llm_registry = None
    if _ceo is not None:
        llm_registry = getattr(_ceo, "_llm_registry", None)

    if llm_registry is not None and llm_registry.count > 0:
        # Stream from LLM
        provider_name = llm_registry.provider_names[0]

        # Build conversation context from memory
        messages: list[LLMMessage] = []
        system_prompt = (
            "You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), "
            "an AI assistant for the AI-OS operating system. You are: "
            "helpful, concise, knowledgeable about technology and programming. "
            "Keep responses clear and well-structured. Use markdown for formatting when helpful."
        )
        messages.append(LLMMessage(role="system", content=system_prompt))

        # Add conversation history for context (last 5 turns)
        if conv is not None:
            context_data = await conv.get_context(turns=5)
            for turn in context_data["recent_turns"]:
                if isinstance(turn, dict):
                    user_txt = turn.get("user", "")
                    if user_txt:
                        messages.append(LLMMessage(role="user", content=user_txt))
                    resp = turn.get("response", {})
                    if isinstance(resp, dict):
                        resp_summary = resp.get("summary", "")
                        if resp_summary:
                            messages.append(LLMMessage(role="assistant", content=resp_summary))

        # Add current message
        messages.append(LLMMessage(role="user", content=user_message))

        # ADR-008: select the model by capability tag, not a concrete ID.
        request = CompletionRequest(
            messages=messages,
            stream=True,
            temperature=0.7,
            max_tokens=2048,
        )

        full_text = ""
        try:
            async for chunk in llm_registry.complete_stream_for_capability(
                ModelCapability.BALANCED,
                request,
                preferred_provider=provider_name,
            ):
                if chunk.content:
                    full_text += chunk.content
                    await websocket.send_json(
                        {
                            "type": "stream",
                            "token": chunk.content,
                            "done": chunk.done,
                        }
                    )
                if chunk.done:
                    break

            # Store the conversation turn
            if conv is not None:
                result = {
                    "success": True,
                    "summary": full_text,
                    "request_type": "chat",
                    "task_count": 0,
                    "completed_count": 0,
                    "agents_used": [],
                }
                await conv.add_turn(user_message, result)

                # Send updated suggestions
                context_data = await conv.get_context(turns=3)
                await websocket.send_json(
                    {
                        "type": "suggestions",
                        "data": {
                            "suggestions": context_data["suggestions"],
                            "session_id": conv.session_id,
                            "turn_count": conv.turn_count,
                        },
                    }
                )

        except Exception as e:
            logger.exception("LLM streaming failed")
            await websocket.send_json(
                {
                    "type": "stream",
                    "token": f"\n\n⚠️ Error: {str(e)[:200]}",
                    "done": True,
                }
            )
    else:
        # Fallback: use CEO for simpler but non-streaming response
        if _ceo is not None:
            await websocket.send_json(
                {
                    "type": "status",
                    "data": {
                        "message": "LLM not available — using AI CEO pipeline instead",
                        "phase": "fallback",
                    },
                }
            )
            result = await _ceo.process_request(user_message)
            full_text = result.get("summary", "") or result.get("error", str(result))  # type: ignore[assignment]

            # Send as a single stream completion
            await websocket.send_json(
                {
                    "type": "stream",
                    "token": full_text,
                    "done": True,
                }
            )

            if conv is not None:
                await conv.add_turn(user_message, result)
        else:
            await websocket.send_json(
                {
                    "type": "error",
                    "data": {"message": "No AI backend available — cannot process message"},
                }
            )


def start_jarvis(
    host: str = "127.0.0.1",
    port: int = 8765,
    ceo: AICEO | None = None,
    open_browser: bool = True,
    tray: bool = True,
    setup_desktop: bool = False,
    auth_enabled: bool | None = None,
) -> None:
    """Start the JARVIS web interface.

    Args:
        host: Host to bind to (default: 127.0.0.1 for security).
            Use "0.0.0.0" to expose to the network.
        port: Port to listen on.
        ceo: Optional AI CEO instance.
        open_browser: Open the browser automatically.
        tray: Show the system tray icon.
        setup_desktop: Create macOS .app bundle and register URL scheme.
        auth_enabled: Enable token authentication. Defaults to config
            setting (``server.auth_enabled``). If True, all API calls
            require a Bearer token.
    """
    import webbrowser

    # Determine auth setting from config — always load config first
    config = None
    try:
        from aios.config.manager import load_config

        config = load_config()
    except Exception as e:
        logger.debug("Could not load config in start_jarvis: %s", e)

    if auth_enabled is None:
        auth_enabled = config.server.enabled if config is not None else True

    # Enable OpenTelemetry tracing if configured (ADR-011) — opt-in via env vars
    setup_tracing(service_name="aios-jarvis")

    # Load TLS configuration
    tls_config = None
    try:
        if config is not None and config.server.tls.enabled:
            tls_config = get_tls_config(
                enabled=True,
                cert_path=config.server.tls.cert_path,
                key_path=config.server.tls.key_path,
                auto_generate=config.server.tls.auto_generate,
            )
            logger.info(
                "🔒 TLS enabled — using cert: %s, key: %s",
                tls_config.cert_path,
                tls_config.key_path,
            )
    except Exception as e:
        logger.warning("Failed to configure TLS: %s — falling back to HTTP", e)
        tls_config = None

    # Desktop setup (one-time)
    if setup_desktop and platform_module.system() == "Darwin":
        try:
            from aios.jarvis.desktop import setup_desktop_integration  # noqa: PLC0415

            results = setup_desktop_integration(create_bundle=True, register_scheme=True)
            if results["app_bundle"]:
                print(f"  📦 App bundle: {results['app_bundle']}")
            if results["url_scheme"]:
                print("  🔗 URL scheme: x-aios-jarvis://")
        except Exception as e:
            logger.debug("Desktop setup skipped: %s", e)

    app = create_app(ceo)

    # Store TLS config on app for routes that need it
    cast(Any, app)._tls_config = tls_config

    # Configure security (auth, rate limiting, security headers)
    security_config = configure_security(
        app,
        enabled=auth_enabled,
        tls_enabled=tls_config is not None,
    )

    # Store auth config on app for WebSocket and route access
    cast(Any, app)._auth_enabled = auth_enabled and bool(security_config.get("token"))
    cast(Any, app)._auth_token = security_config.get("token", "")

    # Determine URL scheme
    tls_active = tls_config is not None and tls_config.enabled
    url = format_tls_url(host, port, tls_active)
    ws_url = format_ws_url(host, port, tls_active)

    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    # Re-initialize tray with the correct URL scheme
    global _tray_icon
    _tray_icon = None
    if tray:
        _init_tray(tls_enabled=tls_active, port=port)

    # Send startup notification
    if tray:
        threading.Timer(
            2.0,
            lambda: _send_native_notification(
                "JARVIS",
                f"AI-OS Interface running{' with HTTPS' if tls_active else ''} on port {port}",
            ),
        ).start()

    # Build startup banner
    scheme_display = "🔒 HTTPS" if tls_active else "⚠️  HTTP"
    auth_display = "enabled" if (auth_enabled and security_config.get("token")) else "disabled"

    print(f"\n{'=' * 60}")
    print("  🤖 JARVIS — AI-OS Interface")
    print(f"  {'=' * 60}")
    print(f"  🌐 URL:        {url}  [{scheme_display}]")
    print(f"  💬 WebSocket:  {ws_url}")
    if auth_enabled and security_config.get("token"):
        print(f"  🔐 Auth:       Bearer token ({auth_display})")
        print(f"  🔑 Token:      {security_config['token']}")
        print("  ⚠️  Set AIOS_JARVIS_AUTH_TOKEN env var to persist this token")
    else:
        print(f"  ⚠️  Auth: {auth_display} — server is open to the network!")
    if tls_active and tls_config is not None:
        print(f"  📜 Cert:       {tls_config.cert_path}")
        print(f"  🔑 Key:        {tls_config.key_path}")
    print(f"  🗄  State:     {_STATE_FILE}")
    print(f"  {'=' * 60}\n")

    # Prepare uvicorn SSL args
    uvicorn_kwargs: dict[str, Any] = {
        "host": host,
        "port": port,
        "log_level": "info",
    }
    if tls_active and tls_config and check_tls_ready(tls_config):
        uvicorn_kwargs["ssl_certfile"] = tls_config.cert_path
        uvicorn_kwargs["ssl_keyfile"] = tls_config.key_path
        logger.info(
            "🔒 uvicorn configured with TLS: certfile=%s, keyfile=%s",
            tls_config.cert_path,
            tls_config.key_path,
        )

    uvicorn.run(app, **uvicorn_kwargs)


def main() -> None:
    """CLI entry point for the `aios-jarvis` command.

    Parses a small set of flags (``--host``, ``--port``, ``--no-browser``,
    ``--no-tray``, ``--setup-desktop``) and delegates to :func:`start_jarvis`.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="aios-jarvis",
        description="Start the JARVIS web interface.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    parser.add_argument(
        "--no-browser", action="store_true", help="Do not open the browser automatically"
    )
    parser.add_argument("--no-tray", action="store_true", help="Do not show the system tray icon")
    parser.add_argument(
        "--setup-desktop",
        action="store_true",
        help="Create macOS .app bundle and register the x-aios-jarvis:// URL scheme",
    )
    args = parser.parse_args()
    start_jarvis(
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
        tray=not args.no_tray,
        setup_desktop=args.setup_desktop,
    )


if __name__ == "__main__":
    main()
