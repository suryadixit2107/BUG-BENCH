"""Failure analysis and comparison derived strictly from recorded results.

No explanations are invented: "likely failure areas" are the rubric categories
whose tests failed, together with the first line of each recorded assertion.
"""

from __future__ import annotations


def _first_line(message: str | None) -> str:
    for line in (message or "").splitlines():
        line = line.strip()
        if line:
            return line[:300]
    return ""


def failure_analysis(evaluation: dict) -> dict:
    tests = evaluation.get("test_results") or []
    failed = [t for t in tests if t["outcome"] in ("failed", "error")]
    not_executed = [t["test_id"] for t in tests if t["outcome"] == "not_executed"]
    by_category: dict[str, list[dict]] = {}
    for t in failed:
        by_category.setdefault(t["category"] or "uncategorised", []).append(
            {"test_id": t["test_id"], "outcome": t["outcome"], "first_line": _first_line(t["message"])}
        )
    breakdown = {c["id"]: c for c in evaluation.get("score_breakdown") or []}
    areas = []
    for category, items in sorted(by_category.items(), key=lambda kv: -len(kv[1])):
        cat = breakdown.get(category)
        areas.append(
            {
                "category": category,
                "label": cat["label"] if cat else category,
                "failed_tests": len(items),
                "points_lost": round(cat["points_possible"] - cat["points_earned"], 2) if cat else None,
                "tests": items,
            }
        )
    integrity = (evaluation.get("integrity") or {}).get("submission_checks") or {}
    return {
        "failed_count": len(failed),
        "not_executed": not_executed,
        "failure_areas": areas,
        "integrity_failures": {k: v["message"] for k, v in integrity.items() if v["outcome"] != "passed"},
        "errors": evaluation.get("errors") or [],
    }


def compare_evaluations(evaluations: list[dict]) -> dict:
    """Side-by-side comparison of fully serialised evaluations."""
    summaries = [
        {
            "id": e["id"],
            "label": e["submission"]["label"],
            "submission_type": e["submission"]["type"],
            "status": e["status"],
            "total_score": e["total_score"],
            "tests_passed": e["tests_passed"],
            "tests_failed": e["tests_failed"],
            "tests_not_executed": e["tests_not_executed"],
            "duration_seconds": e["duration_seconds"],
        }
        for e in evaluations
    ]
    category_ids: list[str] = []
    for e in evaluations:
        for c in e.get("score_breakdown") or []:
            if c["id"] not in category_ids:
                category_ids.append(c["id"])
    categories = []
    for cid in category_ids:
        row = {"category": cid, "scores": {}}
        for e in evaluations:
            match = next((c for c in e.get("score_breakdown") or [] if c["id"] == cid), None)
            row["scores"][e["id"]] = match["points_earned"] if match else None
            row["label"] = match["label"] if match else row.get("label", cid)
        categories.append(row)

    outcomes: dict[str, dict[str, str]] = {}
    for e in evaluations:
        for t in e.get("test_results") or []:
            outcomes.setdefault(t["test_id"], {})[e["id"]] = t["outcome"]
    differing = {tid: res for tid, res in outcomes.items() if len(set(res.values())) > 1 or len(res) != len(evaluations)}
    return {"evaluations": summaries, "categories": categories, "differing_tests": differing}
