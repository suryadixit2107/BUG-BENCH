"""Application configuration, loaded from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_TRUE = {"1", "true", "yes", "on"}


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    return default if raw is None else raw.strip().lower() in _TRUE


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name)
    path = Path(raw) if raw else default
    return path if path.is_absolute() else (PROJECT_ROOT / path)


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    database_url: str
    tasks_dir: Path
    reports_dir: Path
    submissions_dir: Path
    sandbox_mode: str  # auto | docker | local
    allow_unsafe_local: bool
    docker_image: str
    docker_memory: str
    docker_cpus: str
    docker_pids_limit: int
    default_timeout_seconds: int
    max_upload_bytes: int
    max_extracted_bytes: int
    max_files: int
    log_level: str
    validation_runs: int = 3

    @property
    def stored_submissions_dir(self) -> Path:
        return self.data_dir / "submissions"

    @property
    def validation_dir(self) -> Path:
        return self.reports_dir / "validation"


def load_settings() -> Settings:
    _load_dotenv(PROJECT_ROOT / ".env")
    data_dir = _env_path("BUGBENCH_DATA_DIR", PROJECT_ROOT / "data")
    default_db = f"sqlite:///{(data_dir / 'bugbench.db').as_posix()}"
    sandbox_mode = os.environ.get("BUGBENCH_SANDBOX_MODE", "auto").strip().lower()
    if sandbox_mode not in {"auto", "docker", "local"}:
        raise ValueError(f"BUGBENCH_SANDBOX_MODE must be auto, docker or local (got {sandbox_mode!r})")
    return Settings(
        data_dir=data_dir,
        database_url=os.environ.get("BUGBENCH_DATABASE_URL", default_db),
        tasks_dir=_env_path("BUGBENCH_TASKS_DIR", PROJECT_ROOT / "benchmark_tasks"),
        reports_dir=_env_path("BUGBENCH_REPORTS_DIR", PROJECT_ROOT / "reports"),
        submissions_dir=_env_path("BUGBENCH_SUBMISSIONS_DIR", PROJECT_ROOT / "submissions"),
        sandbox_mode=sandbox_mode,
        allow_unsafe_local=_env_bool("BUGBENCH_ALLOW_UNSAFE_LOCAL", False),
        docker_image=os.environ.get("BUGBENCH_DOCKER_IMAGE", "bugbench-runner:latest"),
        docker_memory=os.environ.get("BUGBENCH_DOCKER_MEMORY", "1g"),
        docker_cpus=os.environ.get("BUGBENCH_DOCKER_CPUS", "2"),
        docker_pids_limit=int(os.environ.get("BUGBENCH_DOCKER_PIDS_LIMIT", "256")),
        default_timeout_seconds=int(os.environ.get("BUGBENCH_TIMEOUT_SECONDS", "300")),
        max_upload_bytes=int(os.environ.get("BUGBENCH_MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))),
        max_extracted_bytes=int(os.environ.get("BUGBENCH_MAX_EXTRACTED_BYTES", str(20 * 1024 * 1024))),
        max_files=int(os.environ.get("BUGBENCH_MAX_FILES", "500")),
        log_level=os.environ.get("BUGBENCH_LOG_LEVEL", "INFO").upper(),
        validation_runs=int(os.environ.get("BUGBENCH_VALIDATION_RUNS", "3")),
    )


def ensure_directories(settings: Settings) -> None:
    for path in (settings.data_dir, settings.reports_dir, settings.stored_submissions_dir, settings.validation_dir):
        path.mkdir(parents=True, exist_ok=True)
