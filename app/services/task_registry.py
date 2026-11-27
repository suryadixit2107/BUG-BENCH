"""Loads and validates benchmark task definitions from ``benchmark_tasks/``."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.core.exceptions import NotFoundError, TaskConfigError
from app.grading.scoring import GradingConfig, load_grading_config

TASK_ID_RE = re.compile(r"^[a-z0-9_]{1,64}$")
REQUIRED_KEYS = (
    "id", "name", "version", "prompt_file", "starter_dir", "reference_dir",
    "hidden_tests_dir", "grader_dir", "required_paths", "protected_paths", "timeout_seconds",
)


@dataclass(frozen=True)
class TaskSpec:
    id: str
    root: Path
    metadata: dict
    grading: GradingConfig
    problems: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.metadata["name"]

    @property
    def starter_dir(self) -> Path:
        return self.root / self.metadata["starter_dir"]

    @property
    def reference_dir(self) -> Path:
        return self.root / self.metadata["reference_dir"]

    @property
    def hidden_tests_dir(self) -> Path:
        return self.root / self.metadata["hidden_tests_dir"]

    @property
    def grader_dir(self) -> Path:
        return self.root / self.metadata["grader_dir"]

    @property
    def prompt_path(self) -> Path:
        return self.root / self.metadata["prompt_file"]

    @property
    def lock_path(self) -> Path:
        return self.root / "integrity.lock.json"

    @property
    def timeout_seconds(self) -> int:
        return int(self.metadata["timeout_seconds"])

    @property
    def public_tests_path(self) -> str:
        return self.metadata.get("public_tests_path", "tests")

    def prompt(self) -> str:
        return self.prompt_path.read_text(encoding="utf-8")


def load_task(task_dir: Path) -> TaskSpec:
    """Load one task. Raises TaskConfigError when the definition is unusable."""
    task_file = task_dir / "task.json"
    if not task_file.is_file():
        raise TaskConfigError(f"{task_dir.name}: task.json not found")
    try:
        metadata = json.loads(task_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TaskConfigError(f"{task_dir.name}: task.json is not valid JSON: {exc}") from exc
    if not isinstance(metadata, dict):
        raise TaskConfigError(f"{task_dir.name}: task.json must contain an object")

    problems: list[str] = []
    missing = [k for k in REQUIRED_KEYS if k not in metadata]
    if missing:
        raise TaskConfigError(f"{task_dir.name}: task.json missing keys {missing}")
    if not TASK_ID_RE.match(str(metadata["id"])):
        raise TaskConfigError(f"{task_dir.name}: invalid task id {metadata['id']!r}")
    if metadata["id"] != task_dir.name:
        problems.append(f"task id {metadata['id']!r} does not match directory name {task_dir.name!r}")
    if not isinstance(metadata["timeout_seconds"], int) or metadata["timeout_seconds"] <= 0:
        problems.append("timeout_seconds must be a positive integer")

    for key in ("starter_dir", "reference_dir", "hidden_tests_dir", "grader_dir"):
        if not (task_dir / metadata[key]).is_dir():
            problems.append(f"{key} {metadata[key]!r} does not exist")
    if not (task_dir / metadata["prompt_file"]).is_file():
        problems.append(f"prompt_file {metadata['prompt_file']!r} does not exist")

    grader_dir = task_dir / metadata["grader_dir"]
    grading = load_grading_config(grader_dir / "grading.json")
    if not (grader_dir / "pytest.ini").is_file():
        problems.append("grader/pytest.ini is missing")

    for workspace_key in ("starter_dir", "reference_dir"):
        base = task_dir / metadata[workspace_key]
        for rel in metadata["required_paths"]:
            if not (base / rel).is_file():
                problems.append(f"{workspace_key} is missing required path {rel!r}")

    return TaskSpec(id=metadata["id"], root=task_dir, metadata=metadata, grading=grading, problems=problems)


class TaskRegistry:
    def __init__(self, tasks_dir: Path) -> None:
        self.tasks_dir = tasks_dir

    def task_ids(self) -> list[str]:
        if not self.tasks_dir.is_dir():
            return []
        return sorted(p.name for p in self.tasks_dir.iterdir() if (p / "task.json").is_file())

    def get(self, task_id: str) -> TaskSpec:
        if not TASK_ID_RE.match(task_id):
            raise NotFoundError(f"task {task_id!r} not found")
        task_dir = self.tasks_dir / task_id
        if not (task_dir / "task.json").is_file():
            raise NotFoundError(f"task {task_id!r} not found")
        return load_task(task_dir)

    def all(self) -> list[TaskSpec]:
        return [self.get(task_id) for task_id in self.task_ids()]
