from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.api.dependencies import AppContext, get_context, get_session
from app.evaluation.validation import load_saved_validation
from app.models.evaluation import Evaluation
from app.sandbox.docker import docker_status
from app.schemas.api import HealthOut, Overview

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthOut)
def health(ctx: AppContext = Depends(get_context)) -> HealthOut:
    try:
        ctx.database.ping()
        database = "ok"
    except SQLAlchemyError as exc:
        database = f"error: {exc.__class__.__name__}"
    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        version=__version__,
        database=database,
        docker=docker_status(ctx.settings.docker_image),
        sandbox_mode=ctx.settings.sandbox_mode,
        allow_unsafe_local=ctx.settings.allow_unsafe_local,
    )


@router.get("/stats/overview", response_model=Overview)
def overview(ctx: AppContext = Depends(get_context), session: Session = Depends(get_session)) -> Overview:
    by_status = dict(session.execute(select(Evaluation.status, func.count()).group_by(Evaluation.status)).all())
    scored = select(Evaluation.total_score).where(Evaluation.total_score.is_not(None), Evaluation.status.in_(["completed", "incomplete"]))
    scores = [s for (s,) in session.execute(scored).all()]
    resolved = session.scalar(select(func.count()).where(Evaluation.resolved.is_(True))) or 0
    validation = {}
    for task_id in ctx.registry.task_ids():
        saved = load_saved_validation(task_id, ctx.settings)
        validation[task_id] = None if saved is None else {"passed": saved["passed"], "created_at": saved["created_at"],
                                                          "sandbox_mode": saved.get("sandbox_mode")}
    return Overview(
        total_evaluations=sum(by_status.values()),
        by_status=by_status,
        completed=by_status.get("completed", 0),
        failed_or_errored=sum(by_status.get(s, 0) for s in ("error", "invalid", "timeout", "incomplete")),
        resolved=resolved,
        average_score=round(sum(scores) / len(scores), 2) if scores else None,
        best_score=max(scores) if scores else None,
        tasks=len(ctx.registry.task_ids()),
        validation=validation,
    )
