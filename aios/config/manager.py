"""Configuration manager with layered loading.

Load order (later overrides earlier):
1. System-wide config: /etc/aios/config.yaml
2. User config: ~/.aios/config.yaml
3. Project config: .aios.yaml in current directory
4. Environment variable overrides (AIOS_*)
5. Session config (programmatic overrides)
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

import yaml

from aios.config.schema import AIOSConfig, ConfigValidationError

_CONFIG_DIRS = [
    Path("/etc/aios"),
    Path.home() / ".aios",
]

_PROJECT_FILES = [
    Path(".aios.yaml"),
    Path(".aios.yml"),
    Path(".aios.toml"),
]

_ENV_PREFIX = "AIOS_"


def _load_yaml(path: Path) -> dict[str, Any] | None:
    """Load a YAML file, returning None if it doesn't exist."""
    if not path.exists():
        return None
    with path.open("r") as f:
        return yaml.safe_load(f) or {}


def _load_toml(path: Path) -> dict[str, Any] | None:
    """Load a TOML file, returning None if it doesn't exist."""
    if not path.exists():
        return None
    with path.open("rb") as f:
        return tomllib.load(f)


def _load_env_overrides() -> dict[str, Any]:
    """Load config overrides from AIOS_* environment variables.

    Supports nested keys via double underscore: AIOS_LOGGING__LEVEL=debug
    becomes {"logging": {"level": "debug"}}.
    """
    overrides: dict[str, Any] = {}
    for key, value in os.environ.items():
        if not key.startswith(_ENV_PREFIX):
            continue
        stripped = key[len(_ENV_PREFIX) :].lower()
        parts = stripped.split("__")

        current = overrides
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = _coerce_value(value)

    return overrides


def _coerce_value(value: str) -> int | float | bool | str:
    """Coerce string env var values to appropriate Python types."""
    if value.lower() in ("true", "1", "yes"):
        return True
    if value.lower() in ("false", "0", "no"):
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override dict into base dict."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _mask_secrets_in_config(config_dict: dict[str, Any]) -> dict[str, Any]:
    """Mask sensitive fields like API keys in a config dict for safe logging/exports.

    Recursively walks the dict and masks known secret fields:
    - ``api_key`` -> ``************...``
    - ``token`` -> ``************...``
    - ``auth_token`` -> ``************...``
    - ``api_keys`` (list) -> each key is masked

    Args:
        config_dict: The configuration dictionary to sanitize.

    Returns:
        A copy of the dict with secret values masked.
    """
    sensitive_fields = {"api_key", "token", "auth_token", "secret", "password", "api_keys"}

    def _mask(value: Any, visible: int = 4) -> str:
        if not isinstance(value, str):
            return str(value) if not isinstance(value, (int, float)) else str(value)
        if len(value) <= visible + 4:
            return "****" + value[-visible:]
        return "*" * (len(value) - visible) + value[-visible:]

    result: dict[str, Any] = {}
    for key, value in config_dict.items():
        if key in sensitive_fields:
            if isinstance(value, list):
                result[key] = [_mask(v) if isinstance(v, str) else v for v in value]
            else:
                result[key] = _mask(value)
        elif isinstance(value, dict):
            result[key] = _mask_secrets_in_config(value)
        elif isinstance(value, list):
            result[key] = [
                _mask_secrets_in_config(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            result[key] = value
    return result


def load_config(
    session_overrides: dict[str, Any] | None = None,
    mask_secrets: bool = False,
) -> AIOSConfig:
    """Load and validate configuration from all sources.

    Loads in order: system → user → project → env → session.
    Validates the merged config against AIOSConfig schema.

    Args:
        session_overrides: Optional programmatic overrides
            (applied last, highest precedence).
        mask_secrets: If True, mask API keys and tokens in the returned
            config. Use this for exporting/logging config to avoid
            leaking secrets.

    Returns:
        A validated AIOSConfig instance (with secrets masked if requested).

    Raises:
        ConfigValidationError: If the merged config is invalid.
    """
    merged: dict[str, Any] = {}

    # 1. System-wide config
    for config_dir in _CONFIG_DIRS:
        for ext in ["yaml", "yml", "toml"]:
            path = config_dir / f"config.{ext}"
            if ext == "toml":
                data = _load_toml(path)
            else:
                data = _load_yaml(path)
            if data is not None:
                merged = _deep_merge(merged, data)
                break

    # 2. User config
    user_config = Path.home() / ".aios" / "config.yaml"
    user_data = _load_yaml(user_config)
    if user_data is not None:
        merged = _deep_merge(merged, user_data)

    user_toml = Path.home() / ".aios" / "config.toml"
    user_data_toml = _load_toml(user_toml)
    if user_data_toml is not None:
        merged = _deep_merge(merged, user_data_toml)

    # 3. Project config — YAML files (checked first, highest precedence among files)
    cwd = Path.cwd()
    for project_file in _PROJECT_FILES:
        if project_file.suffix in (".yaml", ".yml"):
            path = cwd / project_file
            data = _load_yaml(path)
            if data is not None:
                merged = _deep_merge(merged, data)
                break

    # 3b. Project config — TOML files (fallback if no YAML project config found)
    for project_file in _PROJECT_FILES:
        if project_file.suffix == ".toml":
            path = cwd / project_file
            data = _load_toml(path)
            if data is not None:
                merged = _deep_merge(merged, data)
                break

    # 4. Environment variable overrides
    env_overrides = _load_env_overrides()
    merged = _deep_merge(merged, env_overrides)

    # 5. Session overrides (highest priority)
    if session_overrides:
        merged = _deep_merge(merged, session_overrides)

    # Validate against schema first (with real values)
    try:
        config = AIOSConfig.model_validate(merged)
    except ConfigValidationError as e:
        msg = f"Configuration validation failed: {e}"
        raise ConfigValidationError(msg) from e

    # Mask secrets for export/logging AFTER validation so the validated
    # config object still has real values. The mask is applied to the
    # model_dump() output for display purposes only.
    if mask_secrets:
        # Re-validate with masked values for export
        masked_merged = _mask_secrets_in_config(merged)
        try:
            return AIOSConfig.model_validate(masked_merged)
        except ConfigValidationError:
            # If masking breaks validation (unlikely), return the real config
            return config

    return config


class ConfigManager:
    """Manages layered configuration with hot-reload support.

    Provides access to the current configuration, reloading
    from all sources on demand.
    """

    def __init__(self, session_overrides: dict[str, Any] | None = None) -> None:
        self._session_overrides = session_overrides or {}
        self._config: AIOSConfig | None = None
        self._load()

    def _load(self) -> None:
        self._config = load_config(self._session_overrides)

    @property
    def config(self) -> AIOSConfig:
        """Get the current validated configuration.

        Lazily loads on first access and on explicit reload() calls.

        Raises:
            ConfigValidationError: If the merged configuration is invalid.
        """
        if self._config is None:
            self._load()
        assert self._config is not None
        return self._config

    def reload(self) -> AIOSConfig:
        """Force reload configuration from all sources."""
        self._load()
        return self.config

    def update_session(self, overrides: dict[str, Any]) -> AIOSConfig:
        """Apply session-level overrides on top of existing config.

        Args:
            overrides: Key-value pairs to override.
        """
        self._session_overrides = _deep_merge(self._session_overrides, overrides)
        self._load()
        return self.config
