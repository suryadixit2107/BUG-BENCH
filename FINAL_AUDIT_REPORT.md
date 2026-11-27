# BugBench — Final Audit Report

Date: 2026-11-27 · Environment: Windows 11, Python 3.12.10, **Docker not installed** · Pushed to GitHub at the owner's request after this audit; CI results not yet observed.

## Executive Summary

BugBench is a working benchmark harness for coding agents: a FastAPI backend, SQLite persistence, an evaluation
engine with a Docker sandbox (and a clearly-labelled local fallback for trusted code), a configurable 100-point
grader, hash-based integrity monitoring, JSON/Markdown reports, a Streamlit dashboard, CLI scripts, CI, and one
fully validated task (**Duplicate Payment Bug**).

Everything below was actually executed on this machine unless marked otherwise. The one significant gap is
that the **Docker sandbox could not be exercised here** because Docker is not installed; its tests are written
and wired into CI but have not been observed running.

## Implementation Status

| Component | Status |
|---|---|
| Task `duplicate_payment` (ticket, buggy starter, 6 public tests, 28 hidden tests, reference, rubric, lock) | Implemented, validated |
| Benchmark validation (`scripts.validate_benchmark`, 15 checks) | Implemented, passing |
| Evaluation engine (statuses, timeouts, crash handling, persistence, reports) | Implemented, tested |
| Docker sandbox | Implemented; **not executed locally** (no Docker) |
| Local executor (trusted code / explicit opt-in) | Implemented, tested (timeout kill, env scrubbing) |
| Grading (configurable rubric, partial credit, not-executed handling) | Implemented, tested |
| Integrity (task hash lock, 5 submission checks, workspace-write detection) | Implemented, tested |
| FastAPI (14 routes incl. upload, compare, rerun, overview) | Implemented, tested via TestClient and a live uvicorn server |
| Streamlit dashboard (7 pages) | Implemented, tested via Streamlit AppTest against a live API; launched headless |
| CLI (`evaluate`, `validate_benchmark`, `init_db`, `update_integrity_lock`) | Implemented, tested |
| CI (lint, tests + validation, Docker job) | Configured; **not run** (not pushed) |
| Docs (README, 7 docs, CONTRIBUTING, SECURITY) | Written |
| External AI-agent integration | **Not implemented** (manual submission only; stated everywhere) |

## Problems Discovered

1. **Shell heredoc file creation failed** in the tool environment → switched to direct file writes.
2. **Timezone round-trip bug in the task app:** SQLite drops tzinfo, so `GET /payments/{id}` returned a different
   `created_at` than `POST`, failing a public test on both starter and reference.
3. **Unimportable submissions were graded as infrastructure errors:** the hidden-test `conftest.py` imported the
   submission at module level, so a syntax error aborted pytest (exit 4, no report) → status `error` instead of
   a graded 0. Found by the timeout security test.
4. **Lost integrity data:** in-place mutation of a SQLAlchemy JSON column after a commit is not tracked, so
   `workspace_changed_during_run` was silently not persisted. Found by a security test.
5. **`cleanup_ok` was never propagated:** set inside a `finally` after the return value was built.
6. **JUnit XML parsed with `xml.etree`** although it is written by a process running untrusted code (flagged by
   ruff S314).
7. **Docker sandbox could not read staged files:** `mkdtemp` creates a `0700` directory, but the container runs as
   uid 65534 (found by review; affects Linux/Docker only).
8. **Host path disclosure:** the directory-traversal error message included the absolute submissions path.
9. Two test-authoring errors (an injected hang placed before `from __future__`; a conftest placed at top level,
   which tripped an extra check).

## Problems Fixed

1. Files written directly.
2. Task models store naive UTC consistently (both starter and reference; bug intent unchanged); lock regenerated.
3. Hidden-test fixture now imports the submission lazily → unimportable code produces per-test errors and is
   graded 0 test points with status `completed`. Validation's negative control now asserts exactly this.
4. Engine always assigns a new dict to the JSON column.
5. `run_suite` refactored so cleanup status is returned.
6. Switched to `defusedxml` with a 20 MB size cap; tests for entity-expansion and oversized reports added.
7. Docker executor chmods the temp root to `0755` before the run (output dir `0777`).
8. Generic error message.
9. Tests corrected; the scenarios they target are still covered.

