"""Sandbox interface shared by the Docker and local executors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class RunSpec:
    """One pytest run.

    ``kind="hidden"`` runs the grader's private tests against ``workspace``;
    ``kind="public"`` runs the workspace's own public tests.
    """

    kind: str
    workspace: Path
    output: Path
    timeout_seconds: int
    grader: Path | None = None
    public_tests_path: str = "tests"

    @property
    def junit_path(self) -> Path:
        return self.output / "junit.xml"


@dataclass
class RunResult:
    exit_code: int | None
    timed_out: bool
    duration_seconds: float
    stdout: str
    stderr: str
    sandbox: dict = field(default_factory=dict)
    infrastructure_error: str | None = None


class Sandbox(ABC):
    mode: str = "abstract"
    isolated: bool = False

    @abstractmethod
    def run(self, spec: RunSpec) -> RunResult:
        """Execute the spec. Must never raise for test failures; only for programming errors."""

    def describe(self) -> dict:
        return {"mode": self.mode, "isolated": self.isolated}


def pytest_args(spec: RunSpec, *, workspace: str, grader: str | None, output: str, sep: str = "/") -> list[str]:
    """Build the pytest argument list using paths as seen *inside* the executor."""
    junit = f"{output}{sep}junit.xml"
    common = ["-q", "-p", "no:cacheprovider", f"--junitxml={junit}", "-o", "junit_family=xunit1"]
    if spec.kind == "hidden":
        if grader is None:
            raise ValueError("hidden runs need a grader directory")
        return [
            "-m", "pytest",
            "-c", f"{grader}{sep}pytest.ini",
            f"--rootdir={grader}",
            *common,
            f"{grader}{sep}hidden_tests",
        ]
    if spec.kind == "public":
        return ["-m", "pytest", f"--rootdir={workspace}", *common, f"{workspace}{sep}{spec.public_tests_path}"]
    raise ValueError(f"unknown run kind {spec.kind!r}")
