"""Local subprocess executor - NOT a security boundary.

Used only for trusted code (the task's own starter / reference) or when an
operator explicitly opts in with ``BUGBENCH_ALLOW_UNSAFE_LOCAL=true``. It does
provide a timeout, process-tree termination, a scrubbed environment and a
throwaway temp/home directory, but the submission runs with the same OS
privileges as BugBench itself.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

from app.sandbox.base import RunResult, RunSpec, Sandbox, pytest_args
from app.utils.files import tail

_PASSTHROUGH_ENV = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL")


class LocalSandbox(Sandbox):
    mode = "local-unsandboxed"
    isolated = False

    def __init__(self, python_executable: str | None = None) -> None:
        self.python = python_executable or sys.executable

    def describe(self) -> dict:
        return {
            "mode": self.mode,
            "isolated": False,
            "warning": "Executed directly on the host without container isolation. Only appropriate for trusted code.",
            "restrictions": ["timeout", "process-tree kill", "scrubbed environment", "temporary HOME/TMP"],
        }

    def _env(self, spec: RunSpec) -> dict[str, str]:
        scratch = spec.output / "tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        env = {k: os.environ[k] for k in _PASSTHROUGH_ENV if k in os.environ}
        env.update(
            {
                "PYTHONPATH": str(spec.workspace),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONHASHSEED": "0",
                "PYTHONNOUSERSITE": "1",
                "TMP": str(scratch),
                "TEMP": str(scratch),
                "TMPDIR": str(scratch),
                "HOME": str(scratch),
                "USERPROFILE": str(scratch),
            }
        )
        return env

    def run(self, spec: RunSpec) -> RunResult:
        spec.output.mkdir(parents=True, exist_ok=True)
        args = [self.python, *pytest_args(
            spec,
            workspace=str(spec.workspace),
            grader=str(spec.grader) if spec.grader else None,
            output=str(spec.output),
            sep=os.sep,
        )]
        cwd = spec.workspace if spec.kind == "public" else spec.output
        popen_kwargs: dict = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        started = time.monotonic()
        try:
            proc = subprocess.Popen(
                args, cwd=cwd, env=self._env(spec), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", **popen_kwargs,
            )
        except OSError as exc:
            return RunResult(None, False, 0.0, "", "", self.describe(), f"failed to start test runner: {exc}")

        timed_out = False
        try:
            stdout, stderr = proc.communicate(timeout=spec.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            try:
                stdout, stderr = proc.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", "process did not exit after kill"
        duration = time.monotonic() - started
        return RunResult(
            exit_code=proc.returncode,
            timed_out=timed_out,
            duration_seconds=round(duration, 3),
            stdout=tail(stdout, 20000),
            stderr=tail(stderr, 20000),
            sandbox=self.describe(),
        )


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.kill()
    except OSError:
        pass