## Benchmark Verification

Final run of `python -m scripts.validate_benchmark --runs 3` (local-unsandboxed executor, trusted code):

**15/15 checks PASS → `RESULT: VALID`, exit code 0** (37.3 s). Starter scores `[59.17, 59.17, 59.17]`, reference scores `[100.0, 100.0, 100.0]`; reproducibility, negative control (unimportable submission: graded run, 0 tests passed) and resettability all pass.

Hidden-suite results (identical across all runs):

| Workspace | Hidden tests passed | Score | Public tests |
|---|---:|---:|---:|
| Starter (buggy) | 16 / 28 | 59.17 | 5 / 6 (missing-key test fails) |
| Reference | 28 / 28 | 100 | 6 / 6 |
| Unimportable submission (negative control) | 0 / 28 | 0 test points | — |

Starter category breakdown: basic 20/20, idempotency 12.5/25, concurrency 5/25, regression 15/15,
edge cases 1.67/10, integrity 5/5. The 12 starter failures include all 7 tests listed as
`expected_starter_failures` (concurrent same-key charges, retry after burst, mixed keys, missing key, conflicting
reuse, transient-failure retry, decline replay).

## Automated Testing

Final full run (`pytest -q -rs`): **117 collected — 113 passed, 0 failed, 4 skipped** in 155.7 s. Fast subset (`pytest -m "not slow"`): 84 passed in 6.5 s.

| Suite | Tests | Notes |
|---|---:|---|
| `tests/unit` | 64 | scoring, JUnit (incl. hostile XML), integrity, config/registry, DB/reports/analysis, sandbox policy + local timeout/env |
| `tests/integration` | 14 | every API endpoint, real evaluations, background polling, filters, compare, reports, rerun, errors |
| `tests/security` | 26 | zip traversal/abs/drive/symlink/limits, dir traversal, upload limits, timeout, temp cleanup, tampered task, integrity violations, workspace writes, grader-config override |
| `tests/system` | 13 | CLI evaluate/validate/init_db, unimportable submission, dashboard (empty, real data, runner, API down), 4 Docker tests |

**Skipped:** the 4 tests in `tests/system/test_docker_sandbox.py` — Docker is not installed (`docker CLI not
found on PATH`). In CI's `docker` job `BUGBENCH_REQUIRE_DOCKER=1` turns these skips into failures.

Lint: `ruff check .` → `All checks passed!`

## API Verification

- All endpoints exercised by `tests/integration/test_api.py` and `tests/security/test_security.py` (TestClient,
  full app lifespan).
- Additionally started a real server (`uvicorn app.main:app --port 8765`) and verified with curl: `/health`
  (DB ok, Docker unavailable reported), `/tasks`, `/tasks/{id}/validation` (404 before validation), starter
  evaluation (completed, 59.17, 16/28), reference evaluation (100, resolved, all six categories full), compare
  (12 differing tests), Markdown report, rerun (identical 59.17), untrusted directory submission (refused, status
  `error`, no score), traversal path (422), overview (aggregates matched the four stored evaluations).

## Dashboard Verification

- `streamlit run dashboard/app.py --server.headless true` started; `/_stcore/health` returned `ok`.
- Streamlit `AppTest` against a live uvicorn API: all 7 pages render without exceptions in the empty state
  (metrics show `0` / `n/a`, comparison shows its empty-state message); with real starter + reference
  evaluations (Total = 2, Best = 100; results, failure analysis, history filter showing exactly 1 reference run);
  the Evaluation Runner button starts a real evaluation that completes with 100; with the API down the page shows
  "Cannot reach the BugBench API" instead of crashing.
- Not verified: visual layout in a real browser (no screenshots taken), file upload via the browser widget.

## Docker Verification

