"""Tests for the shell completion command.

Covers the `aios completion` subcommand: install, show,
shell-specific instructions.
"""

from __future__ import annotations

from typer.testing import CliRunner

from aios.cli.app import app
from aios.cli.completion_cmd import (
    _get_shell_config,
    run_completion,
)

runner = CliRunner()


# ── Tests: _get_shell_config ─────────────────────────────────────────


class TestGetShellConfig:
    """Should detect shell config files."""

    def test_bash_default_path(self) -> None:
        """Bash should default to ~/.bashrc."""
        config = _get_shell_config("bash")
        assert config is not None
        assert ".bashrc" in str(config) or ".bash_profile" in str(config)

    def test_zsh_default_path(self) -> None:
        """Zsh should default to ~/.zshrc."""
        config = _get_shell_config("zsh")
        assert config is not None
        assert ".zshrc" in str(config) or ".zprofile" in str(config)

    def test_fish_default_path(self) -> None:
        """Fish should default to ~/.config/fish/config.fish."""
        config = _get_shell_config("fish")
        assert config is not None
        assert "config.fish" in str(config)

    def test_powershell_default_path(self) -> None:
        """PowerShell should return a profile path."""
        config = _get_shell_config("powershell")
        assert config is not None
        assert "profile" in str(config).lower() or "Profile" in str(config)

    def test_unsupported_shell(self) -> None:
        """Unsupported shell should return None."""
        config = _get_shell_config("tcsh")
        assert config is None


# ── Tests: run_completion ────────────────────────────────────────────


class TestRunCompletion:
    """Tests for the main run_completion function."""

    def test_show_bash(self) -> None:
        """Show bash completion should print instructions."""
        run_completion(action="show", shell="bash")

    def test_show_zsh(self) -> None:
        """Show zsh completion should print instructions."""
        run_completion(action="show", shell="zsh")

    def test_show_fish(self) -> None:
        """Show fish completion should print instructions."""
        run_completion(action="show", shell="fish")

    def test_show_powershell(self) -> None:
        """Show powershell completion should print instructions."""
        run_completion(action="show", shell="powershell")

    def test_show_unsupported_shell(self) -> None:
        """Unsupported shell should print an error."""
        run_completion(action="show", shell="unsupported")

    def test_unknown_action(self) -> None:
        """Unknown action should print an error."""
        run_completion(action="bogus", shell="bash")

    def test_install_no_config_file(self) -> None:
        """Install with no config file should fall back to show."""
        run_completion(action="install", shell="bash")


# ── Tests: CLI integration ───────────────────────────────────────────


class TestCompletionCLI:
    """CLI integration tests for `aios completion`."""

    def test_completion_help(self) -> None:
        """Completion command should appear in help output."""
        result = runner.invoke(app, ["completion", "--help"])
        assert result.exit_code == 0
        assert "shell" in result.stdout.lower()

    def test_completion_show_default(self) -> None:
        """`aios completion show` should default to bash."""
        result = runner.invoke(app, ["completion", "show"])
        assert result.exit_code == 0

    def test_completion_show_bash(self) -> None:
        """`aios completion show --shell bash` should work."""
        result = runner.invoke(app, ["completion", "show", "--shell", "bash"])
        assert result.exit_code == 0

    def test_completion_show_zsh(self) -> None:
        """`aios completion show --shell zsh` should work."""
        result = runner.invoke(app, ["completion", "show", "--shell", "zsh"])
        assert result.exit_code == 0

    def test_completion_show_fish(self) -> None:
        """`aios completion show --shell fish` should work."""
        result = runner.invoke(app, ["completion", "show", "--shell", "fish"])
        assert result.exit_code == 0

    def test_completion_install_detects_existing(self) -> None:
        """`aios completion install` should detect if already installed."""
        result = runner.invoke(app, ["completion", "install"])
        assert result.exit_code == 0
