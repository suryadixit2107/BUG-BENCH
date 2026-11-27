"""Validate benchmark tasks: python -m scripts.validate_benchmark [--task ID] [--runs N].

Exit code 0 only if every validated task passes every check.
"""

from __future__ import annotations

import argparse
import sys

from app.core.config import ensure_directories, load_settings
from app.core.exceptions import BugBenchError
from app.core.logging import configure_logging
from app.database.database import Database
from app.evaluation.validation import save_validation, validate_task
from app.models.evaluation import ValidationRun
from app.services.task_registry import TaskRegistry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", help="validate only this task id")
    parser.add_argument("--runs", type=int, default=None, help="hidden-test repetitions per workspace (default 3)")
    args = parser.parse_args(argv)

    settings = load_settings()
    configure_logging("WARNING")
    ensure_directories(settings)
    registry = TaskRegistry(settings.tasks_dir)
    task_ids = [args.task] if args.task else registry.task_ids()
    if not task_ids:
        print(f"No tasks found in {settings.tasks_dir}")
        return 1

    database = Database(settings.database_url)
    database.init_schema()
    all_passed = True
    for task_id in task_ids:
        try:
            task = registry.get(task_id)
        except BugBenchError as exc:
            print(f"[FAIL] {task_id}: {exc.message}")
            all_passed = False
            continue
        print(f"Validating {task_id} ...", flush=True)
        result = validate_task(task, settings, args.runs)
        path = save_validation(result, settings)
        with database.session() as session:
            session.add(ValidationRun(task_id=task_id, passed=result["passed"], sandbox_mode=result["sandbox_mode"], details=result))
            session.commit()
        for check in result["checks"]:
            print(f"  [{'PASS' if check['passed'] else 'FAIL'}] {check['name']}: {check['detail']}")
        if "starter" in result:
            print(f"  starter scores:   {result['starter']['scores']}")
            print(f"  reference scores: {result['reference']['scores']}")
        print(f"  sandbox: {result['sandbox_mode']}  duration: {result['duration_seconds']}s  saved: {path}")
        print(f"  RESULT: {'VALID' if result['passed'] else 'INVALID'}")
        all_passed = all_passed and result["passed"]
    database.dispose()
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
