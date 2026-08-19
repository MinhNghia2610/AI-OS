"""Tests for the DockerPlugin (aios/plugins/docker.py).

Uses a fake shell backend so no real Docker daemon is required.
"""

from __future__ import annotations

import pytest

from aios.plugins.base import PluginContext
from aios.plugins.docker import DockerPlugin
from aios.plugins.shell import ShellPlugin, ShellResult


class FakeShell:
    """Scripted ShellPlugin replacement that records commands."""

    def __init__(
        self, results: dict[str, ShellResult] | None = None, default: ShellResult | None = None
    ):
        self.results = results or {}
        self.default = default or ShellResult(return_code=0, stdout="")
        self.commands: list[str] = []
        self.destroyed = False

    async def run(
        self, command: str, cwd: str | None = None, timeout: int | None = None
    ) -> ShellResult:
        self.commands.append(command)
        if command in self.results:
            return self.results[command]
        # Fall back on prefix matching for inspect-style commands
        for key, result in self.results.items():
            if key in command:
                return result
        return self.default

    async def destroy(self) -> None:
        self.destroyed = True


def _ctx(config: dict | None = None) -> PluginContext:
    return PluginContext(plugin_id="docker", data_dir="/tmp", config=config or {})


async def _make_plugin(
    shell: FakeShell | None = None,
    config: dict | None = None,
) -> DockerPlugin:
    plugin = DockerPlugin(shell_plugin=shell)
    await plugin.init(_ctx(config))
    return plugin


class TestMetadata:
    """Plugin identity."""

    def test_identity(self) -> None:
        plugin = DockerPlugin()
        assert plugin.id == "docker"
        assert plugin.plugin_type.value == "tool"
        assert "docker.ps" in plugin.capabilities
        assert "docker.compose_up" in plugin.capabilities


