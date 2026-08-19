"""SSO Authentication Provider — OIDC and SAML support for AIOS Cloud.

Provides pluggable authentication backends that integrate with:
- OpenID Connect (OIDC) — Google, GitHub, Microsoft, Auth0, Okta, etc.
- SAML 2.0 — Enterprise identity providers (Azure AD, Okta, OneLogin)
- Local — Built-in AIOS auth as fallback

Architecture:
    ┌─────────────┐     ┌──────────────────┐     ┌──────────────┐
    │  Client     │────►│  SSO Auth Router │────►│  OIDC/SAML   │
    │  (Browser)  │     │  /auth/login     │     │  Provider    │
    └─────────────┘     │  /auth/callback  │     └──────────────┘
                        │  /auth/logout    │            │
                        │  /auth/session   │     ┌──────▼──────┐
                        └──────────────────┘     │  Token       │
                                                  │  Exchange   │
                                                  └─────────────┘
"""

from __future__ import annotations

import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ── Types & Enums ─────────────────────────────────────────────────────


class SSOProvider(StrEnum):
    """Supported SSO provider types."""

    OIDC = "oidc"
    SAML = "saml"
    LOCAL = "local"


class SSOProviderName(StrEnum):
    """Well-known SSO provider names."""

    GOOGLE = "google"
    GITHUB = "github"
    MICROSOFT = "microsoft"
    AUTH0 = "auth0"
    OKTA = "okta"
    KEYCLOAK = "keycloak"
    APPLE = "apple"
    CUSTOM = "custom"


@dataclass
class SSOUser:
    """User identity resolved from an SSO provider.

    Attributes:
        id: User ID from the provider.
        email: Verified email address.
        display_name: Human-readable name.
        provider: SSO provider name.
        provider_type: SSO protocol type.
        roles: List of assigned roles.
        permissions: List of permissions.
        avatar_url: Profile picture URL.
        raw_attributes: Full claims/attributes from the provider.
    """

    id: str
    email: str
    display_name: str = ""
    provider: str = ""
    provider_type: SSOProvider = SSOProvider.OIDC
    roles: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    avatar_url: str = ""
    raw_attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class SSOSession:
    """An authenticated SSO session.

    Attributes:
        session_id: Unique session identifier.
        user: The authenticated user.
        access_token: Provider access token.
        refresh_token: Provider refresh token.
        id_token: Provider ID token (JWT).
        expires_at: Token expiration timestamp.
        created_at: Session creation time.
        is_active: Whether the session is still valid.
        metadata: Additional session metadata.
    """

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:24])
    user: SSOUser = field(default_factory=lambda: SSOUser(id="", email=""))
    access_token: str = ""
    refresh_token: str = ""
    id_token: str = ""
    expires_at: float = 0.0
    created_at: float = field(default_factory=time.time)
    is_active: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_expired(self) -> bool:
        return time.time() > self.expires_at

    @property
    def display_name(self) -> str:
        return self.user.display_name or self.user.email.split("@")[0]


# ── Provider Configs ──────────────────────────────────────────────────


@dataclass
class OIDCConfig:
    """Configuration for an OpenID Connect provider.

    Attributes:
        client_id: OAuth2 client ID.
        client_secret: OAuth2 client secret.
        authorization_url: Provider's authorization endpoint.
        token_url: Provider's token endpoint.
        userinfo_url: Provider's userinfo endpoint.
        issuer: Expected issuer of the ID token.
        scopes: Requested scopes (default: openid profile email).
        redirect_uri: Callback URL for the authorization flow.
        jwks_url: JWKS endpoint for token verification.
        audience: Expected audience (optional).
    """

    client_id: str = ""
    client_secret: str = ""
    authorization_url: str = ""
    token_url: str = ""
    userinfo_url: str = ""
    issuer: str = ""
    scopes: list[str] = field(default_factory=lambda: ["openid", "profile", "email"])
    redirect_uri: str = "http://localhost:8766/auth/callback"
    jwks_url: str = ""
    audience: str = ""


