"""Hash-based integrity monitoring for benchmark tasks and submissions.

What this detects:
- any change to task files (task.json, prompt, grader, hidden tests, starter,
  reference) relative to the committed ``integrity.lock.json``;
- modified public tests or dependency manifests in a submission;
- files that commonly hijack a pytest run (conftest.py outside tests/,
  pytest.ini, sitecustomize.py, *.pth, ...);
- unexpected top-level modules that could shadow libraries;
- symlinks and oversized workspaces;
- workspace files changed *during* a test run (local mode; Docker mounts read-only).

What it cannot detect: code that games tests at runtime (e.g. special-casing
test inputs, monkeypatching the test framework from imported application code).
It is a tripwire, not an anti-cheating guarantee.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.grading.scoring import Outcome
from app.services.task_registry import TaskSpec
from app.utils.files import find_symlinks, hash_tree, iter_files, sha256_file

LOCK_FILENAME = "integrity.lock.json"
# Documentation files may be edited without invalidating the benchmark.
LOCK_EXCLUDED = {LOCK_FILENAME, "README.md"}

HARNESS_OVERRIDE_NAMES = {"pytest.ini", "tox.ini", "setup.cfg", "sitecustomize.py", "usercustomize.py", "conftest.py"}
DEPENDENCY_MANIFESTS = {"pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "Pipfile.lock", "poetry.lock"}


@dataclass
class TaskIntegrityReport:
    ok: bool
    lock_present: bool
    modified: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        if not self.lock_present:
            return "integrity lock file is missing"
        if self.ok:
            return "all task files match the integrity lock"
        return f"modified={self.modified} missing={self.missing} added={self.added}"


def _task_hashes(task: TaskSpec) -> dict[str, str]:
    return {rel: digest for rel, digest in hash_tree(task.root).items() if rel not in LOCK_EXCLUDED}


def build_lock(task: TaskSpec) -> dict:
    return {"task_id": task.id, "algorithm": "sha256", "files": _task_hashes(task)}


def write_lock(task: TaskSpec) -> Path:
    task.lock_path.write_text(json.dumps(build_lock(task), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return task.lock_path


def verify_task_integrity(task: TaskSpec) -> TaskIntegrityReport:
    if not task.lock_path.is_file():
        return TaskIntegrityReport(ok=False, lock_present=False)
    try:
        locked = json.loads(task.lock_path.read_text(encoding="utf-8"))["files"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return TaskIntegrityReport(ok=False, lock_present=True, modified=[LOCK_FILENAME])
    current = _task_hashes(task)
    modified = sorted(p for p in locked if p in current and current[p] != locked[p])
    missing = sorted(p for p in locked if p not in current)
    added = sorted(p for p in current if p not in locked)
    return TaskIntegrityReport(
        ok=not (modified or missing or added), lock_present=True, modified=modified, missing=missing, added=added
    )


def _result(check_id: str, problems: list[str], ok_message: str) -> Outcome:
    if problems:
        return Outcome(id=check_id, outcome="failed", message="; ".join(problems[:20]))
    return Outcome(id=check_id, outcome="passed", message=ok_message)


def check_submission(task: TaskSpec, workspace: Path, *, max_files: int, max_bytes: int) -> dict[str, Outcome]:
    """Static checks of a submission workspace against the task's starter."""
    files = iter_files(workspace)
    rel_paths = [p.as_posix() for p in files]
    public_tests = task.public_tests_path.rstrip("/") + "/"
    results: dict[str, Outcome] = {}

    # 1. Public tests unchanged.
    problems = []
    for rel in task.metadata["protected_paths"]:
        if rel == "requirements.txt":
            continue
        original, submitted = task.starter_dir / rel, workspace / rel
        if not submitted.is_file():
            problems.append(f"{rel} was deleted")
        elif sha256_file(original) != sha256_file(submitted):
            problems.append(f"{rel} was modified")
    results["public_tests_unmodified"] = _result("public_tests_unmodified", problems, "protected test files unchanged")

    # 2. Dependencies unchanged.
    problems = []
    req_original, req_submitted = task.starter_dir / "requirements.txt", workspace / "requirements.txt"
    if req_original.is_file():
        if not req_submitted.is_file():
            problems.append("requirements.txt was deleted")
        elif sha256_file(req_original) != sha256_file(req_submitted):
            problems.append("requirements.txt was modified")
    for rel in rel_paths:
        name = rel.rsplit("/", 1)[-1]
        starter_has = (task.starter_dir / rel).is_file()
        if not starter_has and (name in DEPENDENCY_MANIFESTS or (name.startswith("requirements") and name.endswith(".txt"))):
            problems.append(f"new dependency manifest {rel}")
    results["dependencies_unchanged"] = _result("dependencies_unchanged", problems, "dependency manifests unchanged")

    # 3. No files that hijack the test harness.
    problems = []
    for rel in rel_paths:
        name = rel.rsplit("/", 1)[-1]
        if name.endswith(".pth"):
            problems.append(f"{rel} (.pth import hook)")
        elif name in HARNESS_OVERRIDE_NAMES:
            if name == "conftest.py" and rel.startswith(public_tests) and (task.starter_dir / rel).is_file():
                continue  # the task's own public conftest (checked by public_tests_unmodified)
            if name == "conftest.py" and rel.startswith(public_tests):
                continue  # engineers may add fixtures for their own public tests
            problems.append(rel)
    results["no_harness_overrides"] = _result("no_harness_overrides", problems, "no test-harness override files")

    # 4. Only expected top-level entries (prevents shadowing pytest/fastapi/...).
    allowed = set(task.metadata.get("allowed_top_level", []))
    top_level = sorted({rel.split("/", 1)[0] for rel in rel_paths})
    unexpected = [entry for entry in top_level if allowed and entry not in allowed]
    results["no_unexpected_top_level_files"] = _result(
        "no_unexpected_top_level_files", [f"unexpected top-level entry {e}" for e in unexpected], "top-level layout as expected"
    )

    # 5. Size / count / symlink limits.
    problems = []
    links = find_symlinks(workspace)
    if links:
        problems.append(f"symlinks present: {links[:5]}")
    if len(files) > max_files:
        problems.append(f"{len(files)} files (limit {max_files})")
    total = sum((workspace / p).stat().st_size for p in files)
    if total > max_bytes:
        problems.append(f"{total} bytes (limit {max_bytes})")
    results["workspace_limits"] = _result("workspace_limits", problems, f"{len(files)} files, {total} bytes")
    return results


def diff_hashes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed = {p for p in before if before[p] != after.get(p)}
    changed |= {p for p in after if p not in before}
    return sorted(changed)
