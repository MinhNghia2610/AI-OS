"""Plugin sandbox — isolated subprocess execution environment.

Provides process-level isolation for running plugins in a sandboxed
environment with resource limits, timeouts, and controlled I/O.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("aios.plugins.sandbox")

_SANDBOX_WORKER = """
import importlib.util
import json
import os
import sys


def _run() -> None:
    try:
        raw = sys.stdin.read()
        command = json.loads(raw)
    except (json.JSONDecodeError, OSError) as e:
        result = {"success": False, "error": f"Failed to read command: {e}"}
        sys.stdout.write(json.dumps(result))
        sys.stdout.flush()
        return

    action = command.get("action", "")
    module_path = command.get("module_path", "")
    class_name = command.get("class_name", "")

    if action == "init":
        try:
            spec = importlib.util.spec_from_file_location(
                "sandboxed_plugin", module_path
            )
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot load module from {module_path}")

            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            plugin_class = getattr(module, class_name)
            plugin = plugin_class()

            result = {
                "success": True,
                "output": {
                    "plugin_id": plugin.id,
                    "name": plugin.name,
                    "version": plugin.version,
                    "type": plugin.plugin_type.value,
                    "capabilities": list(plugin.capabilities),
                },
            }
        except Exception as e:
            result = {"success": False, "error": f"{type(e).__name__}: {e}"}
    elif action == "probe":
        result = {
            "success": True,
            "output": {
                "python_version": sys.version,
                "platform": sys.platform,
            },
        }
    else:
        result = {"success": False, "error": f"Unknown action: {action}"}

    sys.stdout.write(json.dumps(result))
    sys.stdout.flush()


if __name__ == "__main__":
    _run()
"""


class SandboxError(Exception):
    """Raised when a sandbox operation fails."""


class SandboxTimeoutError(SandboxError):
    """Raised when a sandboxed operation exceeds its time limit."""


@dataclass
class SandboxResult:
    """Result of a sandboxed execution."""

    success: bool
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0


class SubprocessSandbox:
    """Sandbox that executes plugin operations in an isolated subprocess.

    Provides process-level isolation with:
    - Timeout enforcement (kills hung subprocesses)
    - Resource limits (CPU time, virtual memory via resource module)
    - Controlled stdin/stdout JSON communication
    - Automatic cleanup

    The sandbox runner script is embedded in the module as a string
    to avoid filesystem dependencies and keep the deployment self-contained.
    """

    def __init__(
        self,
        timeout_seconds: int = 30,
        max_memory_mb: int = 256,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_memory_mb = max_memory_mb

    async def probe(self) -> SandboxResult:
        """Run a simple probe to verify the sandbox is working.

        Returns:
            SandboxResult with Python version and platform info.
        """
        return await self._run(action="probe")

    async def init_plugin(
        self,
        module_path: str,
        class_name: str,
    ) -> SandboxResult:
        """Initialize a plugin inside the sandbox.

        The sandbox loads the plugin module, instantiates the class,
        and returns metadata about the plugin.

        Args:
            module_path: Path to the plugin's Python module file.
            class_name: Name of the AIOSPlugin subclass to instantiate.

        Returns:
            SandboxResult with plugin metadata on success.
        """
        return await self._run(
            action="init",
            module_path=module_path,
            class_name=class_name,
        )

    async def _run(self, **kwargs: Any) -> SandboxResult:
        """Execute a sandboxed operation with the given parameters."""
        start_time = time.monotonic()

        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                _SANDBOX_WORKER,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # _set_process_limits handles all platforms (Linux + macOS)
                preexec_fn=_set_process_limits,
            )

            command = json.dumps(kwargs)
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(command.encode()),
                    timeout=self.timeout_seconds,
                )
            except TimeoutError:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
                duration = (time.monotonic() - start_time) * 1000
                return SandboxResult(
                    success=False,
                    error=f"Sandbox timeout after {self.timeout_seconds}s",
                    duration_ms=duration,
                )

            duration = (time.monotonic() - start_time) * 1000

            if proc.returncode != 0:
                stderr_text = stderr.decode().strip()
                msg = stderr_text or f"Exit code {proc.returncode}"
                return SandboxResult(
                    success=False,
                    error=f"Sandbox process failed: {msg}",
                    duration_ms=duration,
                )

            try:
                result = json.loads(stdout.decode())
            except json.JSONDecodeError as e:
                return SandboxResult(
                    success=False,
                    error=f"Sandbox output parse error: {e}",
                    output={"raw_stdout": stdout.decode()[:500]},
                    duration_ms=duration,
                )

            return SandboxResult(
                success=result.get("success", False),
                output=result.get("output", {}),
                error=result.get("error"),
                duration_ms=duration,
            )

        except Exception as e:
            duration = (time.monotonic() - start_time) * 1000
            return SandboxResult(
                success=False,
                error=f"Sandbox error: {e}",
                duration_ms=duration,
            )


def _set_process_limits() -> None:
    """Set resource limits for the sandboxed subprocess (Unix / macOS).

    Limits CPU time and virtual memory to prevent runaway processes.
    Works on both Linux and macOS by handling OS-specific differences.

    On macOS:
    - ``RLIMIT_CPU`` is supported and limits CPU time in seconds.
    - ``RLIMIT_AS`` is NOT supported on macOS — we skip it gracefully.
    - ``RLIMIT_DATA`` is used instead to limit heap memory.
    """
    try:
        import platform as _platform
        import resource  # noqa: PLC0415

        # CPU time limit: 30 seconds (works on all Unix, including macOS)
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
        except (OSError, ValueError, ResourceWarning):
            pass

        # Virtual memory limit
        max_mem = 256 * 1024 * 1024  # 256 MB

        if _platform.system() == "Darwin":
            # macOS: Use RLIMIT_DATA instead of RLIMIT_AS
            # RLIMIT_AS is not supported on macOS
            try:
                resource.setrlimit(resource.RLIMIT_DATA, (max_mem, max_mem))
            except (OSError, ValueError, ResourceWarning):
                pass

            # Also try RLIMIT_RSS (resident set size) on macOS
            try:
                resource.setrlimit(resource.RLIMIT_RSS, (max_mem, max_mem))
            except (OSError, ValueError, ResourceWarning, AttributeError):
                pass
        else:
            # Linux and other Unix: Use RLIMIT_AS (address space)
            try:
                resource.setrlimit(resource.RLIMIT_AS, (max_mem, max_mem))
            except (OSError, ValueError, ResourceWarning):
                pass

        # Number of child processes (prevent fork bombs)
        try:
            resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
        except (OSError, ValueError, ResourceWarning):
            pass

        # Number of open file descriptors
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
        except (OSError, ValueError, ResourceWarning):
            pass

    except (ImportError, OSError, ValueError):
        pass
