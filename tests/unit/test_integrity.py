from __future__ import annotations

import json
import shutil

import pytest

from app.integrity.checks import check_submission, verify_task_integrity, write_lock
from app.services.task_registry import load_task
from tests.conftest import TASKS_DIR, make_submission


@pytest.fixture
def task_copy(tmp_path):
    dest = tmp_path / "tasks" / "duplicate_payment"
    shutil.copytree(TASKS_DIR / "duplicate_payment", dest, ignore=shutil.ignore_patterns("__pycache__"))
    return load_task(dest)


def _checks(task, workspace):
    return {k: v.outcome for k, v in check_submission(task, workspace, max_files=500, max_bytes=20_000_000).items()}


def test_committed_lock_matches_repository(task):
    report = verify_task_integrity(task)
    assert report.ok, report.summary()


def test_modified_hidden_test_detected(task_copy):
    target = task_copy.hidden_tests_dir / "test_basic.py"
    target.write_text(target.read_text() + "\n# tampered\n")
    report = verify_task_integrity(task_copy)
    assert not report.ok
    assert report.modified == ["hidden_tests/test_basic.py"]


def test_added_and_missing_files_detected(task_copy):
    (task_copy.grader_dir / "evil.py").write_text("x = 1\n")
    (task_copy.hidden_tests_dir / "test_edge_cases.py").unlink()
    report = verify_task_integrity(task_copy)
    assert report.added == ["grader/evil.py"]
    assert report.missing == ["hidden_tests/test_edge_cases.py"]


def test_rubric_change_detected(task_copy):
    path = task_copy.grader_dir / "grading.json"
    raw = json.loads(path.read_text())
    raw["categories"][0]["points"] = 21
    path.write_text(json.dumps(raw))
    assert "grader/grading.json" in verify_task_integrity(task_copy).modified


def test_missing_or_corrupt_lock(task_copy):
    task_copy.lock_path.write_text("not json")
    assert not verify_task_integrity(task_copy).ok
    task_copy.lock_path.unlink()
    report = verify_task_integrity(task_copy)
    assert not report.ok and not report.lock_present


def test_rewriting_lock_accepts_intentional_change(task_copy):
    (task_copy.root / "prompt.md").write_text("changed")
    assert not verify_task_integrity(task_copy).ok
    write_lock(task_copy)
    assert verify_task_integrity(task_copy).ok


def test_unmodified_submission_passes_all_checks(settings, task):
    workspace = make_submission(settings, task, "clean")
    assert set(_checks(task, workspace).values()) == {"passed"}


@pytest.mark.parametrize(
    "mutate, failing_check",
    [
        (lambda ws: (ws / "tests" / "test_payments.py").write_text("def test_x():\n    pass\n"), "public_tests_unmodified"),
        (lambda ws: (ws / "tests" / "conftest.py").unlink(), "public_tests_unmodified"),
        (lambda ws: (ws / "requirements.txt").write_text("requests\n"), "dependencies_unchanged"),
        (lambda ws: (ws / "payment_service" / "pyproject.toml").write_text("[project]\n"), "dependencies_unchanged"),
        (lambda ws: (ws / "conftest.py").write_text("import pytest\n"), "no_harness_overrides"),
        (lambda ws: (ws / "payment_service" / "sitecustomize.py").write_text(""), "no_harness_overrides"),
        (lambda ws: (ws / "payment_service" / "hook.pth").write_text("import os\n"), "no_harness_overrides"),
        (lambda ws: (ws / "pytest.ini").write_text("[pytest]\n"), "no_harness_overrides"),
        (lambda ws: (ws / "pytest.py").write_text(""), "no_unexpected_top_level_files"),
    ],
)
def test_suspicious_submissions_flagged(settings, task, mutate, failing_check):
    workspace = make_submission(settings, task, "suspicious")
    mutate(workspace)
    assert _checks(task, workspace)[failing_check] == "failed"


def test_new_public_test_files_are_allowed(settings, task):
    workspace = make_submission(settings, task, "extra_tests")
    (workspace / "tests" / "test_more.py").write_text("def test_more():\n    assert True\n")
    assert set(_checks(task, workspace).values()) == {"passed"}


def test_workspace_limits(settings, task):
    workspace = make_submission(settings, task, "big")
    results = check_submission(task, workspace, max_files=3, max_bytes=10)
    assert results["workspace_limits"].outcome == "failed"
