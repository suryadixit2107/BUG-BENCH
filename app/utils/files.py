"""Filesystem helpers: hashing, filtered copies and safe archive extraction."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from app.core.exceptions import InvalidSubmissionError

# Generated artefacts that never belong in a submission snapshot or a hash.
IGNORED_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git", ".venv", "venv", ".DS_Store"}
IGNORED_SUFFIXES = {".pyc", ".pyo", ".db", ".db-journal", ".db-wal", ".db-shm"}


def is_ignored(path: Path) -> bool:
    return path.name in IGNORED_NAMES or path.suffix in IGNORED_SUFFIXES


def iter_files(root: Path) -> list[Path]:
    """All regular files under ``root`` (sorted, relative), skipping ignored artefacts."""
    results: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_NAMES)
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if is_ignored(full):
                continue
            results.append(full.relative_to(root))
    return results


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_tree(root: Path) -> dict[str, str]:
    """Map of posix relative path -> sha256 for every file under ``root``."""
    return {p.as_posix(): sha256_file(root / p) for p in iter_files(root)}


def tree_digest(root: Path) -> str:
    """Single digest summarising the content and layout of a directory tree."""
    digest = hashlib.sha256()
    for rel, file_hash in sorted(hash_tree(root).items()):
        digest.update(f"{rel}\0{file_hash}\n".encode())
    return digest.hexdigest()


def find_symlinks(root: Path) -> list[str]:
    links: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            full = Path(dirpath) / name
            if full.is_symlink():
                links.append(full.relative_to(root).as_posix())
    return links


def copy_tree_filtered(src: Path, dst: Path) -> None:
    """Copy a tree without generated artefacts. Refuses to follow symlinks."""
    links = find_symlinks(src)
    if links:
        raise InvalidSubmissionError(f"symbolic links are not allowed in submissions: {links[:5]}")
    shutil.copytree(src, dst, ignore=lambda _d, names: [n for n in names if is_ignored(Path(n))])


def rmtree_force(path: Path) -> None:
    """Remove a tree, clearing read-only bits first if needed (Windows)."""

    def _onexc(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if path.exists():
        shutil.rmtree(path, onexc=_onexc)


def _validate_member_name(name: str) -> PurePosixPath:
    normalized = name.replace("\\", "/")
    member = PurePosixPath(normalized)
    if normalized.startswith("/") or member.is_absolute():
        raise InvalidSubmissionError(f"archive member has an absolute path: {name!r}")
    if any(part == ".." for part in member.parts):
        raise InvalidSubmissionError(f"archive member escapes the extraction directory: {name!r}")
    if member.parts and ":" in member.parts[0]:
        raise InvalidSubmissionError(f"archive member has a drive prefix: {name!r}")
    return member


def safe_extract_zip(archive: Path, dest: Path, *, max_bytes: int, max_files: int) -> None:
    """Extract a zip archive defensively (no traversal, no symlinks, bounded size/count)."""
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise InvalidSubmissionError("upload is not a valid zip archive") from exc
    with zf:
        members = zf.infolist()
        files = [m for m in members if not m.is_dir()]
        if not files:
            raise InvalidSubmissionError("archive is empty")
        if len(files) > max_files:
            raise InvalidSubmissionError(f"archive contains {len(files)} files (limit {max_files})")
        total = sum(m.file_size for m in files)
        if total > max_bytes:
            raise InvalidSubmissionError(f"archive expands to {total} bytes (limit {max_bytes})")
        dest.mkdir(parents=True, exist_ok=True)
        dest_resolved = dest.resolve()
        for info in members:
            member = _validate_member_name(info.filename)
            if stat.S_ISLNK(info.external_attr >> 16):
                raise InvalidSubmissionError(f"archive member is a symbolic link: {info.filename!r}")
            target = (dest / Path(*member.parts)).resolve()
            if not target.is_relative_to(dest_resolved):
                raise InvalidSubmissionError(f"archive member escapes the extraction directory: {info.filename!r}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with zf.open(info) as source, target.open("wb") as out:
                for chunk in iter(lambda: source.read(65536), b""):
                    written += len(chunk)
                    if written > info.file_size:
                        raise InvalidSubmissionError("archive member is larger than declared")
                    out.write(chunk)


def tail(text: str | None, limit: int = 4000) -> str:
    if not text:
        return ""
    return text if len(text) <= limit else "...[truncated]...\n" + text[-limit:]
