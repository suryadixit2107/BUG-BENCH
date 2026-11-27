"""Creates immutable submission snapshots from built-ins, directories or zip uploads."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import InvalidSubmissionError
from app.models.evaluation import Submission
from app.services.task_registry import TaskSpec
from app.utils.files import copy_tree_filtered, iter_files, rmtree_force, safe_extract_zip, tree_digest

SUBMISSION_TYPES = ("starter", "reference", "directory", "upload")


def missing_required_paths(task: TaskSpec, workspace: Path) -> list[str]:
    return [rel for rel in task.metadata["required_paths"] if not (workspace / rel).is_file()]


class SubmissionService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def from_builtin(self, session: Session, task: TaskSpec, kind: str, label: str | None = None) -> Submission:
        if kind == "starter":
            source = task.starter_dir
        elif kind == "reference":
            source = task.reference_dir
        else:
            raise InvalidSubmissionError(f"unknown built-in submission {kind!r}")
        return self._snapshot(session, task, kind, source, label or f"{task.id} {kind}", None)

    def from_directory(self, session: Session, task: TaskSpec, path: str, label: str | None = None) -> Submission:
        """Directory submissions must live under the configured submissions/ directory."""
        if not path or "\x00" in path:
            raise InvalidSubmissionError("submission_path is required for directory submissions")
        root = self.settings.submissions_dir.resolve()
        candidate = Path(path)
        candidate = (candidate if candidate.is_absolute() else root / candidate).resolve()
        if not candidate.is_relative_to(root) or candidate == root:
            raise InvalidSubmissionError("submission_path must name a directory inside the submissions/ folder")
        if not candidate.is_dir():
            raise InvalidSubmissionError(f"submission directory not found: {path}")
        return self._snapshot(session, task, "directory", candidate, label or candidate.name, candidate.name)

    def from_zip(self, session: Session, task: TaskSpec, data: bytes, filename: str, label: str | None = None) -> Submission:
        if len(data) > self.settings.max_upload_bytes:
            raise InvalidSubmissionError(f"upload is {len(data)} bytes (limit {self.settings.max_upload_bytes})")
        if not data:
            raise InvalidSubmissionError("upload is empty")
        with tempfile.TemporaryDirectory(prefix="bugbench-upload-") as tmp:
            archive = Path(tmp) / "upload.zip"
            archive.write_bytes(data)
            extracted = Path(tmp) / "extracted"
            safe_extract_zip(
                archive, extracted, max_bytes=self.settings.max_extracted_bytes, max_files=self.settings.max_files
            )
            root = _unwrap_single_directory(task, extracted)
            safe_name = Path(filename or "upload.zip").name[:200]
            return self._snapshot(session, task, "upload", root, label or safe_name, safe_name)

    def _snapshot(
        self, session: Session, task: TaskSpec, kind: str, source: Path, label: str, original_name: str | None
    ) -> Submission:
        missing = missing_required_paths(task, source)
        if missing:
            raise InvalidSubmissionError(f"submission is missing required files: {missing}")
        submission_id = str(uuid.uuid4())
        dest = self.settings.stored_submissions_dir / submission_id
        try:
            copy_tree_filtered(source, dest)
            files = iter_files(dest)
            if len(files) > self.settings.max_files:
                raise InvalidSubmissionError(f"submission has {len(files)} files (limit {self.settings.max_files})")
            submission = Submission(
                id=submission_id,
                task_id=task.id,
                submission_type=kind,
                label=label[:200],
                original_name=original_name,
                storage_path=str(dest),
                content_sha256=tree_digest(dest),
                file_count=len(files),
            )
            session.add(submission)
            session.commit()
            return submission
        except Exception:
            session.rollback()
            rmtree_force(dest)
            raise


def _unwrap_single_directory(task: TaskSpec, extracted: Path) -> Path:
    """Accept archives that wrap the project in one top-level folder."""
    if not missing_required_paths(task, extracted):
        return extracted
    entries = [p for p in extracted.iterdir() if p.name not in {"__MACOSX"}]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return extracted
