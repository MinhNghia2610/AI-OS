"""`aios init` — initialize a new AIOS project."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

console = Console()

_INIT_CONFIG = {
    "project_name": "default",
    "logging": {
        "level": "info",
        "json_format": True,
    },
    "plugins": {
        "directory": "~/.aios/plugins",
        "sandbox": "subprocess",
    },
}


def run_init(
    project_name: str,
    directory: str | None = None,
) -> None:
    """Initialize a new AIOS project directory.

    Creates:
      - .aios.yaml (project configuration)
      - .aios/ (plugin and data directory)
    """
    target_dir = Path(directory or os.getcwd()).expanduser().resolve()

    if not target_dir.exists():
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            progress.add_task(description="Creating project directory...", total=None)
            target_dir.mkdir(parents=True, exist_ok=True)

    config_path = target_dir / ".aios.yaml"
    if config_path.exists():
        console.print(f"[yellow]⚠ Project already initialized at {target_dir}[/yellow]")
        console.print(f"  Config file: {config_path}")
        return

    _INIT_CONFIG["project_name"] = project_name

    with config_path.open("w") as f:
        yaml.dump(_INIT_CONFIG, f, default_flow_style=False, sort_keys=False)

    # Create .aios plugin data directory
    aios_dir = target_dir / ".aios"
    aios_dir.mkdir(exist_ok=True)
    (aios_dir / "plugins").mkdir(exist_ok=True)
    (aios_dir / "data").mkdir(exist_ok=True)

    console.print(f"[green]✓[/green] Initialized AIOS project at [bold]{target_dir}[/bold]")
    console.print(f"  Config: {config_path}")
    console.print(f"  Plugins: {aios_dir / 'plugins'}")
    console.print(f"  Data: {aios_dir / 'data'}")
    console.print("\nRun [cyan]aios run[/cyan] to start the daemon.")
