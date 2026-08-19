"""Docker Plugin — Docker container and image management for AIOS agents.

Provides Docker operations via the Docker CLI (subprocess):
- Container management (list, run, stop, logs)
- Image management (list, pull, build)
- Docker Compose management (up, down, ps)
- System info and health checks

Uses the Docker CLI via subprocess (no docker-py dependency needed).

Usage:
    plugin = DockerPlugin(shell_plugin=shell_instance)
    await plugin.init(PluginContext(plugin_id="docker", data_dir="/tmp", config={}))
    containers = await plugin.ps()
    result = await plugin.run_container("nginx:alpine", ports={"80": "8080"})
"""

from __future__ import annotations

import json
import logging
import shlex
from typing import Any, cast

from aios.plugins.base import AIOSPlugin, HealthStatus, PluginContext, PluginType
from aios.plugins.shell import ShellPlugin

logger = logging.getLogger("aios.plugins.docker")


class DockerPlugin(AIOSPlugin):
    """Plugin for Docker container and image management.

    Wraps Docker CLI commands through a ShellPlugin for safe
    subprocess execution. All operations are validated for
    security before execution.

    Configuration (via PluginContext.config):
        docker_host: Docker daemon socket (default: unix:///var/run/docker.sock).
        default_timeout: Default command timeout in seconds (default: 120).
        max_containers: Maximum containers to list (default: 50).
        allowed_images: If non-empty, only these images can be run.
        compose_dir: Default directory for docker-compose files.
    """

    @property
    def id(self) -> str:
        return "docker"

    @property
    def name(self) -> str:
        return "Docker Plugin"

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def plugin_type(self) -> PluginType:
        return PluginType.TOOL

    @property
    def capabilities(self) -> list[str]:
        return [
            "docker.ps",
            "docker.images",
            "docker.run",
            "docker.stop",
            "docker.logs",
            "docker.pull",
            "docker.build",
            "docker.compose_up",
            "docker.compose_down",
            "docker.compose_ps",
            "docker.info",
            "docker.prune",
        ]

    def __init__(self, shell_plugin: ShellPlugin | None = None) -> None:
        self._shell: ShellPlugin | None = shell_plugin
        self._config: dict[str, Any] = {}
        self._initialized = False
        self._docker_host: str = "unix:///var/run/docker.sock"

    async def init(self, context: PluginContext) -> None:
        """Initialize the Docker plugin.

        Args:
            context: Plugin context with config.

        Raises:
            RuntimeError: If Docker is not available or shell plugin not provided.
        """
        self._config = context.config
        self._docker_host = self._config.get("docker_host", "unix:///var/run/docker.sock")

        # Create a dedicated shell plugin if none provided
        if self._shell is None:
            self._shell = ShellPlugin()
            await self._shell.init(
                PluginContext(
                    plugin_id="docker-shell",
                    data_dir=context.data_dir,
                    config={
                        "default_timeout": self._config.get("default_timeout", 120),
                        "allowed_commands": ["docker", "docker-compose"],
                        "max_output_length": 200_000,
                    },
                )
            )

        # Verify Docker is available
        try:
            result = await self._shell.run("docker info --format '{{.ServerVersion}}'", timeout=15)
            if not result.success:
                raise RuntimeError(f"Docker not available: {result.stderr[:200]}")
            docker_version = result.stdout.strip()
            logger.info(
                "DockerPlugin initialized (Docker v%s, host=%s)",
                docker_version,
                self._docker_host,
            )
        except Exception as e:
            raise RuntimeError(f"Failed to initialize DockerPlugin: {e}") from e

        self._initialized = True

    async def destroy(self) -> None:
        """Clean up resources."""
        self._initialized = False
        if self._shell:
            await self._shell.destroy()
        logger.info("DockerPlugin destroyed")

    async def health(self) -> HealthStatus:
        """Check Docker daemon health.

        Returns:
            HealthStatus with Docker version and container stats.
        """
        if not self._initialized or not self._shell:
            return HealthStatus(healthy=False, message="DockerPlugin not initialized")

        try:
            version_result = await self._shell.run(
                "docker version --format '{{.Server.Version}}'", timeout=10
            )
            info_result = await self._shell.run("docker info --format '{{json .}}'", timeout=10)

            if not version_result.success:
                return HealthStatus(
                    healthy=False,
                    message=f"Docker not responding: {version_result.stderr[:100]}",
                )

            metrics: dict[str, Any] = {
                "version": version_result.stdout.strip(),
            }
            if info_result.success:
                try:
                    info = json.loads(info_result.stdout)
                    metrics["containers_running"] = info.get("ContainersRunning", 0)
                    metrics["containers_total"] = info.get("Containers", 0)
                    metrics["images"] = info.get("Images", 0)
                except (json.JSONDecodeError, KeyError):
                    pass

            return HealthStatus(
                healthy=True,
                message=f"Docker v{metrics.get('version', 'unknown')} "
                f"({metrics.get('containers_running', '?')} running)",
                metrics=metrics,
            )

        except Exception as e:
            return HealthStatus(
                healthy=False,
                message=f"Docker health check failed: {e}",
            )

    # ── Container Operations ────────────────────────────────────────

    async def ps(
        self,
        all_containers: bool = False,
        filters: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """List Docker containers.

        Args:
            all_containers: Include stopped containers.
            filters: Filter dict (e.g., {"name": "myapp", "status": "running"}).

        Returns:
            List of container dicts with id, name, image, status, ports.
        """
        shell = self._require_shell()
        flag = "-a" if all_containers else ""

        filter_args = ""
        if filters:
            filter_args = " ".join(
                f"--filter {k}={shlex.quote(str(v))}" for k, v in filters.items()
            )

        format_str = "{{.ID}}\\t{{.Names}}\\t{{.Image}}\\t{{.Status}}\\t{{.Ports}}\\t{{.CreatedAt}}"
        cmd = f"docker ps {flag} {filter_args} --format '{format_str}' --no-trunc".strip()

        result = await shell.run(cmd, timeout=30)
        if not result.success:
            logger.warning("docker ps failed: %s", result.stderr)
            return []

        containers = []
        for line in result.stdout.strip().split("\n"):
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) >= 4:
                containers.append(
                    {
                        "id": parts[0][:12],
                        "name": parts[1] if len(parts) > 1 else "",
                        "image": parts[2] if len(parts) > 2 else "",
                        "status": parts[3] if len(parts) > 3 else "",
                        "ports": parts[4] if len(parts) > 4 else "",
                        "created": parts[5] if len(parts) > 5 else "",
                    }
                )

        return containers

    async def run_container(
        self,
        image: str,
        command: str | None = None,
        name: str | None = None,
        ports: dict[str, str] | None = None,
        volumes: list[str] | None = None,
        env: dict[str, str] | None = None,
        detach: bool = True,
        rm: bool = False,
    ) -> dict[str, Any]:
        """Run a Docker container.

        Args:
            image: Docker image name (e.g., "nginx:alpine").
            command: Command to run inside the container.
            name: Container name.
            ports: Port mappings (e.g., {"8080": "80"}).
            volumes: Volume mounts (e.g., ["/host/path:/container/path"]).
            env: Environment variables.
            detach: Run in background.
            rm: Remove container when stopped.

        Returns:
            Dict with container info (id, name, status).

        Raises:
            ValueError: If the image is not in the allowed list.
        """
        self._validate_image(image)
        shell = self._require_shell()

        args = ["docker run"]

        if detach:
            args.append("-d")
        if rm:
            args.append("--rm")
        if name:
            args.append(f"--name {shlex.quote(name)}")
        if ports:
            for host_port, container_port in ports.items():
                args.append(f"-p {host_port}:{container_port}")
        if volumes:
            for vol in volumes:
                args.append(f"-v {shlex.quote(vol)}")
        if env:
            for key, val in env.items():
                args.append(f"-e {key}={shlex.quote(val)}")

        args.append(image)
        if command:
            args.append(command)

        cmd = " ".join(args)
        result = await shell.run(cmd, timeout=self._get_timeout())

        if not result.success:
            return {
                "success": False,
                "error": result.stderr[:500],
                "image": image,
            }

        container_id = result.stdout.strip()[:12]

        # Get container status
        inspect_cmd = f"docker inspect {container_id} --format '{{.State.Status}}'"
        status_result = await shell.run(inspect_cmd, timeout=10)

        return {
            "success": True,
            "id": container_id,
            "name": name or container_id,
            "image": image,
            "status": status_result.stdout.strip() if status_result.success else "started",
        }

    async def stop_container(
        self,
        container_id: str,
        timeout: int = 10,
    ) -> bool:
        """Stop a running container.

        Args:
            container_id: Container ID or name.
            timeout: Seconds to wait before killing.

        Returns:
            True if stopped successfully.
        """
        shell = self._require_shell()
        result = await shell.run(
            f"docker stop -t {timeout} {shlex.quote(container_id)}",
            timeout=timeout + 10,
        )
        return result.success

    async def container_logs(
        self,
        container_id: str,
        tail: int = 100,
        follow: bool = False,
    ) -> str:
        """Get container logs.

        Args:
            container_id: Container ID or name.
            tail: Number of lines to show from the end.
            follow: Whether to stream logs (not supported in non-streaming mode).

        Returns:
            Log output as a string.
        """
        shell = self._require_shell()
        flag = "-f" if follow else ""
        result = await shell.run(
            f"docker logs {flag} --tail {tail} {shlex.quote(container_id)}",
            timeout=30,
        )
        return result.stdout if result.success else result.stderr

    # ── Image Operations ───────────────────────────────────────────

    async def list_images(
        self,
        filter_name: str | None = None,
    ) -> list[dict[str, Any]]:
        """List Docker images.

        Args:
            filter_name: Optional image name filter.

        Returns:
            List of image dicts with id, repository, tag, size, created.
        """
        shell = self._require_shell()
        filter_arg = f"--filter reference={shlex.quote(filter_name)}" if filter_name else ""

        format_str = "{{.ID}}\\t{{.Repository}}\\t{{.Tag}}\\t{{.Size}}\\t{{.CreatedAt}}"
        cmd = f"docker images {filter_arg} --format '{format_str}'".strip()

        result = await shell.run(cmd, timeout=30)
        if not result.success:
            return []

        images = []
        for line in result.stdout.strip().split("\n"):
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) >= 3:
                images.append(
                    {
                        "id": parts[0][:12],
                        "repository": parts[1],
                        "tag": parts[2],
                        "size": parts[3] if len(parts) > 3 else "",
                        "created": parts[4] if len(parts) > 4 else "",
                    }
                )

        return images

    async def pull_image(
        self,
        image: str,
        platform: str | None = None,
    ) -> dict[str, Any]:
        """Pull a Docker image.

        Args:
            image: Image name (e.g., "python:3.12-slim").
            platform: Target platform (e.g., "linux/amd64").

        Returns:
            Dict with image info.
        """
        self._validate_image(image)
        shell = self._require_shell()

        platform_arg = f"--platform {shlex.quote(platform)}" if platform else ""
        cmd = f"docker pull {platform_arg} {image}".strip()
        result = await shell.run(cmd, timeout=300)

        if not result.success:
            return {"success": False, "error": result.stderr[:500], "image": image}

        return {"success": True, "image": image, "message": result.stdout[:200]}

    async def build_image(
        self,
        path: str,
        tag: str,
        dockerfile: str = "Dockerfile",
        build_args: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Build a Docker image.

        Args:
            path: Build context path.
            tag: Image tag (e.g., "myapp:latest").
            dockerfile: Dockerfile name.
            build_args: Build arguments.

        Returns:
            Dict with build result.
        """
        shell = self._require_shell()

        args = [f"docker build -t {shlex.quote(tag)}"]
        if dockerfile and dockerfile != "Dockerfile":
            args.append(f"-f {shlex.quote(dockerfile)}")
        if build_args:
            for key, val in build_args.items():
                args.append(f"--build-arg {key}={shlex.quote(val)}")
        args.append(shlex.quote(path))

        result = await shell.run(" ".join(args), timeout=300)
        return {
            "success": result.success,
            "tag": tag,
            "output": result.stdout[-1000:] if result.stdout else "",
            "error": result.stderr[-500:] if result.stderr else "",
        }

    # ── Docker Compose Operations ───────────────────────────────────

    async def compose_up(
        self,
        project_dir: str | None = None,
        file: str = "docker-compose.yml",
        detach: bool = True,
        services: list[str] | None = None,
    ) -> dict[str, Any]:
        """Start Docker Compose services.

        Args:
            project_dir: Directory containing docker-compose.yml.
            file: Compose file name.
            detach: Run in background.
            services: Specific services to start.

        Returns:
            Dict with result info.
        """
        shell = self._require_shell()
        workdir = project_dir or self._config.get("compose_dir")

        cmd_parts = ["docker compose"]
        if file and file != "docker-compose.yml":
            cmd_parts.append(f"-f {shlex.quote(file)}")

        cmd_parts.append("up")
        if detach:
            cmd_parts.append("-d")

        if services:
            for svc in services:
                cmd_parts.append(shlex.quote(svc))

        result = await shell.run(" ".join(cmd_parts), cwd=workdir, timeout=self._get_timeout())
        return {
            "success": result.success,
            "output": result.stdout[-500:] if result.stdout else "",
            "error": result.stderr[-500:] if result.stderr else "",
        }

    async def compose_down(
        self,
        project_dir: str | None = None,
        file: str = "docker-compose.yml",
        volumes: bool = False,
    ) -> bool:
        """Stop Docker Compose services.

        Args:
            project_dir: Directory containing docker-compose.yml.
            file: Compose file name.
            volumes: Remove volumes.

        Returns:
            True if successful.
        """
        shell = self._require_shell()
        workdir = project_dir or self._config.get("compose_dir")

        cmd = ["docker compose"]
        if file and file != "docker-compose.yml":
            cmd.append(f"-f {shlex.quote(file)}")
        cmd.append("down")
        if volumes:
            cmd.append("-v")

        result = await shell.run(" ".join(cmd), cwd=workdir, timeout=60)
        return result.success

    async def compose_ps(
        self,
        project_dir: str | None = None,
        file: str = "docker-compose.yml",
    ) -> list[dict[str, Any]]:
        """List Compose services and their status.

        Args:
            project_dir: Directory containing docker-compose.yml.
            file: Compose file name.

        Returns:
            List of service status dicts.
        """
        shell = self._require_shell()
        workdir = project_dir or self._config.get("compose_dir")

        format_str = "{{.Name}}\\t{{.Status}}\\t{{.RunningFor}}"
        cmd = f"docker compose ps --format '{format_str}'"

        result = await shell.run(cmd, cwd=workdir, timeout=30)
        if not result.success:
            return []

        services = []
        for line in result.stdout.strip().split("\n"):
            if not line.strip() or line.startswith("NAME"):
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                services.append(
                    {
                        "name": parts[0],
                        "status": parts[1],
                        "running_for": parts[2] if len(parts) > 2 else "",
                    }
                )

        return services

    # ── System Operations ───────────────────────────────────────────

    async def info(self) -> dict[str, Any]:
        """Get Docker system information.

        Returns:
            Dict with Docker system info.
        """
        shell = self._require_shell()

        # Get version
        ver_result = await shell.run("docker version --format '{{json .}}'", timeout=15)
        # Get info
        info_result = await shell.run("docker info --format '{{json .}}'", timeout=15)
        # Get disk usage
        df_result = await shell.run("docker system df --format '{{json .}}'", timeout=15)

        info: dict[str, Any] = {}

        if ver_result.success:
            try:
                version_data = json.loads(ver_result.stdout)
                server = version_data.get("Server", {}) or {}
                info["server_version"] = server.get("Version", "unknown")
                info["api_version"] = server.get("ApiVersion", "unknown")
            except (json.JSONDecodeError, KeyError):
                info["server_version"] = "unknown"

        if info_result.success:
            try:
                docker_info = json.loads(info_result.stdout)
                info["containers"] = docker_info.get("Containers", 0)
                info["containers_running"] = docker_info.get("ContainersRunning", 0)
                info["containers_paused"] = docker_info.get("ContainersPaused", 0)
                info["containers_stopped"] = docker_info.get("ContainersStopped", 0)
                info["images"] = docker_info.get("Images", 0)
                info["storage_driver"] = docker_info.get("Driver", "unknown")
                info["os_type"] = docker_info.get("OSType", "unknown")
                info["architecture"] = docker_info.get("Architecture", "unknown")
                info["cpus"] = docker_info.get("NCPU", 0)
                info["memory_mb"] = docker_info.get("MemTotal", 0) // (1024 * 1024)
            except (json.JSONDecodeError, KeyError):
                pass

        if df_result.success:
            try:
                df_data = json.loads(df_result.stdout)
                info["disk_usage"] = df_data.get("LayersSize", 0)
            except (json.JSONDecodeError, KeyError):
                pass

        return info

    async def prune(self, all_unused: bool = False) -> dict[str, Any]:
        """Clean up unused Docker resources.

        Args:
            all_unused: Remove all unused resources (not just dangling).

        Returns:
            Dict with prune results.
        """
        shell = self._require_shell()
        flag = "-a" if all_unused else ""
        cmd = f"docker system prune -f {flag} --volumes".strip()
        result = await shell.run(cmd, timeout=120)

        return {
            "success": result.success,
            "output": result.stdout[:500] if result.stdout else "",
            "error": result.stderr[:500] if result.stderr else "",
        }

    # ── Internal ────────────────────────────────────────────────────

    def _require_shell(self) -> ShellPlugin:
        """Get the shell plugin, raising if unavailable."""
        if not self._initialized or not self._shell:
            raise RuntimeError("DockerPlugin not initialized. Call init() first.")
        return self._shell

    def _validate_image(self, image: str) -> None:
        """Validate that an image is allowed (if allow-list is configured)."""
        allowed = self._config.get("allowed_images", [])
        if allowed:
            if image not in allowed:
                raise ValueError(f"Image '{image}' is not in the allowed list: {allowed}")

    def _get_timeout(self) -> int:
        return cast(int, self._config.get("default_timeout", 120))
