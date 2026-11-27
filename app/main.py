"""BugBench API entry point: ``uvicorn app.main:app``."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from app import __version__
from app.api.dependencies import AppContext
from app.api.routes import evaluations, health, tasks
from app.core.config import Settings, ensure_directories, load_settings
from app.core.exceptions import BugBenchError
from app.core.logging import configure_logging, get_logger
from app.database.database import Database
from app.evaluation.engine import EvaluationEngine
from app.models.evaluation import Evaluation, TaskRecord
from app.services.submission_service import SubmissionService
from app.services.task_registry import TaskRegistry

log = get_logger(__name__)


def build_context(settings: Settings) -> AppContext:
    ensure_directories(settings)
    database = Database(settings.database_url)
    database.init_schema()
    registry = TaskRegistry(settings.tasks_dir)
    return AppContext(
        settings=settings,
        database=database,
        registry=registry,
        engine=EvaluationEngine(settings, database, registry),
        submissions=SubmissionService(settings),
    )


def _startup_housekeeping(ctx: AppContext) -> None:
    with ctx.database.session() as session:
        # Evaluations left running by a crashed/stopped server can never finish.
        session.execute(
            update(Evaluation)
            .where(Evaluation.status.in_(["queued", "running"]))
            .values(status="error", errors=["interrupted: server stopped before the evaluation finished"])
        )
        for task_id in ctx.registry.task_ids():
            try:
                task = ctx.registry.get(task_id)
            except BugBenchError as exc:
                log.error("task %s could not be loaded: %s", task_id, exc.message)
                continue
            record = session.scalar(select(TaskRecord).where(TaskRecord.id == task.id)) or TaskRecord(id=task.id)
            record.name = task.name
            record.version = task.metadata["version"]
            record.category = task.metadata.get("category")
            record.difficulty = task.metadata.get("difficulty")
            record.metadata_json = task.metadata
            session.merge(record)
        session.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    ctx = build_context(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        _startup_housekeeping(ctx)
        log.info("BugBench %s ready (sandbox_mode=%s)", __version__, settings.sandbox_mode)
        yield
        ctx.database.dispose()

    app = FastAPI(
        title="BugBench",
        version=__version__,
        description="BugBench — Test the code. Not the claims. A reproducible benchmark for AI coding agents.",
        lifespan=lifespan,
    )
    app.state.ctx = ctx

    @app.exception_handler(BugBenchError)
    async def _bugbench_error(_request: Request, exc: BugBenchError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    app.include_router(health.router)
    app.include_router(tasks.router)
    app.include_router(evaluations.router)
    return app


app = create_app()
