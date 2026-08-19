"""`aios dist` — Distribution management commands.

Provides CLI subcommands for building ISOs, managing updates,
probing hardware, and managing the package repository.

Usage:
    aios dist build-iso          # Build the AIOS Arch Linux ISO
    aios dist check-updates      # Check for AIOS updates
    aios dist hardware-probe     # Detect and display hardware info
    aios dist repo <action>      # Manage the package repository
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.syntax import Syntax
from rich.table import Table
from rich.tree import Tree

console = Console()
dist_app = typer.Typer(
    name="dist",
    help="Distribution management (ISO, updates, hardware, repo).",
    rich_markup_mode="rich",
)


# ──────────────────────────────────────────────
# build-iso command
# ──────────────────────────────────────────────


@dist_app.command(name="build-iso")
def build_iso(
    version: str = typer.Option(
        "0.1.0",
        "--version",
        "-v",
        help="ISO version string.",
    ),
    output_dir: str = typer.Option(
        "./dist",
        "--output",
        "-o",
        help="Output directory for the built ISO.",
    ),
    iso_name: str = typer.Option(
        "aios-linux",
        "--name",
        "-n",
        help="ISO file name prefix.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-d",
        help="Simulate the build without executing mkarchiso.",
    ),
    check_only: bool = typer.Option(
        False,
        "--check",
        "-c",
        help="Only check prerequisites, don't build.",
    ),
) -> None:
    """Build the AIOS Arch Linux ISO.

    Requires `archiso` to be installed on an Arch Linux build machine.
    Produces a bootable ISO with AIOS pre-installed.
    """
    from aios.distribution.iso_builder import ISOBuilder, ISOConfig

    config = ISOConfig(version=version, output_dir=output_dir, iso_name=iso_name)
    builder = ISOBuilder(config)

    # Check-only mode
    if check_only:
        _show_prerequisites(builder)
        return

    # Dry-run mode
    if dry_run:
        _show_build_plan(builder)
        return

    # Confirm prerequisites
    prereqs = builder.check_prerequisites()
    missing = [tool for tool, avail in prereqs.items() if not avail]
    if missing:
        console.print(f"[red]❌ Missing required tools: {', '.join(missing)}[/red]")
        console.print("[yellow]Install archiso: sudo pacman -S archiso[/yellow]")
        raise typer.Exit(code=1)

    console.print(f"[bold cyan]Building AIOS ISO v{version}...[/bold cyan]")

    # Show build progress
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        progress.add_task("[cyan]Building ISO...", total=None)
        result = builder.build_iso()

    if result["success"]:
        iso_path = result.get("iso_path", "")
        size_mb = result.get("size_mb", 0)
        build_id = result.get("build_id", "")
        console.print("\n[green]✅ ISO built successfully![/green]")
        console.print(f"   [bold]Path:[/bold] {iso_path}")
        console.print(f"   [bold]Size:[/bold] {size_mb:.1f} MB")
        console.print(f"   [bold]Build ID:[/bold] {build_id}")

        manifest = result.get("manifest")
        if manifest:
            manifest_path = Path(output_dir) / f"{iso_name}-{version}.manifest.json"
            console.print(f"   [bold]Manifest:[/bold] {manifest_path}")
    else:
        console.print(f"\n[red]❌ Build failed: {result.get('error', 'Unknown error')}[/red]")
        if result.get("output"):
            console.print("[dim]Last output:[/dim]")
            console.print(Syntax(result["output"], "bash", theme="monokai"))
        raise typer.Exit(code=1)


# ──────────────────────────────────────────────
# check-updates command
# ──────────────────────────────────────────────


@dist_app.command(name="check-updates")
def check_updates(
    channel: str = typer.Option(
        "stable",
        "--channel",
        "-c",
        help="Update channel: stable, beta, nightly.",
    ),
    server_url: str = typer.Option(
        "https://updates.aios.org",
        "--server",
        "-s",
        help="Update server URL.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Show detailed check information.",
    ),
) -> None:
    """Check for available AIOS updates.

    Queries the update server for the latest release on the specified channel.
    """
    from aios.distribution.updater import (
        UpdateChannel,
        UpdateDaemon,
        UpdateDaemonConfig,
    )

    config = UpdateDaemonConfig(
        update_channel=UpdateChannel(channel),
        update_server_url=server_url,
    )
    daemon = UpdateDaemon(config)

    console.print("[bold cyan]Checking for updates...[/bold cyan]")
    console.print(f"   Channel: [green]{channel}[/green]")
    console.print(f"   Current: [yellow]{config.current_version}[/yellow]")
    console.print(f"   Server:  [dim]{server_url}[/dim]")
    console.print()

    import asyncio

    result = asyncio.run(daemon.check_now())

    if result.status == "up_to_date":
        console.print(f"[green]✅ AIOS is up to date (v{result.current_version})[/green]")
    elif result.status == "update_available":
        _show_update_available(result)
    elif result.status == "failed":
        console.print(f"[red]❌ Update check failed: {result.error}[/red]")
    else:
        console.print(f"[yellow]⚠ {result.status}: {result.error or 'Unknown'}[/yellow]")

    if verbose and result.release:
        _show_release_details(result.release)


# ──────────────────────────────────────────────
# hardware-probe command
# ──────────────────────────────────────────────


@dist_app.command(name="hardware-probe")
def hardware_probe(
    json_output: bool = typer.Option(
        False,
        "--json",
        "-j",
        help="Output hardware profile as JSON.",
    ),
) -> None:
    """Probe system hardware and display configuration.

    Detects CPU, memory, GPU, storage, network, and generates
    AIOS configuration recommendations.
    """
    from aios.distribution.hardware import HardwareProber

    console.print("[bold cyan]Probing system hardware...[/bold cyan]")

    prober = HardwareProber()
    profile = prober.probe()

    if json_output:
        console.print_json(json.dumps(prober.to_dict(), indent=2))
        return

    # CPU
    cpu_tree = Tree("[bold]CPU[/bold]")
    cpu_tree.add(f"Model:  [cyan]{profile.cpu_model or 'Unknown'}[/cyan]")
    cpu_tree.add(f"Cores:  [green]{profile.cpu_cores}[/green]")
    cpu_tree.add(f"Threads: [green]{profile.cpu_threads}[/green]")
    cpu_tree.add(f"Arch:   [yellow]{profile.cpu_arch}[/yellow]")
    cpu_tree.add(f"Vendor: [yellow]{profile.cpu_vendor or 'Unknown'}[/yellow]")
    console.print(cpu_tree)

    # Memory
    mem_tree = Tree("[bold]Memory[/bold]")
    mem_tree.add(f"Total:     [green]{profile.memory_total_gb:.1f} GB[/green]")
    mem_tree.add(f"Available: [yellow]{profile.memory_available_gb:.1f} GB[/yellow]")
    mem_tree.add(f"Swap:      [dim]{profile.swap_total_gb:.1f} GB[/dim]")
    console.print(mem_tree)

    # GPU
    gpu_tree = Tree("[bold]GPU[/bold]")
    gpu_tree.add(f"Model:  [cyan]{profile.gpu_model or 'None detected'}[/cyan]")
    gpu_tree.add(f"Vendor: [yellow]{profile.gpu_vendor or 'Unknown'}[/yellow]")
    if profile.has_nvidia_gpu:
        gpu_tree.add("→ [green]NVIDIA GPU detected[/green]")
    if profile.has_amd_gpu:
        gpu_tree.add("→ [red]AMD GPU detected[/red]")
    if profile.has_intel_gpu:
        gpu_tree.add("→ [blue]Intel GPU detected[/blue]")
    console.print(gpu_tree)

    # Storage
    storage_tree = Tree("[bold]Storage[/bold]")
    if profile.disks:
        for disk in profile.disks:
            d_name = disk.get("name", "?")
            d_size = disk.get("size", "?")
            d_type = disk.get("type", "?")
            disk_label = f"{d_name} — {d_size} ({d_type})"
            storage_tree.add(f"[cyan]{disk_label}[/cyan]")
    else:
        storage_tree.add("[dim]No disks detected[/dim]")
    if profile.total_disk_gb > 0:
        disk_str = f"[green]{profile.total_disk_gb:.1f} GB[/green]"
    else:
        disk_str = "[dim]Unknown[/dim]"
    storage_tree.add(f"Total:  {disk_str}")
    storage_tree.add(f"SSD:    {'✅' if profile.has_ssd else '❌'}")
    storage_tree.add(f"NVMe:   {'✅' if profile.has_nvme else '❌'}")
    console.print(storage_tree)

    # Network
    net_tree = Tree("[bold]Network[/bold]")
    if profile.interfaces:
        for iface in profile.interfaces:
            net_tree.add(f"[cyan]{iface}[/cyan]")
    else:
        net_tree.add("[dim]No interfaces detected[/dim]")
    net_tree.add(f"Wi-Fi:    {'✅' if profile.has_wifi else '❌'}")
    net_tree.add(f"Ethernet: {'✅' if profile.has_ethernet else '❌'}")
    console.print(net_tree)

    # System
    sys_tree = Tree("[bold]System[/bold]")
    sys_tree.add(f"OS:     [yellow]{profile.os_name} {profile.os_version}[/yellow]")
    sys_tree.add(f"Kernel: [cyan]{profile.kernel}[/cyan]")
    sys_tree.add(f"Host:   [green]{profile.hostname}[/green]")
    sys_tree.add(f"VM:     {'✅' if profile.virtualization else '❌'}")
    console.print(sys_tree)

    # Recommendations
    rec_panel = Panel.fit(
        f"[bold]AIOS Recommendations[/bold]\n\n"
        f"Memory:     [green]{profile.recommended_memory_gb:.0f} GB[/green] recommended for AIOS\n"
        f"Threads:    [green]{profile.recommended_threads}[/green] threads allocated\n"
        f"Local LLM:  {'✅ Yes' if profile.can_run_local_llm else '❌ No (use cloud)'}\n"
        f"Model:      [cyan]{profile.recommended_llm}[/cyan]",
        title="💡 Recommendations",
        border_style="green",
    )
    console.print(rec_panel)


# ──────────────────────────────────────────────
# repo command
# ──────────────────────────────────────────────


@dist_app.command(name="repo")
def repo_manage(
    action: str = typer.Argument(
        ...,
        help="Action: list, index, build-db, manifest, show.",
    ),
    name: str | None = typer.Option(
        None,
        "--name",
        "-n",
        help="Package name (for show/remove actions).",
    ),
    version: str | None = typer.Option(
        None,
        "--version",
        "-v",
        help="Package version (for index action).",
    ),
    category: str = typer.Option(
        "core",
        "--category",
        "-c",
        help="Package category (core, extra, community).",
    ),
    repo_root: str = typer.Option(
        "/var/lib/aios/packages",
        "--repo-root",
        "-r",
        help="Repository root directory.",
    ),
) -> None:
    """Manage the AIOS package repository.

    Actions: list, index, build-db, manifest, show.

    Examples:
        aios dist repo list                    # List all packages
        aios dist repo index --name my-pkg     # Index a package
        aios dist repo build-db                # Build the repo database
        aios dist repo manifest                # Generate update manifest
        aios dist repo show --name my-pkg      # Show package details
    """
    from aios.distribution.repo import AIOSPackage, PackageRepo, RepoConfig

    config = RepoConfig(repo_root=repo_root)
    repo = PackageRepo(config)

    if action == "list":
        packages = repo.list_packages(category=category if category != "all" else None)
        if not packages:
            console.print("[yellow]No packages in repository.[/yellow]")
            return

        table = Table(title=f"AIOS Package Repository ({category})")
        table.add_column("Name", style="cyan")
        table.add_column("Version", style="green")
        table.add_column("Description")
        table.add_column("Category", style="dim")

        for pkg in packages:
            table.add_row(
                pkg.get("name", "?"),
                pkg.get("version", "?"),
                pkg.get("description", "")[:50],
                pkg.get("category", "?"),
            )
        console.print(table)

    elif action == "index":
        if not name or not version:
            console.print("[red]❌ --name and --version are required for index[/red]")
            raise typer.Exit(code=1)
        new_pkg = AIOSPackage(name=name, version=version, category=category)
        repo.index_package(new_pkg)
        console.print(f"[green]✅ Indexed {name} v{version} in '{category}'[/green]")

    elif action == "build-db":
        db_path = repo.build_repo_db()
        console.print(f"[green]✅ Repository database built: {db_path}[/green]")

    elif action == "manifest":
        manifest = repo.generate_update_manifest()
        console.print_json(json.dumps(manifest, indent=2))

    elif action == "show":
        if not name:
            console.print("[red]❌ --name is required for show[/red]")
            raise typer.Exit(code=1)
        pkg_info = repo.get_package(name, category=category if category != "all" else "core")
        if pkg_info:
            console.print_json(json.dumps(pkg_info, indent=2))
        else:
            console.print(f"[yellow]Package '{name}' not found in '{category}'[/yellow]")

    else:
        console.print(
            f"[red]Unknown action: {action}. Use: list,\
            index,\
            build-db,\
            manifest,\
            show[/red]"
        )
        raise typer.Exit(code=1)


# ──────────────────────────────────────────────
# Helper Functions
# ──────────────────────────────────────────────


def _show_prerequisites(builder: Any) -> None:
    """Display prerequisite check results."""

    checks = builder.check_prerequisites()
    table = Table(title="Build Prerequisites")
    table.add_column("Tool", style="cyan")
    table.add_column("Status")

    for tool, available in checks.items():
        status = "[green]✅ Available[/green]" if available else "[red]❌ Missing[/red]"
        table.add_row(tool, status)

    console.print(table)

    if all(checks.values()):
        console.print("\n[green]✅ All prerequisites satisfied![/green]")
    else:
        missing = [t for t, a in checks.items() if not a]
        console.print(f"\n[red]❌ Missing: {', '.join(missing)}[/red]")
        console.print("[yellow]Install: sudo pacman -S archiso[/yellow]")


def _show_build_plan(builder: Any) -> None:
    """Show the build plan without executing it."""
    config = builder._config
    console.print("[bold cyan]Build Plan (dry-run)[/bold cyan]")
    console.print(f"   ISO Name:  [green]{config.iso_name}-{config.version}.iso[/green]")
    console.print(f"   Output:    [yellow]{config.output_dir}[/yellow]")
    console.print(f"   Arch:      [cyan]{config.arch}[/cyan]")
    console.print(f"   Hostname:  [dim]{config.hostname}[/dim]")
    console.print(f"   Locale:    [dim]{config.locale}[/dim]")
    console.print(f"   Build ID:  [cyan]{config.build_id}[/cyan]")
    console.print(f"\n   Base packages:     {len(config.base_packages)}")
    console.print(f"   AIOS packages:     {len(config.aios_packages)}")
    console.print(f"   Desktop packages:  {len(config.desktop_packages)}")
    console.print(f"   Firmware packages: {len(config.firmware_packages)}")
    console.print(f"   Plugins:           {len(config.preinstalled_plugins)}")
    console.print(f"   Kernel params:     {len(config.kernel_params)}")
    console.print("\n   [dim]Run without --dry-run to build.[/dim]")


def _show_update_available(result: Any) -> None:
    """Display available update information."""

    panel = Panel.fit(
        f"[bold green]Update Available![/bold green]\n\n"
        f"Current: [yellow]v{result.current_version}[/yellow]\n"
        f"Latest:  [bold cyan]v{result.latest_version}[/bold cyan]\n"
        f"Checked: [dim]{result.checked_at}[/dim]\n"
        f"\n[yellow]Run `aios dist update` to install.[/yellow]",
        title="🔄 AIOS Update",
        border_style="green",
    )
    console.print(panel)


def _show_release_details(release: Any) -> None:
    """Display detailed release information."""

    table = Table(title="Release Details")
    table.add_column("Property", style="cyan")
    table.add_column("Value")

    table.add_row("Version", f"v{release.version}")
    table.add_row("Channel", release.channel.value)
    table.add_row("Release Date", release.release_date or "N/A")
    table.add_row(
        "Size", f"{release.size_bytes / (1024 * 1024):.1f} MB" if release.size_bytes else "N/A"
    )
    table.add_row("Breaking", "⚠ Yes" if release.is_breaking else "✅ No")
    if release.release_notes:
        table.add_row("Notes", release.release_notes[:200])
    console.print(table)
