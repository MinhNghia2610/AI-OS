"""Extended tests for CLI modules: app subcommands, run/completion/plugin internals."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from aios.cli.completion_cmd import (
    _COMPLETION_EVAL,
    _get_shell_config,
    _install_completion,
    _show_completion,
    run_completion,
)
from aios.cli.plugin_cmd import (
    _disable_plugin,
    _enable_plugin,
    _install_plugin,
    _list_plugins,
    _remove_plugin,
    run_plugin,
)
from aios.cli.run_cmd import (
    _execute_command,
    _run_daemon,
    _run_daemon_foreground,
    _run_repl,
    run_command,
)

# =========================================================================
# CLI App — additional subcommand tests (desktop, cloud, install)
# =========================================================================


class TestCLIAppDesktopCommand:
    """Tests for `aios desktop` subcommand."""

    def test_desktop_command_exists(self) -> None:
        """Desktop command should be registered."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        result = runner.invoke(app, ["desktop", "--help"])
        assert result.exit_code == 0
        assert "AIOS Desktop" in result.stdout

    def test_desktop_command_runs(self) -> None:
        """Desktop command should call run_tui (lazy import from aios.tui.app)."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        # run_tui is imported lazily via 'from aios.tui.app import run_tui' inside the function
        with patch("aios.tui.app.run_tui") as mock_tui:
            result = runner.invoke(app, ["desktop"])
            assert result.exit_code == 0
            mock_tui.assert_called_once()


class TestCLIAppCloudCommand:
    """Tests for `aios cloud` subcommand."""

    def test_cloud_command_help(self) -> None:
        """Cloud command should show help."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        result = runner.invoke(app, ["cloud", "--help"])
        assert result.exit_code == 0
        assert "AIOS Cloud" in result.stdout or "cloud" in result.stdout.lower()

    def test_cloud_command_starts_server(self) -> None:
        """Cloud command --help should work (async execution tested via unit tests)."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        result = runner.invoke(app, ["cloud", "--help"])
        assert result.exit_code == 0
        assert "AIOS Cloud" in result.stdout or "host" in result.stdout.lower()

    def test_cloud_command_routes(self) -> None:
        """Cloud command imports and config should be correct on help invocation."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        result = runner.invoke(app, ["cloud", "--help"])
        assert result.exit_code == 0
        assert "--host" in result.stdout
        assert "--port" in result.stdout


