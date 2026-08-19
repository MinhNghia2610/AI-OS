"""Tests for OEM Configuration Profiles."""

from __future__ import annotations

import pytest

from aios.distribution.hardware import HardwareProber
from aios.distribution.oem import (
    BUILTIN_PROFILES,
    OEMProfile,
    OEMProfileManager,
    OEMVendor,
)


class TestOEMProfile:
    """Tests for OEMProfile."""

    def test_create_profile(self) -> None:
        profile = OEMProfile(description="Test profile")
        assert profile.vendor == OEMVendor.GENERIC
        assert profile.description == "Test profile"
        assert profile.version == "1.0"

    def test_get_config_yaml(self) -> None:
        profile = OEMProfile(description="Test")
        yaml_str = profile.get_config_yaml()
        assert "AIOS Configuration" in yaml_str
        assert "generic" in yaml_str

    def test_to_dict(self) -> None:
        profile = OEMProfile(description="Test")
        data = profile.to_dict()
        assert data["vendor"] == "generic"
        assert data["description"] == "Test"

    def test_matches_hardware(self) -> None:
        prober = HardwareProber()
        hw = prober.probe()

        # Generic profile should match any hardware
        profile = OEMProfile(min_ram_gb=0.0, min_storage_gb=0.0)
        assert profile.matches_hardware(hw) is True

        # Profile requiring more RAM than available should not match
        profile_high = OEMProfile(min_ram_gb=999999.0)
        assert profile_high.matches_hardware(hw) is False


class TestBuiltinProfiles:
    """Tests for built-in OEM profiles."""

    def test_profiles_exist(self) -> None:
        assert len(BUILTIN_PROFILES) >= 5  # At least 5 built-in profiles

    def test_generic_desktop(self) -> None:
        profile = BUILTIN_PROFILES.get("generic-desktop")
        assert profile is not None
        assert profile.vendor == OEMVendor.GENERIC

    def test_macbook_pro(self) -> None:
        profile = BUILTIN_PROFILES.get("macbook-pro-m1")
        assert profile is not None
        assert profile.vendor == OEMVendor.APPLE
        assert profile.display.refresh_rate == 120

    def test_raspberry_pi(self) -> None:
        profile = BUILTIN_PROFILES.get("raspberry-pi-5")
        assert profile is not None
        assert profile.vendor == OEMVendor.RASPBERRY_PI
        assert profile.power.performance_profile == "powersave"


class TestOEMProfileManager:
    """Tests for OEMProfileManager."""

    @pytest.fixture
    def manager(self) -> OEMProfileManager:
        return OEMProfileManager(profiles_dir="/tmp/_test_aios_oem")

    def test_list_profiles(self, manager: OEMProfileManager) -> None:
        profiles = manager.list_profiles()
        assert len(profiles) >= len(BUILTIN_PROFILES)

    def test_get_profile(self, manager: OEMProfileManager) -> None:
        profile = manager.get_profile("generic-desktop")
        assert profile is not None
        assert profile.vendor == OEMVendor.GENERIC

    def test_get_nonexistent_profile(self, manager: OEMProfileManager) -> None:
        assert manager.get_profile("nonexistent") is None

    def test_add_custom_profile(self, manager: OEMProfileManager) -> None:
        profile = OEMProfile(description="Custom")
        added = manager.add_profile("custom-profile", profile)
        assert added is profile
        assert manager.get_profile("custom-profile") is profile

    def test_cannot_override_builtin(self, manager: OEMProfileManager) -> None:
        profile = OEMProfile(description="Override attempt")
        with pytest.raises(ValueError, match="Cannot override"):
            manager.add_profile("generic-desktop", profile)

    def test_remove_custom_profile(self, manager: OEMProfileManager) -> None:
        manager.add_profile("custom-remove", OEMProfile(description="To remove"))
        assert manager.remove_profile("custom-remove") is True

    def test_cannot_remove_builtin(self, manager: OEMProfileManager) -> None:
        assert manager.remove_profile("generic-desktop") is False

    def test_detect_profile(self, manager: OEMProfileManager) -> None:
        prober = HardwareProber()
        hw = prober.probe()
        result = manager.detect_profile(hw)
        assert result is not None
        pid, profile = result
        assert isinstance(pid, str)
        assert isinstance(profile, OEMProfile)

    def test_suggest_profiles(self, manager: OEMProfileManager) -> None:
        prober = HardwareProber()
        hw = prober.probe()
        suggestions = manager.suggest_profiles(hw)
        assert len(suggestions) >= 1

    def test_generate_config(self, manager: OEMProfileManager) -> None:
        config_yaml = manager.generate_config("generic-desktop")
        assert "AIOS Configuration" in config_yaml
        assert "generic" in config_yaml

    def test_export_profile(self, manager: OEMProfileManager) -> None:
        data = manager.export_profile("generic-desktop")
        assert data["vendor"] == "generic"
        assert data["profile_id"] == "generic-desktop"

    def test_get_stats(self, manager: OEMProfileManager) -> None:
        stats = manager.get_stats()
        assert stats["total_profiles"] >= len(BUILTIN_PROFILES)
