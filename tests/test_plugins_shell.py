"""Tests for the ShellPlugin (aios/plugins/shell.py)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from aios.plugins.base import PluginContext
from aios.plugins.shell import _DENIED_COMMANDS, ShellPlugin, ShellResult


def _ctx(config: dict | None = None) -> PluginContext:
    return PluginContext(plugin_id="shell", data_dir="/tmp", config=config or {})


async def _init_plugin(config: dict | None = None) -> ShellPlugin:
    plugin = ShellPlugin()
    await plugin.init(_ctx(config))
    return plugin


class TestMetadata:
    """Plugin identity and ShellResult."""

    def test_identity(self) -> None:
        plugin = ShellPlugin()
        assert plugin.id == "shell"
        assert plugin.plugin_type.value == "tool"
        assert "shell.run" in plugin.capabilities

    def test_shell_result_success_property(self) -> None:
        assert ShellResult(return_code=0).success is True
        assert ShellResult(return_code=1).success is False
        assert ShellResult(return_code=0, timed_out=True).success is False

    def test_shell_result_to_dict(self) -> None:
        data = ShellResult(return_code=2, stdout="out", stderr="err").to_dict()
        assert data["return_code"] == 2
        assert data["success"] is False
        assert data["stdout"] == "out"

    def test_deny_list_has_critical_entries(self) -> None:
        assert "sudo" in _DENIED_COMMANDS
        assert "dd" in _DENIED_COMMANDS


class TestLifecycle:
    """init/destroy/health."""

    async def test_init_and_destroy(self) -> None:
        plugin = await _init_plugin({"default_timeout": 5})
        assert plugin._initialized is True
        assert plugin._get_timeout() == 5
        await plugin.destroy()
        assert plugin._initialized is False

    async def test_health_uninitialized(self) -> None:
        plugin = ShellPlugin()
        result = await plugin.health()
        assert result.healthy is False

    async def test_health_ok(self) -> None:
        plugin = await _init_plugin()
        result = await plugin.health()
        assert result.healthy is True
        assert "operational" in result.message

    async def test_health_failed_command(self, monkeypatch) -> None:
        plugin = await _init_plugin()

        async def _bad_run(self, command, timeout=None, **kwargs):
            return ShellResult(return_code=1, stderr="boom")

        monkeypatch.setattr(ShellPlugin, "run", _bad_run)
        result = await plugin.health()
        assert result.healthy is False

    async def test_health_exception(self, monkeypatch) -> None:
        plugin = await _init_plugin()

        async def _raise(self, command, timeout=None, **kwargs):
            raise RuntimeError("nope")

        monkeypatch.setattr(ShellPlugin, "run", _raise)
        result = await plugin.health()
        assert result.healthy is False
        assert "nope" in result.message


class TestValidation:
    """Security validation of commands."""

    async def test_empty_command_raises(self) -> None:
        plugin = await _init_plugin()
        with pytest.raises(ValueError, match="empty"):
            plugin._validate_command("")

    async def test_whitespace_command_raises(self) -> None:
        plugin = await _init_plugin()
        with pytest.raises(ValueError, match="empty"):
            plugin._validate_command("   ")

    @pytest.mark.parametrize("cmd", ["sudo ls", "chmod 777 x", "dd if=/dev/zero of=x"])
    async def test_denied_commands_raise(self, cmd: str) -> None:
        plugin = await _init_plugin()
        with pytest.raises(ValueError, match="denied"):
            plugin._validate_command(cmd)

    async def test_denied_multiword_pattern(self) -> None:
        plugin = await _init_plugin()
        with pytest.raises(ValueError, match="denied pattern"):
            plugin._validate_command("echo hi; rm -rf /")

    async def test_custom_deny_list(self) -> None:
        plugin = await _init_plugin({"deny_list": ["git push", "touch"]})
        with pytest.raises(ValueError, match="deny list"):
            plugin._validate_command("touch x")
        with pytest.raises(ValueError, match="denied pattern"):
            plugin._validate_command("echo; git push origin main")

    async def test_allowed_commands_whitelist(self) -> None:
        plugin = await _init_plugin({"allowed_commands": ["ls", "echo"]})
        plugin._validate_command("ls -la")  # allowed
        with pytest.raises(ValueError, match="not in the allowed list"):
            plugin._validate_command("cat /etc/passwd")

    async def test_unbalanced_quotes_falls_back(self) -> None:
        plugin = await _init_plugin()
        plugin._validate_command('echo "unbalanced')
        with pytest.raises(ValueError, match="denied"):
            plugin._validate_command('sudo "unbalanced')


class TestRun:
    """Command execution."""

    async def test_run_success(self) -> None:
        plugin = await _init_plugin()
        result = await plugin.run("echo hello")
        assert result.success is True
        assert "hello" in result.stdout
        assert result.duration_ms >= 0

    async def test_run_failure(self) -> None:
        plugin = await _init_plugin()
        result = await plugin.run("exit 3")
        assert result.success is False
        assert result.return_code == 3

    async def test_run_captures_stderr(self) -> None:
        plugin = await _init_plugin()
        result = await plugin.run("echo oops 1>&2")
        assert "oops" in result.stderr

    async def test_run_with_env(self) -> None:
        plugin = await _init_plugin()
        result = await plugin.run("echo $MY_VAR", env={"MY_VAR": "custom"})
        assert "custom" in result.stdout

    async def test_run_with_cwd(self, temp_dir: Path) -> None:
        plugin = await _init_plugin()
        result = await plugin.run("pwd", cwd=str(temp_dir))
        assert str(temp_dir) in result.stdout

    async def test_run_timeout(self) -> None:
        plugin = await _init_plugin({"default_timeout": 30})
        result = await plugin.run("sleep 5", timeout=1)
        assert result.timed_out is True
        assert result.success is False
        assert "timed out" in result.stderr

    async def test_run_timeout_kills_process(self) -> None:
        plugin = await _init_plugin()
        start = asyncio.get_event_loop().time()
        result = await plugin.run("sleep 10", timeout=1)
        elapsed = asyncio.get_event_loop().time() - start
        assert result.timed_out is True
        assert elapsed < 8  # killed, not left to finish

    async def test_run_validation_error_bubbles(self) -> None:
        plugin = await _init_plugin()
        with pytest.raises(ValueError, match="denied"):
            await plugin.run("sudo ls")

    async def test_run_workdir_violation(self) -> None:
        plugin = await _init_plugin({"allowed_workdirs": ["/tmp"]})
        with pytest.raises(ValueError, match="not in allowed paths"):
            await plugin.run("ls", cwd="/etc")

    async def test_run_workdir_allowed(self, temp_dir: Path) -> None:
        plugin = await _init_plugin({"allowed_workdirs": [str(temp_dir)]})
        result = await plugin.run("echo ok", cwd=str(temp_dir))
        assert result.success is True

    async def test_run_creation_exception_captured(self, monkeypatch) -> None:
        plugin = await _init_plugin()

        async def _boom(*args, **kwargs):
            raise OSError("fork failed")

        monkeypatch.setattr(asyncio, "create_subprocess_shell", _boom)
        result = await plugin.run("echo hi")
        assert result.success is False
        assert "Execution error" in result.stderr

    async def test_run_max_output_truncated(self) -> None:
        plugin = await _init_plugin({"max_output_length": 5})
        result = await plugin.run("echo abcdefghij")
        assert len(result.stdout) <= 5


class TestRunAsyncAndPing:
    """Background execution and ping."""

    async def test_run_async_denied_returns_none(self) -> None:
        plugin = await _init_plugin()
        proc = await plugin.run_async("sudo ls")
        assert proc is None

    async def test_run_async_starts_process(self) -> None:
        plugin = await _init_plugin()
        proc = await plugin.run_async("echo background")
        assert proc is not None
        await proc.wait()
        assert proc.returncode == 0

    async def test_ping_ok(self) -> None:
        plugin = await _init_plugin()
        assert await plugin.ping() is True

    async def test_ping_failure(self, monkeypatch) -> None:
        plugin = await _init_plugin()

        async def _bad(self, command, timeout=None, **kwargs):
            raise RuntimeError("broken")

        monkeypatch.setattr(ShellPlugin, "run", _bad)
        assert await plugin.ping() is False


class TestWorkdirResolution:
    """Working directory resolution."""

    async def test_default_workdir_is_home(self, monkeypatch) -> None:
        plugin = await _init_plugin()
        monkeypatch.setenv("HOME", "/custom/home")
        assert plugin._resolve_workdir(None) == "/custom/home"

    async def test_workdir_no_allowed_dirs(self, temp_dir: Path) -> None:
        plugin = await _init_plugin()
        assert plugin._resolve_workdir(str(temp_dir)) == str(temp_dir)

    async def test_get_allowed_commands(self) -> None:
        plugin = await _init_plugin({"allowed_commands": ["ls"]})
        assert plugin._get_allowed_commands() == ["ls"]
