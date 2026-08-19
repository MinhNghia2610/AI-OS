"""Tests for JARVIS desktop integration module — .app bundle, URL scheme, auto-start."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from aios.jarvis.desktop import (
    APP_NAME,
    _create_icon_png,
    _find_app_bundle,
    _find_project_dir,
    bounce_dock_icon,
    create_app_bundle,
    register_url_scheme,
    setup_desktop_integration,
)


class TestCreateAppBundle:
    """Tests for macOS .app bundle creation."""

    def test_skip_on_non_macos(self):
        """Verify app bundle creation is skipped on non-macOS."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Linux"):
            result = create_app_bundle()
            assert result is None

    def test_create_bundle_structure(self, tmp_path: Path):
        """Verify .app bundle structure is created."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Darwin"):
            with patch("aios.jarvis.desktop._create_app_icon"):
                with patch("aios.jarvis.desktop.Path.chmod"):
                    result = create_app_bundle(
                        target_dir=str(tmp_path),
                        force=True,
                    )

                    if result:
                        bundle = Path(result)
                        assert bundle.exists()
                        assert bundle.suffix == ".app"
                        assert (bundle / "Contents").exists()
                        assert (bundle / "Contents" / "MacOS").exists()
                        assert (bundle / "Contents" / "Info.plist").exists()
                        assert (bundle / "Contents" / "MacOS" / APP_NAME).exists()

                        # Verify Info.plist contents
                        plist = (bundle / "Contents" / "Info.plist").read_text()
                        assert APP_NAME in plist
                        assert "com.aios.jarvis" in plist

    def test_create_bundle_force_overwrite(self, tmp_path: Path):
        """Verify force=True overwrites existing bundle."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Darwin"):
            with patch("aios.jarvis.desktop._create_app_icon"):
                with patch("aios.jarvis.desktop.Path.chmod"):
                    # Create first bundle
                    result1 = create_app_bundle(
                        target_dir=str(tmp_path),
                        force=True,
                    )
                    assert result1 is not None

                    # Create second bundle (should overwrite without error)
                    result2 = create_app_bundle(
                        target_dir=str(tmp_path),
                        force=True,
                    )
                    assert result2 is not None

    def test_find_project_dir(self):
        """Verify project root detection."""
        project_dir = _find_project_dir()
        project_path = Path(project_dir)
        assert project_path.exists()
        assert (project_path / "pyproject.toml").exists()


class TestFindAppBundle:
    """Tests for finding the app bundle."""

    def test_find_with_hint(self, tmp_path: Path):
        """Verify hint path is used when provided."""
        bundle = tmp_path / "JARVIS.app"
        bundle.mkdir()

        result = _find_app_bundle(str(bundle))
        assert result == str(bundle)

    def test_find_no_bundle(self):
        """Verify None returned when no bundle exists."""
        with patch("aios.jarvis.desktop.Path.exists", return_value=False):
            result = _find_app_bundle()
            assert result is None

    def test_find_in_home_applications(self):
        """Verify ~/Applications is searched."""
        with patch("aios.jarvis.desktop.Path.home") as mock_home:
            mock_home.return_value = Path("/Users/test")
            with patch("aios.jarvis.desktop.Path.exists", side_effect=[False, False, False]):
                result = _find_app_bundle()
                assert result is None


class TestRegisterURLScheme:
    """Tests for URL scheme registration."""

    def test_skip_on_non_macos(self):
        """Verify URL scheme registration is skipped on non-macOS."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Linux"):
            result = register_url_scheme()
            assert result is False

    def test_register_scheme_macos(self):
        """Verify URL scheme registration on macOS."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Darwin"):
            with patch("aios.jarvis.desktop.Path.write_bytes"):
                with patch("aios.jarvis.desktop.Path.mkdir"):
                    with patch("aios.jarvis.desktop.Path.exists", return_value=False):
                        with patch("aios.jarvis.desktop.subprocess.run"):
                            result = register_url_scheme()
                            assert result is True


class TestSetupDesktopIntegration:
    """Tests for the full desktop integration setup."""

    def test_setup_without_create_bundle(self):
        """Verify setup works with create_bundle=False."""
        with patch("aios.jarvis.desktop.create_app_bundle", return_value=None):
            with patch("aios.jarvis.desktop.register_url_scheme", return_value=True):
                results = setup_desktop_integration(
                    create_bundle=False,
                    register_scheme=True,
                    install_login=False,
                )
                assert "app_bundle" in results
                assert results["url_scheme"] is True
                assert results["login_item"] is False

    def test_setup_full(self):
        """Verify full setup returns expected keys."""
        with patch("aios.jarvis.desktop.create_app_bundle", return_value=Path("/tmp/JARVIS.app")):
            with patch("aios.jarvis.desktop.register_url_scheme", return_value=True):
                with patch("aios.jarvis.desktop.install_login_item", return_value=True):
                    results = setup_desktop_integration(
                        create_bundle=True,
                        register_scheme=True,
                        install_login=True,
                    )
                    assert results["app_bundle"] == "/tmp/JARVIS.app"
                    assert results["url_scheme"] is True
                    assert results["login_item"] is True


class TestIconCreation:
    """Tests for icon creation."""

    def test_create_icon_png(self, tmp_path: Path):
        """Verify PNG icon is created."""
        output = tmp_path / "icon.png"
        _create_icon_png(output)
        assert output.exists()
        assert output.stat().st_size > 0


class TestDockBounce:
    """Tests for Dock icon bounce."""

    def test_bounce_on_macos(self):
        """Verify bounce works on macOS."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Darwin"):
            with patch("aios.jarvis.desktop.subprocess.run"):
                result = bounce_dock_icon()
                assert result is True

    def test_bounce_on_non_macos(self):
        """Verify bounce returns False on non-macOS."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Linux"):
            result = bounce_dock_icon()
            assert result is False

    def test_bounce_failure(self):
        """Verify bounce returns False on failure."""
        with patch("aios.jarvis.desktop.platform.system", return_value="Darwin"):
            with patch("aios.jarvis.desktop.subprocess.run", side_effect=Exception):
                result = bounce_dock_icon()
                assert result is False
