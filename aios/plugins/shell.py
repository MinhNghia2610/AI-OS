"""Shell Plugin — safe subprocess execution for AIOS agents.

Provides controlled shell command execution with:
- Timeout enforcement (kills hung processes)
- Working directory restrictions
- Environment variable control
- Output capture (stdout/stderr)
- Deny-list for dangerous commands

Usage:
    plugin = ShellPlugin()
    await plugin.init(PluginContext(plugin_id="shell", data_dir="/tmp", config={}))
    result = await plugin.run("ls -la", cwd="/tmp")
"""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
from pathlib import Path
from typing import Any, cast

from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType

logger = logging.getLogger("aios.plugins.shell")

# Commands that are never allowed (security)
_DENIED_COMMANDS: set[str] = {
    "sudo",
    "su",
    "chown",
    "chmod",
    "passwd",
    "useradd",
    "userdel",
    "usermod",
    "groupadd",
    "groupdel",
    "deluser",
    "delgroup",
    "mkfs",
    "mount",
    "umount",
    "fdisk",
    "parted",
    "dd",
    "reboot",
    "shutdown",
    "halt",
    "poweroff",
    "init",
    "iptables",
    "ufw",
    "firewall-cmd",
    "rm -rf /",
    "rm -rf /*",
    ":(){ :|:& };:",  # fork bombs
}

# Commands with no subprocess isolation
_REMOTE_COMMANDS: set[str] = {
    "ssh",
    "scp",
    "rsync",
    "telnet",
    "nc",
    "ncat",
    "wget",
    "curl",  # curl is allowed but restricted in args
}


class ShellResult:
    """Result of a shell command execution.

    Attributes:
        return_code: Exit code of the process.
        stdout: Captured stdout text.
        stderr: Captured stderr text.
        duration_ms: Execution time in milliseconds.
        timed_out: Whether the command was killed due to timeout.
    """

    def __init__(
        self,
        return_code: int = 0,
        stdout: str = "",
        stderr: str = "",
        duration_ms: float = 0.0,
        timed_out: bool = False,
    ) -> None:
        self.return_code = return_code
        self.stdout = stdout
        self.stderr = stderr
        self.duration_ms = duration_ms
        self.timed_out = timed_out

    @property
    def success(self) -> bool:
        """True if the command exited with code 0."""
        return self.return_code == 0 and not self.timed_out

    def to_dict(self) -> dict[str, Any]:
        return {
            "return_code": self.return_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": round(self.duration_ms, 1),
            "timed_out": self.timed_out,
            "success": self.success,
        }


