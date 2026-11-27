"""Domain exceptions. API routes translate these into HTTP errors."""

from __future__ import annotations


class BugBenchError(Exception):
    """Base class for expected, user-facing errors."""

    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(BugBenchError):
    status_code = 404


class InvalidSubmissionError(BugBenchError):
    status_code = 422


class TaskConfigError(BugBenchError):
    status_code = 500


class SandboxUnavailableError(BugBenchError):
    status_code = 503


class IntegrityViolationError(BugBenchError):
    status_code = 409
