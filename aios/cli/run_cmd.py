"""`aios run` — run the AIOS daemon, enter REPL, or execute a command."""

from __future__ import annotations

import asyncio
import signal
import sys

from rich.console import Console
from rich.prompt import Prompt

from aios.config.manager import load_config

console = Console()


def run_command(
    command: str | None = None,
    repl: bool = False,
    foreground: bool = False,
) -> None:
    """Run the AIOS daemon or execute a command.

    Args:
        command: If provided, executes as a single command.
        repl: If True, starts interactive REPL mode.
        foreground: If True, runs the daemon in the foreground.
    """
    if repl:
        _run_repl()
        return

    if command:
        _execute_command(command)
        return

    if foreground:
        _run_daemon_foreground()
    else:
        _run_daemon()


def _run_daemon() -> None:
    """Start the AIOS daemon in the background."""
    config = load_config()
    console.print(
        f"[green]Starting AIOS daemon...[/green]\n"
        f"  Socket: {config.daemon.socket_path}\n"
        f"  Log level: {config.daemon.log_level.value}\n"
        f"  Max plugins: {config.daemon.max_plugins}\n"
        f"\n[dim]Use 'aios run --foreground' to run in the foreground.[/dim]"
    )
    console.print("[yellow]⚠ Daemon mode not yet implemented in Phase 1.[/yellow]")


def _run_daemon_foreground() -> None:
    """Start the AIOS daemon in the foreground."""
    config = load_config()
    console.print(
        f"[bold cyan]AIOS Daemon[/bold cyan] — foreground mode\n"
        f"  Socket: {config.daemon.socket_path}\n"
        f"  Press Ctrl+C to stop."
    )

    def handle_signal(sig: int, frame: object) -> None:
        console.print("\n[yellow]Shutting down AIOS daemon...[/yellow]")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        console.print("[dim]Daemon ready. Waiting for connections...[/dim]")
        loop.run_forever()
    except KeyboardInterrupt:
        pass
    finally:
        console.print("[green]Daemon stopped.[/green]")


def _run_repl() -> None:
    """Start an interactive REPL session."""
    console.print("[bold cyan]AIOS REPL[/bold cyan] — [dim]Type commands or 'exit' to quit[/dim]\n")

    while True:
        try:
            user_input = Prompt.ask("[bold]aios[/bold]")
        except (EOFError, KeyboardInterrupt):
            console.print()
            break

        if user_input.lower() in ("exit", "quit", "q"):
            break

        if user_input.strip():
            _execute_command(user_input)


def _execute_command(command: str) -> None:
    """Execute a single AIOS command.

    In Phase 1, this is a stub that echoes the command.
    In Phase 3+, this dispatches to the Workflow Engine.
    """
    console.print(f"[dim]Executing: {command}[/dim]")
    console.print("[yellow]⚠ Command execution not yet implemented (Phase 3+).[/yellow]")
