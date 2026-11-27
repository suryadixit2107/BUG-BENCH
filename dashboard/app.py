"""BugBench dashboard: streamlit run dashboard/app.py

Every number shown here comes from the BugBench API (and therefore from the
evaluation database). Nothing is simulated; empty data produces empty states.
"""

from __future__ import annotations

import os
import time

import pandas as pd
import requests
import streamlit as st

API_URL = os.environ.get("BUGBENCH_API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = 15
PAGES = ["Overview", "Task Explorer", "Evaluation Runner", "Evaluation Results", "Failure Analysis", "Comparison", "History"]
STATUS_ICON = {"completed": "✅", "incomplete": "🟡", "timeout": "⏱️", "error": "❌", "invalid": "🚫", "queued": "⏳", "running": "🔄"}


class ApiError(Exception):
    pass


def api(method: str, path: str, **kwargs):
    try:
        response = requests.request(method, f"{API_URL}{path}", timeout=kwargs.pop("timeout", TIMEOUT), **kwargs)
    except requests.RequestException as exc:
        raise ApiError(f"Cannot reach the BugBench API at {API_URL} ({exc.__class__.__name__}). "
                       "Start it with: uvicorn app.main:app") from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:300]
        raise ApiError(f"API error {response.status_code}: {detail}")
    if "application/json" in response.headers.get("content-type", ""):
        return response.json()
    return response.text


def safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ApiError as exc:
        st.error(str(exc))
        return None


def fmt_score(value) -> str:
    return "n/a" if value is None else f"{value:g}"


def eval_label(e: dict) -> str:
    return (f"{STATUS_ICON.get(e['status'], '')} {e['submission']['label']} · {fmt_score(e['total_score'])}/100 · "
            f"{e['status']} · {(e['created_at'] or '')[:19]} · {e['id'][:8]}")


def load_evaluations(limit: int = 200, **params) -> list[dict]:
    data = safe(api, "GET", "/evaluations", params={"limit": limit, **params})
    return data["items"] if data else []


def pick_evaluation(key: str, evaluations: list[dict]) -> dict | None:
    if not evaluations:
        st.info("No evaluations recorded yet. Run one from **Evaluation Runner**.")
        return None
    ids = [e["id"] for e in evaluations]
    labels = {e["id"]: eval_label(e) for e in evaluations}
    default = st.session_state.get("selected_evaluation")
    index = ids.index(default) if default in ids else 0
    chosen = st.selectbox("Evaluation", ids, index=index, format_func=labels.get, key=key)
    st.session_state["selected_evaluation"] = chosen
    return safe(api, "GET", f"/evaluations/{chosen}")


# --------------------------------------------------------------------------------------
def page_overview() -> None:
    st.header("Overview")
    health = safe(api, "GET", "/health")
    overview = safe(api, "GET", "/stats/overview")
    if not overview or not health:
        return
    cols = st.columns(5)
    cols[0].metric("Total evaluations", overview["total_evaluations"])
    cols[1].metric("Completed", overview["completed"])
    cols[2].metric("Failed / errored / incomplete", overview["failed_or_errored"])
    cols[3].metric("Average score", fmt_score(overview["average_score"]))
    cols[4].metric("Best score", fmt_score(overview["best_score"]))
    st.caption("Average/best are computed over evaluations that actually ran the hidden tests (completed or incomplete).")

    left, right = st.columns(2)
    with left:
        st.subheader("Benchmark validation")
        for task_id, info in overview["validation"].items():
            if info is None:
                st.warning(f"`{task_id}`: not validated yet — run `python -m scripts.validate_benchmark`")
            elif info["passed"]:
                st.success(f"`{task_id}`: VALID ({info['sandbox_mode']}, {info['created_at'][:19]})")
            else:
                st.error(f"`{task_id}`: INVALID ({info['created_at'][:19]}) — see Task Explorer")
    with right:
        st.subheader("Execution environment")
        docker = health["docker"]
        if docker["available"]:
            st.success(f"Docker sandbox available (server {docker.get('server_version')})")
        else:
            st.warning(f"Docker sandbox unavailable: {docker['reason']}")
            st.caption("Trusted baseline/reference runs use labelled local execution. Untrusted submissions are "
                       + ("**allowed locally (unsafe opt-in enabled)**." if health["allow_unsafe_local"] else "refused."))

    st.subheader("Recent evaluations")
    recent = load_evaluations(limit=10)
    if not recent:
        st.info("No evaluations yet.")
    else:
        st.dataframe(history_frame(recent), hide_index=True, use_container_width=True)


