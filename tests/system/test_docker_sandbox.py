"""Real Docker sandbox tests.

Skipped when Docker or the runner image is unavailable - unless
BUGBENCH_REQUIRE_DOCKER=1 (set in CI's docker job), in which case they FAIL,
so CI cannot silently pass without exercising the sandbox.
"""

from __future__ import annotations

import dataclasses
import os
import subprocess

import pytest

from app.sandbox.base import RunSpec
from app.sandbox.docker import DockerSandbox, docker_status

pytestmark = [pytest.mark.docker, pytest.mark.slow]


@pytest.fixture
def docker_settings(settings):
    status = docker_status(settings.docker_image)
    if not status["available"]:
        if os.environ.get("BUGBENCH_REQUIRE_DOCKER") == "1":
            pytest.fail(f"Docker required but unavailable: {status['reason']}")
        pytest.skip(f"Docker sandbox unavailable: {status['reason']}")
    return dataclasses.replace(settings, sandbox_mode="docker")


def _public_run(tmp_path, settings, test_source: str, timeout: int = 120):
    ws = tmp_path / "root" / "workspace"
    (ws / "tests").mkdir(parents=True)
    (ws / "tests" / "test_probe.py").write_text(test_source)
    spec = RunSpec(kind="public", workspace=ws, output=tmp_path / "root" / "output", timeout_seconds=timeout)
    return DockerSandbox(settings).run(spec)


def test_reference_scores_100_in_docker(docker_settings, task):
    from app.evaluation.runner import run_suite

    suite = run_suite(task, task.reference_dir, DockerSandbox(docker_settings), kind="hidden", timeout_seconds=300)
    assert suite.state == "ok", suite.errors
    assert len(suite.junit.outcomes) == 28
    assert all(o.outcome == "passed" for o in suite.junit.outcomes.values())


def test_network_is_disabled(docker_settings, tmp_path):
    result = _public_run(tmp_path, docker_settings, (
        "import socket, pytest\n\n"
        "def test_net():\n"
        "    with pytest.raises(OSError):\n"
        "        socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
    ))
    assert result.exit_code == 0, result.stdout


def test_runs_as_non_root_with_read_only_workspace(docker_settings, tmp_path):
    result = _public_run(tmp_path, docker_settings, (
        "import os, pathlib, pytest\n\n"
        "def test_user():\n"
        "    assert os.getuid() != 0\n\n"
        "def test_ro():\n"
        "    with pytest.raises(OSError):\n"
        "        pathlib.Path('/workspace/x').write_text('x')\n"
    ))
    assert result.exit_code == 0, result.stdout


def test_timeout_kills_and_removes_container(docker_settings, tmp_path):
    result = _public_run(tmp_path, docker_settings, "import time\n\ndef test_hang():\n    time.sleep(600)\n", timeout=10)
    assert result.timed_out
    leftover = subprocess.run(["docker", "ps", "-aq", "--filter", "name=bugbench-"], capture_output=True, text=True)
    assert leftover.stdout.strip() == ""
