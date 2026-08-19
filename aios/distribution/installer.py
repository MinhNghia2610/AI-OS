"""Installer — AIOS system installation and project initialization.

Updated to include the Rust desktop shell (AIOS Desktop Environment)
alongside the core Python platform.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class InstallConfig:
    """Configuration for AIOS installation."""

    install_dir: str = "~/.aios"
    create_symlink: bool = True
    install_completions: bool = True
    init_shell_rc: bool = True
    create_dirs: bool = True
    components: list[str] = field(default_factory=lambda: ["all"])
    project_dir: str = "."
    install_desktop_shell: bool = True
    desktop_shell_source: str = ""  # Path to prebuilt desktop binary
    desktop_socket_path: str = "/tmp/aios-desktop.sock"


class Installer:
    """Handles AIOS installation, initialization, and project setup."""

    REQUIRED_DIRS = [
        "plugins",
        "memory",
        "config",
        "logs",
        "projects",
    ]

    DESKTOP_DIRS = [
        "desktop/themes",
        "desktop/icons",
        "desktop/fonts",
        "desktop/wallpapers",
    ]

    def __init__(self, config: InstallConfig | None = None) -> None:
        self._config = config or InstallConfig()

    # --- Installation ---

    def install(self) -> dict[str, Any]:
        """Run the full AIOS installation."""
        results: dict[str, Any] = {"success": True, "steps": []}

        if self._config.create_dirs:
            result = self._create_directories()
            results["steps"].append(result)

        if self._config.create_symlink:
            result = self._create_symlink()
            results["steps"].append(result)

        if self._config.install_completions:
            result = self._install_completions()
            results["steps"].append(result)

        if self._config.init_shell_rc:
            result = self._init_shell_rc()
            results["steps"].append(result)

        if self._config.install_desktop_shell:
            result = self._install_desktop_shell()
            results["steps"].append(result)

        results["success"] = all(step.get("success", False) for step in results["steps"])
        return results

    def _create_directories(self) -> dict[str, Any]:
        """Create the AIOS directory structure."""
        install_path = Path(self._config.install_dir).expanduser().resolve()
        created = []
        errors = []

        for dir_name in self.REQUIRED_DIRS:
            dir_path = install_path / dir_name
            try:
                dir_path.mkdir(parents=True, exist_ok=True)
                created.append(str(dir_path))
            except OSError as e:
                errors.append(f"Failed to create {dir_path}: {e}")

        # Create desktop directories
        for dir_name in self.DESKTOP_DIRS:
            dir_path = install_path / dir_name
            try:
                dir_path.mkdir(parents=True, exist_ok=True)
                created.append(str(dir_path))
            except OSError as e:
                errors.append(f"Failed to create {dir_path}: {e}")

        return {
            "step": "create_directories",
            "success": len(errors) == 0,
            "install_path": str(install_path),
            "created": created,
            "errors": errors,
        }

    def _install_desktop_shell(self) -> dict[str, Any]:
        """Install the Rust desktop shell binary and configuration."""
        bin_dir = Path("~/.local/bin").expanduser().resolve()
        bin_dir.mkdir(parents=True, exist_ok=True)

        desktop_bin = bin_dir / "aios-desktop"

        # If a prebuilt binary source is provided, copy it
        if self._config.desktop_shell_source:
            src = Path(self._config.desktop_shell_source)
            if src.exists():
                shutil.copy2(str(src), str(desktop_bin))
                os.chmod(str(desktop_bin), 0o755)
                return {
                    "step": "install_desktop_shell",
                    "success": True,
                    "binary": str(desktop_bin),
                    "source": str(src),
                }

        # If no prebuilt binary, try building from source
        desktop_src = Path(__file__).parent.parent.parent / "desktop"
        if desktop_src.exists() and (desktop_src / "Cargo.toml").exists():
            try:
                result = subprocess.run(
                    ["cargo", "build", "--release"],
                    cwd=str(desktop_src),
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if result.returncode == 0:
                    built_bin = desktop_src / "target" / "release" / "aios-desktop"
                    if built_bin.exists():
                        shutil.copy2(str(built_bin), str(desktop_bin))
                        os.chmod(str(desktop_bin), 0o755)
                        return {
                            "step": "install_desktop_shell",
                            "success": True,
                            "binary": str(desktop_bin),
                            "built": True,
                        }
                return {
                    "step": "install_desktop_shell",
                    "success": False,
                    "error": f"Build failed: {result.stderr[-500:]}",
                }
            except (subprocess.TimeoutExpired, FileNotFoundError) as e:
                return {
                    "step": "install_desktop_shell",
                    "success": False,
                    "error": str(e),
                }

        return {
            "step": "install_desktop_shell",
            "success": False,
            "error": "No desktop shell source or binary found",
        }

    def _create_symlink(self) -> dict[str, Any]:
        """Create a symlink to the AIOS CLI."""
        try:
            subprocess.run(
                [sys.executable, "-m", "aios", "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            symlink_path = Path("~/.local/bin/aios").expanduser().resolve()
            symlink_path.parent.mkdir(parents=True, exist_ok=True)

            if symlink_path.exists():
                symlink_path.unlink()

            script_path = shutil.which("aios")
            if script_path:
                os.symlink(script_path, str(symlink_path))
                return {
                    "step": "create_symlink",
                    "success": True,
                    "path": str(symlink_path),
                }

            return {
                "step": "create_symlink",
                "success": False,
                "error": "AIOS script not found in PATH",
            }
        except Exception as e:
            return {
                "step": "create_symlink",
                "success": False,
                "error": str(e),
            }

    def _install_completions(self) -> dict[str, Any]:
        """Install shell completion scripts."""
        completions_dir = Path("~/.aios/completions").expanduser().resolve()
        completions_dir.mkdir(parents=True, exist_ok=True)

        shells = {
            "bash": "aios.completion.bash",
            "zsh": "aios.completion.zsh",
            "fish": "aios.completion.fish",
        }

        installed = []
        for shell, filename in shells.items():
            filepath = completions_dir / filename
            try:
                filepath.touch(exist_ok=True)
                installed.append(str(filepath))
            except OSError:
                pass

        return {
            "step": "install_completions",
            "success": len(installed) > 0,
            "installed": installed,
        }

    def _init_shell_rc(self) -> dict[str, Any]:
        """Add AIOS to shell rc files."""
        rc_files = {
            "bash": Path("~/.bashrc").expanduser(),
            "zsh": Path("~/.zshrc").expanduser(),
        }

        source_line = (
            "\n# AIOS - Artificial Intelligence"
            'Operating System\nexport PATH="$PATH:$HOME/.local/bin"\n'
        )

        modified = []
        for shell, rc_path in rc_files.items():
            if rc_path.exists():
                content = rc_path.read_text()
                if "# AIOS" not in content:
                    try:
                        with open(rc_path, "a") as f:
                            f.write(source_line)
                        modified.append(str(rc_path))
                    except OSError:
                        pass

        return {
            "step": "init_shell_rc",
            "success": True,
            "modified": modified,
        }

    # --- Project Initialization ---

    def init_project(self, project_name: str = "default") -> dict[str, Any]:
        """Initialize an AIOS project in the current directory."""
        project_path = Path(self._config.project_dir).resolve()
        aios_dir = project_path / ".aios"

        try:
            aios_dir.mkdir(exist_ok=True)
            (aios_dir / "memory").mkdir(exist_ok=True)
            (aios_dir / "plugins").mkdir(exist_ok=True)
            (aios_dir / "desktop").mkdir(exist_ok=True)
            (aios_dir / "desktop" / "themes").mkdir(exist_ok=True)
            (aios_dir / "desktop" / "wallpapers").mkdir(exist_ok=True)

            config_path = aios_dir / "config.yaml"
            if not config_path.exists():
                config_path.write_text(
                    f"""# AIOS Project Configuration
