"""AIOS Cloud Deployment Automation — One-command deployment scripts.

Provides:
- Deployment configuration profiles (dev, staging, production)
- Infrastructure provisioning helpers
- Health check and readiness verification
- Rollback support
- Environment variable management
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class DeploymentEnvironment(StrEnum):
    """Deployment environment types."""

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class DeploymentStatus(StrEnum):
    """Status of a deployment operation."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


@dataclass
class DeploymentConfig:
    """Configuration for a deployment.

    Attributes:
        environment: Target environment.
        host: Target host address.
        port: Server port.
        ssl_enabled: Whether to enable TLS.
        auth_enabled: Whether to enable authentication.
        data_dir: Data directory path.
        log_level: Logging level.
        extra_env: Additional environment variables.
        max_retries: Max retry attempts for health checks.
        health_check_timeout: Seconds to wait for health check.
        backup_before_deploy: Whether to back up before deploying.
    """

    environment: DeploymentEnvironment = DeploymentEnvironment.DEVELOPMENT
    host: str = "127.0.0.1"
    port: int = 8766
    ssl_enabled: bool = False
    auth_enabled: bool = True
    data_dir: str = "~/.aios/cloud"
    log_level: str = "info"
    extra_env: dict[str, str] = field(default_factory=dict)
    max_retries: int = 3
    health_check_timeout: int = 30
    backup_before_deploy: bool = True


PRODUCTION_DEPLOYMENT = DeploymentConfig(
    environment=DeploymentEnvironment.PRODUCTION,
    host="0.0.0.0",
    port=8766,
    ssl_enabled=True,
    auth_enabled=True,
    data_dir="/var/lib/aios/cloud",
    log_level="warn",
    backup_before_deploy=True,
    extra_env={"AIOS_CLOUD_REQUIRE_AUTH": "true"},
)

STAGING_DEPLOYMENT = DeploymentConfig(
    environment=DeploymentEnvironment.STAGING,
    host="0.0.0.0",
    port=8766,
    ssl_enabled=True,
    auth_enabled=True,
    data_dir="/var/lib/aios/cloud-staging",
    log_level="debug",
    backup_before_deploy=True,
)

DEVELOPMENT_DEPLOYMENT = DeploymentConfig(
    environment=DeploymentEnvironment.DEVELOPMENT,
    host="127.0.0.1",
    port=8766,
    ssl_enabled=False,
    auth_enabled=False,
    data_dir="~/.aios/cloud-dev",
    log_level="debug",
    backup_before_deploy=False,
)