def page_tasks() -> None:
    st.header("Task Explorer")
    tasks = safe(api, "GET", "/tasks")
    if tasks is None:
        return
    if not tasks:
        st.info("No benchmark tasks found in benchmark_tasks/.")
        return
    task_id = st.selectbox("Task", [t["id"] for t in tasks], format_func=lambda i: next(t["name"] for t in tasks if t["id"] == i),
                           key="task_explorer_task")
    detail = safe(api, "GET", f"/tasks/{task_id}")
    if not detail:
        return
    cols = st.columns(4)
    cols[0].metric("Difficulty", detail.get("difficulty") or "n/a")
    cols[1].metric("Hidden tests", detail["hidden_test_count"])
    cols[2].metric("Max score", fmt_score(detail["max_score"]))
    cols[3].metric("Integrity lock", "OK" if detail["integrity_ok"] else "MISMATCH")
    st.write(f"**Category:** {detail.get('category')} · **Tags:** {', '.join(detail.get('tags', []))}")
    st.write(detail.get("summary") or "")
    if detail["config_problems"]:
        st.error("Configuration problems: " + "; ".join(detail["config_problems"]))

    st.subheader("Scoring rubric")
    st.dataframe(pd.DataFrame(detail["rubric"]).rename(columns={"item_count": "tests/checks"}), hide_index=True)

    st.subheader("Validation")
    validation = None
    try:
        validation = api("GET", f"/tasks/{task_id}/validation")
    except ApiError as exc:
        if "404" in str(exc):
            st.info("This task has not been validated yet.")
        else:
            st.error(str(exc))
    if validation:
        (st.success if validation["passed"] else st.error)(
            f"{'VALID' if validation['passed'] else 'INVALID'} · {validation['created_at'][:19]} · "
            f"sandbox {validation['sandbox_mode']} · {validation['runs_per_workspace']} run(s) per workspace"
        )
        st.dataframe(pd.DataFrame(validation["checks"]), hide_index=True, use_container_width=True)
        if "starter" in validation:
            st.write(f"Starter scores: {validation['starter']['scores']} · Reference scores: {validation['reference']['scores']}")
    if st.button("Run validation now (≈30–60 s)", key="run_validation"):
        with st.spinner("Running starter, reference and negative-control suites..."):
            result = safe(api, "POST", f"/tasks/{task_id}/validation", params={"runs": 1}, timeout=900)
        if result:
            st.success("Validation finished." if result["passed"] else "Validation FAILED — see checks above after refresh.")
            st.rerun()

    with st.expander("Task prompt given to the engineer / agent", expanded=False):
        st.markdown(detail["prompt_markdown"])
    st.caption(f"Required files: {', '.join(detail['required_paths'])}. Protected files: {', '.join(detail['protected_paths'])}.")


def page_runner() -> None:
    st.header("Evaluation Runner")
    st.info(
        "Supported modes: **baseline** (the buggy starter), **reference** (the known-good fix), and **manual submissions** "
        "(zip upload or a directory under `submissions/`). BugBench is not connected to any external AI agent — "
        "to evaluate an agent, run it on the starter workspace yourself and submit its output here."
    )
    tasks = safe(api, "GET", "/tasks")
    if not tasks:
        return
    task_id = st.selectbox("Task", [t["id"] for t in tasks], key="runner_task")
    mode = st.radio("Submission", ["Baseline (starter)", "Reference solution", "Upload .zip", "Directory in submissions/"],
                    key="runner_mode", horizontal=True)
    label = st.text_input("Label (optional)", key="runner_label", max_chars=200)
    upload = path = None
    if mode == "Upload .zip":
        upload = st.file_uploader("Zip archive of the workspace (must contain payment_service/)", type=["zip"], key="runner_zip")
    elif mode == "Directory in submissions/":
        path = st.text_input("Directory name inside submissions/", key="runner_path")

    if st.button("Start evaluation", type="primary", key="runner_start"):
        created = None
        if mode in ("Baseline (starter)", "Reference solution"):
            created = safe(api, "POST", "/evaluations", json={
                "task_id": task_id, "submission_type": "starter" if mode.startswith("Baseline") else "reference",
                "label": label or None})
        elif mode == "Upload .zip":
            if upload is None:
                st.error("Choose a zip file first.")
            else:
                created = safe(api, "POST", "/evaluations/upload", data={"task_id": task_id, "label": label or ""},
                               files={"file": (upload.name, upload.getvalue(), "application/zip")})
        else:
            if not path:
                st.error("Enter a directory name.")
            else:
                created = safe(api, "POST", "/evaluations", json={
                    "task_id": task_id, "submission_type": "directory", "submission_path": path, "label": label or None})
        if created:
            st.session_state["selected_evaluation"] = created["id"]
            monitor(created["id"])


