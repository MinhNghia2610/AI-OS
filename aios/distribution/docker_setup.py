"""Docker setup — Generate Dockerfile and docker-compose for AIOS."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DockerConfig:
    """Configuration for Docker containerization."""

    python_version: str = "3.12-slim"
    port: int = 8765
    expose_ports: list[int] = field(default_factory=lambda: [8765, 8766])
    volumes: list[str] = field(default_factory=lambda: ["aios_data:/root/.aios"])
    environment: dict[str, str] = field(default_factory=dict)
    install_dev: bool = False
    entrypoint: str = "aios"
    command: str = ""


DEFAULT_DOCKERFILE = """FROM python:{python_version}

LABEL maintainer="AIOS Contributors"
LABEL description="AIOS — Artificial Intelligence Operating System"
LABEL version="0.1.0"

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \\
    build-essential \\
    curl \\
    git \\
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Install AIOS
COPY . /app/
RUN pip install --no-cache-dir -e "{dev_spec}"

# Create AIOS directories
RUN mkdir -p /root/.aios/memory /root/.aios/plugins /root/.aios/config /root/.aios/logs

# Expose ports
{expose_ports}

# Set entrypoint
{entrypoint_cmd}

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \\
    CMD curl -f http://localhost:{port}/api/status || exit 1
"""

DEFAULT_COMPOSE = """version: "3.8"

services:
  aios:
    build:
      context: .
      dockerfile: Dockerfile
    container_name: aios
    ports:
{ports}
    volumes:
{volumes}
    environment:
{environment}
    restart: unless-stopped
    networks:
      - aios-network

  {extra_services}

volumes:
  aios_data:
    driver: local

networks:
  aios-network:
    driver: bridge
"""


def generate_dockerfile(config: DockerConfig | None = None) -> str:
    """Generate a Dockerfile for AIOS."""
    config = config or DockerConfig()

    dev_spec = ".[dev]" if config.install_dev else "."
    expose_lines = "\n".join(f"EXPOSE {port}" for port in config.expose_ports)
    entrypoint_cmd = f'ENTRYPOINT ["{config.entrypoint}"]'
    if config.command:
        entrypoint_cmd += f'\nCMD ["{config.command}"]'

    return DEFAULT_DOCKERFILE.format(
        python_version=config.python_version,
        dev_spec=dev_spec,
        expose_ports=expose_lines,
        entrypoint_cmd=entrypoint_cmd,
        port=config.port,
    )


def generate_docker_compose(
    config: DockerConfig | None = None,
    extra_services: str = "",
) -> str:
    """Generate a docker-compose.yml for AIOS."""
    config = config or DockerConfig()

    ports_lines = "\n".join(f'      - "{port}:{port}"' for port in config.expose_ports)
    volumes_lines = "\n".join(f'      - "{vol}"' for vol in config.volumes)
    env_lines = "\n".join(f"      {key}={value}" for key, value in config.environment.items())

    if not env_lines:
        env_lines = "      AIOS_LOG_LEVEL=info"

    return DEFAULT_COMPOSE.format(
        ports=ports_lines,
        volumes=volumes_lines,
        environment=env_lines,
        extra_services=extra_services,
    )


def generate_k8s_deployment(config: DockerConfig | None = None) -> dict[str, Any]:
    """Generate a Kubernetes deployment manifest."""
    config = config or DockerConfig()

    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "aios", "labels": {"app": "aios"}},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": "aios"}},
            "template": {
                "metadata": {"labels": {"app": "aios"}},
                "spec": {
                    "containers": [
                        {
                            "name": "aios",
                            "image": "aios:latest",
                            "ports": [{"containerPort": port} for port in config.expose_ports],
                            "env": [{"name": k, "value": v} for k, v in config.environment.items()],
                            "volumeMounts": [
                                {
                                    "name": "aios-data",
                                    "mountPath": "/root/.aios",
                                }
                            ],
                        }
                    ],
                    "volumes": [
                        {
                            "name": "aios-data",
                            "persistentVolumeClaim": {"claimName": "aios-pvc"},
                        }
                    ],
                },
            },
        },
    }
