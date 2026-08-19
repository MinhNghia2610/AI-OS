"""Tests for `aios run` — daemon, REPL, and command execution."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from aios.cli.run_cmd import run_command


class TestRunCmd:
    """Unit tests for the run command."""

    def test_run_default(self) -> None:
        """Default invocation (no args) runs daemon in background mode."""
        with patch("aios.cli.run_cmd.load_config") as mock_load:
            mock_load.return_value = MagicMock()
            run_command()  # Should not raise

    def test_run_repl(self) -> None:
        """REPL mode starts interactive session."""
        with (
            patch("aios.cli.run_cmd.load_config") as mock_load,
            patch("aios.cli.run_cmd.Prompt.ask") as mock_prompt,
            patch("aios.cli.run_cmd.console.print") as _,
        ):
            mock_load.return_value = MagicMock()
            mock_prompt.side_effect = EOFError()
            run_command(repl=True)  # Should exit on EOF without raising

    def test_run_command(self) -> None:
        """Single command execution."""
        with patch("aios.cli.run_cmd.console.print") as mock_print:
            run_command(command="status")
            mock_print.assert_any_call(
                "[dim]Executing: status[/dim]",
            )

    def test_run_foreground(self) -> None:
        """Foreground daemon mode starts event loop."""
        with (
            patch("aios.cli.run_cmd.load_config") as mock_load,
            patch("aios.cli.run_cmd.signal.signal") as mock_signal,
            patch("aios.cli.run_cmd.asyncio.new_event_loop") as mock_new_loop,
            patch("aios.cli.run_cmd.asyncio.set_event_loop"),
            patch("aios.cli.run_cmd.console.print"),
        ):
            mock_load.return_value = MagicMock()
            mock_new_loop.return_value.run_forever.side_effect = KeyboardInterrupt()
            run_command(foreground=True)  # Should handle Ctrl+C gracefully
            assert mock_signal.call_count == 2