class TestInitHealth:
    """init and health."""

    async def test_init_success(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="24.0.0\n")}
        )
        plugin = await _make_plugin(shell)
        assert plugin._initialized is True
        assert plugin._docker_host == "unix:///var/run/docker.sock"

    async def test_init_uses_config_host(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell, {"docker_host": "tcp://localhost:2375"})
        assert plugin._docker_host == "tcp://localhost:2375"

    async def test_init_failure_raises(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(
                    return_code=1, stderr="cannot connect"
                )
            }
        )
        with pytest.raises(RuntimeError, match="Docker not available"):
            await _make_plugin(shell)

    async def test_init_exception_raises(self) -> None:
        shell = FakeShell(results={"docker info --format '{{.ServerVersion}}'": ShellResult()})

        async def _boom(command, cwd=None, timeout=None):
            raise OSError("docker binary missing")

        shell.run = _boom  # type: ignore[method-assign]
        with pytest.raises(RuntimeError, match="Failed to initialize"):
            await _make_plugin(shell)

    async def test_init_creates_own_shell(self, monkeypatch) -> None:
        async def _fake_run(self, command, cwd=None, timeout=None):
            return ShellResult(stdout="24.0.0")

        monkeypatch.setattr(ShellPlugin, "run", _fake_run)
        plugin = DockerPlugin()
        await plugin.init(_ctx())
        assert plugin._shell is not None
        assert plugin._shell._config["allowed_commands"] == ["docker", "docker-compose"]
        await plugin.destroy()

    async def test_destroy(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        await plugin.destroy()
        assert plugin._initialized is False
        assert shell.destroyed is True

    async def test_health_not_initialized(self) -> None:
        plugin = DockerPlugin()
        result = await plugin.health()
        assert result.healthy is False

    async def test_health_ok(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker version --format '{{.Server.Version}}'": ShellResult(stdout="25.0.0\n"),
                "docker info --format '{{json .}}'": ShellResult(
                    stdout='{"ContainersRunning": 2, "Containers": 5, "Images": 8}'
                ),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.health()
        assert result.healthy is True
        assert result.metrics["version"] == "25.0.0"
        assert result.metrics["containers_running"] == 2

    async def test_health_version_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker version --format '{{.Server.Version}}'": ShellResult(
                    return_code=1, stderr="daemon down"
                ),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.health()
        assert result.healthy is False
        assert "daemon down" in result.message

    async def test_health_info_bad_json(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker version --format '{{.Server.Version}}'": ShellResult(stdout="1\n"),
                "docker info --format '{{json .}}'": ShellResult(stdout="not json"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.health()
        assert result.healthy is True  # falls back gracefully

    async def test_health_exception(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)

        async def _boom(command, cwd=None, timeout=None):
            raise RuntimeError("crash")

        shell.run = _boom  # type: ignore[method-assign]
        result = await plugin.health()
        assert result.healthy is False
        assert "crash" in result.message


class TestContainers:
    """Container operations."""

    async def test_ps_success(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker ps": ShellResult(
                    stdout="abc123def456\tweb\tnginx:alpine\tUp 2 hours"
                    "\t0.0.0.0:80->80/tcp\t2 hours ago"
                ),
            }
        )
        plugin = await _make_plugin(shell)
        containers = await plugin.ps()
        assert len(containers) == 1
        assert containers[0]["id"] == "abc123def456"
        assert containers[0]["name"] == "web"
        assert containers[0]["image"] == "nginx:alpine"

    async def test_ps_all_and_filters(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        await plugin.ps(all_containers=True, filters={"name": "myapp", "status": "running"})
        cmd = shell.commands[-1]
        assert "-a" in cmd
        assert "--filter name=myapp" in cmd
        assert "--filter status=running" in cmd

    async def test_ps_failure_returns_empty(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker ps": ShellResult(return_code=1, stderr="cannot reach daemon"),
            }
        )
        plugin = await _make_plugin(shell)
        assert await plugin.ps() == []

    async def test_run_container_success(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker inspect": ShellResult(stdout="running"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.run_container("nginx:alpine", name="web", detach=True)
        assert result["success"] is True
        assert result["name"] == "web"
        assert result["status"] == "running"
        assert "--name web" in shell.commands[-2]

    async def test_run_container_full_options(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        await plugin.run_container(
            "python:3.12",
            command="python app.py",
            ports={"8080": "80"},
            volumes=["/data:/app/data"],
            env={"DEBUG": "1"},
            rm=True,
            detach=False,
        )
        cmd = shell.commands[-2]
        assert "--rm" in cmd
        assert "-p 8080:80" in cmd
        assert "-v /data:/app/data" in cmd
        assert "-e DEBUG=1" in cmd
        assert "python app.py" in cmd
        assert not cmd.startswith("docker run -d")

    async def test_run_container_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker run": ShellResult(return_code=125, stderr="port already in use"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.run_container("nginx:alpine")
        assert result["success"] is False
        assert "port already in use" in result["error"]

    async def test_run_container_inspect_failure_defaults_status(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker inspect": ShellResult(return_code=1, stderr="no such container"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.run_container("nginx:alpine")
        assert result["success"] is True
        assert result["status"] == "started"

    async def test_run_container_image_denied(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell, {"allowed_images": ["nginx:alpine"]})
        with pytest.raises(ValueError, match="not in the allowed list"):
            await plugin.run_container("evil:latest")

    async def test_stop_container(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        assert await plugin.stop_container("abc123", timeout=5) is True
        assert "docker stop -t 5 abc123" in shell.commands[-1]

    async def test_stop_container_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker stop": ShellResult(return_code=1, stderr="no such container"),
            }
        )
        plugin = await _make_plugin(shell)
        assert await plugin.stop_container("missing") is False

    async def test_container_logs(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker logs": ShellResult(stdout="line1\nline2\n"),
            }
        )
        plugin = await _make_plugin(shell)
        logs = await plugin.container_logs("abc123", tail=50)
        assert "line1" in logs
        cmd = shell.commands[-1]
        assert "--tail 50" in cmd

    async def test_container_logs_follow_and_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker logs -f": ShellResult(return_code=1, stderr="boom"),
            }
        )
        plugin = await _make_plugin(shell)
        logs = await plugin.container_logs("abc123", follow=True)
        assert logs == "boom"


