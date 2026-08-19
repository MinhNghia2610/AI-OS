"""Tests for `aios completion` — shell completion management."""

from __future__ import annotations

from aios.cli.completion_cmd import _COMPLETION_EVAL, _SHELL_NAMES, run_completion


class TestCompletionCmd:
    """Unit tests for the completion command."""

    def test_shell_names_all_present(self) -> None:
        assert "bash" in _SHELL_NAMES
        assert "zsh" in _SHELL_NAMES
        assert "fish" in _SHELL_NAMES
        assert "powershell" in _SHELL_NAMES

    def test_completion_eval_all_present(self) -> None:
        for shell in ("bash", "zsh", "fish", "powershell"):
            assert shell in _COMPLETION_EVAL
            assert len(_COMPLETION_EVAL[shell]) > 0

    def test_run_completion_show(self) -> None:
        run_completion(action="show", shell="bash")
        # Should not raise

    def test_run_completion_unknown_action(self) -> None:
        run_completion(action="bad_action", shell="bash")
        # Should not raise

    def test_run_completion_unknown_shell(self) -> None:
        run_completion(action="show", shell="unknown_shell")
        # Should not raise
