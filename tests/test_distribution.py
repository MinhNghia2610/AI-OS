"""Tests for the Distribution phase (Phase 7)."""

from __future__ import annotations

from pathlib import Path

from aios.distribution.docker_setup import (
    DockerConfig,
    generate_docker_compose,
    generate_dockerfile,
    generate_k8s_deployment,
)
from aios.distribution.installer import InstallConfig, Installer

# ---------------------------------------------------------------------------
# Installer Tests
# ---------------------------------------------------------------------------


class TestInstaller:
    def test_create_directories(self, tmp_path):
        config = InstallConfig(install_dir=str(tmp_path / ".aios"))
        installer = Installer(config=config)
        result = installer._create_directories()
        assert result["success"]
        assert all(Path(d).exists() for d in result["created"])

    def test_init_project(self, tmp_path):
        config = InstallConfig(project_dir=str(tmp_path))
        installer = Installer(config=config)
        result = installer.init_project(project_name="test-project")
        assert result["success"]
        assert result["project_name"] == "test-project"

    def test_init_project_creates_config(self, tmp_path):
        config = InstallConfig(project_dir=str(tmp_path))
        installer = Installer(config=config)
        result = installer.init_project()
        assert result["success"]
        assert Path(result["config"]).exists()

    def test_init_project_creates_gitignore(self, tmp_path):
        config = InstallConfig(project_dir=str(tmp_path))
        installer = Installer(config=config)
        result = installer.init_project()
        assert result["success"]
        assert (tmp_path / ".gitignore").exists()

    def test_verify_installation(self):
        installer = Installer()
        result = installer.verify_installation()
        assert "checks" in result
        assert result["checks"]["python_version"]

    def test_install_without_dirs(self, tmp_path):
        config = InstallConfig(
            install_dir=str(tmp_path / ".aios"),
            create_dirs=True,
            create_symlink=False,
            install_completions=False,
            init_shell_rc=False,
            install_desktop_shell=False,
        )
        installer = Installer(config=config)
        result = installer.install()
        assert result["success"]


# ---------------------------------------------------------------------------
# Docker Tests
# ---------------------------------------------------------------------------


class TestDockerSetup:
    def test_generate_dockerfile_default(self):
        dockerfile = generate_dockerfile()
        assert "FROM python:3.12-slim" in dockerfile
        assert "EXPOSE 8765" in dockerfile
        assert 'ENTRYPOINT ["aios"]' in dockerfile

    def test_generate_dockerfile_custom(self):
        config = DockerConfig(
            python_version="3.13-slim",
            expose_ports=[8000, 9000],
            entrypoint="python",
            command="-m aios.jarvis.server",
        )
        dockerfile = generate_dockerfile(config)
        assert "FROM python:3.13-slim" in dockerfile
        assert "EXPOSE 8000" in dockerfile
        assert 'ENTRYPOINT ["python"]' in dockerfile
        assert 'CMD ["-m aios.jarvis.server"]' in dockerfile

    def test_generate_dockerfile_with_dev(self):
        config = DockerConfig(install_dev=True)
        dockerfile = generate_dockerfile(config)
        assert ".[dev]" in dockerfile

    def test_generate_compose_default(self):
        compose = generate_docker_compose()
        assert "aios:" in compose
        assert "8765" in compose
        assert "restart: unless-stopped" in compose

    def test_generate_compose_with_env(self):
        config = DockerConfig(
            environment={"AIOS_LOG_LEVEL": "debug", "AIOS_PORT": "8765"},
        )
        compose = generate_docker_compose(config)
        assert "AIOS_LOG_LEVEL=debug" in compose
        assert "AIOS_PORT=8765" in compose

    def test_generate_compose_with_extra_services(self):
        compose = generate_docker_compose(extra_services="redis:\n  image: redis:7")
        assert "redis:" in compose

    def test_generate_k8s_deployment(self):
        deployment = generate_k8s_deployment()
        assert deployment["apiVersion"] == "apps/v1"
        assert deployment["kind"] == "Deployment"
        assert deployment["metadata"]["name"] == "aios"
        assert deployment["spec"]["replicas"] == 1
        assert deployment["spec"]["selector"]["matchLabels"]["app"] == "aios"