project_name: {project_name}
version: "0.1.0"

logging:
  level: info
  json_format: true

memory:
  enabled: true
  session:
    capacity: 500
    default_ttl_seconds: 3600

workflow:
  enabled: true
  max_concurrent_tasks: 5

events:
  enabled: true
  max_history: 10000

desktop:
  enabled: true
  compositor:
    target_frame_rate: 120
  theme:
    mode: dark
    primary_color: "#00f0ff"
  ai_overlay_enabled: true
  voice_enabled: true
"""
                )

            gitignore_path = project_path / ".gitignore"
            if not gitignore_path.exists():
                gitignore_path.write_text(
                    """# AIOS
.aios/memory/*
.aios/logs/*
!**/.gitkeep

# Desktop
desktop/target/
desktop/Cargo.lock

# Python
__pycache__/
*.py[cod]
*.egg-info/
dist/
build/
.venv/
venv/
"""
                )

            return {
                "success": True,
                "project_name": project_name,
                "project_path": str(project_path),
                "aios_dir": str(aios_dir),
                "config": str(config_path),
            }

        except OSError as e:
            return {"success": False, "error": str(e)}

    def verify_installation(self) -> dict[str, Any]:
        """Verify that AIOS is properly installed."""
        checks = {
            "python_version": sys.version >= "3.12",
            "aios_importable": self._check_import(),
            "aios_cli_available": shutil.which("aios") is not None,
            "directories_exist": self._check_directories(),
            "desktop_binary": self._check_desktop_binary(),
        }

        return {
            "success": all(checks.values()),
            "checks": checks,
        }

    def _check_import(self) -> bool:
        try:
            import aios as _aios_check  # noqa: F401

            return True
        except ImportError:
            return False

    def _check_directories(self) -> bool:
        install_path = Path(self._config.install_dir).expanduser().resolve()
        return all((install_path / d).exists() for d in self.REQUIRED_DIRS)

    def _check_desktop_binary(self) -> bool:
        desktop_bin = Path("~/.local/bin/aios-desktop").expanduser().resolve()
        return desktop_bin.exists()
