from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.analysis import compare_evaluations, failure_analysis
from app.api.dependencies import AppContext, get_context, get_session
from app.core.exceptions import NotFoundError
from app.evaluation.engine import STATUSES
from app.models.evaluation import Evaluation, Submission
from app.schemas.api import EvaluationCreate, EvaluationDetail, EvaluationList
from app.services.report_service import serialize_evaluation

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


def _load(session: Session, evaluation_id: str) -> Evaluation:
    evaluation = session.get(Evaluation, evaluation_id)
    if evaluation is None:
        raise NotFoundError(f"evaluation {evaluation_id!r} not found")
    return evaluation


def _detail(evaluation: Evaluation) -> dict:
    data = serialize_evaluation(evaluation)
    data["failure_analysis"] = failure_analysis(data)
    return data


async def _dispatch(ctx: AppContext, session: Session, evaluation: Evaluation, wait: bool, background: BackgroundTasks):
    if wait:
        await run_in_threadpool(ctx.engine.run, evaluation.id)
        session.expire_all()
        return JSONResponse(status_code=status.HTTP_201_CREATED, content=_detail(_load(session, evaluation.id)))
    background.add_task(ctx.engine.run, evaluation.id)
    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=_detail(evaluation))


@router.post("", response_model=EvaluationDetail, status_code=status.HTTP_202_ACCEPTED,
             responses={201: {"description": "Finished evaluation (wait=true)"}})
async def create_evaluation(
    body: EvaluationCreate,
    background: BackgroundTasks,
    ctx: AppContext = Depends(get_context),
    session: Session = Depends(get_session),
):
    task = ctx.registry.get(body.task_id)
    if body.submission_type == "directory":
        if not body.submission_path:
            raise HTTPException(422, detail="submission_path is required when submission_type is 'directory'")
        submission = ctx.submissions.from_directory(session, task, body.submission_path, body.label)
    else:
        if body.submission_path:
            raise HTTPException(422, detail="submission_path is only valid for directory submissions")
        submission = ctx.submissions.from_builtin(session, task, body.submission_type, body.label)
    evaluation = ctx.engine.create(session, submission)
    return await _dispatch(ctx, session, evaluation, body.wait, background)


@router.post("/upload", response_model=EvaluationDetail, status_code=status.HTTP_202_ACCEPTED)
async def upload_evaluation(
    background: BackgroundTasks,
    task_id: str = Form(...),
    file: UploadFile = File(..., description="Zip archive of the workspace"),
    label: str | None = Form(default=None, max_length=200),
    wait: bool = Form(default=False),
    ctx: AppContext = Depends(get_context),
    session: Session = Depends(get_session),
):
    task = ctx.registry.get(task_id)
    data = await file.read(ctx.settings.max_upload_bytes + 1)
    submission = ctx.submissions.from_zip(session, task, data, file.filename or "upload.zip", label)
    evaluation = ctx.engine.create(session, submission)
    return await _dispatch(ctx, session, evaluation, wait, background)


@router.get("", response_model=EvaluationList)
def list_evaluations(
    task_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    submission_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
):
    if status_filter and status_filter not in STATUSES:
        raise HTTPException(422, detail=f"status must be one of {list(STATUSES)}")
    stmt = select(Evaluation)
    if task_id:
        stmt = stmt.where(Evaluation.task_id == task_id)
    if status_filter:
        stmt = stmt.where(Evaluation.status == status_filter)
    if submission_type:
        stmt = stmt.join(Submission).where(Submission.submission_type == submission_type)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(stmt.order_by(Evaluation.created_at.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [serialize_evaluation(e, include_tests=False) for e in rows]}


@router.get("/compare")
def compare(ids: str = Query(..., description="Comma-separated evaluation IDs (2-10)"), session: Session = Depends(get_session)):
    id_list = [i.strip() for i in ids.split(",") if i.strip()]
    if len(set(id_list)) < 2 or len(id_list) > 10:
        raise HTTPException(422, detail="provide between 2 and 10 distinct evaluation IDs")
    evaluations = [serialize_evaluation(_load(session, i)) for i in dict.fromkeys(id_list)]
    return compare_evaluations(evaluations)


@router.get("/{evaluation_id}", response_model=EvaluationDetail)
def get_evaluation(evaluation_id: str, session: Session = Depends(get_session)):
    return _detail(_load(session, evaluation_id))


@router.get("/{evaluation_id}/report")
def get_report(
    evaluation_id: str,
    format: str = Query(default="json", pattern="^(json|markdown)$"),
    ctx: AppContext = Depends(get_context),
    session: Session = Depends(get_session),
):
    evaluation = _load(session, evaluation_id)
    path_str = evaluation.report_json_path if format == "json" else evaluation.report_md_path
    if not path_str:
        raise HTTPException(404, detail=f"no report yet (evaluation status: {evaluation.status})")
    path = Path(path_str).resolve()
    if not path.is_relative_to(ctx.settings.reports_dir.resolve()) or not path.is_file():
        raise HTTPException(404, detail="report file not found")
    media = "application/json" if format == "json" else "text/markdown"
    return FileResponse(path, media_type=media, filename=f"bugbench-{evaluation_id}.{'json' if format == 'json' else 'md'}")


@router.post("/{evaluation_id}/rerun", response_model=EvaluationDetail, status_code=status.HTTP_202_ACCEPTED)
async def rerun(
    evaluation_id: str,
    background: BackgroundTasks,
    wait: bool = False,
    ctx: AppContext = Depends(get_context),
    session: Session = Depends(get_session),
):
    original = _load(session, evaluation_id)
    if original.status in ("queued", "running"):
        raise HTTPException(409, detail="evaluation is still in progress")
    evaluation = ctx.engine.create(session, original.submission, rerun_of=original.id)
    return await _dispatch(ctx, session, evaluation, wait, background)