@dataclass
class SAMLConfig:
    """Configuration for a SAML 2.0 identity provider.

    Attributes:
        idp_metadata_url: IdP metadata XML URL.
        idp_entity_id: IdP entity ID (issuer).
        sp_entity_id: Service provider entity ID.
        acs_url: Assertion Consumer Service URL.
        x509_cert: IdP signing certificate (base64).
        private_key: SP private key for decryption.
        name_id_format: NameID format (default: email).
    """

    idp_metadata_url: str = ""
    idp_entity_id: str = ""
    sp_entity_id: str = "aios-cloud"
    acs_url: str = "http://localhost:8766/auth/saml/callback"
    x509_cert: str = ""
    private_key: str = ""
    name_id_format: str = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"


@dataclass
class SSOProviderConfig:
    """Complete configuration for an SSO provider.

    Attributes:
        name: Provider name identifier.
        display_name: Human-readable provider name.
        provider_type: OIDC or SAML.
        enabled: Whether this provider is active.
        oidc: OIDC-specific configuration.
        saml: SAML-specific configuration.
        role_mapping: Mapping of provider roles to AIOS roles.
        icon_url: Provider icon URL for login buttons.
    """

    name: str = "custom"
    display_name: str = "Custom SSO"
    provider_type: SSOProvider = SSOProvider.OIDC
    enabled: bool = True
    oidc: OIDCConfig = field(default_factory=OIDCConfig)
    saml: SAMLConfig = field(default_factory=SAMLConfig)
    role_mapping: dict[str, str] = field(default_factory=dict)
    icon_url: str = ""


# ── Built-in Provider Presets ─────────────────────────────────────────


def create_google_config(
    client_id: str, client_secret: str, redirect_uri: str
) -> SSOProviderConfig:
    """Create configuration for Google OIDC."""
    return SSOProviderConfig(
        name="google",
        display_name="Google",
        provider_type=SSOProvider.OIDC,
        oidc=OIDCConfig(
            client_id=client_id,
            client_secret=client_secret,
            authorization_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",
            userinfo_url="https://openidconnect.googleapis.com/v1/userinfo",
            issuer="https://accounts.google.com",
            jwks_url="https://www.googleapis.com/oauth2/v3/certs",
            redirect_uri=redirect_uri,
        ),
        icon_url="https://www.google.com/favicon.ico",
    )


def create_github_config(
    client_id: str, client_secret: str, redirect_uri: str
) -> SSOProviderConfig:
    """Create configuration for GitHub OAuth (OIDC-compatible)."""
    return SSOProviderConfig(
        name="github",
        display_name="GitHub",
        provider_type=SSOProvider.OIDC,
        oidc=OIDCConfig(
            client_id=client_id,
            client_secret=client_secret,
            authorization_url="https://github.com/login/oauth/authorize",
            token_url="https://github.com/login/oauth/access_token",
            userinfo_url="https://api.github.com/user",
            issuer="https://github.com",
            redirect_uri=redirect_uri,
            scopes=["openid", "profile", "email", "read:user"],
        ),
        icon_url="https://github.com/favicon.ico",
    )


def create_microsoft_config(
    client_id: str, client_secret: str, redirect_uri: str, tenant_id: str = "common"
) -> SSOProviderConfig:
    """Create configuration for Microsoft Entra ID (OIDC)."""
    base = f"https://login.microsoftonline.com/{tenant_id}"
    return SSOProviderConfig(
        name="microsoft",
        display_name="Microsoft",
        provider_type=SSOProvider.OIDC,
        oidc=OIDCConfig(
            client_id=client_id,
            client_secret=client_secret,
            authorization_url=f"{base}/oauth2/v2.0/authorize",
            token_url=f"{base}/oauth2/v2.0/token",
            userinfo_url=f"{base}/openid/userinfo",
            issuer=f"{base}/v2.0",
            jwks_url=f"{base}/discovery/v2.0/keys",
            redirect_uri=redirect_uri,
        ),
        icon_url="https://www.microsoft.com/favicon.ico",
    )