def monitor(evaluation_id: str, max_seconds: int = 600) -> None:
    placeholder = st.empty()
    deadline = time.time() + max_seconds
    evaluation = None
    while time.time() < deadline:
        evaluation = safe(api, "GET", f"/evaluations/{evaluation_id}")
        if evaluation is None:
            return
        placeholder.info(f"Evaluation `{evaluation_id}` — status: **{evaluation['status']}**")
        if evaluation["status"] not in ("queued", "running"):
            break
        time.sleep(1.0)
    if evaluation and evaluation["status"] in ("queued", "running"):
        placeholder.warning("Still running — check Evaluation Results later.")
        return
    placeholder.empty()
    render_result(evaluation)


def render_result(ev: dict) -> None:
    icon = STATUS_ICON.get(ev["status"], "")
    st.subheader(f"{icon} {ev['submission']['label']}")
    cols = st.columns(5)
    cols[0].metric("Score", f"{fmt_score(ev['total_score'])} / {ev['max_score']:g}")
    cols[1].metric("Status", ev["status"])
    cols[2].metric("Resolved", "yes" if ev["resolved"] else "no")
    cols[3].metric("Tests passed", f"{ev['tests_passed']} / {ev['tests_total']}")
    cols[4].metric("Duration (s)", fmt_score(ev["duration_seconds"]))
    sandbox = ev.get("sandbox") or {}
    if sandbox.get("mode") == "local-unsandboxed":
        st.warning("Executed **without container isolation** (local mode). " + sandbox.get("warning", ""))
    elif sandbox.get("mode") == "docker":
        st.caption("Executed in the Docker sandbox: " + ", ".join(sandbox.get("restrictions", [])))
    if ev["status"] == "incomplete":
        st.warning(f"{ev['tests_not_executed']} test(s) were not executed; they earned no points.")
    for error in ev["errors"]:
        st.error(error.splitlines()[0] if error else error)

    if ev.get("score_breakdown"):
        breakdown = pd.DataFrame(ev["score_breakdown"])
        chart = breakdown.set_index("label")[["points_earned", "points_possible"]]
        st.bar_chart(chart, stack=False)
        st.dataframe(breakdown[["label", "points_earned", "points_possible", "passed", "total", "explanation"]],
                     hide_index=True, use_container_width=True)
    if ev.get("test_results"):
        st.dataframe(pd.DataFrame(ev["test_results"])[["test_id", "category", "outcome", "duration_seconds"]],
                     hide_index=True, use_container_width=True)
    with st.expander("Submission, integrity and sandbox details"):
        st.json({"submission": ev["submission"], "integrity": ev.get("integrity"), "sandbox": sandbox})
    if ev.get("stderr_tail") or ev.get("stdout_tail"):
        with st.expander("Test runner output (tail)"):
            st.code((ev.get("stdout_tail") or "") + "\n" + (ev.get("stderr_tail") or ""))


def page_results() -> None:
    st.header("Evaluation Results")
    ev = pick_evaluation("results_eval", load_evaluations())
    if not ev:
        return
    render_result(ev)
    cols = st.columns(3)
    if ev["has_report"]:
        md = safe(api, "GET", f"/evaluations/{ev['id']}/report", params={"format": "markdown"})
        js = safe(api, "GET", f"/evaluations/{ev['id']}/report", params={"format": "json"})
        if md:
            cols[0].download_button("Download Markdown report", md, file_name=f"bugbench-{ev['id']}.md", key="dl_md")
        if js:
            import json

            cols[1].download_button("Download JSON report", json.dumps(js, indent=2), file_name=f"bugbench-{ev['id']}.json",
                                    key="dl_json")
    if ev["status"] not in ("queued", "running") and cols[2].button("Re-run this submission", key="rerun"):
        created = safe(api, "POST", f"/evaluations/{ev['id']}/rerun")
        if created:
            st.session_state["selected_evaluation"] = created["id"]
            monitor(created["id"])


