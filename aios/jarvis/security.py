"""Security middleware for JARVIS and AIOS servers.

Provides:
- Token-based authentication for WebSocket and REST endpoints
- Rate limiting per IP address
- API key validation and masking
- CORS origin validation
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, Request, WebSocket, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


# ── Auth Token Management ─────────────────────────────────────────────


def generate_auth_token(length: int = 32) -> str:
    """Generate a cryptographically secure random auth token.

    Args:
        length: Number of hex characters (default 32 = 128 bits).

    Returns:
        A hex-encoded random token.
    """
    # Round up for odd lengths: e.g., length=33 -> (33+1)//2 = 17 bytes = 34 hex chars
    return secrets.token_hex((length + 1) // 2)[:length]


def validate_token(token: str, expected_token: str) -> bool:
    """Constant-time comparison of auth tokens to prevent timing attacks.

    Args:
        token: The token provided by the client.
        expected_token: The expected valid token.

    Returns:
        True if tokens match, False otherwise.
    """
    if not expected_token:
        # Auth disabled — allow all requests
        return True
    if not token:
        return False
    try:
        return hmac.compare_digest(token, expected_token)
    except (TypeError, AttributeError):
        return False


def mask_api_key(key: str, visible_chars: int = 4) -> str:
    """Mask an API key for safe logging, showing only last N characters.

    Args:
        key: The API key to mask.
        visible_chars: Number of characters to show at the end (default 4).

    Returns:
        Masked string like '****************sk-4abc'.
    """
    if not key:
        return ""
    if len(key) <= visible_chars + 4:
        return "****" + key[-visible_chars:]
    return "*" * (len(key) - visible_chars) + key[-visible_chars:]


# ── Rate Limiter ──────────────────────────────────────────────────────


@dataclass
class RateLimitEntry:
    """Tracks request count for a single IP within a time window."""

    count: int = 0
    window_start: float = field(default_factory=time.time)


class RateLimiter:
    """In-memory sliding window rate limiter per IP address.

    Thread-safe. Uses a sliding window approach with configurable
    max requests per minute.
    """

    def __init__(self, max_requests: int = 60, window_seconds: int = 60) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._entries: dict[str, RateLimitEntry] = {}
        self._lock = threading.Lock()

    def check(self, ip_address: str) -> bool:
        """Check if a request from this IP is allowed.

        Args:
            ip_address: The client IP address.

        Returns:
            True if allowed, False if rate limited.
        """
        now = time.time()
        with self._lock:
            entry = self._entries.get(ip_address)

            # Reset window if expired
            if entry is None or now - entry.window_start > self._window_seconds:
                entry = RateLimitEntry(window_start=now)
                self._entries[ip_address] = entry

            entry.count += 1

            # Cleanup stale entries periodically
            if len(self._entries) > 1000:
                self._cleanup(now)

            return entry.count <= self._max_requests

    def remaining(self, ip_address: str) -> int:
        """Get remaining requests for this IP in current window.

        Args:
            ip_address: The client IP address.

        Returns:
            Number of requests remaining before rate limit.
        """
        now = time.time()
        with self._lock:
            entry = self._entries.get(ip_address)
            if entry is None or now - entry.window_start > self._window_seconds:
                return self._max_requests
            return max(0, self._max_requests - entry.count)

    def _cleanup(self, now: float) -> None:
        """Remove expired entries to prevent memory leaks."""
        stale = [
            ip
            for ip, entry in self._entries.items()
            if now - entry.window_start > self._window_seconds * 2
        ]
        for ip in stale:
            del self._entries[ip]


# ── Auth Middleware ───────────────────────────────────────────────────


class AuthRequiredError(HTTPException):
    """Raised when authentication is required but not provided."""

    def __init__(self, detail: str = "Authentication required") -> None:
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


class ForbiddenError(HTTPException):
    """Raised when the client is not authorized."""

    def __init__(self, detail: str = "Forbidden") -> None:
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


class RateLimitError(HTTPException):
    """Raised when rate limit is exceeded."""

    def __init__(self, detail: str = "Rate limit exceeded") -> None:
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": "60"},
        )


class AuthMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware for token-based authentication and rate limiting.

    Reads the auth token from:
    1. ``Authorization: Bearer <token>`` header (REST)
    2. ``X-Auth-Token`` header (REST fallback)
    3. ``token`` query parameter (REST only, for WebSocket clients)

    Rate limiting is applied per IP address.
    """

    def __init__(
        self,
        app: FastAPI,
        auth_token: str = "",
        rate_limiter: RateLimiter | None = None,
        enabled: bool = False,
        public_paths: list[str] | None = None,
    ) -> None:
        super().__init__(app)
        self._auth_token = auth_token
        self._rate_limiter = rate_limiter or RateLimiter()
        self._enabled = enabled
        self._public_paths = public_paths or ["/", "/static"]

    async def dispatch(self, request: Request, call_next: Callable[..., Any]) -> Any:
        """Process incoming request: check auth + rate limit.

        Args:
            request: The incoming HTTP request.
            call_next: The next handler in the chain.

        Returns:
            The response, or an error response if auth/rate limit fails.
        """
        # Skip auth for public paths
        path = request.url.path
        if any(path == p or path.startswith(p + "/") for p in self._public_paths):
            return await call_next(request)

        # Rate limiting
        ip = self._get_client_ip(request)
        if not self._rate_limiter.check(ip):
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded. Try again in 60 seconds."},
                headers={"Retry-After": "60", "X-RateLimit-Limit": "60"},
            )

        # Authentication
        if self._enabled and self._auth_token:
            token = self._extract_token(request)
            if not validate_token(token, self._auth_token):
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"detail": "Invalid or missing auth token"},
                    headers={
                        "WWW-Authenticate": "Bearer",
                        "X-Auth-Required": "true",
                    },
                )

        return await call_next(request)

    def _get_client_ip(self, request: Request) -> str:
        """Extract client IP from request, respecting proxy headers."""
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
        client = request.client
        if client:
            return client.host
        return "127.0.0.1"

    def _extract_token(self, request: Request) -> str:
        """Extract auth token from request headers or query params."""
        # Try Authorization: Bearer <token>
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            return auth_header[7:]

        # Try X-Auth-Token header
        token = request.headers.get("X-Auth-Token", "")
        if token:
            return token

        # Try query parameter
        token = request.query_params.get("token", "")
        if token:
            return token

        return ""


