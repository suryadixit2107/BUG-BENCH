"""Runs a test suite for a workspace inside a sandbox and collects results.

Each run uses a fresh temporary directory containing copies of the workspace and
the grader; nothing in the task directory or the stored submission is mutated,
which is what makes runs repeatable and the benchmark resettable.
"""

from __future__ import annotations

import shutil
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from app.core.logging import get_logger
from app.grading.junit import JUnitResult, parse_junit
from app.integrity.checks import diff_hashes
from app.sandbox.base import RunResult, RunSpec, Sandbox
from app.services.task_registry import TaskSpec
from app.utils.files import copy_tree_filtered, hash_tree, rmtree_force

log = get_logger(__name__)

# pytest exit codes: 0 ok, 1 tests failed, 2 interrupted (e.g. collection errors),
# 3 internal error, 4 usage error, 5 no tests collected.
NORMAL_EXIT_CODES = {0, 1, 2}


@dataclass
class SuiteRun:
    run: RunResult | None
    junit: JUnitResult | None
    state: str  # ok | timeout | runner_error | infra_error
    errors: list[str] = field(default_factory=list)
    workspace_changed_during_run: list[str] = field(default_factory=list)
    cleanup_ok: bool = True


def run_suite(task: TaskSpec, workspace_src: Path, sandbox: Sandbox, *, kind: str, timeout_seconds: int) -> SuiteRun:
    tmp = Path(tempfile.mkdtemp(prefix="bugbench-run-"))
    try:
        result = _run_in(tmp, task, workspace_src, sandbox, kind=kind, timeout_seconds=timeout_seconds)
    finally:
        cleanup_ok = _cleanup(tmp)
        if not cleanup_ok:
            log.error("failed to remove temporary evaluation directory %s", tmp)
    result.cleanup_ok = cleanup_ok
    return result


def _run_in(tmp: Path, task: TaskSpec, workspace_src: Path, sandbox: Sandbox, *, kind: str, timeout_seconds: int) -> SuiteRun:
    workspace = tmp / "workspace"
    copy_tree_filtered(workspace_src, workspace)
    grader = None
    if kind == "hidden":
        # Only what pytest needs is staged: the grader's pytest.ini and the hidden tests.
        # The rubric (grading.json) and reference solution are never exposed to the run.
        grader = tmp / "grader"
        grader.mkdir()
        shutil.copy2(task.grader_dir / "pytest.ini", grader / "pytest.ini")
        copy_tree_filtered(task.hidden_tests_dir, grader / "hidden_tests")
    output = tmp / "output"
    spec = RunSpec(
        kind=kind, workspace=workspace, output=output, timeout_seconds=timeout_seconds,
        grader=grader, public_tests_path=task.public_tests_path,
    )
    before = hash_tree(workspace)
    run = sandbox.run(spec)
    changed = diff_hashes(before, hash_tree(workspace))
    return _interpret(run, spec, changed)


def _interpret(run: RunResult, spec: RunSpec, changed: list[str]) -> SuiteRun:
    errors: list[str] = []
    if run.infrastructure_error:
        return SuiteRun(run, None, "infra_error", [run.infrastructure_error], changed)
    junit: JUnitResult | None = None
    if spec.junit_path.is_file():
        try:
            junit = parse_junit(spec.junit_path)
        except ET.ParseError as exc:
            errors.append(f"test report could not be parsed: {exc}")
    if run.timed_out:
        errors.append(f"test run exceeded the {spec.timeout_seconds}s timeout and was killed")
        return SuiteRun(run, junit, "timeout", errors, changed)
    if junit is None:
        errors.append(f"test runner exited with code {run.exit_code} without producing a report")
        return SuiteRun(run, None, "runner_error", errors, changed)
    if run.exit_code not in NORMAL_EXIT_CODES:
        errors.append(f"pytest exited with code {run.exit_code} (internal/usage error or no tests collected)")
    for collection_error in junit.collection_errors:
        errors.append(f"collection error in {collection_error.id}: {(collection_error.message or '')[:500]}")
    return SuiteRun(run, junit, "ok", errors, changed)


def _cleanup(path: Path) -> bool:
    try:
        rmtree_force(path)
    except OSError:
        return False
    return not path.exists()
