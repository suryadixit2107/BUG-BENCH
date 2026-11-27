from __future__ import annotations

import json

from app.analytics.analysis import compare_evaluations, failure_analysis
from app.models.evaluation import Evaluation, Submission, TestResult
from app.services.report_service import build_report, render_markdown, serialize_evaluation, write_reports


def _seed(session, eval_id="e1", score=42.5, status="completed"):
    if session.get(Submission, "s1") is None:
        session.add(Submission(id="s1", task_id="duplicate_payment", submission_type="upload", label="my fix",
                               storage_path="/x", content_sha256="a" * 64, file_count=3))
    evaluation = Evaluation(
        id=eval_id, task_id="duplicate_payment", submission_id="s1", status=status, total_score=score,
        tests_total=2, tests_passed=1, tests_failed=1, errors=[],
        score_breakdown=[
            {"id": "idempotency", "label": "Idempotency", "points_possible": 25, "points_earned": 12.5,
             "passed": 1, "total": 2, "explanation": "1/2 tests passed"},
        ],
        integrity={"task": {"ok": True}, "submission_checks": {"no_harness_overrides": {"outcome": "failed", "message": "conftest.py"}}},
        sandbox={"mode": "local-unsandboxed", "isolated": False},
    )
    evaluation.test_results = [
        TestResult(test_id="test_idempotency.py::test_a", category="idempotency", outcome="passed"),
        TestResult(test_id="test_idempotency.py::test_b", category="idempotency", outcome="failed",
                   message="assert 2 == 1\n where 2 = charges()"),
    ]
    session.add(evaluation)
    session.commit()
    return evaluation


def test_persistence_and_relationships(database):
    with database.session() as session:
        _seed(session)
    with database.session() as session:
        ev = session.get(Evaluation, "e1")
        assert ev.submission.label == "my fix"
        assert [t.outcome for t in ev.test_results] == ["passed", "failed"]
        assert ev.submission.evaluations[0].id == "e1"
        session.delete(ev)
        session.commit()
        assert session.query(TestResult).count() == 0


def test_reports_are_generated_from_persisted_data(database, tmp_path):
    with database.session() as session:
        ev = _seed(session)
        json_path, md_path = write_reports(tmp_path, ev, "Duplicate Payment Bug")
    report = json.loads(json_path.read_text())
    assert report["project"] == "BugBench"
    assert report["evaluation"]["total_score"] == 42.5
    assert report["evaluation"]["id"] == "e1"
    assert report["failure_analysis"]["failed_count"] == 1
    md = md_path.read_text(encoding="utf-8")
    for expected in ("BugBench Evaluation Report", "e1", "42.5", "Idempotency", "test_idempotency.py::test_b",
                     "assert 2 == 1", "local-unsandboxed", "Limitations", "no_harness_overrides"):
        assert expected in md


def test_unscored_report_says_so(database):
    with database.session() as session:
        ev = _seed(session, score=None, status="invalid")
        ev.score_breakdown = None
        ev.test_results = []
        session.commit()
        report = build_report(ev, "Duplicate Payment Bug")
    assert "no score was assigned" in report["summary"]
    assert "_not scored_" in render_markdown(report)


def test_failure_analysis_uses_only_recorded_messages(database):
    with database.session() as session:
        data = serialize_evaluation(_seed(session))
    analysis = failure_analysis(data)
    area = analysis["failure_areas"][0]
    assert area["category"] == "idempotency"
    assert area["points_lost"] == 12.5
    assert area["tests"][0]["first_line"] == "assert 2 == 1"
    assert analysis["integrity_failures"] == {"no_harness_overrides": "conftest.py"}


def test_compare(database):
    with database.session() as session:
        a = serialize_evaluation(_seed(session, "e1"))
        b_ev = _seed(session, "e2", score=100)
        b_ev.test_results[1].outcome = "passed"
        session.commit()
        b = serialize_evaluation(b_ev)
    result = compare_evaluations([a, b])
    assert [e["id"] for e in result["evaluations"]] == ["e1", "e2"]
    assert list(result["differing_tests"]) == ["test_idempotency.py::test_b"]
    assert result["categories"][0]["scores"] == {"e1": 12.5, "e2": 12.5}
