from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from app.core.exceptions import SandboxUnavailableError
from app.sandbox.base import RunSpec, pytest_args
from app.sandbox.docker import DockerSandbox
from app.sandbox.factory import select_sandbox
from app.sandbox.local import LocalSandbox


def test_untrusted_code_refused_without_docker(settings, no_docker):
    with pytest.raises(SandboxUnavailableError, match="Refusing to run an untrusted submission"):
        select_sandbox(settings, trusted=False)


def test_trusted_code_falls_back_to_labelled_local(settings, no_docker):
    sandbox = select_sandbox(settings, trusted=True)
    assert isinstance(sandbox, LocalSandbox)
    assert sandbox.describe()["isolated"] is False
    assert "warning" in sandbox.describe()


def test_explicit_opt_in_allows_local(unsafe_settings, no_docker):
    assert isinstance(select_sandbox(unsafe_settings, trusted=False), LocalSandbox)


def test_docker_mode_never_falls_back(settings, no_docker):
    strict = dataclasses.replace(settings, sandbox_mode="docker", allow_unsafe_local=True)
    with pytest.raises(SandboxUnavailableError, match="Docker sandbox required"):
        select_sandbox(strict, trusted=True)


def test_docker_selected_when_available(settings, monkeypatch):
    monkeypatch.setattr("app.sandbox.factory.docker_status", lambda image=None: {"available": True, "reason": "ok"})
    assert isinstance(select_sandbox(settings, trusted=False), DockerSandbox)


def test_docker_command_applies_restrictions(settings, tmp_path):
    spec = RunSpec(kind="hidden", workspace=tmp_path / "ws", output=tmp_path / "out", timeout_seconds=10, grader=tmp_path / "g")
    cmd = DockerSandbox(settings).build_command(spec, "bugbench-test")
    joined = " ".join(cmd)
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit",
                 "--memory", "--cpus", "--user 65534:65534", ":/workspace:ro", ":/grader:ro", "--rm"):
        assert flag in joined, flag
    assert "docker.sock" not in joined
    assert cmd[-1] == "/grader/hidden_tests"


def test_pytest_args_pin_grader_config():
    spec = RunSpec(kind="hidden", workspace=Path("w"), output=Path("o"), timeout_seconds=1, grader=Path("g"))
    args = pytest_args(spec, workspace="/w", grader="/g", output="/o")
    assert args[:4] == ["-m", "pytest", "-c", "/g/pytest.ini"]
    assert "--rootdir=/g" in args
    with pytest.raises(ValueError):
        pytest_args(dataclasses.replace(spec, grader=None), workspace="/w", grader=None, output="/o")
    with pytest.raises(ValueError):
        pytest_args(dataclasses.replace(spec, kind="other"), workspace="/w", grader="/g", output="/o")


def test_local_sandbox_timeout_kills_process(tmp_path):
    ws = tmp_path / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "tests" / "test_hang.py").write_text("import time\n\ndef test_hang():\n    time.sleep(60)\n")
    spec = RunSpec(kind="public", workspace=ws, output=tmp_path / "out", timeout_seconds=3)
    result = LocalSandbox().run(spec)
    assert result.timed_out
    assert result.duration_seconds < 30


def test_local_sandbox_scrubs_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPER_SECRET_TOKEN", "hunter2")
    ws = tmp_path / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "tests" / "test_env.py").write_text(
        "import os\n\ndef test_env():\n    assert 'SUPER_SECRET_TOKEN' not in os.environ\n"
    )
    spec = RunSpec(kind="public", workspace=ws, output=tmp_path / "out", timeout_seconds=60)
    result = LocalSandbox().run(spec)
    assert result.exit_code == 0, result.stdout + result.stderr