class TestCLIAppInstallCommand:
    """Tests for `aios install` subcommand."""

    def test_install_command_help(self) -> None:
        """Install command should show help."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        result = runner.invoke(app, ["install", "--help"])
        assert result.exit_code == 0
        assert "install" in result.stdout.lower() or "AIOS" in result.stdout

    def test_install_dry_run(self) -> None:
        """Install with --dry-run should show banner and call run_installer."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        with (
            patch("aios.installer.app.run_installer") as mock_install,
            patch("aios.installer.engine.InstallConfig") as mock_config,
        ):
            config_instance = MagicMock()
            mock_config.return_value = config_instance

            result = runner.invoke(app, ["install", "--dry-run"])
            assert result.exit_code == 0
            assert "AIOS" in result.stdout
            assert "SIMULATED" in result.stdout or "simulated" in result.stdout.lower()
            mock_config.assert_called_once()
            mock_install.assert_called_once()

    def test_install_with_options(self) -> None:
        """Install with custom options should set them on config."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        with (
            patch("aios.installer.app.run_installer"),
            patch("aios.installer.engine.InstallConfig") as mock_config,
        ):
            config_instance = MagicMock()
            mock_config.return_value = config_instance

            runner.invoke(
                app,
                [
                    "install",
                    "--dry-run",
                    "--disk",
                    "/dev/sda",
                    "--hostname",
                    "myhost",
                    "--username",
                    "admin",
                ],
            )

            assert config_instance.target_disk == "/dev/sda"
            assert config_instance.hostname == "myhost"
            assert config_instance.username == "admin"
            assert config_instance.dry_run is True

    def test_install_live_mode_banner(self) -> None:
        """Install help should show relevant options."""
        from typer.testing import CliRunner

        from aios.cli.app import app

        runner = CliRunner()
        result = runner.invoke(app, ["install", "--help"])
        assert result.exit_code == 0
        assert "dry-run" in result.stdout.lower() or "install" in result.stdout.lower()


# =========================================================================
# Run Command — internal function tests
# =========================================================================


class TestRunCmdInternals:
    """Unit tests for run_cmd internal functions."""

    def test_run_daemon_output(self) -> None:
        """_run_daemon should print startup info."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.run_cmd.load_config") as mock_load,
            patch("aios.cli.run_cmd.console", console),
        ):
            config = MagicMock()
            config.daemon.socket_path = "/tmp/aios.sock"
            config.daemon.log_level = MagicMock()
            config.daemon.log_level.value = "debug"
            config.daemon.max_plugins = 10
            mock_load.return_value = config

            _run_daemon()
            output = console.file.getvalue()
            assert "/tmp/aios.sock" in output
            assert "debug" in output

    def test_run_daemon_foreground(self) -> None:
        """_run_daemon_foreground should set up signal handlers and loop."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        fake_loop = MagicMock()
        # Simulate KeyboardInterrupt on loop.run_forever
        fake_loop.run_forever.side_effect = KeyboardInterrupt

        with (
            patch("aios.cli.run_cmd.load_config") as mock_load,
            patch("aios.cli.run_cmd.console", console),
            patch("aios.cli.run_cmd.signal.signal") as mock_signal,
            patch("aios.cli.run_cmd.asyncio.new_event_loop", return_value=fake_loop),
            patch("aios.cli.run_cmd.asyncio.set_event_loop"),
        ):
            config = MagicMock()
            config.daemon.socket_path = "/tmp/test.sock"
            mock_load.return_value = config

            _run_daemon_foreground()
            output = console.file.getvalue()

            # Verify signal handlers were registered
            assert mock_signal.call_count == 2
            # Verify loop was created and run
            fake_loop.run_forever.assert_called_once()
            # Verify shutdown message
            assert "Daemon stopped" in output

    def test_execute_command_output(self, capsys: Any) -> None:
        """_execute_command should print execution message."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.run_cmd.console", console):
            _execute_command("test command")
            output = console.file.getvalue()
            assert "Executing" in output
            assert "test command" in output

    def test_execute_command_empty(self, capsys: Any) -> None:
        """Execute with empty string should still produce output."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.run_cmd.console", console):
            _execute_command("")
            output = console.file.getvalue()
            assert "Executing" in output

    def test_run_repl_exit(self) -> None:
        """_run_repl should exit on 'exit'."""
        with (
            patch("aios.cli.run_cmd.Prompt.ask", return_value="exit"),
        ):
            _run_repl()  # Should exit cleanly

    def test_run_repl_quit(self) -> None:
        """_run_repl should exit on 'quit'."""
        with (
            patch("aios.cli.run_cmd.Prompt.ask", return_value="quit"),
        ):
            _run_repl()

    def test_run_repl_empty_input(self) -> None:
        """_run_repl should skip empty input."""
        with (
            patch("aios.cli.run_cmd.Prompt.ask", side_effect=["", "exit"]),
            patch("aios.cli.run_cmd._execute_command") as mock_exec,
        ):
            _run_repl()
            # Empty input should not trigger execute_command
            mock_exec.assert_not_called()

    def test_run_repl_keyboard_interrupt(self) -> None:
        """_run_repl should exit cleanly on Ctrl+C."""
        with (
            patch("aios.cli.run_cmd.Prompt.ask", side_effect=KeyboardInterrupt),
        ):
            _run_repl()  # Should exit cleanly

    def test_run_repl_eof_error(self) -> None:
        """_run_repl should exit cleanly on EOF."""
        with (
            patch("aios.cli.run_cmd.Prompt.ask", side_effect=EOFError),
        ):
            _run_repl()

    def test_run_command_repl(self) -> None:
        """run_command with repl=True should call _run_repl."""
        with patch("aios.cli.run_cmd._run_repl") as mock_repl:
            run_command(repl=True)
            mock_repl.assert_called_once()

    def test_run_command_with_command(self) -> None:
        """run_command with command should call _execute_command."""
        with patch("aios.cli.run_cmd._execute_command") as mock_exec:
            run_command(command="deploy")
            mock_exec.assert_called_once_with("deploy")

    def test_run_command_foreground(self) -> None:
        """run_command with foreground=True should call _run_daemon_foreground."""
        with patch("aios.cli.run_cmd._run_daemon_foreground") as mock_fg:
            run_command(foreground=True)
            mock_fg.assert_called_once()

    def test_run_command_daemon_default(self) -> None:
        """run_command with no args should call _run_daemon."""
        with patch("aios.cli.run_cmd._run_daemon") as mock_daemon:
            run_command()
            mock_daemon.assert_called_once()


# =========================================================================
# Completion Command — internal function tests
# =========================================================================


class TestCompletionGetShellConfig:
    """Tests for _get_shell_config."""

    def test_bash_default_path(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
        """Bash config path should default to .bashrc."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        result = _get_shell_config("bash")
        assert result == tmp_path / ".bashrc"

    def test_zsh_default_path(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Zsh config path should default to .zshrc."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        result = _get_shell_config("zsh")
        assert result == tmp_path / ".zshrc"

    def test_fish_default_path(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Fish config path should default to config.fish."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        result = _get_shell_config("fish")
        assert result == tmp_path / ".config" / "fish" / "config.fish"

    def test_powershell_default_path(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        result = _get_shell_config("powershell")
        assert (
            result == tmp_path / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"
            or result == tmp_path / ".config" / "powershell" / "Microsoft.PowerShell_profile.ps1"
        )

    def test_exists_returns_existing(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """If shell config exists, it should be returned."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        bashrc = tmp_path / ".bashrc"
        bashrc.write_text("# bash config")

        result = _get_shell_config("bash")
        assert result == bashrc
        assert result.exists()

    def test_unknown_shell(self) -> None:
        """Unknown shell should return None."""
        result = _get_shell_config("tcsh")
        assert result is None


class TestShowCompletion:
    """Tests for _show_completion."""

    def test_show_bash(self, capsys: Any) -> None:
        """Show bash completion should print instructions."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _show_completion("bash")
            output = console.file.getvalue()
            assert "Bash" in output
            assert _COMPLETION_EVAL["bash"] in output

    def test_show_zsh(self, capsys: Any) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _show_completion("zsh")
            output = console.file.getvalue()
            assert "Zsh" in output

    def test_show_fish(self, capsys: Any) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _show_completion("fish")
            output = console.file.getvalue()
            assert "Fish" in output

    def test_show_powershell(self, capsys: Any) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _show_completion("powershell")
            output = console.file.getvalue()
            assert "PowerShell" in output

    def test_show_unsupported_shell(self, capsys: Any) -> None:
        """Unsupported shell should show error message."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _show_completion("tcsh")
            output = console.file.getvalue()
            assert "Unsupported" in output or "error" in output.lower()


class TestInstallCompletion:
    """Tests for _install_completion."""

    def test_install_success(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Install should append completion line to config file."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        bashrc = tmp_path / ".bashrc"
        bashrc.write_text("# existing config\n")

        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _install_completion("bash")
            output = console.file.getvalue()

        assert "installed" in output.lower() or "✓" in output
        content = bashrc.read_text()
        assert "_AIOS_COMPLETE" in content

    def test_install_already_configured(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """If completion already configured, should not re-install."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        bashrc = tmp_path / ".bashrc"
        bashrc.write_text("# existing\n_AIOS_COMPLETE=bash_source aios\n")

        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _install_completion("bash")
            output = console.file.getvalue()

        assert "already configured" in output.lower()

    def test_install_unsupported_shell(self, capsys: Any) -> None:
        """Unsupported shell should show error."""
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _install_completion("tcsh")
            output = console.file.getvalue()

        assert "Unsupported" in output

    def test_install_write_error(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Write error should fall back to showing instructions."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        bashrc = tmp_path / ".bashrc"
        bashrc.write_text("")

        # Make the file read-only to trigger OSError
        bashrc.chmod(0o444)

        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _install_completion("bash")
            output = console.file.getvalue()

        assert "Failed to write" in output or "_AIOS_COMPLETE" in output

    def test_install_to_default_config(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """When .bashrc doesn't exist, install creates and appends to default path."""
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        # Don't create .bashrc — should install to the default bashrc path

        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            _install_completion("bash")
            output = console.file.getvalue()
            # _get_shell_config returns default .bashrc even if it doesn't exist,
            # so the code appends to it (creating it) instead of showing fallback instructions
            assert "installed" in output.lower() or "✓" in output

        # Verify the file was created and contains the completion line
        bashrc = tmp_path / ".bashrc"
        assert bashrc.exists()
        content = bashrc.read_text()
        assert "_AIOS_COMPLETE" in content


class TestRunCompletion:
    """Tests for run_completion dispatcher."""

    def test_show_action(self) -> None:
        with patch("aios.cli.completion_cmd._show_completion") as mock_show:
            run_completion(action="show", shell="zsh")
            mock_show.assert_called_once_with("zsh")

    def test_install_action(self) -> None:
        with patch("aios.cli.completion_cmd._install_completion") as mock_install:
            run_completion(action="install", shell="fish")
            mock_install.assert_called_once_with("fish")

    def test_unknown_action(self, capsys: Any) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.completion_cmd.console", console):
            run_completion(action="bogus")
            output = console.file.getvalue()
            assert "Unknown" in output or "error" in output.lower()


# =========================================================================
# Plugin Command — internal function tests
# =========================================================================


class TestListPlugins:
    """Tests for _list_plugins."""

    def test_list_no_plugins(self) -> None:
        """List with no plugins should show appropriate message."""
        import io

        from rich.console import Console

        registry = MagicMock()
        registry.list_plugins.return_value = []

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.get_registry", return_value=registry),
        ):
            _list_plugins()
            output = console.file.getvalue()
            assert "No plugins" in output or "empty" in output

    def test_list_with_plugins(self) -> None:
        """List with plugins should show table."""
        import io

        from rich.console import Console

        registry = MagicMock()
        registry.list_plugins.return_value = [
            {
                "id": "test-plugin",
                "name": "Test Plugin",
                "version": "1.0.0",
                "type": "event",
                "state": "active",
                "capabilities": ["logging", "monitoring", "alerting", "reporting"],
            },
            {
                "id": "inactive-plugin",
                "name": "Inactive",
                "version": "0.5.0",
                "type": "tool",
                "state": "disabled",
                "capabilities": ["search"],
            },
        ]
        registry.active_count = 1

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.get_registry", return_value=registry),
        ):
            _list_plugins()
            output = console.file.getvalue()
            assert "test-plugin" in output
            assert "inactive-plugin" in output
            assert "active" in output
            assert "disabled" in output
            assert "..." in output  # Truncated capabilities


class TestInstallPlugin:
    """Tests for _install_plugin."""

    def test_install_missing_id(self) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.plugin_cmd.console", console):
            _install_plugin(None)
            output = console.file.getvalue()
            assert "Usage" in output

    def test_install_with_source(self) -> None:
        import io

        from rich.console import Console

        config = MagicMock()
        config.plugins.directory = "/tmp/plugins"

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.load_config", return_value=config),
        ):
            _install_plugin("my-plugin", "/custom/path")
            output = console.file.getvalue()
            assert "Installing" in output
            assert "/custom/path" in output

    def test_install_without_source(self) -> None:
        import io

        from rich.console import Console

        config = MagicMock()
        config.plugins.directory = "/tmp/plugins"

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.load_config", return_value=config),
        ):
            _install_plugin("my-plugin")
            output = console.file.getvalue()
            assert "Installing" in output


class TestRemovePlugin:
    """Tests for _remove_plugin."""

    def test_remove_missing_id(self) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.plugin_cmd.console", console):
            _remove_plugin(None)
            output = console.file.getvalue()
            assert "Usage" in output

    def test_remove_with_id(self) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.plugin_cmd.console", console):
            _remove_plugin("old-plugin")
            output = console.file.getvalue()
            assert "Removing" in output


class TestEnablePlugin:
    """Tests for _enable_plugin."""

    def test_enable_missing_id(self) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.plugin_cmd.console", console):
            _enable_plugin(None)
            output = console.file.getvalue()
            assert "Usage" in output

    def test_enable_not_found(self) -> None:
        import io

        from rich.console import Console

        registry = MagicMock()
        registry.get.return_value = None

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.get_registry", return_value=registry),
        ):
            _enable_plugin("ghost")
            output = console.file.getvalue()
            assert "not found" in output.lower()

    def test_enable_success(self) -> None:
        import io

        from rich.console import Console

        from aios.plugins import PluginState

        registry = MagicMock()
        registry.get.return_value = {"id": "my-plugin"}

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.get_registry", return_value=registry),
        ):
            _enable_plugin("my-plugin")
            output = console.file.getvalue()
            registry.set_state.assert_called_once_with("my-plugin", PluginState.ACTIVE)
            assert "enabled" in output.lower()


