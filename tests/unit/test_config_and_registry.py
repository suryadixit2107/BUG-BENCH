from __future__ import annotations

import json
import shutil

import pytest

from app.core.config import load_settings
from app.core.exceptions import NotFoundError, TaskConfigError
from app.services.task_registry import TaskRegistry, load_task
from tests.conftest import TASKS_DIR


def test_settings_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("BUGBENCH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BUGBENCH_SANDBOX_MODE", "LOCAL")
    monkeypatch.setenv("BUGBENCH_ALLOW_UNSAFE_LOCAL", "yes")
    monkeypatch.setenv("BUGBENCH_TIMEOUT_SECONDS", "42")
    monkeypatch.delenv("BUGBENCH_DATABASE_URL", raising=False)
    s = load_settings()
    assert s.data_dir == tmp_path
    assert s.sandbox_mode == "local"
    assert s.allow_unsafe_local is True
    assert s.default_timeout_seconds == 42
    assert s.database_url.endswith("bugbench.db")


def test_defaults_are_safe(monkeypatch):
    for var in ("BUGBENCH_SANDBOX_MODE", "BUGBENCH_ALLOW_UNSAFE_LOCAL"):
        monkeypatch.delenv(var, raising=False)
    s = load_settings()
    assert s.sandbox_mode == "auto"
    assert s.allow_unsafe_local is False


def test_invalid_sandbox_mode_rejected(monkeypatch):
    monkeypatch.setenv("BUGBENCH_SANDBOX_MODE", "yolo")
    with pytest.raises(ValueError):
        load_settings()


def test_registry_lists_and_loads_task(registry):
    assert "duplicate_payment" in registry.task_ids()
    task = registry.get("duplicate_payment")
    assert task.problems == []
    assert task.name == "Duplicate Payment Bug"
    assert "Idempotency-Key" in task.prompt()


@pytest.mark.parametrize("task_id", ["missing_task", "../duplicate_payment", "DUPLICATE", ""])
def test_unknown_or_malicious_task_ids(registry, task_id):
    with pytest.raises(NotFoundError):
        registry.get(task_id)


@pytest.fixture
def task_dir(tmp_path):
    dest = tmp_path / "duplicate_payment"
    shutil.copytree(TASKS_DIR / "duplicate_payment", dest)
    return dest


def test_invalid_json_rejected(task_dir):
    (task_dir / "task.json").write_text("{nope")
    with pytest.raises(TaskConfigError, match="not valid JSON"):
        load_task(task_dir)


def test_missing_keys_rejected(task_dir):
    meta = json.loads((task_dir / "task.json").read_text())
    del meta["required_paths"]
    (task_dir / "task.json").write_text(json.dumps(meta))
    with pytest.raises(TaskConfigError, match="missing keys"):
        load_task(task_dir)


def test_missing_directories_reported_as_problems(task_dir):
    shutil.rmtree(task_dir / "reference_solution")
    task = load_task(task_dir)
    assert any("reference_dir" in p for p in task.problems)


def test_bad_rubric_rejected(task_dir):
    path = task_dir / "grader" / "grading.json"
    raw = json.loads(path.read_text())
    raw["categories"][0]["points"] = 50
    path.write_text(json.dumps(raw))
    with pytest.raises(TaskConfigError, match="sum to"):
        load_task(task_dir)


def test_empty_tasks_dir(tmp_path):
    assert TaskRegistry(tmp_path / "nothing").task_ids() == []
