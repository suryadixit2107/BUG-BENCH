"""End-to-end workflows: CLI scripts, real evaluations, and the dashboard against a live API."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import requests

from app.core.config import PROJECT_ROOT
from app.database.database import Database
from app.evaluation.engine import EvaluationEngine
from app.models.evaluation import Evaluation
from app.services.submission_service import SubmissionService
from app.services.task_registry import TaskRegistry
from tests.conftest import TASK_ID, make_submission

pytestmark = pytest.mark.slow
DASHBOARD = PROJECT_ROOT / "dashboard" / "app.py"


def _cli(args: list[str], tmp_path: Path, **env) -> subprocess.CompletedProcess:
    environment = {
        **os.environ,
        "BUGBENCH_DATA_DIR": str(tmp_path / "data"),
        "BUGBENCH_REPORTS_DIR": str(tmp_path / "reports"),
        "BUGBENCH_SUBMISSIONS_DIR": str(tmp_path / "submissions"),
        "BUGBENCH_SANDBOX_MODE": "local",
        **env,
    }
    environment.pop("BUGBENCH_DATABASE_URL", None)
    return subprocess.run([sys.executable, "-m", *args], cwd=PROJECT_ROOT, env=environment, capture_output=True,
                          text=True, timeout=600)


def test_cli_evaluate_reference_and_starter(tmp_path):
    ref = _cli(["scripts.evaluate", "--task", TASK_ID, "--type", "reference"], tmp_path)
    assert ref.returncode == 0, ref.stdout + ref.stderr
    assert "score:   100.0 / 100" in ref.stdout
    assert "local-unsandboxed" in ref.stdout
    starter = _cli(["scripts.evaluate", "--task", TASK_ID, "--type", "starter"], tmp_path)
    assert starter.returncode == 1
    assert "resolved: False" in starter.stdout
    reports = list((tmp_path / "reports").glob("*/report.md"))
    assert len(reports) == 2


def test_cli_refuses_untrusted_directory_without_docker(tmp_path):
    sub = tmp_path / "submissions" / "fix"
    sub.parent.mkdir(parents=True)
    import shutil

    shutil.copytree(PROJECT_ROOT / "benchmark_tasks" / TASK_ID / "reference_solution", sub)
    result = _cli(["scripts.evaluate", "--task", TASK_ID, "--type", "directory", "--path", "fix"], tmp_path)
    if "status:  error" in result.stdout:
        assert "Refusing to run an untrusted submission" in result.stdout
        assert result.returncode == 1
    else:  # Docker available on this host: the run is sandboxed instead
        assert "sandbox: docker" in result.stdout


def test_cli_validate_benchmark(tmp_path):
    result = _cli(["scripts.validate_benchmark", "--task", TASK_ID, "--runs", "1"], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RESULT: VALID" in result.stdout
    assert (tmp_path / "reports" / "validation" / f"{TASK_ID}.json").is_file()


def test_cli_init_db(tmp_path):
    result = _cli(["scripts.init_db"], tmp_path)
    assert result.returncode == 0
    assert (tmp_path / "data" / "bugbench.db").is_file()


def test_unimportable_submission_scores_zero_tests(unsafe_settings, no_docker, task):
    ws = make_submission(unsafe_settings, task, "broken")
    (ws / "payment_service" / "service.py").write_text("def broken(:\n")
    database = Database(unsafe_settings.database_url)
    database.init_schema()
    registry = TaskRegistry(unsafe_settings.tasks_dir)
    engine = EvaluationEngine(unsafe_settings, database, registry)
    with database.session() as session:
        ev_id = engine.create(session, SubmissionService(unsafe_settings).from_directory(session, task, "broken")).id
    engine.run(ev_id)
    with database.session() as session:
        ev = session.get(Evaluation, ev_id)
        assert ev.status == "completed"
        assert ev.tests_passed == 0
        assert ev.total_score == 5.0  # only the (actually executed) integrity checks pass
        assert ev.resolved is False
        assert all(t.outcome == "error" for t in ev.test_results)
    database.dispose()


# ---------------------------------------------------------------------------- dashboard
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live_api(settings, no_docker):
    import uvicorn

    from app.main import create_app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if requests.get(f"{url}/health", timeout=1).ok:
                break
        except requests.RequestException:
            time.sleep(0.1)
    yield url
    server.should_exit = True
    thread.join(timeout=10)


def _app_test(monkeypatch, url):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("BUGBENCH_API_URL", url)
    return AppTest.from_file(str(DASHBOARD), default_timeout=60)


def _visit_all_pages(at):
    for page in ("Overview", "Task Explorer", "Evaluation Runner", "Evaluation Results", "Failure Analysis", "Comparison", "History"):
        at.sidebar.radio(key="page").set_value(page).run()
        assert not at.exception, f"{page}: {at.exception}"


def test_dashboard_empty_state(monkeypatch, live_api):
    at = _app_test(monkeypatch, live_api)
    at.run()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Total evaluations"] == "0"
    assert metrics["Average score"] == "n/a"
    _visit_all_pages(at)
    at.sidebar.radio(key="page").set_value("Comparison").run()
    assert any("At least two" in i.value for i in at.info)


def test_dashboard_with_real_evaluations(monkeypatch, live_api):
    for kind in ("starter", "reference"):
        r = requests.post(f"{live_api}/evaluations", json={"task_id": TASK_ID, "submission_type": kind, "wait": True}, timeout=300)
        assert r.status_code == 201
    at = _app_test(monkeypatch, live_api)
    at.run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Total evaluations"] == "2"
    assert metrics["Best score"] == "100"
    _visit_all_pages(at)

    at.sidebar.radio(key="page").set_value("Evaluation Results").run()
    assert any(m.label == "Score" for m in at.metric)
    at.sidebar.radio(key="page").set_value("Failure Analysis").run()
    assert not at.exception
    at.sidebar.radio(key="page").set_value("History").run()
    at.selectbox(key="hist_type").set_value("reference").run()
    assert not at.exception
    assert "1 evaluation(s)." in [c.value for c in at.caption]


def test_dashboard_runner_starts_real_evaluation(monkeypatch, live_api):
    at = _app_test(monkeypatch, live_api)
    at.run()
    at.sidebar.radio(key="page").set_value("Evaluation Runner").run()
    at.radio(key="runner_mode").set_value("Reference solution").run()
    at.button(key="runner_start").click().run(timeout=300)
    assert not at.exception
    items = requests.get(f"{live_api}/evaluations", timeout=10).json()["items"]
    assert len(items) == 1 and items[0]["status"] == "completed" and items[0]["total_score"] == 100


def test_dashboard_api_down_shows_error(monkeypatch):
    at = _app_test(monkeypatch, f"http://127.0.0.1:{_free_port()}")
    at.run()
    assert not at.exception
    assert any("Cannot reach the BugBench API" in e.value for e in at.error)
