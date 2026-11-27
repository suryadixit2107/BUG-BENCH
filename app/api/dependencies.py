"""Shared application context and FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.database import Database
from app.evaluation.engine import EvaluationEngine
from app.services.submission_service import SubmissionService
from app.services.task_registry import TaskRegistry


@dataclass
class AppContext:
    settings: Settings
    database: Database
    registry: TaskRegistry
    engine: EvaluationEngine
    submissions: SubmissionService


def get_context(request: Request) -> AppContext:
    return request.app.state.ctx


def get_session(request: Request) -> Iterator[Session]:
    ctx: AppContext = request.app.state.ctx
    with ctx.database.session() as session:
        yield session
