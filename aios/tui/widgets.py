"""AIOS Desktop Widgets — File browser, process manager, and network monitor.

Each widget is a Textual Static subclass that can be embedded inside
an AIOSWindow for a true desktop experience.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import shutil
import subprocess
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from textual.app import ComposeResult
from textual.containers import ScrollableContainer, Vertical
from textual.widgets import DataTable, Label, Static, Tree
from textual.widgets.tree import TreeNode

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# File Browser Widget
# ──────────────────────────────────────────────


class FileBrowser(Static):
    """A file system browser using Textual's Tree widget.

    Shows directories and files in a collapsible tree structure.
    Click to expand directories, click files to view info.
    Supports the current working directory as root.
    """

    def __init__(self, root_path: str | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._root = root_path or os.getcwd()
        self._tree: Tree[Any] | None = None

    def on_mount(self) -> None:
        self._build_tree()

    def compose(self) -> ComposeResult:
        self._tree = Tree(f"📁 {self._root}", id="file-tree")
        yield ScrollableContainer(self._tree)

    def _build_tree(self) -> None:
        """Build the file tree from the root path."""
        if not self._tree:
            return
        self._tree.clear()
        root_node = self._tree.root
        self._populate_node(root_node, self._root, depth=0, max_depth=2)

    def _populate_node(
        self, node: TreeNode[Any], path: str, depth: int = 0, max_depth: int = 3
    ) -> None:
        """Populate a tree node with directory contents."""
        if depth > max_depth:
            node.add("[dim]...[/dim]")
            return

        try:
            entries = sorted(Path(path).iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            node.add("[red]⚠ Permission denied[/red]")
            return
        except FileNotFoundError:
            node.add("[red]⚠ Not found[/red]")
            return

        for entry in entries[:50]:  # Limit to 50 entries
            name = entry.name
            if name.startswith(".") and depth > 0:
                continue  # Skip hidden files in subdirectories

            if entry.is_dir():
                child = node.add(f"📁 {name}")
                # Lazy load: add a placeholder and load on expand
                try:
                    has_children = any(True for _ in entry.iterdir() if not _.name.startswith("."))
                    if has_children:
                        child.add("[dim]loading...[/dim]")
                        child.data = {"path": str(entry), "depth": depth + 1}
                except PermissionError:
                    pass
            elif entry.is_file():
                size = entry.stat().st_size
                size_str = self._format_size(size)
                icon = self._file_icon(name)
                child = node.add(f"{icon} {name}  [dim]{size_str}[/dim]")
                child.data = {"path": str(entry), "is_file": True}

    @staticmethod
    def _file_icon(name: str) -> str:
        """Get an icon for a file based on extension."""
        ext = Path(name).suffix.lower()
        icons = {
            ".py": "🐍",
            ".js": "🟨",
            ".ts": "🔵",
            ".rs": "🦀",
            ".go": "🔷",
            ".md": "📝",
            ".txt": "📄",
            ".json": "📋",
            ".yaml": "⚙",
            ".yml": "⚙",
            ".toml": "⚙",
            ".cfg": "⚙",
            ".conf": "⚙",
            ".jpg": "🖼",
            ".png": "🖼",
            ".gif": "🖼",
            ".svg": "🖼",
            ".mp3": "🎵",
            ".wav": "🎵",
            ".mp4": "🎬",
            ".mov": "🎬",
            ".zip": "📦",
            ".tar": "📦",
            ".gz": "📦",
            ".7z": "📦",
            ".pdf": "📕",
            ".html": "🌐",
            ".css": "🎨",
            ".sh": "💻",
            ".bash": "💻",
            ".zsh": "💻",
            ".db": "🗄",
            ".sqlite": "🗄",
            ".sql": "🗃",
            ".lock": "🔒",
            ".key": "🔑",
            ".pem": "🔑",
        }
        return icons.get(ext, "📄")

    @staticmethod
    def _format_size(size: int) -> str:
        if size < 1024:
            return f"{size}B"
        elif size < 1024**2:
            return f"{size / 1024:.0f}K"
        elif size < 1024**3:
            return f"{size / 1024**2:.1f}M"
        else:
            return f"{size / 1024**3:.1f}G"

    def on_tree_node_selected(self, event: Tree.NodeSelected[Any]) -> None:
        """Handle clicking on a tree node."""
        node = event.node
        data = node.data or {}
        path = data.get("path", "")

        if path and os.path.isdir(path) and not node.is_expanded:
            # Load directory contents
            node.children.clear()  # type: ignore[attr-defined]
            self._populate_node(node, path, depth=data.get("depth", 0) + 1)
            node.expand()


# ──────────────────────────────────────────────
# Process Manager Widget
# ──────────────────────────────────────────────


class ProcessManager(Static):
    """Shows running system processes with CPU and memory usage.

    Uses `ps` on Linux/macOS to get process information.
    Updates every 3 seconds.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._refresh_task: asyncio.Task[Any] | None = None
        self._processes: list[dict[str, Any]] = []

    def on_mount(self) -> None:
        self._refresh_task = asyncio.create_task(self._refresh_loop())

    def on_unmount(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("[bold]System Processes[/bold]", id="proc-header")
            yield DataTable(id="proc-table")

    async def _refresh_loop(self) -> None:
        try:
            while True:
                self._fetch_processes()
                self._update_table()
                await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            pass

    def _fetch_processes(self) -> None:
        """Fetch process list using ps."""
        try:
            if platform.system() == "Linux":
                result = subprocess.run(
                    ["ps", "aux", "--no-headers"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            else:
                # macOS
                result = subprocess.run(
                    ["ps", "aux", "-c"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )

            if result.returncode != 0:
                return

            self._processes = []
            for line in result.stdout.strip().split("\n"):
                parts = line.split(None, 10)
                if len(parts) >= 11:
                    try:
                        proc = {
                            "user": parts[0],
                            "pid": int(parts[1]),
                            "cpu": float(parts[2]),
                            "mem": float(parts[3]),
                            "vsz": parts[4],
                            "rss": parts[5],
                            "tty": parts[6],
                            "stat": parts[7],
                            "start": parts[8],
                            "time": parts[9],
                            "command": parts[10][:60],
                        }
                        self._processes.append(proc)
                    except (ValueError, IndexError):
                        pass
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    def _update_table(self) -> None:
        """Update the DataTable with current process data."""
        try:
            table = self.query_one("#proc-table", DataTable)
        except Exception as e:
            logger.debug("Process table widget not found: %s", e)
            return

        table.clear()

        # Only show first time
        if not table.columns:
            table.add_column("PID", width=6)
            table.add_column("CPU%", width=6)
            table.add_column("MEM%", width=6)
            table.add_column("Command", width=40)

        # Show top 30 processes by CPU
        sorted_procs = sorted(self._processes, key=lambda p: p["cpu"], reverse=True)[:30]
        for proc in sorted_procs:
            "red" if proc["cpu"] > 50 else "yellow" if proc["cpu"] > 10 else "white"
            table.add_row(
                str(proc["pid"]),
                f"{proc['cpu']:.1f}",
                f"{proc['mem']:.1f}",
                proc["command"][:40],
            )


# ──────────────────────────────────────────────
# Network Monitor Widget
# ──────────────────────────────────────────────


class NetworkMonitor(Static):
    """Shows network interfaces, traffic, and connection info.

    Uses `ifconfig` or `ip` on Linux, `ifconfig` on macOS.
    Updates every 3 seconds.
    """

    INTERFACE_COLORS: ClassVar[dict[str, str]] = {
        "lo": "dim",
        "en0": "green",
        "en1": "green",
        "eth0": "green",
        "wlan0": "yellow",
        "wlp": "yellow",
        "wlx": "yellow",
    }

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._refresh_task: asyncio.Task[Any] | None = None
        self._interfaces: list[dict[str, Any]] = []
        self._rx_history: dict[str, deque[int]] = {}
        self._tx_history: dict[str, deque[int]] = {}

    def on_mount(self) -> None:
        self._refresh_task = asyncio.create_task(self._refresh_loop())

    def on_unmount(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("[bold]Network Interfaces[/bold]", id="net-header")
            yield DataTable(id="net-table")

    async def _refresh_loop(self) -> None:
        try:
            while True:
                self._fetch_network()
                self._update_table()
                await asyncio.sleep(3.0)
        except asyncio.CancelledError:
            pass

    def _update_table(self) -> None:
        """Update the DataTable with current network data."""
        try:
            table = self.query_one("#net-table", DataTable)
        except Exception as e:
            logger.debug("Network table widget not found: %s", e)
            return

        table.clear()

        if not table.columns:
            table.add_column("Interface", width=12)
            table.add_column("State", width=6)
            table.add_column("RX", width=10)
            table.add_column("TX", width=10)

        for iface in self._interfaces:
            table.add_row(
                iface["name"],
                iface["state"],
                iface["rx_speed"],
                iface["tx_speed"],
            )

    def _fetch_network(self) -> None:
        """Fetch network interface information."""
        try:
            if platform.system() == "Linux":
                result = subprocess.run(
                    ["ip", "-o", "link", "show"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    self._parse_ip_output(result.stdout)
            else:
                # macOS
                result = subprocess.run(
                    ["ifconfig", "-l"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    ifaces = result.stdout.strip().split()
                    self._interfaces = []
                    for iface in ifaces:
                        if iface == "lo":
                            continue
                        detail = subprocess.run(
                            ["ifconfig", iface],
                            capture_output=True,
                            text=True,
                            timeout=5,
                        )
                        self._parse_ifconfig_output(iface, detail.stdout)

        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    def _parse_ip_output(self, output: str) -> None:
        """Parse 'ip link show' output."""
        self._interfaces = []
        for line in output.split("\n"):
            if ":" in line and "LOOPBACK" not in line.upper():
                parts = line.split(":")
                if len(parts) >= 2:
                    iface = parts[1].strip().split("@")[0]
                    flags_str = parts[2] if len(parts) > 2 else ""
                    is_up = "UP" in flags_str.upper()

                    # Get MAC and stats
                    try:
                        detail = subprocess.run(
                            ["ip", "-s", "link", "show", iface],
                            capture_output=True,
                            text=True,
                            timeout=5,
                        )
                        rx_bytes, tx_bytes = self._parse_ip_stats(detail.stdout)
                    except (FileNotFoundError, subprocess.TimeoutExpired):
                        rx_bytes = tx_bytes = 0

                    # Calculate speeds
                    rx_speed, tx_speed = self._calc_speed(iface, rx_bytes, tx_bytes)

                    self._interfaces.append(
                        {
                            "name": iface,
                            "state": "UP" if is_up else "DOWN",
                            "rx_bytes": rx_bytes,
                            "tx_bytes": tx_bytes,
                            "rx_speed": rx_speed,
                            "tx_speed": tx_speed,
                        }
                    )

    def _parse_ip_stats(self, output: str) -> tuple[int, int]:
        """Parse RX/TX bytes from 'ip -s link show'."""
        lines = output.split("\n")
        rx = tx = 0
        for i, line in enumerate(lines):
            if "RX:" in line and i + 1 < len(lines):
                parts = lines[i + 1].strip().split()
                if parts:
                    try:
                        rx = int(parts[0])
                    except ValueError:
                        pass
            if "TX:" in line and i + 1 < len(lines):
                parts = lines[i + 1].strip().split()
                if parts:
                    try:
                        tx = int(parts[0])
                    except ValueError:
                        pass
        return rx, tx

    def _parse_ifconfig_output(self, iface: str, output: str) -> None:
        """Parse ifconfig output for macOS."""
        is_up = "UP" in output
        rx_bytes = 0
        tx_bytes = 0
        for line in output.split("\n"):
            stripped = line.strip()
            if stripped.startswith("inet ") and "127.0.0.1" not in stripped:
                pass  # We have an IP
            parts = stripped.split()
            if "packets" in stripped and len(parts) >= 8:
                try:
                    if "RX" in stripped.upper():
                        rx_bytes = int(parts[1]) if len(parts) > 1 else 0
                    elif "TX" in stripped.upper():
                        tx_bytes = int(parts[1]) if len(parts) > 1 else 0
                except ValueError:
                    pass

        rx_speed, tx_speed = self._calc_speed(iface, rx_bytes, tx_bytes)
        self._interfaces.append(
            {
                "name": iface,
                "state": "UP" if is_up else "DOWN",
                "rx_bytes": rx_bytes,
                "tx_bytes": tx_bytes,
                "rx_speed": rx_speed,
                "tx_speed": tx_speed,
            }
        )

    def _calc_speed(self, iface: str, rx: int, tx: int) -> tuple[str, str]:
        """Calculate RX/TX speeds based on byte delta."""
        if iface not in self._rx_history:
            self._rx_history[iface] = deque(maxlen=2)
            self._tx_history[iface] = deque(maxlen=2)

        self._rx_history[iface].append(rx)
        self._tx_history[iface].append(tx)

        if len(self._rx_history[iface]) < 2:
            return ("0 B/s", "0 B/s")

        rx_delta = rx - self._rx_history[iface][-2]
        tx_delta = tx - self._tx_history[iface][-2]
        # Assume 3s interval
        rx_speed = self._format_speed(rx_delta / 3.0)
        tx_speed = self._format_speed(tx_delta / 3.0)
        return (rx_speed, tx_speed)

    @staticmethod
    def _format_speed(bytes_per_sec: float) -> str:
        if bytes_per_sec < 0:
            return "0 B/s"
        if bytes_per_sec < 1024:
            return f"{bytes_per_sec:.0f} B/s"
        elif bytes_per_sec < 1024**2:
            return f"{bytes_per_sec / 1024:.1f} KB/s"
        elif bytes_per_sec < 1024**3:
            return f"{bytes_per_sec / 1024**2:.1f} MB/s"
        else:
            return f"{bytes_per_sec / 1024**3:.1f} GB/s"


# ──────────────────────────────────────────────
# Code Review Dashboard Widget
# ──────────────────────────────────────────────


class CodeReviewDashboard(Static):
    """Live code review dashboard — displays git events from the event bus.

    Subscribes to git.* events and renders live repo status, recent
    reviews, commit activity, and error notifications. Updates every
    2 seconds for a smooth real-time feel.

    Events displayed:
        git.multirepo.status   — Aggregate repo status overview
        git.review.result      — Review results with quality ratings
        git.commit.detected    — New commit notifications
        git.error              — Error alerts

    Usage:
        dashboard = CodeReviewDashboard(event_bus=my_event_bus)
        window_manager.create_window(body=dashboard, ...)
    """

    # How many recent events to keep for display
    MAX_EVENT_HISTORY: ClassVar[int] = 50
    MAX_COMMITS_SHOWN: ClassVar[int] = 10
    MAX_REVIEWS_SHOWN: ClassVar[int] = 8
    MAX_ERRORS_SHOWN: ClassVar[int] = 5

    def __init__(
        self,
        event_bus: Any | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._event_bus = event_bus
        self._refresh_task: asyncio.Task[Any] | None = None

        # Event history stores (newest first via appendleft)
        self._events: deque[Any] = deque(maxlen=self.MAX_EVENT_HISTORY)
        self._commits: deque[dict[str, Any]] = deque(maxlen=self.MAX_COMMITS_SHOWN)
        self._reviews: deque[dict[str, Any]] = deque(maxlen=self.MAX_REVIEWS_SHOWN)
        self._errors: deque[dict[str, Any]] = deque(maxlen=self.MAX_ERRORS_SHOWN)

        # Per-repo state: name -> {status, review_count, last_error, ...}
        self._repos: dict[str, dict[str, Any]] = {}

        # Overall stats
        self._total_repos: int = 0
        self._running_count: int = 0
        self._failed_count: int = 0
        self._start_time: float = 0.0

    def on_mount(self) -> None:
        """Subscribe to git events and start the refresh loop."""
        if self._event_bus is not None:
            try:
                self._event_bus.subscribe("git.*", self._on_git_event)
            except Exception as e:
                logger.debug("Failed to subscribe to git events: %s", e)

        self._start_time = time.time()
        self._refresh_task = asyncio.create_task(self._refresh_loop())

    def on_unmount(self) -> None:
        """Clean up subscriptions and refresh loop."""
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()

        if self._event_bus is not None:
            try:
                self._event_bus.unsubscribe("git.*", self._on_git_event)
            except Exception:
                pass

    # ── Event Handling ─────────────────────────────────────────────

    def _on_git_event(self, event: Any) -> None:
        """Process an incoming git.* event from the event bus."""
        try:
            event_type = getattr(event, "type", "")
            payload = getattr(event, "payload", {}) or {}

            self._events.appendleft(event)

            if event_type == "git.multirepo.status":
                self._handle_multirepo_status(payload)
            elif event_type == "git.review.result":
                self._handle_review_result(payload)
            elif event_type == "git.commit.detected":
                self._handle_commit_detected(payload)
            elif event_type == "git.error" or event_type == "git.multirepo.repo_error":
                self._handle_error(event_type, payload)

        except Exception as e:
            logger.debug("Error processing git event: %s", e)

    def _handle_multirepo_status(self, payload: dict[str, Any]) -> None:
        """Update repo state from git.multirepo.status event."""
        self._total_repos = payload.get("total_repos", 0)
        self._running_count = payload.get("running", 0)
        self._failed_count = payload.get("failed", 0)

        repos_data = payload.get("repos", {})
        for name, state in repos_data.items():
            if name not in self._repos:
                self._repos[name] = {
                    "name": name,
                    "path": state.get("path", ""),
                    "status": "pending",
                    "review_count": 0,
                    "last_error": None,
                }
            self._repos[name]["status"] = state.get("status", "unknown")
            self._repos[name]["review_count"] = state.get("review_count", 0)
            self._repos[name]["last_error"] = state.get("last_error")

    def _handle_review_result(self, payload: dict[str, Any]) -> None:
        """Store a review result for display."""
        self._reviews.appendleft(
            {
                "commit_sha": payload.get("commit_sha", "")[:8],
                "commit_message": payload.get("commit_message", "")[:50],
                "branch": payload.get("branch", ""),
                "success": payload.get("success", False),
                "quality": payload.get("quality", "")[:60],
                "issues_found": payload.get("issues_found", 0),
                "timestamp": datetime.now().strftime("%H:%M:%S"),
            }
        )

    def _handle_commit_detected(self, payload: dict[str, Any]) -> None:
        """Store a commit detection event."""
        if payload.get("initial", False):
            return  # Skip initial discovery events

        self._commits.appendleft(
            {
                "sha": payload.get("sha", "")[:8],
                "message": payload.get("message", "")[:50],
                "branch": payload.get("branch", ""),
                "new_commits": payload.get("new_commits", 1),
                "timestamp": datetime.now().strftime("%H:%M:%S"),
            }
        )

    def _handle_error(self, event_type: str, payload: dict[str, Any]) -> None:
        """Store an error event for display."""
        repo_name = payload.get("repo_name", payload.get("repo", "unknown"))
        error_msg = payload.get("error", "Unknown error")[:80]

        self._errors.appendleft(
            {
                "repo": repo_name,
                "error": error_msg,
                "timestamp": datetime.now().strftime("%H:%M:%S"),
            }
        )

    # ── Refresh Loop ───────────────────────────────────────────────

    async def _refresh_loop(self) -> None:
        """Periodically re-render the dashboard."""
        try:
            while True:
                self._render()
                await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            pass

    # ── Rendering ──────────────────────────────────────────────────

    def _render(self) -> Any:
        """Render the full dashboard panel."""

        elements: list[Any] = []

        # ── Section 1: Repo Status Overview ────────────────────────
        repo_table = Table(show_header=False, box=None, padding=(0, 1))
        repo_table.add_column("Icon", style="bold", width=2, no_wrap=True)
        repo_table.add_column("Repo", style="cyan", no_wrap=True)
        repo_table.add_column("Status", width=14, no_wrap=True)
        repo_table.add_column("Reviews", width=8, justify="right", no_wrap=True)

        if self._repos:
            for name, state in sorted(self._repos.items()):
                icon = self._status_icon(state["status"])
                status_str = self._status_text(state["status"])
                repo_table.add_row(
                    icon,
                    name[:16],
                    status_str,
                    str(state.get("review_count", 0)),
                )
        else:
            repo_table.add_row("⏳", "Waiting for data...", "", "")

        # Summary row
        if self._total_repos > 0:
            repo_table.add_row(
                "",
                "[bold]Total[/bold]",
                f"{self._running_count} running / {self._failed_count} failed",
                "",
            )

        elements.append(Panel(repo_table, title="📊 Repo Status", border_style="blue"))

        # ── Section 2: Recent Reviews ──────────────────────────────
        if self._reviews:
            review_table = Table(show_header=True, box=None, padding=(0, 1))
            review_table.add_column("Time", width=8, no_wrap=True)
            review_table.add_column("Commit", width=8, no_wrap=True)
            review_table.add_column("Message", width=30)
            review_table.add_column("Result", width=8, no_wrap=True)

            for r in list(self._reviews)[: self.MAX_REVIEWS_SHOWN]:
                result = "[green]PASS[/green]" if r["success"] else "[yellow]ISSUES[/yellow]"
                review_table.add_row(
                    r["timestamp"],
                    f"[{r['commit_sha']}]",
                    r["commit_message"][:30],
                    result,
                )

            elements.append(Panel(review_table, title="📝 Recent Reviews", border_style="green"))

        # ── Section 3: Recent Commits ──────────────────────────────
        if self._commits:
            commit_table = Table(show_header=True, box=None, padding=(0, 1))
            commit_table.add_column("Time", width=8, no_wrap=True)
            commit_table.add_column("SHA", width=8, no_wrap=True)
            commit_table.add_column("Message", width=30)

            for c in list(self._commits)[: self.MAX_COMMITS_SHOWN]:
                commit_table.add_row(
                    c["timestamp"],
                    c["sha"],
                    c["message"][:30],
                )

            elements.append(Panel(commit_table, title="🔄 Recent Commits", border_style="cyan"))

        # ── Section 4: Errors ──────────────────────────────────────
        if self._errors:
            error_table = Table(show_header=True, box=None, padding=(0, 1))
            error_table.add_column("Time", width=8, no_wrap=True)
            error_table.add_column("Repo", width=14)
            error_table.add_column("Error", width=30)

            for e in list(self._errors)[: self.MAX_ERRORS_SHOWN]:
                error_table.add_row(
                    e["timestamp"],
                    e["repo"][:14],
                    f"[red]{e['error'][:30]}[/red]",
                )

            elements.append(Panel(error_table, title="⚠ Errors", border_style="red"))

        # ── Empty State ────────────────────────────────────────────
        if not self._reviews and not self._commits and not self._errors:
            empty_table = Table(show_header=False, box=None, padding=(0, 1))
            empty_table.add_column("", style="dim")
            empty_table.add_row("   Waiting for git events from the event bus...")
            empty_table.add_row("   Launch a CodeReviewBot or MultiRepoReviewBot to start.")
            elements.append(
                Panel(
                    empty_table,
                    title="📝 Code Review Dashboard",
                    border_style="dim",
                )
            )

        # Combine all sections
        content = Group(*elements)
        self.update(
            Panel(content, title="📋 Live Code Review Dashboard", border_style="bright_blue")
        )

    @staticmethod
    def _status_icon(status: str) -> str:
        icons = {
            "running": "●",
            "completed": "✓",
            "failed": "✗",
            "cancelled": "◌",
            "pending": "○",
        }
        return icons.get(status, "?")

    @staticmethod
    def _status_text(status: str) -> str:
        colors = {
            "running": "[green]RUNNING[/green]",
            "completed": "[blue]COMPLETED[/blue]",
            "failed": "[red]FAILED[/red]",
            "cancelled": "[yellow]CANCELLED[/yellow]",
            "pending": "[dim]PENDING[/dim]",
        }
        return colors.get(status, status)

    @property
    def repos(self) -> dict[str, dict[str, Any]]:
        """Current repo states (for testing/inspection)."""
        return dict(self._repos)

    @property
    def reviews(self) -> list[dict[str, Any]]:
        """Recent reviews (for testing/inspection)."""
        return list(self._reviews)

    @property
    def commits(self) -> list[dict[str, Any]]:
        """Recent commits (for testing/inspection)."""
        return list(self._commits)

    @property
    def errors(self) -> list[dict[str, Any]]:
        """Recent errors (for testing/inspection)."""
        return list(self._errors)


# ──────────────────────────────────────────────
# System Monitor Grid (Quick Overview)
# ──────────────────────────────────────────────


class SystemMonitorGrid(Static):
    """Quick system stats overview: CPU, memory, disk, uptime.

    Renders as a Rich Panel with formatted stats. Updates every 5 seconds.
    """

    _cpu_last_idle: ClassVar[int | None] = None
    _cpu_last_total: ClassVar[int | None] = None

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._refresh_task: asyncio.Task[Any] | None = None

    def on_mount(self) -> None:
        self._refresh_task = asyncio.create_task(self._refresh_loop())

    def on_unmount(self) -> None:
        if self._refresh_task and not self._refresh_task.done():
            self._refresh_task.cancel()

    async def _refresh_loop(self) -> None:
        try:
            while True:
                self._update_stats()
                await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            pass

    def _update_stats(self) -> None:
        """Update the displayed system stats."""
        cpu_pct = self._get_cpu_usage()
        mem_info = self._get_memory_info()
        disk_info = self._get_disk_info()
        uptime = self._get_uptime()

        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Metric", style="cyan", no_wrap=True)
        table.add_column("Value", style="white")

        cpu_icon = "🟢" if cpu_pct < 50 else "🟡" if cpu_pct < 80 else "🔴"
        table.add_row(f"{cpu_icon} CPU", f"{cpu_pct:.1f}%")

        mem_icon = "🟢" if mem_info["pct"] < 50 else "🟡" if mem_info["pct"] < 80 else "🔴"
        table.add_row(
            f"{mem_icon} Memory",
            f"{mem_info['used_gb']:.1f}GB / {mem_info['total_gb']:.1f}GB ({mem_info['pct']:.0f}%)",
        )

        disk_icon = "🟢" if disk_info["pct"] < 50 else "🟡" if disk_info["pct"] < 80 else "🔴"
        table.add_row(
            f"{disk_icon} Disk",
            f"{disk_info['used_gb']:.1f}GB / {disk_info['total_gb']:.1f}GB "
            f"({disk_info['pct']:.0f}%)",
        )

        table.add_row("⏱ Uptime", uptime)

        self.update(Panel(table, title="📊 System Monitor"))

    @staticmethod
    def _get_cpu_usage() -> float:
        """Get CPU usage percentage."""
        try:
            if platform.system() == "Linux":
                with open("/proc/stat") as f:
                    line = f.readline().strip().split()
                if len(line) >= 5:
                    idle = int(line[4])
                    total = sum(int(v) for v in line[1:])
                    # Simple approximation: 100 - (idle / total * 100)
                    if (
                        SystemMonitorGrid._cpu_last_idle is not None
                        and SystemMonitorGrid._cpu_last_total is not None
                    ):
                        d_idle = idle - SystemMonitorGrid._cpu_last_idle
                        d_total = total - SystemMonitorGrid._cpu_last_total
                        if d_total > 0:
                            return 100.0 * (1.0 - d_idle / d_total)
                    SystemMonitorGrid._cpu_last_idle = idle
                    SystemMonitorGrid._cpu_last_total = total
            return 0.0
        except (FileNotFoundError, PermissionError):
            return 0.0

    @staticmethod
    def _get_memory_info() -> dict[str, float]:
        """Get memory usage info."""
        result = {"total_gb": 0.0, "used_gb": 0.0, "pct": 0.0}
        try:
            if platform.system() == "Linux":
                with open("/proc/meminfo") as f:
                    meminfo = {}
                    for line in f:
                        parts = line.split(":")
                        if len(parts) == 2:
                            meminfo[parts[0].strip()] = parts[1].strip()

                total_kb = int(meminfo.get("MemTotal", "0").split()[0])
                available_kb = int(meminfo.get("MemAvailable", "0").split()[0])
                if total_kb > 0:
                    result["total_gb"] = total_kb / (1024 * 1024)
                    used_kb = total_kb - available_kb
                    result["used_gb"] = used_kb / (1024 * 1024)
                    result["pct"] = (used_kb / total_kb) * 100
            else:
                # macOS
                import psutil  # Optional on macOS

                mem = psutil.virtual_memory()
                result["total_gb"] = mem.total / (1024**3)
                result["used_gb"] = mem.used / (1024**3)
                result["pct"] = mem.percent
        except (FileNotFoundError, ImportError):
            pass
        return result

    @staticmethod
    def _get_disk_info() -> dict[str, float]:
        """Get disk usage info."""
        result = {"total_gb": 0.0, "used_gb": 0.0, "pct": 0.0}
        try:
            usage = shutil.disk_usage("/")
            result["total_gb"] = usage.total / (1024**3)
            result["used_gb"] = usage.used / (1024**3)
            result["pct"] = (usage.used / usage.total) * 100
        except (FileNotFoundError, PermissionError):
            pass
        return result

    @staticmethod
    def _get_uptime() -> str:
        """Get system uptime string."""
        try:
            if platform.system() == "Linux":
                with open("/proc/uptime") as f:
                    seconds = float(f.read().split()[0])
            else:
                result = subprocess.run(
                    ["sysctl", "-n", "kern.boottime"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                # Parse boot time from sysctl output
                import re

                match = re.search(r"sec = (\d+)", result.stdout)
                if match:
                    boot_sec = int(match.group(1))
                    seconds = time.time() - boot_sec
                else:
                    return "Unknown"

            days, remainder = divmod(int(seconds), 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes = remainder // 60

            parts = []
            if days > 0:
                parts.append(f"{days}d")
            if hours > 0:
                parts.append(f"{hours}h")
            parts.append(f"{minutes}m")
            return " ".join(parts)

        except (FileNotFoundError, subprocess.TimeoutExpired, ValueError):
            return "Unknown"
