"""File System Plugin — safe file I/O operations for AIOS agents.

Provides controlled file system access with:
- Path restriction (only allowed directories)
- File size limits
- Binary/text mode support
- Recursive directory listing
- Path traversal prevention

Usage:
    plugin = FileSystemPlugin()
    await plugin.init(PluginContext(plugin_id="fs", data_dir="/tmp", config={}))
    content = await plugin.read_file("/tmp/test.txt")
    files = await plugin.list_directory("/tmp")
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, cast

from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType

logger = logging.getLogger("aios.plugins.fs")

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB default


class FileSystemPlugin(AIOSPlugin):
    """Plugin for safe file system read/write operations.

    Provides secure file I/O with path traversal protection,
    file size limits, and configurable allowed directories.

    Configuration (via PluginContext.config):
        allowed_paths: List of directories that can be accessed.
            If empty, only the data_dir from PluginContext is allowed.
        max_file_size: Maximum file size in bytes (default: 10 MB).
        read_only: If True, write operations are disabled (default: False).
    """

    @property
    def id(self) -> str:
        return "filesystem"

    @property
    def name(self) -> str:
        return "File System Plugin"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return [
            "filesystem.read",
            "filesystem.write",
            "filesystem.list",
            "filesystem.exists",
            "filesystem.mkdir",
            "filesystem.stat",
        ]

    def __init__(self) -> None:
        self._data_dir: str = "/tmp"
        self._config: dict[str, Any] = {}
        self._initialized = False

    async def init(self, context: PluginContext) -> None:
        """Initialize the filesystem plugin."""
        self._data_dir = context.data_dir
        self._config = context.config

        # Ensure the data directory exists
        Path(self._data_dir).mkdir(parents=True, exist_ok=True)

        self._initialized = True
        logger.info(
            "FileSystemPlugin initialized (data_dir=%s, read_only=%s)",
            self._data_dir,
            self._is_read_only(),
        )

    async def destroy(self) -> None:
        """Clean up resources."""
        self._initialized = False
        logger.info("FileSystemPlugin destroyed")

    async def health(self) -> HealthStatus:
        """Check if the filesystem plugin is operational."""
        if not self._initialized:
            return HealthStatus(
                healthy=False,
                message="FileSystemPlugin not initialized",
            )
        try:
            test_path = Path(self._data_dir) / ".aios_health_check"
            test_path.write_text("ok")
            test_path.unlink(missing_ok=True)
            return HealthStatus(
                healthy=True,
                message=f"File system operational (data_dir: {self._data_dir})",
            )
        except Exception as e:
            return HealthStatus(
                healthy=False,
                message=f"File system health check failed: {e}",
            )

    # ── Public API ──────────────────────────────────────────────────

    async def read_file(
        self,
        path: str,
        encoding: str = "utf-8",
        max_size: int | None = None,
    ) -> str:
        """Read a text file and return its contents.

        Args:
            path: Path to the file to read.
            encoding: File encoding (default: utf-8).
            max_size: Maximum bytes to read. Uses config max_file_size if None.

        Returns:
            The file contents as a string.

        Raises:
            FileNotFoundError: If the file doesn't exist.
            ValueError: If the path is not allowed or file exceeds size limit.
            PermissionError: If the file can't be read.
        """
        resolved = self._resolve_path(path)
        self._validate_file_size(resolved, max_size)
        content = resolved.read_text(encoding=encoding)
        logger.debug("Read file: %s (%d bytes)", resolved, len(content))
        return content

    async def write_file(
        self,
        path: str,
        content: str,
        encoding: str = "utf-8",
    ) -> int:
        """Write content to a text file.

        Args:
            path: Path to the file to write.
            content: Content to write.
            encoding: File encoding (default: utf-8).

        Returns:
            Number of bytes written.

        Raises:
            ValueError: If the path is not allowed or plugin is read-only.
            OSError: If the file can't be written.
        """
        if self._is_read_only():
            raise ValueError("FileSystemPlugin is in read-only mode")

        resolved = self._resolve_path(path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        bytes_written = resolved.write_text(content, encoding=encoding)
        logger.debug("Wrote file: %s (%d bytes)", resolved, bytes_written)
        return bytes_written

    async def list_directory(
        self,
        path: str,
        pattern: str | None = None,
        recursive: bool = False,
    ) -> list[dict[str, Any]]:
        """List files and directories in a path.

        Args:
            path: Directory path to list.
            pattern: Optional glob pattern to filter (e.g., "*.py").
            recursive: Whether to recurse into subdirectories.

        Returns:
            List of dicts with name, path, type (file/dir), size, and modified time.
        """
        resolved = self._resolve_path(path)
        if not resolved.is_dir():
            raise NotADirectoryError(f"Path is not a directory: {resolved}")

        entries: list[dict[str, Any]] = []

        if pattern:
            if recursive:
                iterator = resolved.rglob(pattern)
            else:
                iterator = resolved.glob(pattern)
        else:
            if recursive:
                iterator = resolved.rglob("*")
            else:
                iterator = resolved.iterdir()

        for entry in sorted(iterator):
            try:
                stat = entry.stat()
                entries.append(
                    {
                        "name": entry.name,
                        "path": str(entry.relative_to(resolved)),
                        "full_path": str(entry),
                        "type": "directory" if entry.is_dir() else "file",
                        "size": stat.st_size,
                        "modified": stat.st_mtime,
                    }
                )
            except OSError:
                continue

        return entries

    async def exists(self, path: str) -> bool:
        """Check if a path exists.

        Args:
            path: Path to check.

        Returns:
            True if the path exists and is allowed.
        """
        try:
            resolved = self._resolve_path(path)
            return resolved.exists()
        except ValueError:
            return False

    async def mkdir(
        self,
        path: str,
        parents: bool = True,
        exist_ok: bool = True,
    ) -> bool:
        """Create a directory."""
        """Create a directory.

        Args:
            path: Directory path to create.
            parents: Whether to create parent directories.
            exist_ok: Whether to succeed if the directory already exists.

        Returns:
            True if the directory was created.

        Raises:
            ValueError: If the path is not allowed or plugin is read-only.
        """
        if self._is_read_only():
            raise ValueError("FileSystemPlugin is in read-only mode")

        resolved = self._resolve_path(path)
        resolved.mkdir(parents=parents, exist_ok=exist_ok)
        return True

    async def stat(self, path: str) -> dict[str, Any]:
        """Get file/directory statistics.

        Args:
            path: Path to stat.

        Returns:
            Dict with size, modified time, created time, type, and permissions.
        """
        resolved = self._resolve_path(path)
        stat_result = resolved.stat()
        return {
            "size": stat_result.st_size,
            "modified": stat_result.st_mtime,
            "created": stat_result.st_ctime,
            "type": "directory" if resolved.is_dir() else "file",
            "permissions": oct(stat_result.st_mode),
            "exists": resolved.exists(),
        }

    # ── Path Security ───────────────────────────────────────────────

    def _resolve_path(self, path: str) -> Path:
        """Resolve a path and validate it's within allowed directories.

        Args:
            path: The path to resolve.

        Returns:
            Resolved absolute Path.

        Raises:
            ValueError: If the path is not within allowed directories.
            FileNotFoundError: If the path doesn't exist.
        """
        resolved = Path(path).expanduser().resolve()

        # Build list of allowed directories
        allowed_paths = self._config.get("allowed_paths", [])
        allowed_dirs = [self._data_dir] + list(allowed_paths)
        allowed_resolved = [str(Path(d).expanduser().resolve()) for d in allowed_dirs]

        # Check if the resolved path is within any allowed directory
        path_str = str(resolved)
        is_allowed = any(
            path_str == d or path_str.startswith(d.rstrip("/") + "/") for d in allowed_resolved
        )

        if not is_allowed:
            raise ValueError(
                f"Path '{path}' resolves to '{path_str}' which is not in allowed paths: "
                f"{self._data_dir}{' + ' + ', '.join(allowed_paths) if allowed_paths else ''}"
            )

        return resolved

    def _validate_file_size(self, path: Path, max_size: int | None = None) -> None:
        """Validate that a file doesn't exceed the size limit."""
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        limit = max_size or self._config.get("max_file_size", MAX_FILE_SIZE)
        file_size = path.stat().st_size

        if file_size > limit:
            raise ValueError(
                f"File '{path}' is {file_size} bytes, exceeding the limit of {limit} bytes"
            )

    def _is_read_only(self) -> bool:
        return cast(bool, self._config.get("read_only", False))


class FileSystemError(Exception):
    """Raised when a filesystem operation fails."""