class TestImages:
    """Image operations."""

    async def test_list_images(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker images": ShellResult(stdout="img123\tnginx\talpine\t25MB\t2 days ago"),
            }
        )
        plugin = await _make_plugin(shell)
        images = await plugin.list_images()
        assert len(images) == 1
        assert images[0]["repository"] == "nginx"
        assert images[0]["tag"] == "alpine"

    async def test_list_images_filter_and_failure(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        await plugin.list_images(filter_name="nginx")
        assert "--filter reference=nginx" in shell.commands[-1]

        shell2 = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker images": ShellResult(return_code=1, stderr="err"),
            }
        )
        plugin2 = await _make_plugin(shell2)
        assert await plugin2.list_images() == []

    async def test_pull_image_success_and_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker pull": ShellResult(stdout="Pulled!"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.pull_image("python:3.12")
        assert result["success"] is True
        assert "Pulled!" in result["message"]

        shell2 = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker pull": ShellResult(return_code=1, stderr="not found"),
            }
        )
        plugin2 = await _make_plugin(shell2)
        result2 = await plugin2.pull_image("ghost:latest")
        assert result2["success"] is False

    async def test_pull_image_platform(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        await plugin.pull_image("python:3.12", platform="linux/arm64")
        assert "--platform linux/arm64" in shell.commands[-1]

    async def test_build_image(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        result = await plugin.build_image("/build", "myapp:latest")
        assert result["success"] is True
        assert "-t myapp:latest" in shell.commands[-1]

        await plugin.build_image(
            "/build", "myapp:latest",
            dockerfile="Custom.dockerfile", build_args={"VERSION": "1.2"},
        )
        assert "-f Custom.dockerfile" in shell.commands[-1]
        assert "--build-arg VERSION=1.2" in shell.commands[-1]

    async def test_build_image_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker build": ShellResult(return_code=1, stderr="build failed"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.build_image("/build", "bad:latest")
        assert result["success"] is False
        assert "build failed" in result["error"]


class TestCompose:
    """Docker Compose operations."""

    async def test_compose_up(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        result = await plugin.compose_up("/proj")
        assert result["success"] is True
        cmd = shell.commands[-1]
        assert "docker compose up -d" in cmd

    async def test_compose_up_custom_file_and_services(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        await plugin.compose_up(
            "/proj", file="compose.prod.yml", detach=False, services=["api", "db"]
        )
        cmd = shell.commands[-1]
        assert "-f compose.prod.yml" in cmd
        assert "up" in cmd
        assert "api" in cmd and "db" in cmd

    async def test_compose_up_uses_config_dir(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell, {"compose_dir": "/cfg"})
        await plugin.compose_up()
        assert "docker compose up -d" in shell.commands[-1]

    async def test_compose_up_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker compose up": ShellResult(return_code=1, stderr="syntax error"),
            }
        )
        plugin = await _make_plugin(shell)
        result = await plugin.compose_up("/proj")
        assert result["success"] is False
        assert "syntax error" in result["error"]

    async def test_compose_down(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        assert await plugin.compose_down("/proj", volumes=True) is True
        assert "docker compose down -v" in shell.commands[-1]

        assert await plugin.compose_down("/proj", file="compose.prod.yml") is True
        assert "-f compose.prod.yml" in shell.commands[-1]

    async def test_compose_ps(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker compose ps": ShellResult(
                    stdout="NAME\tSTATUS\tRUNNING\napi\tUp 2 hours\t2 hours\n"
                ),
            }
        )
        plugin = await _make_plugin(shell)
        services = await plugin.compose_ps("/proj")
        assert len(services) == 1
        assert services[0]["name"] == "api"
        assert services[0]["status"] == "Up 2 hours"

    async def test_compose_ps_failure(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker compose ps": ShellResult(return_code=1, stderr="no compose file"),
            }
        )
        plugin = await _make_plugin(shell)
        assert await plugin.compose_ps("/proj") == []


class TestSystemOps:
    """System-level operations."""

    async def test_info(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker version --format '{{json .}}'": ShellResult(
                    stdout='{"Server": {"Version": "25.0.1", "ApiVersion": "1.44"}}'
                ),
                "docker info --format '{{json .}}'": ShellResult(
                    stdout='{"Containers": 4, "ContainersRunning": 2, "ContainersPaused": 0, '
                    '"ContainersStopped": 2, "Images": 9, "Driver": "overlay2", "OSType": "linux", '
                    '"Architecture": "x86_64", "NCPU": 8, "MemTotal": 17179869184}'
                ),
                "docker system df --format '{{json .}}'": ShellResult(
                    stdout='{"LayersSize": 12345}'
                ),
            }
        )
        plugin = await _make_plugin(shell)
        info = await plugin.info()
        assert info["server_version"] == "25.0.1"
        assert info["api_version"] == "1.44"
        assert info["containers"] == 4
        assert info["containers_running"] == 2
        assert info["memory_mb"] == 16384  # 17179869184 // (1024*1024)
        assert info["disk_usage"] == 12345

    async def test_info_bad_json(self) -> None:
        shell = FakeShell(
            results={
                "docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n"),
                "docker version --format '{{json .}}'": ShellResult(stdout="garbage"),
                "docker info --format '{{json .}}'": ShellResult(stdout="garbage"),
                "docker system df --format '{{json .}}'": ShellResult(stdout="garbage"),
            }
        )
        plugin = await _make_plugin(shell)
        info = await plugin.info()
        assert info["server_version"] == "unknown"
        assert "containers" not in info

    async def test_prune(self) -> None:
        shell = FakeShell(
            results={"docker info --format '{{.ServerVersion}}'": ShellResult(stdout="1\n")}
        )
        plugin = await _make_plugin(shell)
        result = await plugin.prune()
        assert result["success"] is True
        assert "docker system prune -f" in shell.commands[-1]
        assert "-a" not in shell.commands[-1]

        await plugin.prune(all_unused=True)
        assert "-a" in shell.commands[-1]

    async def test_require_shell_raises(self) -> None:
        plugin = DockerPlugin()
        with pytest.raises(RuntimeError, match="not initialized"):
            plugin._require_shell()

    async def test_get_timeout_default_and_custom(self, monkeypatch) -> None:
        async def _fake_run(self, command, cwd=None, timeout=None):
            return ShellResult(stdout="24.0.0")

        monkeypatch.setattr(ShellPlugin, "run", _fake_run)
        plugin = DockerPlugin()
        assert plugin._get_timeout() == 120
        await plugin.init(_ctx({"default_timeout": 30}))
        assert plugin._get_timeout() == 30
        await plugin.destroy()