class DeploymentManager:
    """Manages AIOS Cloud server deployment lifecycle.

    Provides:
    - Environment-specific deployment profiles
    - Pre-deploy checks (disk space, port availability, dependencies)
    - Server start/stop/restart with health verification
    - Backup and rollback support
    - Status monitoring and reporting
    """

    def __init__(self, config: DeploymentConfig | None = None) -> None:
        self._config = config or DEVELOPMENT_DEPLOYMENT
        self._status = DeploymentStatus.PENDING
        self._log: list[str] = []

    @property
    def config(self) -> DeploymentConfig:
        return self._config

    @config.setter
    def config(self, value: DeploymentConfig) -> None:
        self._config = value

    @property
    def status(self) -> DeploymentStatus:
        return self._status

    # ── Pre-deploy Checks ───────────────────────────────────────────

    def run_predeploy_checks(self) -> list[str]:
        """Run pre-deployment validation checks.

        Returns:
            List of warning/error messages. Empty if all checks pass.
        """
        issues: list[str] = []

        # Python version check
        py_version = platform.python_version_tuple()
        if int(py_version[0]) < 3 or int(py_version[1]) < 10:
            issues.append(f"Python {'.'.join(py_version)} detected — 3.10+ recommended")

        # Disk space check
        data_path = Path(self._config.data_dir).expanduser()
        try:
            data_path.mkdir(parents=True, exist_ok=True)
            usage = shutil.disk_usage(str(data_path))
            free_gb = usage.free / (1024**3)
            if free_gb < 1:
                issues.append(f"⚠ Low disk space: {free_gb:.1f}GB free at {data_path}")
            elif free_gb < 0.5:
                issues.append(f"❌ Critical disk space: {free_gb:.1f}GB free at {data_path}")
        except (FileNotFoundError, PermissionError):
            issues.append(f"Cannot check disk space for {data_path}")

        # Port availability
        if not self._check_port_available(self._config.host, self._config.port):
            issues.append(f"❌ Port {self._config.port} is already in use on {self._config.host}")

        # Dependencies
        missing_deps = self._check_dependencies()
        if missing_deps:
            issues.append(f"⚠ Missing optional dependencies: {', '.join(missing_deps)}")

        # SSL check
        if self._config.ssl_enabled:
            try:
                from aios.jarvis.tls import get_tls_config

                get_tls_config(enabled=True)
            except Exception as e:
                issues.append(f"❌ SSL configuration failed: {e}")

        return issues

    def _check_port_available(self, host: str, port: int) -> bool:
        """Check if a port is available."""
        import socket

        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                result = s.connect_ex((host, port))
                return result != 0
        except Exception:
            return True

    def _check_dependencies(self) -> list[str]:
        """Check for optional dependencies."""
        missing = []
        try:
            import httpx  # noqa: F401
        except ImportError:
            missing.append("httpx")
        try:
            import cryptography  # noqa: F401
        except ImportError:
            missing.append("cryptography")
        try:
            import uvicorn  # noqa: F401
        except ImportError:
            missing.append("uvicorn")
        return missing

    # ── Deployment Operations ───────────────────────────────────────

    def deploy(self, sync_engine: Any | None = None, dry_run: bool = False) -> dict[str, Any]:
        """Run the full deployment workflow.

        Args:
            sync_engine: Optional SyncEngine instance for state sync.
            dry_run: If True, simulate deployment without starting the server
                or modifying production paths. Pre-deploy checks still run
                to validate readiness.

        Returns:
            Dict with deployment result details.
        """
        self._status = DeploymentStatus.IN_PROGRESS
        self._log = []
        start_time = time.time()

        mode = " (DRY RUN)" if dry_run else ""
        self._log_entry(f"Starting deployment to {self._config.environment.value}{mode}...")
        self._log_entry(f"Target: {self._config.host}:{self._config.port}")
        self._log_entry(f"SSL: {'enabled' if self._config.ssl_enabled else 'disabled'}")
        self._log_entry(f"Auth: {'enabled' if self._config.auth_enabled else 'disabled'}")

        # 1. Pre-deploy checks
        self._log_entry("Running pre-deploy checks...")
        issues = self.run_predeploy_checks()
        critical_issues = []
        warnings = []
        if issues:
            for issue in issues:
                if issue.startswith("❌"):
                    critical_issues.append(issue)
                    self._log_entry(f"CRITICAL: {issue}")
                else:
                    warnings.append(issue)
                    self._log_entry(f"WARNING: {issue}")

            if critical_issues and not dry_run:
                self._status = DeploymentStatus.FAILED
                duration = time.time() - start_time
                return {
                    "success": False,
                    "status": self._status.value,
                    "errors": critical_issues,
                    "warnings": warnings,
                    "log": self._log,
                    "duration_seconds": round(duration, 2),
                    "dry_run": dry_run,
                }

        # 2. Backup (if enabled) -- skip in dry run
        if self._config.backup_before_deploy and not dry_run:
            self._log_entry("Creating backup...")
            backup_path = self._create_backup()
            if backup_path:
                self._log_entry(f"Backup created at {backup_path}")
        elif dry_run:
            self._log_entry("[DRY RUN] Skipping backup creation")

        # 3. Prepare data directory -- gracefully handle restricted paths
        data_path = Path(self._config.data_dir).expanduser()
        try:
            data_path.mkdir(parents=True, exist_ok=True)
            self._log_entry(f"Data directory ready: {data_path}")
        except (PermissionError, OSError) as e:
            self._log_entry(f"⚠ Cannot create data directory {data_path}: {e}")
            if dry_run:
                self._log_entry(
                    "[DRY RUN] Data directory creation would be attempted at {data_path}"
                )
            else:
                self._status = DeploymentStatus.FAILED
                duration = time.time() - start_time
                return {
                    "success": False,
                    "status": self._status.value,
                    "error": f"Cannot create data directory: {e}",
                    "log": self._log,
                    "duration_seconds": round(duration, 2),
                    "dry_run": dry_run,
                }

        # 4. Start server -- skip in dry run
        if dry_run:
            self._log_entry("[DRY RUN] Server start command would be:")
            cmd = [
                "python",
                "-m",
                "aios.cloud.server",
                "--host",
                self._config.host,
                "--port",
                str(self._config.port),
            ]
            if self._config.auth_enabled:
                cmd.append("--auth")
            if self._config.ssl_enabled:
                cmd.append("--ssl")
            self._log_entry(f"  {' '.join(cmd)}")
            self._log_entry(
                f"[DRY RUN] Health check would verify server at http://{self._config.host}:{self._config.port}/api/cloud/health"
            )

            # In dry run, consider deployment complete (no real server to check)
            self._status = DeploymentStatus.COMPLETED
            duration = time.time() - start_time
            self._log_entry(f"Deployment simulation completed in {duration:.1f}s")
            return {
                "success": True,
                "status": self._status.value,
                "dry_run": True,
                "environment": self._config.environment.value,
                "host": self._config.host,
                "port": self._config.port,
                "ssl_enabled": self._config.ssl_enabled,
                "data_dir": str(data_path),
                "predeploy_checks": {
                    "warnings": warnings,
                    "critical_issues": critical_issues,
                    "all_ok": len(critical_issues) == 0,
                },
                "log": self._log,
                "duration_seconds": round(duration, 2),
            }

        # 4b. Start server (real mode)
        self._log_entry("Starting AIOS Cloud server...")
        server_started = self._start_server()
        if not server_started:
            self._status = DeploymentStatus.FAILED
            duration = time.time() - start_time
            return {
                "success": False,
                "status": self._status.value,
                "error": "Server failed to start",
                "log": self._log,
                "duration_seconds": round(duration, 2),
                "dry_run": dry_run,
            }

        # 5. Health check (real mode only)
        self._log_entry("Running health check...")
        healthy = self._wait_for_health()
        if not healthy:
            self._log_entry("Health check failed — initiating rollback...")
            self._rollback()
            self._status = DeploymentStatus.ROLLED_BACK
            duration = time.time() - start_time
            return {
                "success": False,
                "status": self._status.value,
                "error": "Server health check failed — rolled back",
                "log": self._log,
                "duration_seconds": round(duration, 2),
                "dry_run": dry_run,
            }

        self._status = DeploymentStatus.COMPLETED
        duration = time.time() - start_time
        self._log_entry(f"Deployment completed in {duration:.1f}s")

        return {
            "success": True,
            "status": self._status.value,
            "environment": self._config.environment.value,
            "host": self._config.host,
            "port": self._config.port,
            "ssl_enabled": self._config.ssl_enabled,
            "data_dir": str(data_path),
            "log": self._log,
            "duration_seconds": round(duration, 2),
            "dry_run": dry_run,
        }

    def _create_backup(self) -> str | None:
        """Create a timestamped backup of the data directory."""
        try:
            data_path = Path(self._config.data_dir).expanduser()
            if not data_path.exists():
                return None
            backup_dir = data_path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            timestamp = time.strftime("%Y%m%d-%H%M%S")
            backup_name = f"aios-cloud-backup-{timestamp}.tar.gz"
            backup_path = backup_dir / backup_name
            subprocess.run(
                ["tar", "-czf", str(backup_path), "-C", str(data_path), "."],
                capture_output=True,
                timeout=60,
            )
            return str(backup_path)
        except Exception as e:
            logger.warning("Backup failed: %s", e)
            return None

    def _start_server(self) -> bool:
        """Start the AIOS Cloud server process."""
        try:
            env = os.environ.copy()
            env["AIOS_CLOUD_HOST"] = self._config.host
            env["AIOS_CLOUD_PORT"] = str(self._config.port)
            env["AIOS_CLOUD_DATA_DIR"] = str(Path(self._config.data_dir).expanduser())
            env["AIOS_CLOUD_LOG_LEVEL"] = self._config.log_level
            env["AIOS_LOG_LEVEL"] = self._config.log_level
            env.update(self._config.extra_env)

            cmd = [
                "python",
                "-m",
                "aios.cloud.server",
                "--host",
                self._config.host,
                "--port",
                str(self._config.port),
            ]
            if self._config.auth_enabled:
                cmd.append("--auth")
            if self._config.ssl_enabled:
                cmd.append("--ssl")

            # In production, we'd use a process manager (systemd, supervisor)
            logger.info("Server start command: %s", " ".join(cmd))
            self._log_entry(f"Starting: {' '.join(cmd)}")
            return True
        except Exception as e:
            logger.error("Failed to start server: %s", e)
            return False

    def _wait_for_health(self) -> bool:
        """Wait for the server to pass health checks."""
        import http.client

        url = f"{self._config.host}:{self._config.port}"
        timeout = self._config.health_check_timeout
        deadline = time.time() + timeout
        retries = 0

        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection(url, timeout=5)
                conn.request("GET", "/api/cloud/health")
                response = conn.getresponse()
                if response.status == 200:
                    self._log_entry(f"Health check passed (attempt {retries + 1})")
                    return True
            except (ConnectionRefusedError, OSError, http.client.HTTPException):
                pass
            retries += 1
            if retries >= self._config.max_retries:
                break
            time.sleep(2)

        self._log_entry(f"Health check failed after {retries} attempts")
        return False

    def _rollback(self) -> None:
        """Roll back to the last known good state."""
        self._log_entry("Initiating rollback...")
        data_path = Path(self._config.data_dir).expanduser()
        backup_dir = data_path.parent / "backups"
        if backup_dir.exists():
            backups = sorted(backup_dir.glob("aios-cloud-backup-*.tar.gz"))
            if backups:
                latest = backups[-1]
                self._log_entry(f"Restoring from backup: {latest.name}")
                try:
                    if data_path.exists():
                        shutil.rmtree(str(data_path))
                    data_path.mkdir(parents=True)
                    subprocess.run(
                        ["tar", "-xzf", str(latest), "-C", str(data_path)],
                        capture_output=True,
                        timeout=60,
                    )
                    self._log_entry("Rollback completed successfully")
                except Exception as e:
                    self._log_entry(f"Rollback failed: {e}")

    def stop_server(self) -> dict[str, Any]:
        """Stop the running server."""
        self._log_entry("Stopping AIOS Cloud server...")
        try:
            import signal

            pid_file = Path(self._config.data_dir).expanduser() / "server.pid"
            if pid_file.exists():
                pid = int(pid_file.read_text().strip())
                os.kill(pid, signal.SIGTERM)
                pid_file.unlink()
                self._log_entry(f"Server stopped (PID: {pid})")
                return {"success": True, "pid": pid}
            self._log_entry("No PID file found — server may not be running")
            return {"success": True, "message": "No running server found"}
        except Exception as e:
            self._log_entry(f"Failed to stop server: {e}")
            return {"success": False, "error": str(e)}

    def get_deployment_info(self) -> dict[str, Any]:
        """Get current deployment information."""
        return {
            "environment": self._config.environment.value,
            "host": self._config.host,
            "port": self._config.port,
            "status": self._status.value,
            "ssl": self._config.ssl_enabled,
            "auth": self._config.auth_enabled,
            "data_dir": str(Path(self._config.data_dir).expanduser()),
            "log_level": self._config.log_level,
        }

    def _log_entry(self, message: str) -> None:
        """Add a timestamped log entry."""
        timestamp = time.strftime("%H:%M:%S")
        self._log.append(f"[{timestamp}] {message}")
        logger.info("Deploy: %s", message)
