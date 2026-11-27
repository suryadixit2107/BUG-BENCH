# Architecture

## Components

| Module | Responsibility |
|---|---|
| `app/core/config.py` | Settings from environment / `.env` (paths, sandbox policy, limits). |
| `app/database/database.py` | SQLAlchemy engine, session factory, schema creation (SQLite with WAL + FK). |
| `app/models/evaluation.py` | `TaskRecord`, `Submission`, `Evaluation`, `TestResult`, `ValidationRun`. |
| `app/services/task_registry.py` | Loads `benchmark_tasks/<id>/task.json` + rubric, reports config problems. |
| `app/services/submission_service.py` | Creates immutable snapshots in `data/submissions/<uuid>/` from built-ins, a directory under `submissions/`, or a zip. |
| `app/evaluation/runner.py` | Stages a fresh temp dir (workspace copy, grader `pytest.ini`, hidden tests), runs the sandbox, detects workspace writes, parses JUnit, always cleans up. |
| `app/evaluation/engine.py` | Orchestrates an evaluation and records every outcome; never raises to the caller. |
| `app/evaluation/validation.py` | Benchmark self-validation (see EVALUATION.md). |
| `app/sandbox/` | `DockerSandbox`, `LocalSandbox`, and `select_sandbox` policy. |
| `app/grading/` | Rubric parsing/validation, scoring, JUnit parsing (defusedxml). |
| `app/integrity/checks.py` | Task hash lock, submission static checks. |
| `app/services/report_service.py` | Serialisation + JSON/Markdown reports. |
| `app/analytics/analysis.py` | Failure grouping and comparisons from recorded data only. |
| `app/api/` | FastAPI routers. |
| `dashboard/app.py` | Streamlit UI; talks only to the API. |

## Evaluation lifecycle

```
queued ─► running ─┬─► completed   (all expected tests executed; score may be anything 0–100)
                   ├─► incomplete  (some expected tests/checks not executed; they earn 0)
                   ├─► timeout     (killed at the time limit)
                   ├─► invalid     (submission missing required files / missing from storage)
                   └─► error       (benchmark integrity failure, sandbox unavailable, runner crash, internal error)
```

`resolved = (status == completed) and total == 100`. A run is never "successful" just because the process
didn't crash.

## Data flow for one evaluation

1. **Submission snapshot** — copied (no symlinks, no caches), hashed, recorded. Re-runs use the same snapshot.
2. **Task integrity** — every task file is compared with `integrity.lock.json`; any mismatch → `error`, no grading.
3. **Submission checks** — 5 static checks (scored as the 5-point integrity category).
4. **Sandbox selection** — Docker if available; local only for trusted code (`starter`/`reference`) or explicit opt-in.
5. **Staging** — temp dir with `workspace/` (copy), `grader/pytest.ini`, `grader/hidden_tests/`, `output/`.
   The rubric and the reference solution are never staged.
6. **Run** — `python -m pytest -c grader/pytest.ini --rootdir grader --junitxml output/junit.xml grader/hidden_tests`
   with `PYTHONPATH=workspace`. Pinning `-c`/`--rootdir` stops a submission's `pytest.ini`/`conftest.py` from
   changing collection.
7. **Grade** — JUnit outcomes are mapped onto the rubric manifest; missing tests are `not_executed`.
8. **Persist + report** — per-test rows, breakdown, integrity, sandbox details, stdout/stderr tails, report files.

## Concurrency model

Background evaluations run in FastAPI's thread pool (`BackgroundTasks`). Each evaluation uses its own DB session
and temp directory. There is no external job queue; on startup, evaluations left `queued`/`running` by a
previous process are marked `error` so they are never shown as in progress forever.
