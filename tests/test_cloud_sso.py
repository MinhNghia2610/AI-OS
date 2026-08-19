"""Tests for SSO Authentication Provider."""

from __future__ import annotations

import pytest

from aios.cloud.sso import (
    OIDCConfig,
    SSOManager,
    SSOProvider,
    SSOProviderConfig,
    SSOSession,
    SSOUser,
    create_auth0_config,
    create_github_config,
    create_google_config,
    create_microsoft_config,
)


class TestSSOUser:
    """Tests for SSOUser."""

    def test_create_user(self) -> None:
        user = SSOUser(id="abc123", email="user@example.com", display_name="Test User")
        assert user.id == "abc123"
        assert user.email == "user@example.com"
        assert user.display_name == "Test User"

    def test_empty_display_name_defaults(self) -> None:
        user = SSOUser(id="1", email="test@example.com")
        assert user.display_name == ""


class TestSSOSession:
    """Tests for SSOSession."""

    def test_create_session(self) -> None:
        user = SSOUser(id="1", email="test@example.com")
        session = SSOSession(user=user)
        assert session.is_active is True
        assert session.user.email == "test@example.com"
        assert len(session.session_id) == 24

    def test_display_name_from_user(self) -> None:
        user = SSOUser(id="1", email="test@example.com", display_name="Tester")
        session = SSOSession(user=user)
        assert session.display_name == "Tester"

    def test_is_expired(self) -> None:
        user = SSOUser(id="1", email="test@example.com")
        session = SSOSession(user=user, expires_at=0)
        assert session.is_expired is True


class TestSSOManager:
    """Tests for SSOManager."""

    @pytest.fixture
    def manager(self) -> SSOManager:
        return SSOManager(state_dir="/tmp/_test_aios_sso")

    def test_register_and_get_provider(self, manager: SSOManager) -> None:
        config = SSOProviderConfig(
            name="test",
            display_name="Test Provider",
            provider_type=SSOProvider.OIDC,
        )
        manager.register_provider(config)
        assert manager.provider_count == 1
        assert manager.get_provider("test") is config

    def test_register_duplicate_provider(self, manager: SSOManager) -> None:
        config = SSOProviderConfig(
            name="test",
            display_name="Test",
            provider_type=SSOProvider.OIDC,
        )
        manager.register_provider(config)
        with pytest.raises(ValueError, match="already registered"):
            manager.register_provider(config)

    def test_remove_provider(self, manager: SSOManager) -> None:
        config = SSOProviderConfig(
            name="test",
            display_name="Test",
            provider_type=SSOProvider.OIDC,
        )
        manager.register_provider(config)
        assert manager.remove_provider("test") is True
        assert manager.remove_provider("nonexistent") is False

    def test_get_enabled_providers(self, manager: SSOManager) -> None:
        config1 = SSOProviderConfig(
            name="enabled",
            display_name="Enabled",
            provider_type=SSOProvider.OIDC,
            enabled=True,
        )
        config2 = SSOProviderConfig(
            name="disabled",
            display_name="Disabled",
            provider_type=SSOProvider.OIDC,
            enabled=False,
        )
        manager.register_provider(config1)
        manager.register_provider(config2)
        enabled = manager.get_enabled_providers()
        assert len(enabled) == 1
        assert enabled[0].name == "enabled"

    def test_get_authorization_url(self, manager: SSOManager) -> None:
        config = SSOProviderConfig(
            name="test",
            display_name="Test",
            provider_type=SSOProvider.OIDC,
            oidc=OIDCConfig(
                client_id="client123",
                client_secret="secret",
                authorization_url="https://auth.example.com/authorize",
                redirect_uri="https://localhost/callback",
            ),
        )
        manager.register_provider(config)
        url = manager.get_authorization_url("test", state="mystate")
        assert "client_id=client123" in url
        assert "redirect_uri=https%3A%2F%2Flocalhost%2Fcallback" in url
        assert "state=mystate" in url

    def test_get_authorization_url_unknown_provider(self, manager: SSOManager) -> None:
        with pytest.raises(ValueError, match="Unknown provider"):
            manager.get_authorization_url("nonexistent")

    def test_session_lifecycle(self, manager: SSOManager) -> None:
        user = SSOUser(id="1", email="test@example.com")
        session = SSOSession(user=user, expires_at=9999999999)
        manager._sessions[session.session_id] = session

        assert manager.get_session(session.session_id) is session
        assert manager.get_session("nonexistent") is None

        manager.invalidate_session(session.session_id)
        assert manager.get_session(session.session_id) is None

    def test_get_all_active_sessions(self, manager: SSOManager) -> None:
        user1 = SSOUser(id="1", email="one@example.com")
        user2 = SSOUser(id="2", email="two@example.com")
        s1 = SSOSession(user=user1, expires_at=9999999999)
        s2 = SSOSession(user=user2, expires_at=9999999999)
        manager._sessions[s1.session_id] = s1
        manager._sessions[s2.session_id] = s2

        active = manager.get_all_active_sessions()
        assert len(active) == 2

    def test_get_user_by_email(self, manager: SSOManager) -> None:
        user = SSOUser(id="1", email="findme@example.com")
        session = SSOSession(user=user, expires_at=9999999999)
        manager._sessions[session.session_id] = session

        found = manager.get_user_by_email("findme@example.com")
        assert found is not None
        assert found.email == "findme@example.com"
        assert manager.get_user_by_email("missing@example.com") is None

    def test_invalidate_all_sessions(self, manager: SSOManager) -> None:
        user = SSOUser(id="1", email="user@example.com")
        s1 = SSOSession(user=user, expires_at=9999999999)
        s2 = SSOSession(user=user, expires_at=9999999999)
        manager._sessions[s1.session_id] = s1
        manager._sessions[s2.session_id] = s2

        count = manager.invalidate_all_sessions("user@example.com")
        assert count == 2
        assert manager.get_all_active_sessions() == []

    def test_get_stats(self, manager: SSOManager) -> None:
        config = SSOProviderConfig(
            name="test",
            display_name="Test",
            provider_type=SSOProvider.OIDC,
        )
        manager.register_provider(config)
        stats = manager.get_stats()
        assert stats["providers"] == 1
        assert stats["enabled_providers"] == 1


class TestProviderPresets:
    """Tests for built-in provider configuration presets."""

    def test_google_config(self) -> None:
        config = create_google_config("client", "secret", "http://localhost/callback")
        assert config.name == "google"
        assert config.oidc.client_id == "client"
        assert "accounts.google.com" in config.oidc.authorization_url

    def test_github_config(self) -> None:
        config = create_github_config("client", "secret", "http://localhost/callback")
        assert config.name == "github"
        assert "github.com/login/oauth" in config.oidc.authorization_url

    def test_microsoft_config(self) -> None:
        config = create_microsoft_config("client", "secret", "http://localhost/callback")
        assert config.name == "microsoft"
        assert "login.microsoftonline.com" in config.oidc.authorization_url

    def test_auth0_config(self) -> None:
        config = create_auth0_config(
            "client", "secret", "http://localhost/callback", "myapp.auth0.com"
        )
        assert config.name == "auth0"
        assert "myapp.auth0.com" in config.oidc.authorization_url
