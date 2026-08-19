"""Tests for the AIOS CLI application."""

from __future__ import annotations

from typing import Any

from typer.testing import CliRunner

from aios.cli.app import app

runner = CliRunner()


class TestCLIVersion:
    """Tests for the --version flag."""

    def test_version_flag(self) -> None:
        """--version should print the version and exit."""
        result = runner.invoke(app, ["--version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.stdout

    def test_version_short(self) -> None:
        """-V should print the version and exit."""
        result = runner.invoke(app, ["-V"])
        assert result.exit_code == 0
        assert "0.1.0" in result.stdout


class TestCLIHelp:
    """Tests for --help."""

    def test_help_flag(self) -> None:
        """--help should display help text."""
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "AIOS" in result.stdout

    def test_no_args_shows_banner(self) -> None:
        """Running without args should show the banner."""
        result = runner.invoke(app)
        assert result.exit_code == 0
        assert "AIOS" in result.stdout


class TestInitCommand:
    """Tests for `aios init`."""

    def test_init_default(self, tmp_path: Any) -> None:
        """Init with default project name should create .aios.yaml."""
        result = runner.invoke(app, ["init", "test-project", "--dir", str(tmp_path)])
        assert result.exit_code == 0
        assert "Initialized" in result.stdout
        assert (tmp_path / ".aios.yaml").exists()

    def test_init_twice_shows_warning(self, tmp_path: Any) -> None:
        """Running init twice should show a warning."""
        runner.invoke(app, ["init", "test", "--dir", str(tmp_path)])
        result = runner.invoke(app, ["init", "test", "--dir", str(tmp_path)])
        assert "already initialized" in result.stdout.lower() or "already" in result.stdout.lower()

    def test_init_creates_directory(self, tmp_path: Any) -> None:
        """Init with a non-existent dir should create it and set up project."""
        new_dir = tmp_path / "brand-new"
        result = runner.invoke(app, ["init", "fresh-project", "--dir", str(new_dir)])
        assert result.exit_code == 0
        assert "Initialized" in result.stdout
        assert new_dir.exists()
        assert (new_dir / ".aios.yaml").exists()
        assert (new_dir / ".aios" / "plugins").exists()
        assert (new_dir / ".aios" / "data").exists()


class TestConfigCommand:
    """Tests for `aios config`."""

    def test_config_no_args(self) -> None:
        """Config without args should show summary."""
        result = runner.invoke(app, ["config"])
        assert result.exit_code == 0

    def test_config_show_all(self) -> None:
        """Config --all should show all values."""
        result = runner.invoke(app, ["config", "--all"])
        assert result.exit_code == 0


class TestPluginCommand:
    """Tests for `aios plugin`."""

    def test_plugin_list(self) -> None:
        """Plugin list should show plugins (likely empty)."""
        result = runner.invoke(app, ["plugin", "list"])
        assert result.exit_code == 0

    def test_plugin_list_alias(self) -> None:
        """Plugin ls should work as alias for list."""
        result = runner.invoke(app, ["plugin", "ls"])
        assert result.exit_code == 0

    def test_plugin_unknown_action(self) -> None:
        """Plugin with unknown action should show error."""
        result = runner.invoke(app, ["plugin", "bogus"])
        assert result.exit_code == 0
        assert "Unknown" in result.stdout or "error" in result.stdout.lower()

    def test_plugin_list_no_plugins(self) -> None:
        """Plugin list with no plugins should show appropriate message."""
        result = runner.invoke(app, ["plugin", "list"])
        assert "No" in result.stdout or "plugins" in result.stdout.lower()

    def test_plugin_install_no_id(self) -> None:
        """Plugin install without plugin-id should show usage."""
        result = runner.invoke(app, ["plugin", "install"])
        assert result.exit_code == 0

    def test_plugin_install_with_id(self) -> None:
        """Plugin install with a plugin-id should show install message."""
        result = runner.invoke(app, ["plugin", "install", "my-plugin"])
        assert result.exit_code == 0
        assert "Installing" in result.stdout

    def test_plugin_install_with_source(self) -> None:
        """Plugin install with --source should show source path."""
        result = runner.invoke(app, ["plugin", "install", "my-plugin", "--source", "/custom/path"])
        assert result.exit_code == 0

    def test_plugin_remove_no_id(self) -> None:
        """Plugin remove without plugin-id should show usage."""
        result = runner.invoke(app, ["plugin", "remove"])
        assert result.exit_code == 0

    def test_plugin_remove_with_id(self) -> None:
        """Plugin remove with a plugin-id should show removal message."""
        result = runner.invoke(app, ["plugin", "remove", "old-plugin"])
        assert result.exit_code == 0
        assert "Removing" in result.stdout

    def test_plugin_enable_not_found(self) -> None:
        """Plugin enable for non-existent plugin should show not found."""
        result = runner.invoke(app, ["plugin", "enable", "ghost-plugin"])
        assert result.exit_code == 0
        assert "not found" in result.stdout.lower() or "not found" in result.stdout.lower()

    def test_plugin_enable_no_id(self) -> None:
        """Plugin enable without plugin-id should show usage."""
        result = runner.invoke(app, ["plugin", "enable"])
        assert result.exit_code == 0

    def test_plugin_disable_not_found(self) -> None:
        """Plugin disable for non-existent plugin should show not found."""
        result = runner.invoke(app, ["plugin", "disable", "ghost-plugin"])
        assert result.exit_code == 0
        assert "not found" in result.stdout.lower()

    def test_plugin_disable_no_id(self) -> None:
        """Plugin disable without plugin-id should show usage."""
        result = runner.invoke(app, ["plugin", "disable"])
        assert result.exit_code == 0


class TestRunCommand:
    """Tests for `aios run`."""

    def test_run_daemon(self) -> None:
        """Run daemon should show appropriate message."""
        result = runner.invoke(app, ["run"])
        assert result.exit_code == 0

    def test_run_foreground(self) -> None:
        """Run --foreground should start daemon in foreground mode."""
        result = runner.invoke(app, ["run", "--foreground"], timeout=2)
        assert result.exit_code == 0 or result.exit_code == 1

    def test_run_command_exec(self) -> None:
        """Run with a command argument should execute it."""
        result = runner.invoke(app, ["run", "deploy"])
        assert result.exit_code == 0
        assert "deploy" in result.stdout or "Executing" in result.stdout

    def test_run_repl_exit(self) -> None:
        """Run --repl should start REPL; sending 'exit' should stop it."""
        result = runner.invoke(app, ["run", "--repl"], input="exit\n")
        assert result.exit_code == 0
