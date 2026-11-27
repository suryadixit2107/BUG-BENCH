"""Docker executor with defensive restrictions.

Restrictions applied to every evaluation container:
``--network none``, memory/CPU/PID limits, read-only root filesystem, a small
tmpfs for /tmp, all Linux capabilities dropped, ``no-new-privileges``, a
non-root user (nobody), read-only mounts for the workspace and grader, and no
Docker socket or host secrets mounted. Containers are removed after the run and
force-killed on timeout.

This reduces risk but is not a hardened sandbox: containers share the host
kernel. Untrusted code at scale warrants gVisor/Kata/Firecracker or dedicated VMs.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid

from app.core.config import Settings
from app.sandbox.base import RunResult, RunSpec, Sandbox, pytest_args
from app.utils.files import tail

CONTAINER_USER = "65534:65534"


def docker_binary() -> str | None:
    return shutil.which("docker")


def docker_status(image: str | None = None) -> dict:
    """Probe Docker without raising. Returns {'available': bool, 'reason': str, ...}."""
    binary = docker_binary()
    if binary is None:
        return {"available": False, "reason": "docker CLI not found on PATH"}
    try:
        info = subprocess.run(
            [binary, "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "reason": f"docker info failed: {exc}"}
    if info.returncode != 0:
        return {"available": False, "reason": f"docker daemon not reachable: {info.stderr.strip()[:300]}"}
    status = {"available": True, "reason": "ok", "server_version": info.stdout.strip()}
    if image:
        inspect = subprocess.run([binary, "image", "inspect", image], capture_output=True, timeout=15, check=False)
        status["image"] = image
        status["image_present"] = inspect.returncode == 0
        if inspect.returncode != 0:
            status["available"] = False
            status["reason"] = f"runner image {image!r} not built (run: docker build -f Dockerfile.runner -t {image} .)"
    return status


class DockerSandbox(Sandbox):
    mode = "docker"
    isolated = True

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.binary = docker_binary() or "docker"

    def describe(self) -> dict:
        return {
            "mode": self.mode,
            "isolated": True,
            "image": self.settings.docker_image,
            "restrictions": [
                "network=none", f"memory={self.settings.docker_memory}", f"cpus={self.settings.docker_cpus}",
                f"pids-limit={self.settings.docker_pids_limit}", "read-only rootfs", "cap-drop=ALL",
                "no-new-privileges", f"user={CONTAINER_USER}", "workspace+grader mounted read-only",
            ],
            "warning": "Container isolation shares the host kernel; it is not a hardened sandbox.",
        }

    def build_command(self, spec: RunSpec, name: str) -> list[str]:
        mounts = ["-v", f"{spec.workspace.resolve()}:/workspace:ro", "-v", f"{spec.output.resolve()}:/output:rw"]
        if spec.grader is not None:
            mounts += ["-v", f"{spec.grader.resolve()}:/grader:ro"]
        workdir = "/workspace" if spec.kind == "public" else "/tmp"  # noqa: S108 - path inside the container
        return [
            self.binary, "run", "--rm", "--name", name,
            "--network", "none",
            "--memory", self.settings.docker_memory, "--memory-swap", self.settings.docker_memory,
            "--cpus", self.settings.docker_cpus,
            "--pids-limit", str(self.settings.docker_pids_limit),
            "--read-only", "--tmpfs", "/tmp:rw,size=256m",  # noqa: S108 - container tmpfs
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", CONTAINER_USER,
            "-e", "PYTHONPATH=/workspace", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONHASHSEED=0",
            "-e", "HOME=/tmp",
            "-w", workdir,
            *mounts,
            self.settings.docker_image,
            "python", *pytest_args(spec, workspace="/workspace", grader="/grader" if spec.grader else None, output="/output"),
        ]

    def run(self, spec: RunSpec) -> RunResult:
        spec.output.mkdir(parents=True, exist_ok=True)
        # The container runs as nobody: it must be able to traverse the (0700) temp
        # root, read the staged workspace/grader, and write junit.xml to output.
        spec.workspace.parent.chmod(0o755)
        spec.output.chmod(0o777)
        name = f"bugbench-{uuid.uuid4().hex[:12]}"
        command = self.build_command(spec, name)
        started = time.monotonic()
        timed_out = False
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=spec.timeout_seconds, check=False,
                                  encoding="utf-8", errors="replace")
            exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = None
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        except OSError as exc:
            return RunResult(None, False, 0.0, "", "", self.describe(), f"failed to start docker: {exc}")
        finally:
            # Always make sure the container is gone (covers timeout and crashes).
            subprocess.run([self.binary, "rm", "-f", name], capture_output=True, timeout=30, check=False)
        infra_error = None
        if exit_code == 125:
            infra_error = f"docker could not start the container: {stderr.strip()[:500]}"
        return RunResult(
            exit_code=exit_code,
            timed_out=timed_out,
            duration_seconds=round(time.monotonic() - started, 3),
            stdout=tail(stdout, 20000),
            stderr=tail(stderr, 20000),
            sandbox=self.describe(),
            infrastructure_error=infra_error,
        )