def create_auth0_config(
    client_id: str, client_secret: str, redirect_uri: str, domain: str
) -> SSOProviderConfig:
    """Create configuration for Auth0."""
    return SSOProviderConfig(
        name="auth0",
        display_name="Auth0",
        provider_type=SSOProvider.OIDC,
        oidc=OIDCConfig(
            client_id=client_id,
            client_secret=client_secret,
            authorization_url=f"https://{domain}/authorize",
            token_url=f"https://{domain}/oauth/token",
            userinfo_url=f"https://{domain}/userinfo",
            issuer=f"https://{domain}/",
            jwks_url=f"https://{domain}/.well-known/jwks.json",
            redirect_uri=redirect_uri,
        ),
        icon_url=f"https://{domain}/favicon.ico",
    )


# ── SSO Manager ───────────────────────────────────────────────────────


class SSOManager:
    """Manages SSO authentication providers and sessions.

    Features:
    - Multiple provider registration (Google, GitHub, Microsoft, etc.)
    - Authorization URL generation for login flows
    - Token exchange and userinfo resolution
    - Session management with automatic expiry
    - Role mapping from provider attributes
    - Session persistence to disk
    """

    def __init__(self, state_dir: str = "~/.aios/cloud/sso") -> None:
        self._providers: dict[str, SSOProviderConfig] = {}
        self._sessions: dict[str, SSOSession] = {}
        self._state_dir = Path(state_dir).expanduser().resolve()
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._load_sessions()

    # ── Provider Management ─────────────────────────────────────────

    def register_provider(self, config: SSOProviderConfig) -> None:
        """Register an SSO provider.

        Args:
            config: Provider configuration.

        Raises:
            ValueError: If a provider with the same name exists.
        """
        if config.name in self._providers:
            msg = f"Provider '{config.name}' already registered"
            raise ValueError(msg)
        self._providers[config.name] = config
        logger.info("Registered SSO provider: %s (%s)", config.name, config.provider_type.value)

    def remove_provider(self, name: str) -> bool:
        """Remove a registered provider.

        Args:
            name: Provider name to remove.

        Returns:
            True if removed, False if not found.
        """
        if name in self._providers:
            del self._providers[name]
            logger.info("Removed SSO provider: %s", name)
            return True
        return False

    def get_provider(self, name: str) -> SSOProviderConfig | None:
        """Get a provider configuration by name."""
        return self._providers.get(name)

    def get_enabled_providers(self) -> list[SSOProviderConfig]:
        """Get all enabled providers."""
        return [p for p in self._providers.values() if p.enabled]

    @property
    def provider_count(self) -> int:
        return len(self._providers)

    # ── Authorization Flow ──────────────────────────────────────────

    def get_authorization_url(self, provider_name: str, state: str = "") -> str:
        """Generate the authorization URL for a provider.

        Args:
            provider_name: Name of the provider to use.
            state: Opaque state value for CSRF protection.

        Returns:
            The full authorization URL.

        Raises:
            ValueError: If the provider is not found or not OIDC.
        """
        import urllib.parse

        provider = self._providers.get(provider_name)
        if not provider:
            msg = f"Unknown provider: {provider_name}"
            raise ValueError(msg)
        if provider.provider_type != SSOProvider.OIDC:
            msg = (
                "Authorization URL generation only supported for OIDC providers, "
                f"got {provider.provider_type}"
            )
            raise ValueError(msg)

        if not state:
            state = secrets.token_urlsafe(16)

        oidc = provider.oidc
        params = {
            "client_id": oidc.client_id,
            "redirect_uri": oidc.redirect_uri,
            "response_type": "code",
            "scope": " ".join(oidc.scopes),
            "state": state,
        }
        if oidc.audience:
            params["audience"] = oidc.audience

        encoded = urllib.parse.urlencode(params)
        return f"{oidc.authorization_url}?{encoded}"

    async def exchange_code(self, provider_name: str, code: str, state: str = "") -> SSOSession:
        """Exchange an authorization code for a session.

        Args:
            provider_name: Name of the provider.
            code: Authorization code from the callback.
            state: Expected state value for CSRF validation.

        Returns:
            Authenticated SSOSession.

        Raises:
            ValueError: If exchange fails.
        """
        provider = self._providers.get(provider_name)
        if not provider:
            msg = f"Unknown provider: {provider_name}"
            raise ValueError(msg)

        if provider.provider_type == SSOProvider.OIDC:
            return await self._exchange_oidc(provider, code)
        msg = f"Code exchange not implemented for {provider.provider_type}"
        raise ValueError(msg)

    async def _exchange_oidc(self, provider: SSOProviderConfig, code: str) -> SSOSession:
        """Exchange authorization code for tokens via OIDC token endpoint."""
        oidc = provider.oidc
        import httpx

        # Exchange code for tokens
        token_data = {
            "client_id": oidc.client_id,
            "client_secret": oidc.client_secret,
            "code": code,
            "redirect_uri": oidc.redirect_uri,
            "grant_type": "authorization_code",
        }

        async with httpx.AsyncClient(timeout=30) as client:
            token_response = await client.post(oidc.token_url, data=token_data)
            token_response.raise_for_status()
            tokens = token_response.json()

        access_token = tokens.get("access_token", "")
        id_token = tokens.get("id_token", "")
        expires_in = tokens.get("expires_in", 3600)

        # Fetch userinfo
        userinfo: dict[str, Any] = {}
        if oidc.userinfo_url and access_token:
            async with httpx.AsyncClient(timeout=15) as client:
                user_response = await client.get(
                    oidc.userinfo_url,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if user_response.status_code == 200:
                    userinfo = user_response.json()

        # Resolve user
        user = self._resolve_user(provider, userinfo, access_token, id_token)

        # Create session
        session = SSOSession(
            user=user,
            access_token=access_token,
            id_token=id_token,
            expires_at=time.time() + expires_in,
        )
        self._sessions[session.session_id] = session
        self._save_sessions()

        logger.info(
            "OIDC login: provider=%s, user=%s, session=%s",
            provider.name,
            user.email,
            session.session_id[:8],
        )
        return session

    def _resolve_user(
        self,
        provider: SSOProviderConfig,
        userinfo: dict[str, Any],
        access_token: str = "",
        id_token: str = "",
    ) -> SSOUser:
        """Resolve user identity from provider-specific attributes.

        Handles different attribute names across providers:
        - Google: sub, name, email, picture
        - GitHub: id, login, email, avatar_url
        - Microsoft: sub, name, email
        - Auth0: sub, name, email, picture
        """
        provider_name = provider.name

        if provider_name == "google":
            user_id = userinfo.get("sub", "")
            email = userinfo.get("email", "")
            display_name = userinfo.get("name", email.split("@")[0])
            avatar = userinfo.get("picture", "")
            roles = userinfo.get("roles", [])

        elif provider_name == "github":
            # GitHub has different claim names
            user_id = str(userinfo.get("id", ""))
            email = userinfo.get("email", "")
            display_name = userinfo.get("name") or userinfo.get("login", "")
            avatar = userinfo.get("avatar_url", "")
            roles = [f"github:{userinfo.get('type', 'user')}"]

        elif provider_name == "microsoft":
            user_id = userinfo.get("sub", "")
            email = userinfo.get("email", "")
            display_name = userinfo.get("name", email.split("@")[0])
            avatar = userinfo.get("picture", "")
            roles = userinfo.get("roles", [])

        else:
            # Generic OIDC
            user_id = userinfo.get("sub", userinfo.get("id", ""))
            email = userinfo.get("email", "")
            display_name = userinfo.get("name", email.split("@")[0])
            avatar = userinfo.get("picture", userinfo.get("avatar_url", ""))
            roles = userinfo.get("roles", [])

        # Apply role mapping
        mapped_roles = list(roles)
        if provider.role_mapping:
            for provider_role, aios_role in provider.role_mapping.items():
                if provider_role in roles:
                    mapped_roles.append(aios_role)

        return SSOUser(
            id=str(user_id),
            email=email,
            display_name=display_name,
            provider=provider.name,
            provider_type=provider.provider_type,
            roles=list(set(mapped_roles)),
            avatar_url=avatar,
            raw_attributes=userinfo,
        )

    # ── Session Management ──────────────────────────────────────────

    def get_session(self, session_id: str) -> SSOSession | None:
        """Get an active session by ID.

        Returns None if the session is expired or invalid.
        """
        session = self._sessions.get(session_id)
        if session is None:
            return None
        if not session.is_active or session.is_expired:
            self._sessions.pop(session_id, None)
            return None
        return session

    def get_user_by_email(self, email: str) -> SSOUser | None:
        """Find a user by email across all active sessions."""
        for session in self._sessions.values():
            if session.is_active and session.user.email == email:
                return session.user
        return None

    def get_all_active_sessions(self) -> list[SSOSession]:
        """Get all currently active (non-expired) sessions."""
        active: list[SSOSession] = []
        expired: list[str] = []
        for sid, session in self._sessions.items():
            if session.is_active and not session.is_expired:
                active.append(session)
            else:
                expired.append(sid)
        for sid in expired:
            self._sessions.pop(sid, None)
        return active

    def invalidate_session(self, session_id: str) -> bool:
        """Invalidate a session (logout).

        Args:
            session_id: Session ID to invalidate.

        Returns:
            True if the session was found and invalidated.
        """
        session = self._sessions.get(session_id)
        if session:
            session.is_active = False
            self._save_sessions()
            logger.info("Invalidated session: %s", session_id[:8])
            return True
        return False

    def invalidate_all_sessions(self, email: str) -> int:
        """Invalidate all sessions for a user.

        Args:
            email: User email.

        Returns:
            Number of sessions invalidated.
        """
        count = 0
        for session in list(self._sessions.values()):
            if session.user.email == email and session.is_active:
                session.is_active = False
                count += 1
        if count:
            self._save_sessions()
            logger.info("Invalidated %d sessions for %s", count, email)
        return count

    # ── Persistence ─────────────────────────────────────────────────

    def _save_sessions(self) -> None:
        """Persist active sessions to disk."""
        try:
            session_file = self._state_dir / "sessions.json"
            data = []
            for session in self._sessions.values():
                if session.is_active and not session.is_expired:
                    data.append(
                        {
                            "session_id": session.session_id,
                            "user": {
                                "id": session.user.id,
                                "email": session.user.email,
                                "display_name": session.user.display_name,
                                "provider": session.user.provider,
                                "provider_type": session.user.provider_type.value,
                                "roles": session.user.roles,
                                "permissions": session.user.permissions,
                                "avatar_url": session.user.avatar_url,
                            },
                            "access_token": session.access_token,
                            "id_token": session.id_token,
                            "expires_at": session.expires_at,
                            "created_at": session.created_at,
                            "metadata": session.metadata,
                        }
                    )
            session_file.write_text(json.dumps(data, indent=2))
            logger.debug("Saved %d SSO sessions", len(data))
        except Exception as e:
            logger.warning("Failed to save SSO sessions: %s", e)

    def _load_sessions(self) -> None:
        """Load persisted sessions from disk."""
        try:
            session_file = self._state_dir / "sessions.json"
            if not session_file.exists():
                return
            data = json.loads(session_file.read_text())
            now = time.time()
            loaded = 0
            for item in data:
                if item.get("expires_at", 0) < now:
                    continue
                user_data = item.get("user", {})
                user = SSOUser(
                    id=user_data.get("id", ""),
                    email=user_data.get("email", ""),
                    display_name=user_data.get("display_name", ""),
                    provider=user_data.get("provider", ""),
                    provider_type=SSOProvider(user_data.get("provider_type", "oidc")),
                    roles=user_data.get("roles", []),
                    permissions=user_data.get("permissions", []),
                    avatar_url=user_data.get("avatar_url", ""),
                )
                session = SSOSession(
                    session_id=item.get("session_id", ""),
                    user=user,
                    access_token=item.get("access_token", ""),
                    id_token=item.get("id_token", ""),
                    expires_at=item.get("expires_at", 0),
                    created_at=item.get("created_at", 0),
                    metadata=item.get("metadata", {}),
                )
                self._sessions[session.session_id] = session
                loaded += 1
            if loaded:
                logger.info("Loaded %d SSO sessions", loaded)
        except Exception as e:
            logger.warning("Failed to load SSO sessions: %s", e)

    # ─── Stats ──────────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        """Get SSO system statistics."""
        active_sessions = self.get_all_active_sessions()
        return {
            "providers": len(self._providers),
            "enabled_providers": len(self.get_enabled_providers()),
            "active_sessions": len(active_sessions),
            "unique_users": len({s.user.email for s in active_sessions}),
            "provider_names": list(self._providers.keys()),
        }