def page_failures() -> None:
    st.header("Failure Analysis")
    ev = pick_evaluation("failures_eval", load_evaluations())
    if not ev:
        return
    analysis = ev["failure_analysis"]
    st.caption("Derived only from recorded test outcomes and assertion messages; no explanations are generated.")
    if not analysis["failure_areas"] and not analysis["not_executed"] and not analysis["errors"] and not analysis["integrity_failures"]:
        st.success("No failures recorded for this evaluation.")
        return
    for error in analysis["errors"]:
        st.error(error.splitlines()[0] if error else error)
    if analysis["not_executed"]:
        st.warning(f"Not executed ({len(analysis['not_executed'])}): " + ", ".join(analysis["not_executed"][:10]))
    if analysis["integrity_failures"]:
        st.subheader("Integrity check failures")
        st.table(pd.DataFrame([{"check": k, "detail": v} for k, v in analysis["integrity_failures"].items()]))
    if analysis["failure_areas"]:
        st.subheader("Failed tests by rubric category")
        st.dataframe(pd.DataFrame([{k: a[k] for k in ("label", "failed_tests", "points_lost")} for a in analysis["failure_areas"]]),
                     hide_index=True)
        for area in analysis["failure_areas"]:
            with st.expander(f"{area['label']} — {area['failed_tests']} failed"):
                for test in area["tests"]:
                    st.markdown(f"**`{test['test_id']}`** ({test['outcome']})")
                    if test["first_line"]:
                        st.code(test["first_line"])
        messages = {t["test_id"]: t["message"] for t in ev["test_results"] if t["outcome"] in ("failed", "error")}
        chosen = st.selectbox("Full message for test", list(messages), key="failure_msg")
        if chosen:
            st.code(messages[chosen] or "(no message recorded)")


def page_compare() -> None:
    st.header("Evaluation Comparison")
    evaluations = [e for e in load_evaluations() if e["total_score"] is not None]
    if len(evaluations) < 2:
        st.info("At least two scored evaluations are needed for a comparison.")
        return
    labels = {e["id"]: eval_label(e) for e in evaluations}
    chosen = st.multiselect("Evaluations (2–10)", list(labels), default=list(labels)[:2], format_func=labels.get,
                            max_selections=10, key="compare_ids")
    if len(chosen) < 2:
        st.info("Select at least two evaluations.")
        return
    result = safe(api, "GET", "/evaluations/compare", params={"ids": ",".join(chosen)})
    if not result:
        return
    st.dataframe(pd.DataFrame(result["evaluations"]), hide_index=True, use_container_width=True)
    short = {e["id"]: f"{e['label']} ({e['id'][:8]})" for e in result["evaluations"]}
    cat = pd.DataFrame([{**{"category": c["label"]}, **{short[k]: v for k, v in c["scores"].items()}} for c in result["categories"]])
    if not cat.empty:
        st.subheader("Category scores")
        st.bar_chart(cat.set_index("category"), stack=False)
        st.dataframe(cat, hide_index=True)
    st.subheader(f"Tests with different outcomes ({len(result['differing_tests'])})")
    if result["differing_tests"]:
        rows = [{"test_id": tid, **{short.get(k, k): v for k, v in res.items()}} for tid, res in result["differing_tests"].items()]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.success("All tests had identical outcomes.")


def history_frame(items: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([
        {
            "created": (e["created_at"] or "")[:19],
            "status": e["status"],
            "score": e["total_score"],
            "resolved": e["resolved"],
            "passed": f"{e['tests_passed']}/{e['tests_total']}",
            "submission": e["submission"]["label"],
            "type": e["submission"]["type"],
            "sandbox": (e.get("sandbox") or {}).get("mode"),
            "duration_s": e["duration_seconds"],
            "id": e["id"],
        }
        for e in items
    ])


def page_history() -> None:
    st.header("Evaluation History")
    tasks = safe(api, "GET", "/tasks") or []
    cols = st.columns(3)
    task = cols[0].selectbox("Task", ["(all)"] + [t["id"] for t in tasks], key="hist_task")
    status = cols[1].selectbox("Status", ["(all)", "completed", "incomplete", "timeout", "error", "invalid", "queued", "running"],
                               key="hist_status")
    sub_type = cols[2].selectbox("Submission type", ["(all)", "starter", "reference", "upload", "directory"], key="hist_type")
    params = {k: v for k, v in {"task_id": task, "status": status, "submission_type": sub_type}.items() if v != "(all)"}
    items = load_evaluations(limit=500, **params)
    if not items:
        st.info("No evaluations match these filters.")
        return
    st.dataframe(history_frame(items), hide_index=True, use_container_width=True)
    st.caption(f"{len(items)} evaluation(s).")


def main() -> None:
    st.set_page_config(page_title="BugBench", page_icon="🐞", layout="wide")
    st.sidebar.title("🐞 BugBench")
    st.sidebar.caption("Test the code. Not the claims.")
    page = st.sidebar.radio("Navigate", PAGES, key="page")
    st.sidebar.caption(f"API: {API_URL}")
    {
        "Overview": page_overview,
        "Task Explorer": page_tasks,
        "Evaluation Runner": page_runner,
        "Evaluation Results": page_results,
        "Failure Analysis": page_failures,
        "Comparison": page_compare,
        "History": page_history,
    }[page]()


main()