**Not verified.** Docker is not installed on this machine (`docker` not on PATH). What exists:
`DockerSandbox` with the restrictions listed in docs/SECURITY.md; unit test asserting the exact `docker run`
flags; 4 real Docker tests (reference scores 100 in a container, network disabled, non-root + read-only
workspace, timeout kills and removes the container); `Dockerfile.runner`; and a CI job that builds the image,
runs those tests with skips forbidden, validates the benchmark with `BUGBENCH_SANDBOX_MODE=docker`, and evaluates
the reference as an untrusted directory submission. None of this has been observed running.
To verify: install Docker, `docker build -f Dockerfile.runner -t bugbench-runner:latest .`, then
`pytest -m docker` and `BUGBENCH_SANDBOX_MODE=docker python -m scripts.validate_benchmark`.

## Security Review

Implemented: untrusted code refused on the host by default; Docker restrictions (network none, limits,
read-only, cap-drop, no-new-privileges, non-root, RO mounts, cleanup); safe zip extraction; directory
confinement; task-id validation; defusedxml + size cap for reports; report-path confinement; env scrubbing and
process-tree kill for the local executor; hidden tests/rubric/reference never placed in snapshots; rubric and
reference never staged into runs; grader `pytest.ini`/rootdir pinned.

Remaining: shared-kernel containers; hidden tests readable by submission code during grading; runtime gaming
undetectable; JUnit report produced inside the sandbox; no API authentication; local opt-in mode has no isolation.

## Scoring Verification

Unit tests cover: exact 100 for all-pass, proportional partial credit, failed/error/skipped/not-executed earning
nothing, incomplete flag, unexpected tests unscored, unknown outcomes rejected, six invalid-rubric cases, and the
real rubric summing to 100 with 28 tests. End-to-end: reference 100, starter 59.17 (hand-checked against the
per-category formula), integrity violations reduce the integrity category from 5 to 3 (total 98, not resolved),
unimportable submission 5 (integrity only), timeout yields 0 passed tests.

## Integrity Verification

Tests verify: committed lock matches repository; modified hidden test, added grader file, deleted hidden test,
rubric change, corrupt lock, and missing lock are all detected; re-locking accepts intentional changes; a tampered
task copy makes evaluation refuse to grade; 9 kinds of suspicious submission each fail the intended check
(modified/deleted public test, changed requirements, new pyproject, root conftest, sitecustomize, `.pth`,
`pytest.ini`, top-level `pytest.py`); new public test files are allowed; limits enforced; workspace writes during
a run are detected and persisted.

## Remaining Issues

1. Docker sandbox and CI never executed (environmental).
2. Concurrency tests are single-process; an in-process lock would satisfy them (other tests still require real
   idempotency handling). See docs/LIMITATIONS.md.
3. No authentication; no job queue; no migrations; one task.
4. No dashboard screenshots in the repository.
5. Local `data/`, `reports/`, `.venv/` exist from verification runs; they are git-ignored.

## GitHub Readiness

Ready to commit: clean structure, MIT license, docs, CI, `.gitignore`/`.dockerignore`, no secrets, no TODOs, no
empty files, lint clean. It has **not** been initialised as a git repository or pushed (per instructions). The
first CI run is the first time the Docker path will execute; treat that run as part of acceptance.

## Exact Run Commands

```bash
cd BugBench
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m scripts.init_db
python -m scripts.validate_benchmark                 # expect RESULT: VALID
pytest                                               # full suite (Docker tests skip without Docker)
ruff check .

uvicorn app.main:app --reload                        # http://127.0.0.1:8000/docs
streamlit run dashboard/app.py                       # http://localhost:8501 (second terminal)

python -m scripts.evaluate --task duplicate_payment --type starter
python -m scripts.evaluate --task duplicate_payment --type reference

# Untrusted submissions need Docker:
docker build -f Dockerfile.runner -t bugbench-runner:latest .
python -m scripts.evaluate --task duplicate_payment --type directory --path my_fix   # submissions/my_fix
pytest -m docker
```

## Final Status

**READY WITH DOCUMENTED LIMITATIONS**

The benchmark, grader, engine, API, dashboard and reports work and were verified with real executions; the task
is validated (bug observable, reference = 100, reproducible, negative control, resettable). It is not "READY"
because the Docker sandbox — the component that makes evaluating untrusted submissions safe — has not been
executed in any environment yet, and untrusted submissions are therefore currently refused on this machine.
