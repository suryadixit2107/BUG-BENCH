"""Run one evaluation from the command line (no API server needed).

    python -m scripts.evaluate --task duplicate_payment --type reference
    python -m scripts.evaluate --task duplicate_payment --type starter
    python -m scripts.evaluate --task duplicate_payment --type directory --path my_fix
    python -m scripts.evaluate --task duplicate_payment --type upload --path fix.zip

Directory paths are resolved inside ./submissions. Exit code 0 only when the
evaluation completed and resolved the task.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.core.config import ensure_directories, load_settings
from app.core.exceptions import BugBenchError
from app.core.logging import configure_logging
from app.database.database import Database
from app.evaluation.engine import EvaluationEngine
from app.models.evaluation import Evaluation
from app.services.submission_service import SubmissionService
from app.services.task_registry import TaskRegistry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", required=True)
    parser.add_argument("--type", required=True, choices=["starter", "reference", "directory", "upload"])
    parser.add_argument("--path", help="directory (inside ./submissions) or zip file")
    parser.add_argument("--label")
    args = parser.parse_args(argv)

    settings = load_settings()
    configure_logging("WARNING")
    ensure_directories(settings)
    database = Database(settings.database_url)
    database.init_schema()
    registry = TaskRegistry(settings.tasks_dir)
    engine = EvaluationEngine(settings, database, registry)
    submissions = SubmissionService(settings)

    try:
        task = registry.get(args.task)
        with database.session() as session:
            if args.type in ("starter", "reference"):
                submission = submissions.from_builtin(session, task, args.type, args.label)
            elif args.type == "directory":
                submission = submissions.from_directory(session, task, args.path or "", args.label)
            else:
                if not args.path:
                    raise BugBenchError("--path is required for zip uploads")
                archive = Path(args.path)
                submission = submissions.from_zip(session, task, archive.read_bytes(), archive.name, args.label)
            evaluation_id = engine.create(session, submission).id
    except BugBenchError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 2

    print(f"Evaluation {evaluation_id} running ...", flush=True)
    engine.run(evaluation_id)
    with database.session() as session:
        ev = session.get(Evaluation, evaluation_id)
        print(f"status:  {ev.status}")
        print(f"sandbox: {(ev.sandbox or {}).get('mode')}")
        print(f"score:   {ev.total_score} / {ev.max_score:g}  (resolved: {ev.resolved})")
        print(f"tests:   {ev.tests_passed} passed, {ev.tests_failed} failed, {ev.tests_not_executed} not executed")
        for cat in ev.score_breakdown or []:
            print(f"  - {cat['label']:<28} {cat['points_earned']:>6g} / {cat['points_possible']:<4g} {cat['explanation']}")
        for err in ev.errors or []:
            print(f"error:   {err.splitlines()[0] if err else err}")
        print(f"report:  {ev.report_md_path}")
        resolved = ev.resolved
    database.dispose()
    return 0 if resolved else 1


if __name__ == "__main__":
    sys.exit(main())
