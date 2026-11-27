from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.api.dependencies import AppContext, get_context, get_session
from app.evaluation.validation import load_saved_validation, save_validation, validate_task
from app.integrity.checks import verify_task_integrity
from app.models.evaluation import ValidationRun
from app.schemas.api import CategorySummary, TaskDetail, TaskSummary
from app.services.task_registry import TaskSpec

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _summary(task: TaskSpec, ctx: AppContext) -> dict:
    saved = load_saved_validation(task.id, ctx.settings)
    meta = task.metadata
    return {
        "id": task.id,
        "name": task.name,
        "version": meta["version"],
        "category": meta.get("category"),
        "difficulty": meta.get("difficulty"),
        "summary": meta.get("summary"),
        "tags": meta.get("tags", []),
        "config_problems": task.problems,
        "validation_passed": saved["passed"] if saved else None,
        "validation_at": saved["created_at"] if saved else None,
    }


@router.get("", response_model=list[TaskSummary])
def list_tasks(ctx: AppContext = Depends(get_context)):
    return [_summary(task, ctx) for task in ctx.registry.all()]


@router.get("/{task_id}", response_model=TaskDetail)
def get_task(task_id: str, ctx: AppContext = Depends(get_context)):
    task = ctx.registry.get(task_id)
    return {
        **_summary(task, ctx),
        "prompt_markdown": task.prompt(),
        "max_score": task.grading.max_score,
        "hidden_test_count": len(task.grading.test_ids()),
        "public_tests_path": task.public_tests_path,
        "timeout_seconds": task.timeout_seconds,
        "required_paths": task.metadata["required_paths"],
        "protected_paths": task.metadata["protected_paths"],
        "rubric": [
            CategorySummary(id=c.id, label=c.label, points=c.points, source=c.source, item_count=len(c.items))
            for c in task.grading.categories
        ],
        "integrity_ok": verify_task_integrity(task).ok,
    }


@router.get("/{task_id}/validation")
def get_validation(task_id: str, ctx: AppContext = Depends(get_context)):
    ctx.registry.get(task_id)  # 404 for unknown tasks
    saved = load_saved_validation(task_id, ctx.settings)
    if saved is None:
        raise HTTPException(404, detail="task has not been validated yet; POST to this endpoint or run scripts.validate_benchmark")
    return saved


@router.post("/{task_id}/validation")
async def run_validation(
    task_id: str,
    runs: int = Query(default=3, ge=1, le=10),
    ctx: AppContext = Depends(get_context),
    session: Session = Depends(get_session),
):
    task = ctx.registry.get(task_id)
    result = await run_in_threadpool(validate_task, task, ctx.settings, runs)
    save_validation(result, ctx.settings)
    session.add(ValidationRun(task_id=task_id, passed=result["passed"], sandbox_mode=result["sandbox_mode"], details=result))
    session.commit()
    return result
