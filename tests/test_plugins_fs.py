"""Tests for the FileSystemPlugin (aios/plugins/fs.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from aios.plugins.base import PluginContext
from aios.plugins.fs import MAX_FILE_SIZE, FileSystemPlugin


def _ctx(data_dir: str | Path, config: dict | None = None) -> PluginContext:
    return PluginContext(
        plugin_id="fs",
        data_dir=str(data_dir),
        config=config or {},
    )


async def _init_plugin(data_dir: str | Path, config: dict | None = None) -> FileSystemPlugin:
    plugin = FileSystemPlugin()
    await plugin.init(_ctx(data_dir, config))
    return plugin


class TestMetadata:
    """Plugin identity and capabilities."""

    def test_identity(self) -> None:
        plugin = FileSystemPlugin()
        assert plugin.id == "filesystem"
        assert plugin.name == "File System Plugin"
        assert plugin.version == "1.0.0"
        assert plugin.plugin_type.value == "tool"
        assert "filesystem.read" in plugin.capabilities
        assert "filesystem.write" in plugin.capabilities

    def test_uninitialized_health(self) -> None:
        plugin = FileSystemPlugin()
        # sync helper to inspect health without event loop
        import asyncio

        result = asyncio.run(plugin.health())
        assert result.healthy is False
        assert "not initialized" in result.message


class TestInitDestroy:
    """init/destroy lifecycle."""

    async def test_init_creates_data_dir(self, temp_dir: Path) -> None:
        nested = temp_dir / "nested" / "dir"
        await _init_plugin(nested)
        assert nested.exists()

    async def test_init_read_only_flag_logged(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir, {"read_only": True})
        assert plugin._is_read_only() is True

    async def test_destroy(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        await plugin.destroy()
        assert plugin._initialized is False

    async def test_health_ok(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        result = await plugin.health()
        assert result.healthy is True
        assert "operational" in result.message

    async def test_health_failure(self, temp_dir: Path, monkeypatch) -> None:
        plugin = await _init_plugin(temp_dir)

        def _boom(*args, **kwargs):
            raise OSError("permission denied")

        monkeypatch.setattr(Path, "write_text", _boom)
        result = await plugin.health()
        assert result.healthy is False
        assert "permission denied" in result.message


class TestReadWrite:
    """File read/write operations."""

    async def test_write_and_read_roundtrip(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "hello.txt"

        written = await plugin.write_file(str(target), "hello world")
        assert written == len("hello world")
        assert target.read_text() == "hello world"

        content = await plugin.read_file(str(target))
        assert content == "hello world"

    async def test_write_read_only_raises(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir, {"read_only": True})
        with pytest.raises(ValueError, match="read-only"):
            await plugin.write_file(str(temp_dir / "x.txt"), "data")

    async def test_write_creates_parent_dirs(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "a" / "b" / "c.txt"
        await plugin.write_file(str(target), "deep")
        assert target.read_text() == "deep"

    async def test_read_missing_file_raises(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        with pytest.raises(FileNotFoundError):
            await plugin.read_file(str(temp_dir / "missing.txt"))

    async def test_read_exceeds_size_limit(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir, {"max_file_size": 5})
        target = temp_dir / "big.txt"
        target.write_text("this is longer than five bytes")
        with pytest.raises(ValueError, match="exceeding the limit"):
            await plugin.read_file(str(target))

    async def test_read_explicit_max_size(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "medium.txt"
        target.write_text("0123456789")
        with pytest.raises(ValueError):
            await plugin.read_file(str(target), max_size=3)

    async def test_read_unreadable(self, temp_dir: Path, monkeypatch) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "locked.txt"
        target.write_text("data")

        def _boom(*args, **kwargs):
            raise PermissionError("denied")

        monkeypatch.setattr(Path, "read_text", _boom)
        with pytest.raises(PermissionError):
            await plugin.read_file(str(target))


class TestPathSecurity:
    """Path traversal protection."""

    async def test_absolute_path_outside_data_dir(self, temp_dir: Path, tmp_path: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        outside = tmp_path / "outside.txt"
        outside.write_text("secret")
        with pytest.raises(ValueError, match="not in allowed paths"):
            await plugin.read_file(str(outside))

    async def test_traversal_attempt(self, temp_dir: Path, tmp_path: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        (tmp_path / "secret.txt").write_text("secret")
        traversal = str(temp_dir / ".." / tmp_path.name / "secret.txt")
        with pytest.raises(ValueError, match="not in allowed paths"):
            await plugin.read_file(traversal)

    async def test_custom_allowed_paths(self, temp_dir: Path, tmp_path: Path) -> None:
        plugin = await _init_plugin(temp_dir, {"allowed_paths": [str(tmp_path)]})
        target = tmp_path / "ok.txt"
        target.write_text("allowed")
        content = await plugin.read_file(str(target))
        assert content == "allowed"

    async def test_exact_allowed_root(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        # The data dir itself is allowed
        assert plugin._resolve_path(str(temp_dir)) == temp_dir.resolve()

    async def test_exists_outside_returns_false(self, temp_dir: Path, tmp_path: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        assert await plugin.exists(str(tmp_path / "nope.txt")) is False

    async def test_exists_within(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "present.txt"
        target.write_text("x")
        assert await plugin.exists(str(target)) is True
        assert await plugin.exists(str(temp_dir / "absent.txt")) is False


class TestDirectoryOps:
    """Directory listing and creation."""

    async def test_list_directory(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        (temp_dir / "a.txt").write_text("a")
        (temp_dir / "b.txt").write_text("b")
        (temp_dir / "sub").mkdir()

        entries = await plugin.list_directory(str(temp_dir))
        names = {e["name"] for e in entries}
        assert names == {"a.txt", "b.txt", "sub"}
        by_name = {e["name"]: e for e in entries}
        assert by_name["a.txt"]["type"] == "file"
        assert by_name["a.txt"]["size"] == 1
        assert by_name["sub"]["type"] == "directory"

    async def test_list_pattern(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        (temp_dir / "a.py").write_text("x")
        (temp_dir / "b.txt").write_text("x")

        entries = await plugin.list_directory(str(temp_dir), pattern="*.py")
        assert [e["name"] for e in entries] == ["a.py"]

    async def test_list_recursive(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        nested = temp_dir / "sub" / "deep"
        nested.mkdir(parents=True)
        (nested / "c.py").write_text("x")

        entries = await plugin.list_directory(str(temp_dir), recursive=True)
        paths = {e["path"] for e in entries}
        assert "sub/deep/c.py" in paths

    async def test_list_not_directory(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "file.txt"
        target.write_text("x")
        with pytest.raises(NotADirectoryError):
            await plugin.list_directory(str(target))

    async def test_list_skips_unreadable(self, temp_dir: Path, monkeypatch) -> None:
        plugin = await _init_plugin(temp_dir)
        (temp_dir / "ok.txt").write_text("x")

        real_stat = Path.stat

        def _bad_stat(self, *args, **kwargs):
            if self.name == "bad.txt":
                raise OSError("stale handle")
            return real_stat(self, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", _bad_stat)
        (temp_dir / "bad.txt").write_text("y")
        entries = await plugin.list_directory(str(temp_dir))
        assert [e["name"] for e in entries] == ["ok.txt"]

    async def test_mkdir(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        assert await plugin.mkdir(str(temp_dir / "newdir")) is True
        assert (temp_dir / "newdir").is_dir()

    async def test_mkdir_read_only(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir, {"read_only": True})
        with pytest.raises(ValueError, match="read-only"):
            await plugin.mkdir(str(temp_dir / "x"))

    async def test_stat(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        target = temp_dir / "s.txt"
        target.write_text("abc")

        info = await plugin.stat(str(target))
        assert info["size"] == 3
        assert info["type"] == "file"
        assert info["exists"] is True
        assert info["permissions"].startswith("0o")

        dir_info = await plugin.stat(str(temp_dir))
        assert dir_info["type"] == "directory"


class TestInternals:
    """Internal helpers."""

    async def test_validate_file_size_missing(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        with pytest.raises(FileNotFoundError):
            plugin._validate_file_size(temp_dir / "missing")

    async def test_resolve_path_expands_user(self, temp_dir: Path, monkeypatch) -> None:
        plugin = await _init_plugin(temp_dir)
        monkeypatch.setenv("HOME", str(temp_dir))
        monkeypatch.delenv("USERPROFILE", raising=False)
        resolved = plugin._resolve_path("~/file.txt")
        assert resolved == (temp_dir / "file.txt").resolve()

    async def test_default_max_size_constant(self, temp_dir: Path) -> None:
        plugin = await _init_plugin(temp_dir)
        assert plugin._config.get("max_file_size", MAX_FILE_SIZE) == MAX_FILE_SIZE

    def test_filesystem_error_is_exception(self) -> None:
        from aios.plugins.fs import FileSystemError

        assert issubclass(FileSystemError, Exception)
