"""Evaluation orchestration: integrity -> sandboxed tests -> grading -> persistence -> reports."""

from __future__ import annotations

import time
import traceback
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import BugBenchError, NotFoundError
from app.core.logging import get_logger
from app.database.database import Database
from app.evaluation.runner import run_suite
from app.grading.scoring import Outcome, ScoreResult, score
from app.integrity.checks import check_submission, verify_task_integrity
from app.models.evaluation import Evaluation, Submission, TestResult, utcnow
from app.sandbox.factory import TRUSTED_SUBMISSION_TYPES, select_sandbox
from app.services.report_service import write_reports
from app.services.submission_service import missing_required_paths
from app.services.task_registry import TaskRegistry
from app.utils.files import tail

log = get_logger(__name__)

TERMINAL_STATUSES = frozenset({"completed", "incomplete", "invalid", "error", "timeout"})
STATUSES = ("queued", "running", *sorted(TERMINAL_STATUSES))


class EvaluationEngine:
    def __init__(self, settings: Settings, database: Database, registry: TaskRegistry) -> None:
        self.settings = settings
        self.database = database
        self.registry = registry

    # -- creation -----------------------------------------------------------------
    def create(self, session: Session, submission: Submission, rerun_of: str | None = None) -> Evaluation:
        evaluation = Evaluation(
            id=str(uuid.uuid4()),
            task_id=submission.task_id,
            submission_id=submission.id,
            status="queued",
            errors=[],
            rerun_of=rerun_of,
        )
        session.add(evaluation)
        session.commit()
        return evaluation

    # -- execution ----------------------------------------------------------------
    def run(self, evaluation_id: str) -> None:
        """Execute a queued evaluation. Never raises; failures are recorded on the evaluation."""
        started = time.monotonic()
        with self.database.session() as session:
            evaluation = session.get(Evaluation, evaluation_id)
            if evaluation is None:
                raise NotFoundError(f"evaluation {evaluation_id} not found")
            evaluation.status = "running"
            evaluation.started_at = utcnow()
            session.commit()
            try:
                self._execute(session, evaluation)
            except Exception as exc:  # unexpected: record, never mark successful
                session.rollback()
                log.exception("evaluation %s crashed", evaluation_id)
                evaluation = session.get(Evaluation, evaluation_id)
                evaluation.status = "error"
                evaluation.errors = [*(evaluation.errors or []), f"internal error: {exc}", tail(traceback.format_exc(), 3000)]
            evaluation.finished_at = utcnow()
            evaluation.duration_seconds = round(time.monotonic() - started, 3)
            session.commit()
            try:
                self._write_reports(session, evaluation)
            except Exception as exc:
                log.exception("report generation failed for %s", evaluation_id)
                evaluation.errors = [*(evaluation.errors or []), f"report generation failed: {exc}"]
                session.commit()

    def _execute(self, session: Session, evaluation: Evaluation) -> None:
        errors: list[str] = []
        try:
            task = self.registry.get(evaluation.task_id)
        except BugBenchError as exc:
            evaluation.status, evaluation.errors = "error", [exc.message]
            return
        if task.problems:
            evaluation.status, evaluation.errors = "error", [f"task configuration invalid: {p}" for p in task.problems]
            return

        task_integrity = verify_task_integrity(task)
        evaluation.integrity = {"task": task_integrity.to_dict(), "submission_checks": {}, "workspace_changed_during_run": []}
        if not task_integrity.ok:
            evaluation.status = "error"
            evaluation.errors = [f"benchmark integrity check failed, refusing to grade: {task_integrity.summary()}"]
            return

        submission = evaluation.submission
        workspace = Path(submission.storage_path)
        if not workspace.is_dir():
            evaluation.status, evaluation.errors = "invalid", ["submission files are missing from storage"]
            return
        missing = missing_required_paths(task, workspace)
        if missing:
            evaluation.status, evaluation.errors = "invalid", [f"submission is missing required files: {missing}"]
            return

        checks = check_submission(
            task, workspace, max_files=self.settings.max_files, max_bytes=self.settings.max_extracted_bytes
        )
        # JSON columns are not mutation-tracked: always assign a new dict.
        evaluation.integrity = {
            **evaluation.integrity,
            "submission_checks": {k: {"outcome": v.outcome, "message": v.message} for k, v in checks.items()},
        }

        trusted = submission.submission_type in TRUSTED_SUBMISSION_TYPES
        try:
            sandbox = select_sandbox(self.settings, trusted=trusted)
        except BugBenchError as exc:
            evaluation.status, evaluation.errors = "error", [exc.message]
            evaluation.sandbox = {"mode": "unavailable", "isolated": False, "reason": exc.message}
            return
        evaluation.sandbox = sandbox.describe()
        session.commit()

        timeout = min(task.timeout_seconds, self.settings.default_timeout_seconds)
        suite = run_suite(task, workspace, sandbox, kind="hidden", timeout_seconds=timeout)
        errors.extend(suite.errors)
        if not suite.cleanup_ok:
            errors.append("temporary evaluation directory could not be fully removed")
        evaluation.integrity = {**evaluation.integrity, "workspace_changed_during_run": suite.workspace_changed_during_run}
        if suite.workspace_changed_during_run:
            errors.append(f"submission modified its own workspace during the run: {suite.workspace_changed_during_run[:10]}")
        if suite.run is not None:
            evaluation.stdout_tail = tail(suite.run.stdout)
            evaluation.stderr_tail = tail(suite.run.stderr)
            evaluation.test_duration_seconds = suite.run.duration_seconds

        test_outcomes = suite.junit.outcomes if suite.junit is not None else None
        result = score(task.grading, test_outcomes, checks)
        self._store_results(session, evaluation, task.grading, test_outcomes, suite.junit.collection_errors if suite.junit else [], result)

        if suite.state == "timeout":
            evaluation.status = "timeout"
        elif suite.state in ("runner_error", "infra_error"):
            evaluation.status = "error"
        else:
            evaluation.status = "completed" if result.complete else "incomplete"
        evaluation.resolved = evaluation.status == "completed" and result.resolved
        evaluation.errors = errors

    def _store_results(self, session, evaluation, grading, test_outcomes, collection_errors, result: ScoreResult) -> None:
        evaluation.test_results.clear()
        outcomes = test_outcomes or {}
        rows: list[TestResult] = []
        for test_id in grading.test_ids():
            outcome = outcomes.get(test_id) or Outcome(test_id, "not_executed")
            rows.append(TestResult(test_id=test_id, category=grading.category_of(test_id), outcome=outcome.outcome,
                                   duration_seconds=outcome.duration, message=outcome.message))
        for test_id in result.unexpected_tests:
            o = outcomes[test_id]
            rows.append(TestResult(test_id=test_id, category=None, outcome=o.outcome, duration_seconds=o.duration, message=o.message))
        for o in collection_errors:
            rows.append(TestResult(test_id=o.id, category=None, outcome="error", duration_seconds=o.duration, message=o.message))
        evaluation.test_results.extend(rows)

        graded = [r for r in rows if r.category is not None]
        evaluation.tests_total = len(graded)
        evaluation.tests_passed = sum(r.outcome == "passed" for r in graded)
        evaluation.tests_not_executed = sum(r.outcome == "not_executed" for r in graded)
        evaluation.tests_failed = evaluation.tests_total - evaluation.tests_passed - evaluation.tests_not_executed
        evaluation.total_score = result.total
        evaluation.max_score = result.max_score
        evaluation.score_breakdown = result.to_dict()["categories"]

    def _write_reports(self, session: Session, evaluation: Evaluation) -> None:
        task_name = evaluation.task_id
        try:
            task_name = self.registry.get(evaluation.task_id).name
        except BugBenchError:
            pass
        json_path, md_path = write_reports(self.settings.reports_dir, evaluation, task_name)
        evaluation.report_json_path = str(json_path)
        evaluation.report_md_path = str(md_path)
        session.commit()
