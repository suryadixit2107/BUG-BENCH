"""API integration tests. Evaluations really execute the hidden suite (local mode for trusted code)."""

from __future__ import annotations

import time

import pytest

from tests.conftest import TASK_ID, make_submission, zip_directory

pytestmark = pytest.mark.slow


def _evaluate(client, submission_type="reference", **extra):
    payload = {"task_id": TASK_ID, "submission_type": submission_type, "wait": True, **extra}
    response = client.post("/evaluations", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_health(api):
    body = api.get("/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["docker"]["available"] in (True, False)
    assert body["allow_unsafe_local"] is False


def test_openapi_docs_available(api):
    assert api.get("/openapi.json").status_code == 200
    assert api.get("/docs").status_code == 200


def test_list_and_get_tasks(api):
    tasks = api.get("/tasks").json()
    assert [t["id"] for t in tasks] == [TASK_ID]
    detail = api.get(f"/tasks/{TASK_ID}").json()
    assert detail["max_score"] == 100
    assert detail["hidden_test_count"] == 28
    assert sum(c["points"] for c in detail["rubric"]) == 100
    assert detail["integrity_ok"] is True
    assert "PAY-2187" in detail["prompt_markdown"]
    # Hidden test names and the reference solution are not exposed by the task endpoint.
    assert "test_concurrent_same_key_charges_once" not in str(detail)


def test_unknown_task_404(api):
    assert api.get("/tasks/nope").status_code == 404
    assert api.get("/tasks/nope/validation").status_code == 404


def test_validation_endpoint_runs_and_persists(api):
    assert api.get(f"/tasks/{TASK_ID}/validation").status_code == 404
    result = api.post(f"/tasks/{TASK_ID}/validation?runs=1").json()
    assert result["passed"] is True, [c for c in result["checks"] if not c["passed"]]
    assert result["reference"]["scores"] == [100.0]
    assert result["starter"]["scores"][0] < 100
    assert api.get(f"/tasks/{TASK_ID}/validation").json()["passed"] is True
    assert api.get("/tasks").json()[0]["validation_passed"] is True


def test_reference_evaluation_scores_100(api):
    ev = _evaluate(api, "reference")
    assert ev["status"] == "completed"
    assert ev["total_score"] == 100
    assert ev["resolved"] is True
    assert ev["tests_passed"] == ev["tests_total"] == 28
    assert ev["sandbox"]["mode"] == "local-unsandboxed"
    assert ev["sandbox"]["isolated"] is False
    assert len(ev["score_breakdown"]) == 6
    assert ev["integrity"]["task"]["ok"] is True


def test_starter_evaluation_exposes_bug(api):
    ev = _evaluate(api, "starter")
    assert ev["status"] == "completed"
    assert ev["resolved"] is False
    assert 0 < ev["total_score"] < 100
    failed = {t["test_id"] for t in ev["test_results"] if t["outcome"] == "failed"}
    assert "test_concurrency.py::test_concurrent_same_key_charges_once" in failed
    categories = {c["id"]: c for c in ev["score_breakdown"]}
    assert categories["basic_correctness"]["points_earned"] == 20
    assert categories["concurrency"]["points_earned"] < 25
    assert ev["failure_analysis"]["failed_count"] == len(failed)


def test_untrusted_submission_refused_without_docker(api):
    make_submission(api.app_settings, api.app.state.ctx.registry.get(TASK_ID), "fix1")
    ev = _evaluate(api, "directory", submission_path="fix1")
    assert ev["status"] == "error"
    assert ev["total_score"] is None
    assert ev["resolved"] is False
    assert "Refusing to run an untrusted submission" in ev["errors"][0]


def test_directory_submission_with_explicit_opt_in(unsafe_api):
    task = unsafe_api.app.state.ctx.registry.get(TASK_ID)
    make_submission(unsafe_api.app_settings, task, "fix2")
    ev = _evaluate(unsafe_api, "directory", submission_path="fix2", label="my fix")
    assert ev["status"] == "completed" and ev["total_score"] == 100
    assert ev["submission"]["type"] == "directory"
    assert ev["submission"]["label"] == "my fix"


def test_zip_upload(unsafe_api):
    task = unsafe_api.app.state.ctx.registry.get(TASK_ID)
    data = zip_directory(task.starter_dir, prefix="project/")
    response = unsafe_api.post(
        "/evaluations/upload",
        data={"task_id": TASK_ID, "label": "zipped", "wait": "true"},
        files={"file": ("starter.zip", data, "application/zip")},
    )
    assert response.status_code == 201, response.text
    ev = response.json()
    assert ev["submission"]["type"] == "upload"
    assert ev["status"] == "completed"
    assert ev["total_score"] < 100


def test_background_evaluation_and_polling(api):
    response = api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "reference"})
    assert response.status_code == 202
    ev_id = response.json()["id"]
    deadline = time.time() + 120
    status = None
    while time.time() < deadline:
        status = api.get(f"/evaluations/{ev_id}").json()["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert status == "completed"


def test_list_filter_compare_report_rerun(api):
    ref = _evaluate(api, "reference")
    starter = _evaluate(api, "starter")

    listing = api.get("/evaluations").json()
    assert listing["total"] == 2
    assert api.get("/evaluations", params={"submission_type": "reference"}).json()["total"] == 1
    assert api.get("/evaluations", params={"status": "completed", "task_id": TASK_ID}).json()["total"] == 2
    assert api.get("/evaluations", params={"status": "bogus"}).status_code == 422

    comparison = api.get("/evaluations/compare", params={"ids": f"{ref['id']},{starter['id']}"}).json()
    assert {e["id"] for e in comparison["evaluations"]} == {ref["id"], starter["id"]}
    assert "test_concurrency.py::test_concurrent_same_key_charges_once" in comparison["differing_tests"]
    assert api.get("/evaluations/compare", params={"ids": ref["id"]}).status_code == 422
    assert api.get("/evaluations/compare", params={"ids": f"{ref['id']},missing"}).status_code == 404

    report = api.get(f"/evaluations/{ref['id']}/report").json()
    assert report["evaluation"]["total_score"] == 100
    md = api.get(f"/evaluations/{starter['id']}/report", params={"format": "markdown"})
    assert md.status_code == 200 and "BugBench Evaluation Report" in md.text
    assert api.get(f"/evaluations/{ref['id']}/report", params={"format": "pdf"}).status_code == 422

    rerun = api.post(f"/evaluations/{starter['id']}/rerun", params={"wait": True}).json()
    assert rerun["rerun_of"] == starter["id"]
    assert rerun["submission"]["id"] == starter["submission"]["id"]
    assert rerun["total_score"] == starter["total_score"]  # deterministic

    overview = api.get("/stats/overview").json()
    assert overview["total_evaluations"] == 3
    assert overview["best_score"] == 100
    assert overview["average_score"] == round((100 + 2 * starter["total_score"]) / 3, 2)


def test_not_found_and_validation_errors(api):
    assert api.get("/evaluations/does-not-exist").status_code == 404
    assert api.get("/evaluations/does-not-exist/report").status_code == 404
    assert api.post("/evaluations/does-not-exist/rerun").status_code == 404
    assert api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "magic"}).status_code == 422
    assert api.post("/evaluations", json={"task_id": "nope", "submission_type": "starter"}).status_code == 404
    assert api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "directory"}).status_code == 422
    assert api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "starter", "submission_path": "x"}).status_code == 422
    assert api.post("/evaluations", json={"task_id": TASK_ID, "submission_type": "starter", "extra": 1}).status_code == 422


def test_empty_overview(api):
    overview = api.get("/stats/overview").json()
    assert overview["total_evaluations"] == 0
    assert overview["average_score"] is None
    assert overview["best_score"] is None
