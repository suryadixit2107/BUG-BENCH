"""Chooses an executor according to configuration and submission trust."""

from __future__ import annotations

from app.core.config import Settings
from app.core.exceptions import SandboxUnavailableError
from app.sandbox.base import Sandbox
from app.sandbox.docker import DockerSandbox, docker_status
from app.sandbox.local import LocalSandbox

TRUSTED_SUBMISSION_TYPES = frozenset({"starter", "reference"})


def select_sandbox(settings: Settings, *, trusted: bool) -> Sandbox:
    """Return the executor to use, or raise SandboxUnavailableError.

    Untrusted submissions are never run on the host unless the operator set
    BUGBENCH_ALLOW_UNSAFE_LOCAL=true.
    """
    mode = settings.sandbox_mode
    if mode in ("auto", "docker"):
        status = docker_status(settings.docker_image)
        if status["available"]:
            return DockerSandbox(settings)
        if mode == "docker":
            raise SandboxUnavailableError(f"Docker sandbox required but unavailable: {status['reason']}")
        reason = status["reason"]
    else:
        reason = "BUGBENCH_SANDBOX_MODE=local"

    if trusted or settings.allow_unsafe_local:
        return LocalSandbox()
    raise SandboxUnavailableError(
        f"Docker sandbox unavailable ({reason}). Refusing to run an untrusted submission directly on the host. "
        "Build the runner image, or set BUGBENCH_ALLOW_UNSAFE_LOCAL=true to accept the risk explicitly."
    )
