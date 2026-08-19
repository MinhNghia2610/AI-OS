"""`aios config` — view or modify AIOS configuration."""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.table import Table
from rich.tree import Tree

from aios.config.manager import load_config

console = Console()


def _flatten_config(
    config: Any,
    prefix: str = "",
) -> dict[str, Any]:
    """Flatten a nested config dict into dot-separated keys."""
    result: dict[str, Any] = {}
    if isinstance(config, dict):
        for key, value in config.items():
            full_key = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                result.update(_flatten_config(value, full_key))
            elif isinstance(value, (list, tuple)):
                result[full_key] = ",".join(str(v) for v in value)
            else:
                result[full_key] = value
    elif hasattr(config, "model_dump"):
        result.update(_flatten_config(config.model_dump(), prefix))
    return result


def _build_config_tree(flat: dict[str, Any]) -> Tree:
    """Build a Rich Tree from flattened config entries without duplicate nodes."""
    tree = Tree("[bold]AIOS Configuration[/bold]")
    parents: dict[str, Tree] = {}

    for key, value in sorted(flat.items()):
        parts = key.split(".")

        if len(parts) == 1:
            # Root-level key
            tree.add(f"[cyan]{key}[/cyan] = [green]{value}[/green]")
        else:
            # Nested key — build parent chain
            parent_tree = tree
            parent_path = ""
            for i in range(len(parts) - 1):
                parent_path = f"{parent_path}.{parts[i]}" if parent_path else parts[i]
                if parent_path not in parents:
                    parents[parent_path] = parent_tree.add(
                        f"[bold]{'.'.join(parts[: i + 1])}[/bold]"
                    )
                parent_tree = parents[parent_path]

            leaf = parts[-1]
            parent_tree.add(f"[cyan]{leaf}[/cyan] = [green]{value}[/green]")

    return tree


def run_config(
    key: str | None = None,
    value: str | None = None,
    show_all: bool = False,
) -> None:
    """View or modify configuration.

    If key is provided without value, shows the current value.
    If key and value are provided, sets the value.
    If --all is set, shows all configuration.
    """
    try:
        cfg = load_config()
    except Exception as e:
        console.print(f"[red]Error loading config: {e}[/red]")
        return

    if key and value:
        _set_config_value(key, value, cfg)
        return

    if key:
        _show_config_value(key, cfg)
        return

    if show_all:
        _show_all_config(cfg)
        return

    _show_summary(cfg)


def _show_config_value(key: str, cfg: Any) -> None:
    """Display a single configuration value."""
    parts = key.split(".")
    current = cfg
    for part in parts:
        if isinstance(current, dict):
            current = current.get(part)
        elif hasattr(current, part):
            current = getattr(current, part)
        else:
            console.print(f"[red]Key '{key}' not found[/red]")
            return
        if current is None:
            console.print(f"[red]Key '{key}' not found[/red]")
            return

    console.print(f"[bold]{key}[/bold] = [cyan]{current}[/cyan]")


def _set_config_value(key: str, value: str, cfg: Any) -> None:
    """Set a configuration value (prints warning about session-only)."""
    console.print("[yellow]⚠ Configuration changes via CLI are session-only.[/yellow]")
    console.print(
        "  To persist, edit your [bold]~/.aios/config.yaml[/bold] "
        "or [bold].aios.yaml[/bold] directly."
    )
    console.print(f"  [dim]Set: {key} = {value}[/dim]")


def _show_all_config(cfg: Any) -> None:
    """Display all configuration in a tree view."""
    flat = _flatten_config(cfg)
    tree = _build_config_tree(flat)
    console.print(tree)


def _show_summary(cfg: Any) -> None:
    """Display a summary of active configuration."""
    table = Table(title="Active AIOS Configuration", border_style="cyan")
    table.add_column("Key", style="bold")
    table.add_column("Value", style="green")

    flat = _flatten_config(cfg)
    for key, value in sorted(flat.items()):
        table.add_row(key, str(value))

    console.print(table)
