"""Request / response schemas for the BugBench API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SubmissionType = Literal["starter", "reference", "directory"]


class HealthOut(BaseModel):
    status: str
    version: str
    database: str
    docker: dict[str, Any]
    sandbox_mode: str
    allow_unsafe_local: bool


class CategorySummary(BaseModel):
    id: str
    label: str
    points: float
    source: str
    item_count: int


class TaskSummary(BaseModel):
    id: str
    name: str
    version: str
    category: str | None = None
    difficulty: str | None = None
    summary: str | None = None
    tags: list[str] = []
    config_problems: list[str] = []
    validation_passed: bool | None = None
    validation_at: str | None = None


class TaskDetail(TaskSummary):
    prompt_markdown: str
    max_score: float
    hidden_test_count: int
    public_tests_path: str
    timeout_seconds: int
    required_paths: list[str]
    protected_paths: list[str]
    rubric: list[CategorySummary]
    integrity_ok: bool


class EvaluationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=64)
    submission_type: SubmissionType
    submission_path: str | None = Field(default=None, max_length=1024)
    label: str | None = Field(default=None, max_length=200)
    wait: bool = Field(default=False, description="Run synchronously and return the finished evaluation.")


class EvaluationSummary(BaseModel):
    id: str
    task_id: str
    status: str
    resolved: bool
    total_score: float | None
    max_score: float
    tests_total: int
    tests_passed: int
    tests_failed: int
    tests_not_executed: int
    duration_seconds: float | None
    created_at: str | None
    created_at_local: str | None
    finished_at: str | None
    submission: dict[str, Any]
    sandbox: dict[str, Any] | None
    errors: list[str]
    rerun_of: str | None
    has_report: bool


class EvaluationDetail(EvaluationSummary):
    started_at: str | None
    test_duration_seconds: float | None
    score_breakdown: list[dict[str, Any]]
    integrity: dict[str, Any] | None
    test_results: list[dict[str, Any]]
    stdout_tail: str | None
    stderr_tail: str | None
    failure_analysis: dict[str, Any]


class EvaluationList(BaseModel):
    total: int
    items: list[EvaluationSummary]


class Overview(BaseModel):
    total_evaluations: int
    by_status: dict[str, int]
    completed: int
    failed_or_errored: int
    resolved: int
    average_score: float | None
    best_score: float | None
    tasks: int
    validation: dict[str, Any]