def validate_websocket_token(
    websocket: WebSocket,
    expected_token: str,
    enabled: bool = False,
) -> bool:
    """Validate an auth token for WebSocket connections.

    WebSocket clients should pass the token as a query parameter:
    ``ws://host:port/ws?token=abc123``

    Args:
        websocket: The WebSocket connection.
        expected_token: The expected valid token.
        enabled: Whether auth is enabled.

    Returns:
        True if authorized, False otherwise.
    """
    if not enabled or not expected_token:
        return True

    # Extract token from query parameters
    token = websocket.query_params.get("token", "")
    return validate_token(token, expected_token)


# ── Helmet Security Headers ───────────────────────────────────────────


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds security headers to all HTTP responses.

    Based on the OWASP Secure Headers Project recommendations.
    Includes a strict Content Security Policy that allows:
    - Same-origin scripts, styles, images, fonts
    - Three.js from unpkg CDN (import map)
    - Google Fonts (stylesheets + font files)
    - WebSocket connections to same origin
    - Inline styles for dynamic UI
    """

    # Content Security Policy — locked down but functional
    # Allows the JARVIS frontend to load Three.js (CDN),
    # Google Fonts, WebSockets, and inline UI styles.
    _CSP = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self' ws: wss:; "
        "media-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )

    async def dispatch(self, request: Request, call_next: Callable[..., Any]) -> Any:
        """Add security headers to the response.

        Args:
            request: The incoming HTTP request.
            call_next: The next handler in the chain.

        Returns:
            The response with security headers added.
        """
        response = await call_next(request)

        # Prevent MIME type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"

        # Prevent clickjacking
        response.headers["X-Frame-Options"] = "DENY"

        # Enable XSS filter in older browsers
        response.headers["X-XSS-Protection"] = "1; mode=block"

        # Referrer policy — only send origin for same-origin requests
        response.headers["Referrer-Policy"] = "same-origin"

        # Disable cross-domain policies (Flash, Silverlight)
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"

        # Content Security Policy — prevent XSS, data injection, clickjacking
        # Combined with X-Frame-Options: DENY for defense in depth
        response.headers["Content-Security-Policy"] = self._CSP

        return response


class StrictTransportSecurityMiddleware(BaseHTTPMiddleware):
    """Adds HTTP Strict-Transport-Security header to responses.

    Only enabled when TLS is active. Tells browsers to always
    use HTTPS for this domain for the specified duration.
    """

    def __init__(self, app: FastAPI, max_age: int = 31536000) -> None:
        """Initialize HSTS middleware.

        Args:
            app: The FastAPI application.
            max_age: Seconds to enforce HTTPS (default 1 year).
        """
        super().__init__(app)
        self._header_value = f"max-age={max_age}; includeSubDomains"

    async def dispatch(self, request: Request, call_next: Callable[..., Any]) -> Any:
        """Add HSTS header to all responses."""
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = self._header_value
        return response


def _persist_auth_token(token: str) -> None:
    """Persist a generated auth token to the user config file.

    Writes to ``~/.aios/config.yaml`` so the token survives restarts.
    The token is stored under ``server.token``.
    """
    config_path = Path.home() / ".aios" / "config.yaml"
    try:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        if config_path.exists():
            with open(config_path) as f:
                config: dict[str, Any] = yaml.safe_load(f) or {}
        else:
            config = {}

        # Only write if server.token is not already explicitly configured
        if isinstance(config.get("server"), dict) and config["server"].get("token"):
            return  # Already has a token configured — don't overwrite

        config.setdefault("server", {})
        config["server"]["token"] = token

        with open(config_path, "w") as f:
            yaml.dump(config, f, default_flow_style=False)

        # Restrict permissions on the config file
        config_path.chmod(0o600)

        logger.info("🔐 Auth token persisted to %s", config_path)
    except Exception as e:
        logger.warning("Failed to persist auth token to config: %s", e)


def get_or_create_auth_token() -> tuple[str, bool]:
    """Get the configured auth token or generate one.

    Reads from AIOS_JARVIS_AUTH_TOKEN env var, then config file token,
    or generates a random token and persists it to the config file.

    Returns:
        Tuple of (token, was_generated) where was_generated indicates
        whether a random token was created (vs configured).
    """
    # Check env var first (highest priority)
    env_token = os.environ.get("AIOS_JARVIS_AUTH_TOKEN", "")
    if env_token:
        logger.info("JARVIS auth token loaded from AIOS_JARVIS_AUTH_TOKEN environment variable")
        return env_token, False

    # Check config file token
    try:
        from aios.config.manager import load_config

        config = load_config()
        if config.server.token:
            logger.info("JARVIS auth token loaded from config")
            return config.server.token, False
    except Exception as e:
        logger.debug("Could not load auth token from config: %s", e)

    # Generate random token and persist it
    token = generate_auth_token()
    _persist_auth_token(token)
    logger.info(
        "🔐 Generated and persisted JARVIS auth token. "
        "Token will be reused across restarts.\n"
        f"   Token: {token}\n"
        "   To set a custom token, set AIOS_JARVIS_AUTH_TOKEN"
        "env var or configure server.token in config."
    )
    return token, True


def configure_security(
    app: FastAPI,
    enabled: bool = True,
    tls_enabled: bool = False,
) -> dict[str, Any]:
    """Configure security middleware on a FastAPI application.

    Sets up:
    - Auth middleware (if enabled)
    - Security headers middleware
    - HSTS middleware (if TLS enabled)
    - Rate limiting

    Args:
        app: The FastAPI application.
        enabled: Whether authentication is enabled.
        tls_enabled: Whether TLS/HTTPS is active (adds HSTS header).

    Returns:
        Dict with 'token', 'rate_limiter', and 'enabled' for use in
        WebSocket auth validation.
    """
    # Get auth token
    token, was_generated = get_or_create_auth_token()

    # Create rate limiter
    try:
        from aios.config.manager import load_config

        config = load_config()
        rate_limit = config.server.rate_limit_per_minute
    except Exception as e:
        logger.debug("Could not load rate limit from config, using default 60: %s", e)
        rate_limit = 60

    rate_limiter = RateLimiter(max_requests=rate_limit)

    # Security headers middleware is already applied in create_app() -- do not add it again here.
    # This avoids duplicate middleware registration.

    # Add HSTS middleware (only when TLS is active)
    if tls_enabled:
        app.add_middleware(StrictTransportSecurityMiddleware)
        logger.info("🔒 HSTS enabled — browsers will enforce HTTPS for 1 year")

    # Add auth + rate limit middleware
    app.add_middleware(
        AuthMiddleware,
        auth_token=token,
        rate_limiter=rate_limiter,
        enabled=enabled,
        public_paths=["/", "/static"],
    )

    scheme = "HTTPS" if tls_enabled else "HTTP"
    logger.info(
        "🔒 Security configured: scheme=%s, auth=%s, rate_limit=%d/min, token_set=%s",
        scheme,
        "enabled" if enabled else "disabled",
        rate_limit,
        bool(token),
    )

    return {
        "token": token,
        "rate_limiter": rate_limiter,
        "enabled": enabled,
    }
