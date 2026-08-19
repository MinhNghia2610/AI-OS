"""Tests for `aios init` — project initialization."""

from __future__ import annotations

import tempfile
from pathlib import Path

from aios.cli.init_cmd import run_init


class TestInitCmd:
    """Unit tests for the init command."""

    def test_run_init_creates_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "test_project"
            run_init(project_name="test", directory=str(target))
            assert (target / ".aios.yaml").exists()
            assert (target / ".aios" / "plugins").exists()
            assert (target / ".aios" / "data").exists()

    def test_run_init_existing_skips(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "existing"
            target.mkdir()
            (target / ".aios.yaml").write_text("existing: config")
            run_init(project_name="test", directory=str(target))
            # Config should not be overwritten
            assert (target / ".aios.yaml").read_text() == "existing: config"

    def test_run_init_creates_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "new_dir"
            assert not target.exists()
            run_init(project_name="test", directory=str(target))
            assert target.exists()
            assert (target / ".aios.yaml").exists()
