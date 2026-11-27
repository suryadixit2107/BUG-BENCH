"""Regenerate a task's integrity lock after an intentional change.

    python -m scripts.update_integrity_lock --task duplicate_payment

Review the diff of integrity.lock.json before committing: every changed hash
should correspond to a change you made on purpose.
"""

from __future__ import annotations

import argparse
import sys

from app.core.config import load_settings
from app.integrity.checks import write_lock
from app.services.task_registry import TaskRegistry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", help="task id (default: all tasks)")
    args = parser.parse_args(argv)
    registry = TaskRegistry(load_settings().tasks_dir)
    for task_id in [args.task] if args.task else registry.task_ids():
        path = write_lock(registry.get(task_id))
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
