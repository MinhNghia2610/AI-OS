"""AIOS CLI — main application entry point."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.panel import Panel

from aios import __version__
from aios.cli.dist_cmd import dist_app as _dist_app

console = Console()
app = typer.Typer(
    name="aios",
    help="AIOS — Artificial Intelligence Operating System",
    rich_markup_mode="rich",
    add_completion=True,
)


def version_callback(value: bool) -> None:
    """Print version and exit."""
    if value:
        console.print(f"[bold]AIOS[/bold] version [cyan]{__version__}[/cyan]")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show version and exit.",
        callback=version_callback,
        is_eager=True,
    ),
) -> None:
    """AIOS — Artificial Intelligence Operating System."""
    if ctx.invoked_subcommand is None and not version:
        _print_banner()


def _print_banner() -> None:
    """Print the AIOS welcome banner."""
    banner = Panel.fit(
        "[bold cyan]AIOS[/bold cyan] — [italic]AI is not an application — "
        "AI is the operating layer of computing.[/italic]\n\n"
        f"Version: [green]{__version__}[/green]\n"
        "Use [yellow]aios --help[/yellow] to see all commands.",
        border_style="cyan",
    )
    console.print(banner)


# ---------------------------------------------------------------------------
# Subcommand groups
# ---------------------------------------------------------------------------


@app.command()
def init(
    project_name: str = typer.Argument(
        "default",
        help="Name of the project to initialize.",
    ),
    directory: str | None = typer.Option(
        None,
        "--dir",
        "-d",
        help="Project directory (default: current directory).",
    ),
) -> None:
    """Initialize a new AIOS project."""
    from aios.cli.init_cmd import run_init  # noqa: PLC0415

    run_init(project_name, directory)


@app.command()
def config(
    key: str | None = typer.Argument(
        None,
        help="Config key to view or set (e.g., 'logging.level').",
    ),
    value: str | None = typer.Argument(
        None,
        help="Value to set (omit to view current value).",
    ),
    show_all: bool = typer.Option(
        False,
        "--all",
        "-a",
        help="Show all configuration values.",
    ),
) -> None:
    """View or modify AIOS configuration."""
    from aios.cli.config_cmd import run_config  # noqa: PLC0415

    run_config(key, value, show_all)


@app.command()
def plugin(
    action: str = typer.Argument(
        ...,
        help="Action: list, install, remove, enable, disable.",
    ),
    plugin_id: str | None = typer.Argument(
        None,
        help="Plugin identifier (required for install/remove/enable/disable).",
    ),
    source: str | None = typer.Option(
        None,
        "--source",
        "-s",
        help="Plugin source path or URL (for install).",
    ),
) -> None:
    """Manage AIOS plugins."""
    from aios.cli.plugin_cmd import run_plugin  # noqa: PLC0415

    run_plugin(action, plugin_id, source)


@app.command()
def run(
    command: str | None = typer.Argument(
        None,
        help="Command to run (omit to start the AIOS daemon).",
    ),
    repl: bool = typer.Option(
        False,
        "--repl",
        "-r",
        help="Start interactive REPL mode.",
    ),
    foreground: bool = typer.Option(
        False,
        "--foreground",
        "-f",
        help="Run the daemon in the foreground (not as a daemon).",
    ),
) -> None:
    """Run the AIOS daemon or execute a command."""
    from aios.cli.run_cmd import run_command  # noqa: PLC0415

    run_command(command, repl, foreground)


@app.command()
def completion(
    action: str = typer.Argument(
        "install",
        help="Action: install, show.",
    ),
    shell: str = typer.Option(
        "bash",
        "--shell",
        "-s",
        help="Shell type: bash, zsh, fish, powershell.",
    ),
) -> None:
    """Install or show shell completion for AIOS commands."""
    from aios.cli.completion_cmd import run_completion  # noqa: PLC0415

    run_completion(action, shell)


# ---------------------------------------------------------------------------
# JARVIS subcommand — Web-based Desktop Interface
# ---------------------------------------------------------------------------


@app.command()
def jarvis(
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Host to bind the JARVIS server to.",
    ),
    port: int = typer.Option(
        8765,
        "--port",
        "-p",
        help="Port for the JARVIS web interface.",
    ),
    no_browser: bool = typer.Option(
        False,
        "--no-browser",
        help="Don't open the browser automatically.",
    ),
    no_tray: bool = typer.Option(
        False,
        "--no-tray",
        help="Don't show the system tray icon.",
    ),
    setup_desktop: bool = typer.Option(
        False,
        "--setup-desktop",
        help="Create macOS .app bundle and register URL scheme (macOS only).",
    ),
    auth_enabled: bool | None = typer.Option(
        None,
        "--auth",
        help="Enable/disable authentication (default: from config).",
    ),
) -> None:
    """Start the JARVIS web interface — Stark System-inspired AI desktop.

    Launches a web-based AI interface with:
    - Real-time chat with AI CEO
    - Agent monitoring dashboard
    - Voice input/output (TTS/STT via Web Speech API)
    - System telemetry and file browser
    - Quick actions for common tasks

    Open http://127.0.0.1:8765 in your browser after starting.
    """
    from aios.jarvis.server import start_jarvis  # noqa: PLC0415

    console.print("[bold cyan]Starting JARVIS — AI-OS Interface...[/bold cyan]")
    console.print(f"   Host: [green]{host}[/green]")
    console.print(f"   Port: [green]{port}[/green]")
    auth_str = "from config" if auth_enabled is None else "enabled" if auth_enabled else "disabled"
    console.print(f"   Auth: [yellow]{auth_str}[/yellow]")
    console.print("[dim]Press Ctrl+C to stop.[/dim]\n")

    start_jarvis(
        host=host,
        port=port,
        open_browser=not no_browser,
        tray=not no_tray,
        setup_desktop=setup_desktop,
        auth_enabled=auth_enabled,
    )


# ---------------------------------------------------------------------------
# TUI subcommand — Native Terminal Dashboard
# ---------------------------------------------------------------------------


@app.command()
def desktop() -> None:
    """Start the AIOS Desktop — native full-screen terminal environment.

    Launches the AIOS Terminal Dashboard (TUI), the native desktop
    interface for the AIOS Arch Linux distribution. Replaces the
    web-based JARVIS interface with a keyboard-driven terminal UI.

    Keyboard shortcuts:
      F1-F6  Quick actions (generate, research, security, etc.)
      Ctrl+C  Exit dashboard
      Ctrl+L  Clear output
    """
    from aios.tui.app import run_tui  # noqa: PLC0415

    console.print("[cyan]Starting AIOS Desktop...[/cyan]")
    console.print("[dim]F1-F6: Quick actions | Ctrl+C: Exit | Ctrl+L: Clear[/dim]")
    run_tui()


# ---------------------------------------------------------------------------
# Cloud subcommand
# ---------------------------------------------------------------------------


@app.command()
def cloud(
    host: str = typer.Option(
        "0.0.0.0",
        "--host",
        help="Host to bind the AIOS Server to.",
    ),
    port: int = typer.Option(
        8766,
        "--port",
        "-p",
        help="Port for the AIOS Server.",
    ),
) -> None:
    """Start the AIOS Cloud server (headless remote execution)."""
    import asyncio
    import signal

    from aios.cloud.server import AIOSServer, ServerConfig  # noqa: PLC0415

    async def _run() -> None:
        config = ServerConfig(host=host, port=port)
        server = AIOSServer(config=config)
        await server.start()

        console.print(f"[green]AIOS Cloud Server running on {host}:{port}[/green]")
        console.print("[dim]Press Ctrl+C to stop.[/dim]")

        # Keep running until interrupted
        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()

        def _signal_handler() -> None:
            console.print("\n[yellow]Shutting down AIOS Cloud Server...[/yellow]")
            stop_event.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _signal_handler)

        await stop_event.wait()
        await server.stop()
        console.print("[green]AIOS Cloud Server stopped.[/green]")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Install subcommand — Guided OS Installer
# ---------------------------------------------------------------------------


@app.command()
def install(
    dry_run: bool = typer.Option(
        True,
        "--dry-run",
        "-n",
        help="Simulate installation without making changes (safe for development).",
    ),
    disk: str | None = typer.Option(
        None,
        "--disk",
        "-d",
        help="Target disk for installation (e.g., /dev/sda). Auto-detected if not provided.",
    ),
    hostname: str | None = typer.Option(
        None,
        "--hostname",
        help="System hostname.",
    ),
    username: str | None = typer.Option(
        None,
        "--username",
        "-u",
        help="Primary user username.",
    ),
) -> None:
    """Launch the AIOS guided OS installer.

    Starts a full-screen terminal wizard that walks through:
    - Language/locale configuration
    - Hardware detection
    - Disk partitioning & filesystem selection
    - User & password setup
    - Software selection
    - Installation with real-time progress

    By default, runs in --dry-run mode (simulated) for safe testing.
    Pass --disk to target a real device on an Arch Linux live ISO.
    """
    from aios.installer.app import run_installer  # noqa: PLC0415
    from aios.installer.engine import InstallConfig  # noqa: PLC0415

    config = InstallConfig()
    config.dry_run = dry_run

    if disk:
        config.target_disk = disk
    if hostname:
        config.hostname = hostname
    if username:
        config.username = username

    console.print("[bold cyan]╔══════════════════════════════════════╗[/bold cyan]")
    console.print("[bold cyan]║      AIOS Guided OS Installer        ║[/bold cyan]")
    console.print("[bold cyan]╚══════════════════════════════════════╝[/bold cyan]")

    if dry_run:
        console.print(
            "[yellow]⚠ Running in SIMULATEDmode (--dry-run). No changes will be made.[/yellow]"
        )
        console.print(
            "[yellow]⚠ Pass a real --disk flag"
            "on Arch Linux live ISO for actual installation.[/yellow]"
        )
    else:
        console.print(
            "[red bold]⚠ LIVE INSTALLATION MODE— Changes will be made to disk![/red bold]"
        )

    console.print("[dim]Press Enter to start the installer wizard...[/dim]")

    run_installer(config)


# ---------------------------------------------------------------------------
# Distribution subcommand group
# ---------------------------------------------------------------------------

app.add_typer(
    _dist_app,
    name="dist",
    help="Distribution management (ISO, updates, hardware, repo).",
)

if __name__ == "__main__":
    app()
