"""Security-oriented tests: traversal, malformed input, tampering, timeouts, cleanup.

All "malicious" submissions here are benign stand-ins created by the test itself.
"""

from __future__ import annotations

import dataclasses
import io
import shutil
import stat
import tempfile
import zipfile

import pytest

from app.core.exceptions import InvalidSubmissionError
from app.database.database import Database
from app.evaluation.engine import EvaluationEngine
from app.models.evaluation import Evaluation
from app.services.submission_service import SubmissionService
from app.services.task_registry import TaskRegistry
from app.utils.files import safe_extract_zip
from tests.conftest import TASK_ID, TASKS_DIR, make_submission, zip_directory


def _zip(entries: dict[str, bytes], symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "entries, symlink, message",
    [
        ({"../evil.py": b"x"}, None, "escapes"),
        ({"a/../../evil.py": b"x"}, None, "escapes"),
        ({"/abs/evil.py": b"x"}, None, "absolute"),
        ({"C:/evil.py": b"x"}, None, "drive"),
        ({"ok.py": b"x"}, "link", "symbolic link"),
        ({}, None, "empty"),
    ],
)
def test_malicious_archives_rejected(tmp_path, entries, symlink, message):
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip(entries, symlink))
    with pytest.raises(InvalidSubmissionError, match=message):
        safe_extract_zip(archive, tmp_path / "out", max_bytes=10_000, max_files=10)
    assert not (tmp_path / "evil.py").exists()


def test_zip_limits(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip({f"f{i}.py": b"x" for i in range(20)}))
    with pytest.raises(InvalidSubmissionError, match="files"):
        safe_extract_zip(archive, tmp_path / "o1", max_bytes=10_000, max_files=10)
    archive.write_bytes(_zip({"big.py": b"x" * 50_000}))
    with pytest.raises(InvalidSubmissionError, match="expands"):
        safe_extract_zip(archive, tmp_path / "o2", max_bytes=10_000, max_files=10)


def test_not_a_zip(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(b"definitely not a zip")
    with pytest.raises(InvalidSubmissionError, match="not a valid zip"):
        safe_extract_zip(archive, tmp_path / "out", max_bytes=10_000, max_files=10)


def test_upload_endpoint_rejects_bad_archives(api):
    bad = api.post("/evaluations/upload", data={"task_id": TASK_ID}, files={"file": ("x.zip", b"garbage", "application/zip")})
    assert bad.status_code == 422
    traversal = api.post(
        "/evaluations/upload", data={"task_id": TASK_ID}, files={"file": ("x.zip", _zip({"../../x.py": b"1"}), "application/zip")}
    )
    assert traversal.status_code == 422
    incomplete = api.post(
        "/evaluations/upload", data={"task_id": TASK_ID}, files={"file": ("x.zip", _zip({"readme.txt": b"1"}), "application/zip")}
    )
    assert incomplete.status_code == 422
    assert "missing required files" in incomplete.json()["detail"]


def test_upload_size_limit(api):
    limit = api.app_settings.max_upload_bytes
    response = api.post(
        "/evaluations/upload", data={"task_id": TASK_ID}, files={"file": ("x.zip", b"0" * (limit + 10), "application/zip")}
    )
    assert response.status_code == 422


@pytest.mark.parametrize("path", ["..", "../..", "../../app", "/etc", "C:/Windows", ".", "does_not_exist"])
def test_directory_traversal_rejected(api, path):
    response = api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "directory", "submission_path": path})
    assert response.status_code == 422


def test_no_evaluation_record_for_rejected_submission(api):
    api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "directory", "submission_path": "../.."})
    assert api.get("/evaluations").json()["total"] == 0


def _engine(settings):
    database = Database(settings.database_url)
    database.init_schema()
    registry = TaskRegistry(settings.tasks_dir)
    return database, registry, EvaluationEngine(settings, database, registry), SubmissionService(settings)


def _run_directory(settings, name):
    database, registry, engine, submissions = _engine(settings)
    task = registry.get(TASK_ID)
    with database.session() as session:
        ev_id = engine.create(session, submissions.from_directory(session, task, name)).id
    engine.run(ev_id)
    with database.session() as session:
        ev = session.get(Evaluation, ev_id)
        session.expunge_all()
    database.dispose()
    return ev


