"""Serialises evaluations and writes JSON / Markdown reports from persisted results."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from app import __version__
from app.analytics.analysis import failure_analysis
from app.models.evaluation import Evaluation
from app.utils.timefmt import to_local

LIMITATIONS = [
    "Scores reflect only the hidden acceptance tests and static integrity checks listed in this report.",
    "Passing all tests does not prove the absence of bugs; tests sample behaviour.",
    "Integrity checks are tripwires; they cannot detect code that games tests at runtime.",
    "Docker isolation shares the host kernel and is not a hardened sandbox.",
]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def serialize_evaluation(evaluation: Evaluation, *, include_tests: bool = True) -> dict:
    submission = evaluation.submission
    data = {
        "id": evaluation.id,
        "task_id": evaluation.task_id,
        "status": evaluation.status,
        "resolved": evaluation.resolved,
        "total_score": evaluation.total_score,
        "max_score": evaluation.max_score,
        "tests_total": evaluation.tests_total,
        "tests_passed": evaluation.tests_passed,
        "tests_failed": evaluation.tests_failed,
        "tests_not_executed": evaluation.tests_not_executed,
        "duration_seconds": evaluation.duration_seconds,
        "test_duration_seconds": evaluation.test_duration_seconds,
        "created_at": _iso(evaluation.created_at),
        "created_at_local": to_local(evaluation.created_at),
        "started_at": _iso(evaluation.started_at),
        "finished_at": _iso(evaluation.finished_at),
        "rerun_of": evaluation.rerun_of,
        "errors": evaluation.errors or [],
        "sandbox": evaluation.sandbox,
        "submission": {
            "id": submission.id,
            "type": submission.submission_type,
            "label": submission.label,
            "original_name": submission.original_name,
            "content_sha256": submission.content_sha256,
            "file_count": submission.file_count,
        },
        "has_report": bool(evaluation.report_json_path),
    }
    if include_tests:
        data["score_breakdown"] = evaluation.score_breakdown or []
        data["integrity"] = evaluation.integrity
        data["test_results"] = [
            {
                "test_id": r.test_id,
                "category": r.category,
                "outcome": r.outcome,
                "duration_seconds": r.duration_seconds,
                "message": r.message,
            }
            for r in evaluation.test_results
        ]
        data["stdout_tail"] = evaluation.stdout_tail
        data["stderr_tail"] = evaluation.stderr_tail
    return data


def _summary(data: dict) -> str:
    status = data["status"]
    if data["total_score"] is None:
        return f"Evaluation ended with status '{status}' before any tests were executed; no score was assigned."
    text = (
        f"Status '{status}'. Score {data['total_score']:g}/{data['max_score']:g}; "
        f"{data['tests_passed']}/{data['tests_total']} hidden tests passed"
    )
    if data["tests_not_executed"]:
        text += f", {data['tests_not_executed']} not executed (no points awarded)"
    text += ". " + ("All acceptance criteria met." if data["resolved"] else "The task is not fully resolved.")
    return text


def build_report(evaluation: Evaluation, task_name: str) -> dict:
    data = serialize_evaluation(evaluation)
    return {
        "project": "BugBench",
        "bugbench_version": __version__,
        "task": {"id": evaluation.task_id, "name": task_name},
        "evaluation": data,
        "failure_analysis": failure_analysis(data),
        "summary": _summary(data),
        "limitations": LIMITATIONS,
    }


def render_markdown(report: dict) -> str:
    ev = report["evaluation"]
    sandbox = ev.get("sandbox") or {}
    integrity = ev.get("integrity") or {}
    lines = [
        "# BugBench Evaluation Report",
        "",
        "_Test the code. Not the claims._",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Task | {report['task']['name']} (`{report['task']['id']}`) |",
        f"| Evaluation ID | `{ev['id']}` |",
        f"| Submission | {ev['submission']['label']} ({ev['submission']['type']}, sha256 `{ev['submission']['content_sha256'][:16]}…`) |",
        f"| Created | {ev['created_at_local']} ({ev['created_at']}) |",
        f"| Status | **{ev['status']}** |",
        f"| Resolved | {'yes' if ev['resolved'] else 'no'} |",
        f"| Total score | **{ev['total_score'] if ev['total_score'] is not None else 'n/a'} / {ev['max_score']:g}** |",
        f"| Tests | {ev['tests_passed']} passed, {ev['tests_failed']} failed, {ev['tests_not_executed']} not executed |",
        f"| Duration | {ev['duration_seconds']} s total, {ev['test_duration_seconds']} s in tests |",
        f"| Sandbox | {sandbox.get('mode', 'n/a')} (isolated: {sandbox.get('isolated', False)}) |",
        "",
        "## Summary",
        "",
        report["summary"],
        "",
        "## Category scores",
        "",
        "| Category | Earned | Possible | Passed | Notes |",
        "|---|---:|---:|---:|---|",
    ]
    for cat in ev.get("score_breakdown") or []:
        earned, possible = f"{cat['points_earned']:g}", f"{cat['points_possible']:g}"
        lines.append(f"| {cat['label']} | {earned} | {possible} | {cat['passed']}/{cat['total']} | {cat['explanation']} |")
    if not ev.get("score_breakdown"):
        lines.append("| _not scored_ | | | | |")

    lines += ["", "## Test results", "", "| Test | Category | Outcome |", "|---|---|---|"]
    for t in ev.get("test_results") or []:
        lines.append(f"| `{t['test_id']}` | {t['category'] or '-'} | {t['outcome']} |")

    failures = [t for t in ev.get("test_results") or [] if t["outcome"] in ("failed", "error")]
    if failures:
        lines += ["", "## Failure details", ""]
        for t in failures:
            message = (t["message"] or "").strip().splitlines()
            lines += [f"### `{t['test_id']}`", "", "```", *message[:25], "```", ""]

    lines += ["", "## Integrity", ""]
    task_integrity = integrity.get("task") or {}
    lines.append(f"- Task files match integrity lock: **{task_integrity.get('ok', 'not checked')}**")
    for check, info in (integrity.get("submission_checks") or {}).items():
        lines.append(f"- `{check}`: {info['outcome']} — {info['message']}")
    changed = integrity.get("workspace_changed_during_run") or []
    lines.append(f"- Workspace modified during run: {changed if changed else 'no'}")

    lines += ["", "## Errors", ""]
    lines += [f"- {e.splitlines()[0] if e else e}" for e in ev["errors"]] or ["- none"]
    lines += ["", "## Sandbox", ""]
    for key, value in sandbox.items():
        lines.append(f"- {key}: {value}")
    lines += ["", "## Limitations", ""] + [f"- {item}" for item in report["limitations"]]
    return "\n".join(lines) + "\n"


def write_reports(reports_dir: Path, evaluation: Evaluation, task_name: str) -> tuple[Path, Path]:
    report = build_report(evaluation, task_name)
    target = reports_dir / evaluation.id
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "report.json"
    md_path = target / "report.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path
