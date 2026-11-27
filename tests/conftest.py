"""Shared fixtures. Every test gets isolated data/report/submission directories."""

from __future__ import annotations

import dataclasses
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from app.core.config import PROJECT_ROOT, Settings, ensure_directories, load_settings
from app.database.database import Database
from app.services.task_registry import TaskRegistry

TASK_ID = "duplicate_payment"
TASKS_DIR = PROJECT_ROOT / "benchmark_tasks"


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    for var in ("BUGBENCH_SANDBOX_MODE", "BUGBENCH_ALLOW_UNSAFE_LOCAL", "BUGBENCH_DATABASE_URL"):
        monkeypatch.delenv(var, raising=False)
    base = load_settings()
    s = dataclasses.replace(
        base,
        data_dir=tmp_path / "data",
        database_url=f"sqlite:///{(tmp_path / 'data' / 'bugbench.db').as_posix()}",
        reports_dir=tmp_path / "reports",
        submissions_dir=tmp_path / "submissions",
        tasks_dir=TASKS_DIR,
        sandbox_mode="auto",
        allow_unsafe_local=False,
        validation_runs=1,
    )
    ensure_directories(s)
    s.submissions_dir.mkdir(parents=True, exist_ok=True)
    return s


@pytest.fixture
def unsafe_settings(settings) -> Settings:
    """Settings that allow running (our own, benign) test submissions locally."""
    return dataclasses.replace(settings, allow_unsafe_local=True)


@pytest.fixture
def no_docker(monkeypatch):
    """Make sandbox selection deterministic regardless of the host's Docker install."""
    monkeypatch.setattr(
        "app.sandbox.factory.docker_status", lambda image=None: {"available": False, "reason": "disabled in tests"}
    )


@pytest.fixture
def database(settings):
    db = Database(settings.database_url)
    db.init_schema()
    yield db
    db.dispose()


@pytest.fixture
def registry() -> TaskRegistry:
    return TaskRegistry(TASKS_DIR)


@pytest.fixture
def task(registry):
    return registry.get(TASK_ID)


def make_submission(settings: Settings, task, name: str, source: str = "reference") -> Path:
    """Copy starter/reference into the submissions dir so it can be modified."""
    src = task.reference_dir if source == "reference" else task.starter_dir
    dest = settings.submissions_dir / name
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dest


def zip_directory(path: Path, prefix: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for file in sorted(path.rglob("*")):
            if file.is_file() and "__pycache__" not in file.parts:
                zf.write(file, prefix + file.relative_to(path).as_posix())
    return buffer.getvalue()


@pytest.fixture
def api(settings, no_docker):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings)
    with TestClient(app) as client:
        client.app_settings = settings
        yield client


@pytest.fixture
def unsafe_api(unsafe_settings, no_docker):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(unsafe_settings)
    with TestClient(app) as client:
        client.app_settings = unsafe_settings
        yield client
