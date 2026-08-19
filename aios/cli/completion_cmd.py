"""`aios completion` — install or show shell completions.

Supports bash, zsh, and fish shell completions using Typer's
built-in shell completion support.
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.panel import Panel

console = Console()

_SHELL_NAMES = {
    "bash": "Bash",
    "zsh": "Zsh",
    "fish": "Fish",
    "powershell": "PowerShell",
}

# The eval line to add to shell config files for AIOS completion.
# Typer uses the _AIOS_COMPLETE environment variable for shell completion.
_COMPLETION_EVAL = {
    "bash": 'eval "$(_AIOS_COMPLETE=bash_source aios)"',
    "zsh": 'eval "$(_AIOS_COMPLETE=zsh_source aios)"',
    "fish": "eval (env _AIOS_COMPLETE=fish_source aios)",
    "powershell": (
        "Register-ArgumentCompleter -CommandName 'aios' -ScriptBlock {"
        " param($wordToComplete, $commandAst, $cursorPosition)"
        " _AIOS_COMPLETE=powershell_source aios | ForEach-Object {"
        " [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)"
        " }"
        " }"
    ),
}

_COMPLETION_INSTRUCTIONS = {
    "bash": (
        "# Add the following line to your ~/.bashrc or ~/.bash_profile:\n"
        + _COMPLETION_EVAL["bash"]
    ),
    "zsh": ("# Add the following line to your ~/.zshrc:\n" + _COMPLETION_EVAL["zsh"]),
    "fish": (
        "# Add the following line to your ~/.config/fish/config.fish:\n" + _COMPLETION_EVAL["fish"]
    ),
    "powershell": (
        "# Add the following to your PowerShell profile:\n" + _COMPLETION_EVAL["powershell"]
    ),
}


def run_completion(
    action: str = "install",
    shell: str = "bash",
) -> None:
    """Install or show shell completion configuration.

    Args:
        action: 'install' (try to auto-install) or 'show' (print instructions).
        shell: One of bash, zsh, fish, powershell.
    """
    if action == "show":
        _show_completion(shell)
    elif action == "install":
        _install_completion(shell)
    else:
        console.print(f"[red]Unknown action: '{action}'[/red]\n  Available: install, show")


def _show_completion(shell: str) -> None:
    """Display instructions for setting up shell completion."""
    instructions = _COMPLETION_INSTRUCTIONS.get(shell)
    if instructions is None:
        console.print(
            f"[red]Unsupported shell: '{shell}'[/red]\n"
            f"  Supported shells: {', '.join(_SHELL_NAMES.keys())}"
        )
        return

    display_name = _SHELL_NAMES.get(shell, shell)
    panel = Panel(
        instructions.strip(),
        title=f"[bold]AIOS {display_name} Completion[/bold]",
        border_style="cyan",
        subtitle=f"Shell: {display_name}",
    )
    console.print(panel)
    console.print(
        "\nAfter adding the line and restarting your shell (or sourcing your config),\n"
        "try typing [cyan]aios <TAB>[/cyan] to test completion."
    )


def _install_completion(shell: str) -> None:
    """Try to auto-install shell completion by detecting config file."""
    if shell not in _COMPLETION_EVAL:
        console.print(
            f"[red]Unsupported shell: '{shell}'[/red]\n"
            f"  Supported shells: {', '.join(_SHELL_NAMES.keys())}"
        )
        return

    config_path = _get_shell_config(shell)
    if config_path is None:
        console.print(
            f"[yellow]Could not detect {_SHELL_NAMES.get(shell, shell)} config file.[/yellow]"
        )
        _show_completion(shell)
        return

    # Check if completion is already installed
    existing = config_path.read_text() if config_path.exists() else ""
    if "_AIOS_COMPLETE" in existing:
        console.print(
            f"[green]\u2713[/green] AIOS completion is already configured "
            f"in [bold]{config_path}[/bold]"
        )
        return

    # Append the completion eval line to the config file
    completion_line = _COMPLETION_EVAL[shell]
    try:
        with config_path.open("a") as f:
            f.write(f"\n# AIOS shell completion\n{completion_line}\n")
        console.print(
            f"[green]\u2713[/green] AIOS completion installed to [bold]{config_path}[/bold]"
        )
        console.print(
            "\nRun [cyan]source " + str(config_path) + "[/cyan] or restart your shell to activate."
        )
    except OSError as e:
        console.print(f"[red]Failed to write to {config_path}: {e}[/red]")
        _show_completion(shell)


def _get_shell_config(shell: str) -> Path | None:
    """Detect the shell configuration file path.

    Args:
        shell: Shell name (bash, zsh, fish).

    Returns:
        Path to the config file, or None if unable to detect.
    """
    home = Path.home()

    configs = {
        "bash": [
            home / ".bashrc",
            home / ".bash_profile",
            home / ".bash_aliases",
        ],
        "zsh": [
            home / ".zshrc",
            home / ".zprofile",
        ],
        "fish": [
            home / ".config" / "fish" / "config.fish",
        ],
        "powershell": [
            Path(home / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"),
            Path(home / ".config" / "powershell" / "Microsoft.PowerShell_profile.ps1"),
        ],
    }

    candidates = configs.get(shell, [])
    for candidate in candidates:
        if candidate.exists():
            return candidate

    # Return the most common config file path even if it doesn't exist
    return candidates[0] if candidates else None