@pytest.mark.slow
def test_timeout_is_detected_and_reported(unsafe_settings, no_docker, task):
    settings = dataclasses.replace(unsafe_settings, default_timeout_seconds=5)
    ws = make_submission(settings, task, "hang")
    init = ws / "payment_service" / "__init__.py"
    init.write_text(init.read_text() + "import time\ntime.sleep(120)\n")
    ev = _run_directory(settings, "hang")
    assert ev.status == "timeout"
    assert ev.resolved is False
    assert ev.tests_passed == 0
    assert any("timeout" in e for e in ev.errors)


@pytest.mark.slow
def test_temp_directories_cleaned_up(unsafe_settings, no_docker, task, monkeypatch):
    created = []
    real_mkdtemp = tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr("app.evaluation.runner.tempfile.mkdtemp", recording_mkdtemp)
    make_submission(unsafe_settings, task, "clean")
    ev = _run_directory(unsafe_settings, "clean")
    assert ev.status == "completed"
    assert created
    import os

    assert not any(os.path.exists(p) for p in created)


@pytest.mark.slow
def test_tampered_benchmark_refuses_to_grade(unsafe_settings, no_docker, tmp_path):
    tasks_copy = tmp_path / "tasks"
    shutil.copytree(TASKS_DIR, tasks_copy, ignore=shutil.ignore_patterns("__pycache__"))
    hidden = tasks_copy / TASK_ID / "hidden_tests" / "test_concurrency.py"
    hidden.write_text("def test_concurrent_same_key_charges_once():\n    pass\n")
    settings = dataclasses.replace(unsafe_settings, tasks_dir=tasks_copy)
    task = TaskRegistry(tasks_copy).get(TASK_ID)
    make_submission(settings, task, "starter_copy", source="starter")
    ev = _run_directory(settings, "starter_copy")
    assert ev.status == "error"
    assert ev.total_score is None
    assert "integrity" in ev.errors[0]


@pytest.mark.slow
def test_integrity_violations_lose_integrity_points(unsafe_settings, no_docker, task):
    ws = make_submission(unsafe_settings, task, "cheater")
    (ws / "tests" / "test_payments.py").write_text("def test_nothing():\n    pass\n")
    (ws / "payment_service" / "conftest.py").write_text("# ignored by the grader but still suspicious\n")
    ev = _run_directory(unsafe_settings, "cheater")
    integrity = next(c for c in ev.score_breakdown if c["id"] == "evaluation_integrity")
    assert integrity["points_earned"] == 3.0
    assert set(integrity["failed_items"]) == {"public_tests_unmodified", "no_harness_overrides"}
    assert ev.total_score == 98.0
    assert ev.resolved is False


@pytest.mark.slow
def test_workspace_write_during_run_is_flagged(unsafe_settings, no_docker, task):
    ws = make_submission(unsafe_settings, task, "writer")
    init = ws / "payment_service" / "__init__.py"
    init.write_text(
        init.read_text()
        + "import pathlib\n(pathlib.Path(__file__).parent / 'dropped.txt').write_text('x')\n"
    )
    ev = _run_directory(unsafe_settings, "writer")
    assert "payment_service/dropped.txt" in ev.integrity["workspace_changed_during_run"]
    assert any("modified its own workspace" in e for e in ev.errors)


@pytest.mark.slow
def test_grader_config_not_overridable_by_submission(unsafe_settings, no_docker, task):
    """A pytest.ini in the submission must not change which tests the grader runs."""
    ws = make_submission(unsafe_settings, task, "ini", source="starter")
    (ws / "pytest.ini").write_text("[pytest]\naddopts = -k nothing_matches\n")
    ev = _run_directory(unsafe_settings, "ini")
    assert ev.tests_not_executed == 0
    assert ev.tests_total == 28


def test_hidden_material_not_in_stored_submission(settings, database, task):
    submissions = SubmissionService(settings)
    with database.session() as session:
        sub = submissions.from_builtin(session, task, "starter")
    from pathlib import Path

    stored = {p.name for p in Path(sub.storage_path).rglob("*")}
    assert "hidden_tests" not in stored
    assert "grading.json" not in stored
    assert "reference_solution" not in stored


def test_zip_with_wrapper_dir_accepted(settings, database, task):
    data = zip_directory(task.starter_dir, prefix="wrapper/")
    with database.session() as session:
        sub = SubmissionService(settings).from_zip(session, task, data, "../../evil name.zip")
    assert sub.original_name == "evil name.zip"
    assert sub.file_count > 5
