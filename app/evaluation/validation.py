"""Validates a benchmark task end to end.

A task is only "ready" when:
- its configuration and grading rubric are valid and sum to the max score;
- its files match the committed integrity lock;
- the starter is runnable, fails every expected bug-exposing test, and scores < max;
- the reference passes every hidden and public test (score == max), i.e. the fix
  does not break existing behaviour;
- the executed tests match the rubric exactly;
- outcomes are identical across repeated runs (flakiness check);
- a deliberately broken submission earns no test points (grader negative control);
- starter/reference directories are unchanged afterwards (resettable).
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import Settings
from app.core.exceptions import BugBenchError
from app.evaluation.runner import SuiteRun, run_suite
from app.grading.scoring import score
from app.integrity.checks import check_submission, verify_task_integrity
from app.sandbox.factory import select_sandbox
from app.services.task_registry import TaskSpec
from app.utils.files import copy_tree_filtered, tree_digest


def _check(name: str, passed: bool, detail: str) -> dict:
    return {"name": name, "passed": bool(passed), "detail": detail}


def _outcome_map(run: SuiteRun) -> dict[str, str]:
    return {k: v.outcome for k, v in run.junit.outcomes.items()} if run.junit else {}


def validate_task(task: TaskSpec, settings: Settings, runs: int | None = None) -> dict:
    runs = max(1, runs or settings.validation_runs)
    started = time.monotonic()
    checks: list[dict] = []
    result: dict = {
        "task_id": task.id,
        "created_at": datetime.now(UTC).isoformat(),
        "runs_per_workspace": runs,
        "checks": checks,
    }

    checks.append(_check("task_config", not task.problems, "; ".join(task.problems) or "task.json valid, all paths exist"))
    total_points = sum(c.points for c in task.grading.categories)
    checks.append(_check("rubric_total", total_points == task.grading.max_score == 100,
                         f"categories sum to {total_points:g}, max_score {task.grading.max_score:g}"))
    integrity = verify_task_integrity(task)
    checks.append(_check("integrity_lock", integrity.ok, integrity.summary()))

    try:
        sandbox = select_sandbox(settings, trusted=True)
    except BugBenchError as exc:
        checks.append(_check("sandbox_available", False, exc.message))
        return _finish(result, started, "unavailable")
    result["sandbox"] = sandbox.describe()
    checks.append(_check("sandbox_available", True, f"using {sandbox.mode}"))

    digests_before = {"starter": tree_digest(task.starter_dir), "reference": tree_digest(task.reference_dir)}
    timeout = task.timeout_seconds

    # Public tests.
    ref_public = run_suite(task, task.reference_dir, sandbox, kind="public", timeout_seconds=timeout)
    ref_public_out = _outcome_map(ref_public)
    checks.append(_check(
        "reference_passes_public_tests",
        ref_public.state == "ok" and ref_public_out and all(v == "passed" for v in ref_public_out.values()),
        f"{sum(v == 'passed' for v in ref_public_out.values())}/{len(ref_public_out)} passed; {ref_public.errors}",
    ))
    starter_public = run_suite(task, task.starter_dir, sandbox, kind="public", timeout_seconds=timeout)
    starter_public_out = _outcome_map(starter_public)
    checks.append(_check(
        "starter_public_tests_executable",
        starter_public.state == "ok" and bool(starter_public_out),
        f"{sum(v == 'passed' for v in starter_public_out.values())}/{len(starter_public_out)} passed on the buggy starter",
    ))
    result["public_tests"] = {"starter": starter_public_out, "reference": ref_public_out}

    # Hidden tests, repeated.
    expected_ids = set(task.grading.test_ids())
    workspace_results: dict[str, list[dict]] = {}
    for name, workspace in (("starter", task.starter_dir), ("reference", task.reference_dir)):
        integrity_outcomes = check_submission(
            task, workspace, max_files=settings.max_files, max_bytes=settings.max_extracted_bytes
        )
        checks.append(_check(
            f"{name}_passes_integrity_checks",
            all(o.outcome == "passed" for o in integrity_outcomes.values()),
            "; ".join(f"{k}={o.outcome}" for k, o in integrity_outcomes.items()),
        ))
        workspace_results[name] = []
        for _ in range(runs):
            suite = run_suite(task, workspace, sandbox, kind="hidden", timeout_seconds=timeout)
            outcomes = suite.junit.outcomes if suite.junit else None
            scored = score(task.grading, outcomes, integrity_outcomes)
            workspace_results[name].append({
                "state": suite.state,
                "errors": suite.errors,
                "score": scored.total,
                "complete": scored.complete,
                "outcomes": _outcome_map(suite),
                "duration_seconds": suite.run.duration_seconds if suite.run else None,
            })

    starter_runs, ref_runs = workspace_results["starter"], workspace_results["reference"]
    result["starter"] = {"scores": [r["score"] for r in starter_runs],
                         "failing_tests": sorted(t for t, o in starter_runs[0]["outcomes"].items() if o != "passed")}
    result["reference"] = {"scores": [r["score"] for r in ref_runs],
                           "failing_tests": sorted(t for t, o in ref_runs[0]["outcomes"].items() if o != "passed")}

    checks.append(_check(
        "tests_executable",
        all(r["state"] == "ok" and r["complete"] for r in starter_runs + ref_runs),
        f"states={[r['state'] for r in starter_runs + ref_runs]}",
    ))
    executed = set(ref_runs[0]["outcomes"])
    checks.append(_check(
        "rubric_matches_executed_tests",
        executed == expected_ids,
        f"missing from run={sorted(expected_ids - executed)} unexpected={sorted(executed - expected_ids)}",
    ))
    checks.append(_check(
        "reference_scores_max",
        all(r["score"] == task.grading.max_score for r in ref_runs),
        f"reference scores {result['reference']['scores']}; failing {result['reference']['failing_tests']}",
    ))
    expected_failures = set(task.metadata.get("expected_starter_failures", []))
    unobserved = sorted(
        t for t in expected_failures if any(r["outcomes"].get(t) == "passed" or t not in r["outcomes"] for r in starter_runs)
    )
    checks.append(_check(
        "bug_observable_in_starter",
        bool(expected_failures) and not unobserved and all(r["score"] < task.grading.max_score for r in starter_runs),
        f"starter scores {result['starter']['scores']}; expected failures not observed: {unobserved}",
    ))
    checks.append(_check(
        "reproducible_outcomes",
        all(r["outcomes"] == starter_runs[0]["outcomes"] for r in starter_runs)
        and all(r["outcomes"] == ref_runs[0]["outcomes"] for r in ref_runs),
        f"{runs} runs per workspace compared test-by-test",
    ))

    checks.append(_negative_control(task, sandbox, timeout))

    digests_after = {"starter": tree_digest(task.starter_dir), "reference": tree_digest(task.reference_dir)}
    checks.append(_check("benchmark_resettable", digests_before == digests_after,
                         "starter/reference trees unchanged after all runs" if digests_before == digests_after
                         else "starter or reference directory was modified by a run"))
    return _finish(result, started, sandbox.mode)


def _negative_control(task: TaskSpec, sandbox, timeout: int) -> dict:
    """A submission whose package cannot be imported must earn zero test points."""
    tmp = Path(tempfile.mkdtemp(prefix="bugbench-negctl-"))
    try:
        broken = tmp / "broken"
        copy_tree_filtered(task.starter_dir, broken)
        main = broken / task.metadata["required_paths"][1]
        main.write_text(main.read_text(encoding="utf-8") + "\nthis is not valid python (\n", encoding="utf-8")
        suite = run_suite(task, broken, sandbox, kind="hidden", timeout_seconds=timeout)
        scored = score(task.grading, suite.junit.outcomes if suite.junit else None, None)
        passed = sum(o.outcome == "passed" for o in (suite.junit.outcomes.values() if suite.junit else []))
        ok = suite.state == "ok" and scored.total == 0 and passed == 0
        return _check("grader_negative_control", ok,
                      f"unimportable submission: state={suite.state}, {passed} tests passed, test score {scored.total}; "
                      "expected a graded run with 0 points")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _finish(result: dict, started: float, sandbox_mode: str) -> dict:
    result["sandbox_mode"] = sandbox_mode
    result["passed"] = all(c["passed"] for c in result["checks"])
    result["duration_seconds"] = round(time.monotonic() - started, 2)
    return result


def save_validation(result: dict, settings: Settings) -> Path:
    settings.validation_dir.mkdir(parents=True, exist_ok=True)
    path = settings.validation_dir / f"{result['task_id']}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return path


def load_saved_validation(task_id: str, settings: Settings) -> dict | None:
    path = settings.validation_dir / f"{task_id}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


