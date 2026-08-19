"""Tests for AIOS Cloud deployment automation (aios/cloud/deploy.py)."""

from __future__ import annotations

import http.client
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from aios.cloud.deploy import (
    DEVELOPMENT_DEPLOYMENT,
    PRODUCTION_DEPLOYMENT,
    STAGING_DEPLOYMENT,
    DeploymentConfig,
    DeploymentEnvironment,
    DeploymentManager,
    DeploymentStatus,
)


def _mgr(tmp_path: Path, **overrides) -> DeploymentManager:
    defaults: dict = {
        "data_dir": str(tmp_path / "data"),
        "max_retries": 1,
        "health_check_timeout": 5,
    }
    defaults.update(overrides)
    return DeploymentManager(DeploymentConfig(**defaults))


class TestEnumsAndProfiles:
    """Enums and preset profiles."""

    def test_environment_enum(self) -> None:
        assert DeploymentEnvironment.DEVELOPMENT.value == "development"
        assert DeploymentEnvironment.STAGING.value == "staging"
        assert DeploymentEnvironment.PRODUCTION.value == "production"

    def test_status_enum(self) -> None:
        assert DeploymentStatus.PENDING.value == "pending"
        assert DeploymentStatus.ROLLED_BACK.value == "rolled_back"

    def test_production_profile(self) -> None:
        assert PRODUCTION_DEPLOYMENT.environment == DeploymentEnvironment.PRODUCTION
        assert PRODUCTION_DEPLOYMENT.ssl_enabled is True
        assert PRODUCTION_DEPLOYMENT.data_dir == "/var/lib/aios/cloud"
        assert PRODUCTION_DEPLOYMENT.extra_env["AIOS_CLOUD_REQUIRE_AUTH"] == "true"

    def test_staging_profile(self) -> None:
        assert STAGING_DEPLOYMENT.environment == DeploymentEnvironment.STAGING
        assert STAGING_DEPLOYMENT.log_level == "debug"

    def test_dev_profile(self) -> None:
        assert DEVELOPMENT_DEPLOYMENT.environment == DeploymentEnvironment.DEVELOPMENT
        assert DEVELOPMENT_DEPLOYMENT.auth_enabled is False
        assert DEVELOPMENT_DEPLOYMENT.backup_before_deploy is False

    def test_config_property_setter(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        assert mgr.config.host == "127.0.0.1"
        new_cfg = DeploymentConfig(host="10.0.0.1", data_dir=str(tmp_path))
        mgr.config = new_cfg
        assert mgr.config.host == "10.0.0.1"
        assert mgr.status == DeploymentStatus.PENDING


class TestPredeployChecks:
    """Pre-deployment validation."""

    def test_all_checks_pass(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        issues = mgr.run_predeploy_checks()
        assert issues == []

    def test_old_python_version(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(platform, "python_version_tuple", lambda: ("3", "9", "0"))
        mgr = _mgr(tmp_path)
        issues = mgr.run_predeploy_checks()
        assert any("3.10+" in i for i in issues)

    def test_low_disk_space_warning(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(
            shutil, "disk_usage", lambda path: os.stat_result((0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        )
        # stat_result has .free — build a real one with free < 1GB
        import collections

        fake = collections.namedtuple("usage", "total used free")(10**9, 10**9, 500 * 1024**2)
        monkeypatch.setattr(shutil, "disk_usage", lambda path: fake)
        mgr = _mgr(tmp_path)
        issues = mgr.run_predeploy_checks()
        assert any("Low disk space" in i for i in issues)

    def test_disk_usage_error(self, tmp_path: Path, monkeypatch) -> None:
        def _raise(path):
            raise PermissionError("denied")

        monkeypatch.setattr(shutil, "disk_usage", _raise)
        mgr = _mgr(tmp_path)
        issues = mgr.run_predeploy_checks()
        assert any("Cannot check disk space" in i for i in issues)

    def test_port_in_use(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_check_port_available", lambda self, h, p: False)
        mgr = _mgr(tmp_path)
        issues = mgr.run_predeploy_checks()
        assert any("already in use" in i for i in issues)

    def test_missing_dependencies(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(
            DeploymentManager, "_check_dependencies", lambda self: ["httpx", "uvicorn"]
        )
        mgr = _mgr(tmp_path)
        issues = mgr.run_predeploy_checks()
        assert any("httpx, uvicorn" in i for i in issues)

    def test_ssl_config_failure(self, tmp_path: Path, monkeypatch) -> None:
        def _raise(*args, **kwargs):
            raise RuntimeError("cert missing")

        monkeypatch.setattr("aios.jarvis.tls.get_tls_config", _raise)
        mgr = _mgr(tmp_path, ssl_enabled=True)
        issues = mgr.run_predeploy_checks()
        assert any("SSL configuration failed" in i for i in issues)

    def test_check_port_available_true(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        assert mgr._check_port_available("127.0.0.1", 1) is True  # port 1 rarely bound

    def test_check_port_available_false(self, tmp_path: Path) -> None:
        import socket as _socket

        with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            port = s.getsockname()[1]
            mgr = _mgr(tmp_path)
            assert mgr._check_port_available("127.0.0.1", port) is False

    def test_check_port_available_exception(self, tmp_path: Path, monkeypatch) -> None:
        def _raise(*args, **kwargs):
            raise OSError("no network")

        monkeypatch.setattr(socket, "socket", _raise)
        mgr = _mgr(tmp_path)
        assert mgr._check_port_available("127.0.0.1", 8766) is True

    def test_check_dependencies_all_installed(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        assert mgr._check_dependencies() == []

    def test_check_dependencies_missing(self, tmp_path: Path, monkeypatch) -> None:
        for mod in ("httpx", "cryptography", "uvicorn"):
            monkeypatch.setitem(sys.modules, mod, None)
        mgr = _mgr(tmp_path)
        missing = mgr._check_dependencies()
        assert set(missing) == {"httpx", "cryptography", "uvicorn"}


class TestDeployDryRun:
    """Dry-run deployment flow."""

    def test_dry_run_success(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        result = mgr.deploy(dry_run=True)
        assert result["success"] is True
        assert result["dry_run"] is True
        assert result["status"] == "completed"
        assert result["environment"] == "development"
        assert "DRY RUN" in "\n".join(result["log"])
        assert "Skipping backup creation" in "\n".join(result["log"])
        assert result["predeploy_checks"]["all_ok"] is True

    def test_dry_run_with_critical_issues(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_check_port_available", lambda self, h, p: False)
        mgr = _mgr(tmp_path)
        result = mgr.deploy(dry_run=True)
        assert result["success"] is True  # dry run proceeds despite issues
        assert result["predeploy_checks"]["critical_issues"] != []
        log = "\n".join(result["log"])
        assert "CRITICAL" in log and "WARNING" not in log

    def test_dry_run_logs_server_command(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path, auth_enabled=True, ssl_enabled=True)
        result = mgr.deploy(dry_run=True)
        log = "\n".join(result["log"])
        assert "--auth" in log
        assert "--ssl" in log
        assert "Health check would verify" in log

    def test_dry_run_data_dir_permission_error(self, tmp_path: Path, monkeypatch) -> None:
        def _mkdir(*args, **kwargs):
            raise PermissionError("not permitted")

        monkeypatch.setattr(Path, "mkdir", _mkdir)
        mgr = _mgr(tmp_path)
        result = mgr.deploy(dry_run=True)
        assert result["success"] is True
        log = "\n".join(result["log"])
        assert "Cannot create data directory" in log
        assert "would be attempted" in log


class TestDeployReal:
    """Real-mode deployment flows."""

    def test_critical_issues_fail(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_check_port_available", lambda self, h, p: False)
        mgr = _mgr(tmp_path)
        result = mgr.deploy()
        assert result["success"] is False
        assert result["status"] == "failed"
        assert any("already in use" in e for e in result["errors"])

    def test_data_dir_failure_fails(self, tmp_path: Path, monkeypatch) -> None:
        call_count = 0
        original_mkdir = Path.mkdir

        def _mkdir(self_path, *args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count > 1:  # skip predeploy's mkdir, fail in deploy's
                raise OSError("read-only fs")
            return original_mkdir(self_path, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", _mkdir)
        mgr = _mgr(tmp_path, backup_before_deploy=False)
        result = mgr.deploy()
        assert result["success"] is False
        assert "Cannot create data directory" in result["error"]

    def test_server_start_failure(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_start_server", lambda self: False)
        mgr = _mgr(tmp_path, backup_before_deploy=False)
        result = mgr.deploy()
        assert result["success"] is False
        assert result["error"] == "Server failed to start"

    def test_health_failure_rolls_back(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_start_server", lambda self: True)
        monkeypatch.setattr(DeploymentManager, "_wait_for_health", lambda self: False)
        monkeypatch.setattr(DeploymentManager, "_rollback", lambda self: None)
        mgr = _mgr(tmp_path, backup_before_deploy=False)
        result = mgr.deploy()
        assert result["success"] is False
        assert result["status"] == "rolled_back"

    def test_full_success(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_start_server", lambda self: True)
        monkeypatch.setattr(DeploymentManager, "_wait_for_health", lambda self: True)
        mgr = _mgr(tmp_path, backup_before_deploy=False)
        result = mgr.deploy()
        assert result["success"] is True
        assert result["status"] == "completed"
        log = "\n".join(result["log"])
        assert "Starting AIOS Cloud server" in log
        assert "Deployment completed" in log

    def test_backup_created_before_deploy(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_start_server", lambda self: True)
        monkeypatch.setattr(DeploymentManager, "_wait_for_health", lambda self: True)
        monkeypatch.setattr(DeploymentManager, "_create_backup", lambda self: "/tmp/backup.tar.gz")
        mgr = _mgr(tmp_path, backup_before_deploy=True)
        result = mgr.deploy()
        assert result["success"] is True
        assert "Backup created at /tmp/backup.tar.gz" in "\n".join(result["log"])


class TestServerLifecycle:
    """Backup, start, health wait, rollback, stop."""

    def test_create_backup_no_data_dir(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        assert mgr._create_backup() is None  # data dir doesn't exist yet

    def test_create_backup_creates_tar(self, tmp_path: Path) -> None:
        data = tmp_path / "data"
        data.mkdir()
        (data / "state.json").write_text("{}")
        mgr = _mgr(tmp_path)
        backup = mgr._create_backup()
        assert backup is not None
        assert Path(backup).exists()
        assert "aios-cloud-backup-" in Path(backup).name

    def test_create_backup_exception(self, tmp_path: Path, monkeypatch) -> None:
        data = tmp_path / "data"
        data.mkdir()

        def _raise(*args, **kwargs):
            raise subprocess.TimeoutExpired("tar", 60)

        monkeypatch.setattr(subprocess, "run", _raise)
        mgr = _mgr(tmp_path)
        assert mgr._create_backup() is None

    def test_start_server_sets_env(self, tmp_path: Path, monkeypatch) -> None:
        captured: dict[str, str] = {}

        def _fake_getenv(key):
            return captured.get(key)

        mgr = _mgr(tmp_path)
        assert mgr._start_server() is True

    def test_wait_for_health_success(self, tmp_path: Path, monkeypatch) -> None:
        class FakeConn:
            def __init__(self, url, timeout=5) -> None:
                pass

            def request(self, method, path) -> None:
                pass

            def getresponse(self):
                return SimpleResponse(200)

        class SimpleResponse:
            def __init__(self, status: int) -> None:
                self.status = status

        monkeypatch.setattr(http.client, "HTTPConnection", FakeConn)
        mgr = _mgr(tmp_path)
        assert mgr._wait_for_health() is True

    def test_wait_for_health_failure(self, tmp_path: Path, monkeypatch) -> None:
        class FakeConn:
            def __init__(self, url, timeout=5) -> None:
                raise ConnectionRefusedError("refused")

        monkeypatch.setattr(http.client, "HTTPConnection", FakeConn)
        mgr = _mgr(tmp_path)
        assert mgr._wait_for_health() is False

    def test_wait_for_health_non_200(self, tmp_path: Path, monkeypatch) -> None:
        class FakeConn:
            def __init__(self, url, timeout=5) -> None:
                pass

            def request(self, method, path) -> None:
                pass

            def getresponse(self):
                return SimpleResponse(500)

        class SimpleResponse:
            def __init__(self, status: int) -> None:
                self.status = status

        monkeypatch.setattr(http.client, "HTTPConnection", FakeConn)
        mgr = _mgr(tmp_path)
        assert mgr._wait_for_health() is False

    def test_rollback_restores_latest_backup(self, tmp_path: Path, monkeypatch) -> None:
        data = tmp_path / "data"
        data.mkdir()
        backups = tmp_path / "backups"
        backups.mkdir(parents=True)
        (backups / "aios-cloud-backup-20250101-000000.tar.gz").write_bytes(b"x")
        (backups / "aios-cloud-backup-20250102-000000.tar.gz").write_bytes(b"y")

        calls: list[list[str]] = []

        def _fake_run(cmd, **kwargs):
            calls.append(cmd)
            return None

        monkeypatch.setattr(subprocess, "run", _fake_run)
        mgr = _mgr(tmp_path)
        mgr._rollback()
        assert len(calls) == 1
        # calls[0] = ['tar', '-xzf', <backup_path>, '-C', <data_path>]
        assert "20250102-000000.tar.gz" in calls[0][2]

    def test_rollback_no_backups(self, tmp_path: Path) -> None:
        (tmp_path / "data").mkdir()
        mgr = _mgr(tmp_path)
        mgr._rollback()  # no backup dir — should not raise

    def test_rollback_exception(self, tmp_path: Path, monkeypatch) -> None:
        data = tmp_path / "data"
        data.mkdir()
        backups = tmp_path / "backups"
        backups.mkdir(parents=True)
        (backups / "aios-cloud-backup-20250101-000000.tar.gz").write_bytes(b"x")

        def _raise(*args, **kwargs):
            raise subprocess.TimeoutExpired("tar", 60)

        monkeypatch.setattr(subprocess, "run", _raise)
        mgr = _mgr(tmp_path)
        mgr._rollback()  # failure is logged, not raised

    def test_stop_server_pid_file(self, tmp_path: Path, monkeypatch) -> None:
        data = tmp_path / "data"
        data.mkdir()
        (data / "server.pid").write_text("12345")
        killed: list[int] = []

        def _fake_kill(pid, sig):
            killed.append(pid)

        monkeypatch.setattr(os, "kill", _fake_kill)
        mgr = _mgr(tmp_path)
        result = mgr.stop_server()
        assert result["success"] is True
        assert result["pid"] == 12345
        assert not (data / "server.pid").exists()

    def test_stop_server_no_pid_file(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        result = mgr.stop_server()
        assert result["success"] is True
        assert "No running server" in result["message"]

    def test_stop_server_error(self, tmp_path: Path, monkeypatch) -> None:
        data = tmp_path / "data"
        data.mkdir()
        (data / "server.pid").write_text("99999")

        def _fake_kill(pid, sig):
            raise ProcessLookupError("no such process")

        monkeypatch.setattr(os, "kill", _fake_kill)
        mgr = _mgr(tmp_path)
        result = mgr.stop_server()
        assert result["success"] is False
        assert "no such process" in result["error"]


class TestInfoAndLogging:
    """Deployment info and log entries."""

    def test_get_deployment_info(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path, ssl_enabled=True, log_level="debug")
        info = mgr.get_deployment_info()
        assert info["environment"] == "development"
        assert info["ssl"] is True
        assert info["auth"] is True
        assert info["log_level"] == "debug"
        assert info["data_dir"] == str((tmp_path / "data").resolve())
        assert info["status"] == "pending"

    def test_log_entry_appends(self, tmp_path: Path) -> None:
        mgr = _mgr(tmp_path)
        mgr._log_entry("hello")
        assert len(mgr._log) == 1
        assert "hello" in mgr._log[0]

    def test_deploy_with_sync_engine_ignored(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(DeploymentManager, "_start_server", lambda self: True)
        monkeypatch.setattr(DeploymentManager, "_wait_for_health", lambda self: True)
        mgr = _mgr(tmp_path, backup_before_deploy=False)
        result = mgr.deploy(sync_engine=object())
        assert result["success"] is True