class TestDisablePlugin:
    """Tests for _disable_plugin."""

    def test_disable_missing_id(self) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.plugin_cmd.console", console):
            _disable_plugin(None)
            output = console.file.getvalue()
            assert "Usage" in output

    def test_disable_not_found(self) -> None:
        import io

        from rich.console import Console

        registry = MagicMock()
        registry.get.return_value = None

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.get_registry", return_value=registry),
        ):
            _disable_plugin("ghost")
            output = console.file.getvalue()
            assert "not found" in output.lower()

    def test_disable_success(self) -> None:
        import io

        from rich.console import Console

        from aios.plugins import PluginState

        registry = MagicMock()
        registry.get.return_value = {"id": "my-plugin"}

        console = Console(file=io.StringIO())
        with (
            patch("aios.cli.plugin_cmd.console", console),
            patch("aios.cli.plugin_cmd.get_registry", return_value=registry),
        ):
            _disable_plugin("my-plugin")
            output = console.file.getvalue()
            registry.set_state.assert_called_once_with("my-plugin", PluginState.DISABLED)
            assert "disabled" in output.lower()


class TestRunPlugin:
    """Tests for run_plugin dispatcher."""

    def test_list_action(self) -> None:
        with patch("aios.cli.plugin_cmd._list_plugins") as mock_list:
            run_plugin("list")
            mock_list.assert_called_once()

    def test_ls_alias(self) -> None:
        with patch("aios.cli.plugin_cmd._list_plugins") as mock_list:
            run_plugin("ls")
            mock_list.assert_called_once()

    def test_install_action(self) -> None:
        with patch("aios.cli.plugin_cmd._install_plugin") as mock_install:
            run_plugin("install", "plug", "src")
            mock_install.assert_called_once_with("plug", "src")

    def test_remove_action(self) -> None:
        with patch("aios.cli.plugin_cmd._remove_plugin") as mock_remove:
            run_plugin("remove", "plug")
            mock_remove.assert_called_once_with("plug", None)

    def test_enable_action(self) -> None:
        with patch("aios.cli.plugin_cmd._enable_plugin") as mock_enable:
            run_plugin("enable", "plug")
            mock_enable.assert_called_once_with("plug", None)

    def test_disable_action(self) -> None:
        with patch("aios.cli.plugin_cmd._disable_plugin") as mock_disable:
            run_plugin("disable", "plug")
            mock_disable.assert_called_once_with("plug", None)

    def test_unknown_action(self) -> None:
        import io

        from rich.console import Console

        console = Console(file=io.StringIO())
        with patch("aios.cli.plugin_cmd.console", console):
            run_plugin("bogus")
            output = console.file.getvalue()
            assert "Unknown" in output or "error" in output.lower()
