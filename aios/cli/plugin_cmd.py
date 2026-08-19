"""`aios plugin` — manage AIOS plugins."""

from __future__ import annotations

from rich.console import Console
from rich.table import Table

from aios.config.manager import load_config
from aios.plugins import PluginState, get_registry

console = Console()


def run_plugin(
    action: str,
    plugin_id: str | None = None,
    source: str | None = None,
) -> None:
    """Manage AIOS plugins.

    Args:
        action: One of: list, install, remove, enable, disable.
        plugin_id: Plugin identifier (required for most actions).
        source: Plugin source (for install).
    """
    actions = {
        "list": _list_plugins,
        "ls": _list_plugins,
        "install": _install_plugin,
        "remove": _remove_plugin,
        "enable": _enable_plugin,
        "disable": _disable_plugin,
    }

    handler = actions.get(action)
    if handler is None:
        console.print(
            f"[red]Unknown action: '{action}'[/red]\n"
            f"  Available: list, install, remove, enable, disable"
        )
        return

    handler(plugin_id, source)


def _list_plugins(plugin_id: str | None = None, source: str | None = None) -> None:
    """List all registered plugins."""
    registry = get_registry()
    plugins = registry.list_plugins()

    if not plugins:
        console.print("[yellow]No plugins registered.[/yellow]")
        console.print("  Run [cyan]aios init[/cyan] to set up your project first.")
        return

    table = Table(title="AIOS Plugins", border_style="cyan")
    table.add_column("ID", style="bold")
    table.add_column("Name")
    table.add_column("Version", style="green")
    table.add_column("Type")
    table.add_column("State")
    table.add_column("Capabilities")

    for p in plugins:
        state_style = {
            "active": "green",
            "error": "red",
            "loading": "yellow",
            "registered": "blue",
            "disabled": "dim",
            "unloaded": "dim",
        }.get(p["state"], "white")

        table.add_row(
            p["id"],
            p["name"],
            p["version"],
            p["type"],
            f"[{state_style}]{p['state']}[/{state_style}]",
            ", ".join(p["capabilities"][:3]) + ("..." if len(p["capabilities"]) > 3 else ""),
        )

    console.print(table)
    console.print(
        f"\nTotal: [bold]{len(plugins)}[/bold] plugins, "
        f"[green]{registry.active_count}[/green] active"
    )


def _install_plugin(plugin_id: str | None = None, source: str | None = None) -> None:
    """Install a plugin."""
    if not plugin_id:
        console.print("[red]Usage: aios plugin install <plugin-id> [--source PATH][/red]")
        return

    config = load_config()
    plugin_dir = config.plugins.directory

    console.print(f"[green]Installing plugin '{plugin_id}'...[/green]")
    if source:
        console.print(f"  Source: {source}")
    console.print(f"  Directory: {plugin_dir}")
    console.print("[yellow]⚠ Plugin installation not yet implemented in Phase 1.[/yellow]")


def _remove_plugin(plugin_id: str | None = None, source: str | None = None) -> None:
    """Remove a plugin."""
    if not plugin_id:
        console.print("[red]Usage: aios plugin remove <plugin-id>[/red]")
        return

    console.print(f"[yellow]Removing plugin '{plugin_id}'...[/yellow]")
    console.print("[yellow]⚠ Plugin removal not yet implemented in Phase 1.[/yellow]")


def _enable_plugin(plugin_id: str | None = None, source: str | None = None) -> None:
    """Enable a plugin."""
    if not plugin_id:
        console.print("[red]Usage: aios plugin enable <plugin-id>[/red]")
        return

    registry = get_registry()
    plugin = registry.get(plugin_id)
    if plugin is None:
        console.print(f"[red]Plugin '{plugin_id}' not found.[/red]")
        console.print("  Run [cyan]aios plugin list[/cyan] to see available plugins.")
        return

    registry.set_state(plugin_id, PluginState.ACTIVE)
    console.print(f"[green]✓[/green] Plugin '[bold]{plugin_id}[/bold]' enabled.")


def _disable_plugin(plugin_id: str | None = None, source: str | None = None) -> None:
    """Disable a plugin."""
    if not plugin_id:
        console.print("[red]Usage: aios plugin disable <plugin-id>[/red]")
        return

    registry = get_registry()
    plugin = registry.get(plugin_id)
    if plugin is None:
        console.print(f"[red]Plugin '{plugin_id}' not found.[/red]")
        return

    registry.set_state(plugin_id, PluginState.DISABLED)
    console.print(f"[yellow]●[/yellow] Plugin '[bold]{plugin_id}[/bold]' disabled.")