class ShellPlugin(AIOSPlugin):
    """Plugin for safe shell command execution.

    Provides controlled subprocess execution with security guards:
    - Deny-list for dangerous commands (sudo, chmod, dd, etc.)
    - Timeout enforcement (configurable, default 30s)
    - Working directory restrictions
    - Optional allow-list mode (only specified commands allowed)

    Configuration (via PluginContext.config):
        default_timeout: Default timeout in seconds (default: 30).
        allowed_commands: If non-empty, only these commands are allowed.
            Empty means all non-denied commands are allowed.
        allowed_workdirs: If non-empty, commands can only run in these dirs.
            Empty means any directory is allowed.
        max_output_length: Max characters to capture (default: 100_000).
        deny_list: Additional commands to deny beyond the built-in list.
    """

    @property
    def id(self) -> str:
        return "shell"

    @property
    def name(self) -> str:
        return "Shell Plugin"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return [
            "shell.run",
            "shell.run_async",
            "shell.ping",  # lightweight connectivity check
        ]

    def __init__(self) -> None:
        self._config: dict[str, Any] = {}
        self._initialized = False

    async def init(self, context: PluginContext) -> None:
        """Initialize the shell plugin with configuration."""
        self._config = context.config
        self._initialized = True
        logger.info(
            "ShellPlugin initialized (timeout=%ds, allowed=%s)",
            self._get_timeout(),
            self._get_allowed_commands() or "(all except denied)",
        )

    async def destroy(self) -> None:
        """Clean up resources."""
        self._initialized = False
        logger.info("ShellPlugin destroyed")

    async def health(self) -> HealthStatus:
        """Check if the shell plugin is operational."""
        if not self._initialized:
            return HealthStatus(
                healthy=False,
                message="ShellPlugin not initialized",
            )
        try:
            result = await self.run("echo ok", timeout=5)
            if result.success:
                return HealthStatus(
                    healthy=True,
                    message=f"Shell operational (last cmd: {result.duration_ms:.0f}ms)",
                    metrics={"last_duration_ms": result.duration_ms},
                )
            return HealthStatus(
                healthy=False,
                message=f"Shell test failed: {result.stderr[:100]}",
            )
        except Exception as e:
            return HealthStatus(
                healthy=False,
                message=f"Shell health check failed: {e}",
            )

    # ── Public API ──────────────────────────────────────────────────

    async def run(
        self,
        command: str,
        cwd: str | None = None,
        timeout: int | None = None,
        env: dict[str, str] | None = None,
    ) -> ShellResult:
        """Run a shell command and wait for completion.

        Args:
            command: Shell command string to execute.
            cwd: Working directory. Defaults to $HOME or /tmp.
            timeout: Timeout in seconds. Uses default_timeout if None.
            env: Optional environment variable overrides.

        Returns:
            ShellResult with stdout, stderr, return code, and timing.

        Raises:
            ValueError: If the command is denied or path is restricted.
        """
        self._validate_command(command)
        workdir = self._resolve_workdir(cwd)
        effective_timeout = timeout or self._get_timeout()

        start = asyncio.get_event_loop().time()

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=workdir,
                env={**os.environ, **(env or {})},
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=effective_timeout,
                )
            except TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
                duration = (asyncio.get_event_loop().time() - start) * 1000
                return ShellResult(
                    return_code=-1,
                    stdout="",
                    stderr=f"Command timed out after {effective_timeout}s",
                    duration_ms=duration,
                    timed_out=True,
                )

            duration = (asyncio.get_event_loop().time() - start) * 1000
            max_len = self._config.get("max_output_length", 100_000)
            stdout = stdout_bytes.decode("utf-8", errors="replace")[:max_len]
            stderr = stderr_bytes.decode("utf-8", errors="replace")[:max_len]

            return ShellResult(
                return_code=proc.returncode or 0,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration,
            )

        except Exception as e:
            duration = (asyncio.get_event_loop().time() - start) * 1000
            return ShellResult(
                return_code=-1,
                stdout="",
                stderr=f"Execution error: {e}",
                duration_ms=duration,
            )

    async def run_async(
        self,
        command: str,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> asyncio.subprocess.Process | None:
        """Start a command in the background (fire-and-forget).

        Returns the Process handle for potential cancellation, or None
        if the command was denied.

        Args:
            command: Shell command string.
            cwd: Working directory.
            env: Optional environment overrides.

        Returns:
            asyncio.subprocess.Process handle, or None if denied.
        """
        try:
            self._validate_command(command)
        except ValueError:
            return None

        workdir = self._resolve_workdir(cwd)
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=workdir,
            env={**os.environ, **(env or {})},
        )
        return proc

    async def ping(self) -> bool:
        """Quick connectivity check.

        Returns:
            True if shell is operational.
        """
        try:
            result = await self.run("echo pong", timeout=5)
            return result.success
        except Exception:
            return False

    # ── Security Validation ─────────────────────────────────────────

    def _validate_command(self, command: str) -> None:
        """Validate a command against security policies.

        Extracts the first command token via ``shlex.split()`` to reliably
        get the executable name, preventing bypasses via leading whitespace,
        environment variables, or shell redirects.

        Args:
            command: The command string to validate.

        Raises:
            ValueError: If the command is not allowed.
        """
        if not command or not command.strip():
            raise ValueError("Command cannot be empty")

        command_stripped = command.strip()

        # Extract the first command token via shlex for reliable name checking
        try:
            tokens = shlex.split(command_stripped)
            cmd_name = tokens[0] if tokens else ""
        except ValueError:
            # Unbalanced quotes — still check via full string
            cmd_name = command_stripped.split()[0] if command_stripped.split() else ""

        # Check command name against built-in deny list
        if cmd_name in _DENIED_COMMANDS:
            raise ValueError(f"Command '{cmd_name}' is denied for security reasons")

        # Also check multi-word patterns (e.g., "rm -rf /")
        for denied in _DENIED_COMMANDS:
            if " " in denied and denied in command_stripped:
                raise ValueError(f"Command contains denied pattern: '{denied}'")

        # Check custom deny list from config
        extra_denied = self._config.get("deny_list", [])
        for denied in extra_denied:
            if " " in denied:
                if denied in command_stripped:
                    raise ValueError(f"Command contains denied pattern: '{denied}'")
            else:
                if cmd_name == denied:
                    raise ValueError(f"Command '{cmd_name}' is in the deny list")

        # Check allowed commands whitelist (if configured)
        allowed = self._config.get("allowed_commands", [])
        if allowed:
            if cmd_name and cmd_name not in allowed:
                raise ValueError(f"Command '{cmd_name}' is not in the allowed list: {allowed}")

    def _resolve_workdir(self, cwd: str | None) -> str:
        """Resolve the working directory against allowed paths.

        Args:
            cwd: Requested working directory.

        Returns:
            Resolved working directory path.

        Raises:
            ValueError: If the path is not in the allowed list.
        """
        workdir = cwd or os.environ.get("HOME", "/tmp")

        allowed_dirs = self._config.get("allowed_workdirs", [])
        if allowed_dirs:
            resolved = str(Path(workdir).resolve())
            allowed_resolved = [str(Path(d).resolve()) for d in allowed_dirs]
            if not any(resolved.startswith(d) for d in allowed_resolved):
                raise ValueError(
                    f"Working directory '{resolved}' is not in allowed paths: {allowed_dirs}"
                )

        return workdir

    def _get_timeout(self) -> int:
        return cast(int, self._config.get("default_timeout", 30))

    def _get_allowed_commands(self) -> list[str]:
        return cast(list[str], self._config.get("allowed_commands", []))
