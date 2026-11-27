# BugBench

**Test the code. Not the claims.**

BugBench is a reproducible benchmark harness for evaluating AI coding agents (or human engineers) on realistic
software-engineering tasks. A submission is graded only by what its code actually does under a private
acceptance suite — not by what the agent says it did.

It ships with one fully validated task, **Duplicate Payment Bug**: a FastAPI + SQLAlchemy payment service that
double-charges customers when requests are retried or sent concurrently.

---

## Why

Coding-agent evaluations are easy to get subtly wrong: tests that don't actually expose the bug, reference
solutions that don't pass, flaky concurrency tests, graders that award points for tests that never ran, and
workspaces that leak the answer. BugBench treats the benchmark itself as code under test:

- the **starter must fail** the bug-exposing tests, and the **reference must score 100**, every run;
- outcomes must be **identical across repeated runs** (flakiness check);
- a **broken submission must score zero** (grader negative control);
- task files are **hash-locked**, and grading refuses to run if they change;
- tests that were **not executed earn nothing**, and the evaluation is marked incomplete.

## Features (implemented)

| Area | What exists |
|---|---|
| Benchmark task | `duplicate_payment`: realistic ticket, buggy starter, 6 public tests, 28 hidden tests, reference fix |
| Validation | `python -m scripts.validate_benchmark` — 15 checks (config, rubric, integrity lock, bug observable, reference = 100, reproducibility, negative control, resettable) |
| Evaluation engine | Snapshots submission → integrity checks → sandboxed pytest run → JUnit parsing → scoring → DB → JSON/Markdown report |
| Sandbox | Docker executor (`--network none`, memory/CPU/PID limits, read-only rootfs, `cap-drop ALL`, non-root, RO mounts, auto-cleanup); clearly-labelled local fallback for **trusted** code only |
| Grading | Configurable 100-point rubric (`grader/grading.json`), partial credit, per-category explanations, incomplete detection |
| Integrity | SHA-256 task lock, protected public tests/deps, harness-override & shadowing detection, workspace-write detection |
| API | FastAPI with OpenAPI docs: tasks, validation, evaluations (JSON/dir/zip), list/filter, compare, reports, rerun, overview |
| Dashboard | Streamlit: overview, task explorer, runner, results, failure analysis, comparison, history — all from the API |
| Persistence | SQLAlchemy + SQLite: tasks, submissions, evaluations, per-test results, validation runs |
| Tests | 117 tests: unit, integration, system (CLI + dashboard against a live API), security; Docker tests run in CI |
| CI | GitHub Actions: lint, full suite + validation, and a Docker job that builds the runner image and *requires* Docker tests |

**Not implemented:** no external AI agent is integrated. To evaluate an agent, run it on the starter workspace
yourself and submit its output (zip or directory). See [docs/ROADMAP.md](docs/ROADMAP.md).

## Architecture

```
            ┌────────────┐      HTTP       ┌──────────────────────────────────────────────┐
 Streamlit ─┤ dashboard  ├────────────────►│ FastAPI (app/main.py)                         │
            └────────────┘                 │  routes ─► SubmissionService (snapshot, zip)  │
 CLI scripts ─────────────────────────────►│        ─► EvaluationEngine                    │
                                           │             1. task integrity lock check      │
                                           │             2. submission integrity checks    │
                                           │             3. select sandbox (docker/local)  │
                                           │             4. run hidden tests  ──────────┐  │
                                           │             5. parse JUnit, score, persist │  │
                                           │             6. JSON + Markdown reports     │  │
                                           └────────────────────────────────────────────┼──┘
                                                                                        ▼
                                   temp dir: workspace/ (copy, RO)  grader/{pytest.ini,hidden_tests} (RO)  output/
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Technology stack

Python 3.11+ · FastAPI · Pydantic · SQLAlchemy 2 · SQLite · pytest · Docker · Streamlit · pandas · GitHub Actions · ruff

## Project structure

```
app/
  api/            routes (health, tasks, evaluations) + dependencies
  core/           config (env vars / .env), logging, exceptions
  database/       engine/session/schema creation
  models/         SQLAlchemy models
  schemas/        API schemas
  services/       task registry, submissions, reports
  evaluation/     engine, suite runner, benchmark validation
  sandbox/        Docker + local executors, selection policy
  grading/        rubric parsing/scoring, JUnit parsing
  integrity/      hash locks and submission checks
  analytics/      failure analysis, comparison
  utils/          hashing, safe copy, safe zip extraction
benchmark_tasks/duplicate_payment/
  task.json  prompt.md  starter/  hidden_tests/  reference_solution/  grader/  integrity.lock.json
dashboard/app.py
scripts/          validate_benchmark, evaluate, init_db, update_integrity_lock
tests/            unit/ integration/ system/ security/
docs/             ARCHITECTURE, EVALUATION, SCORING, TASK_DESIGN, SECURITY, LIMITATIONS, ROADMAP
```

## Installation

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; defaults work out of the box
python -m scripts.init_db       # optional; the API also creates the schema on startup
```

Optional, for sandboxed evaluation of untrusted submissions:

```bash
docker build -f Dockerfile.runner -t bugbench-runner:latest .
```

## Running

```bash
uvicorn app.main:app --reload                 # API → http://127.0.0.1:8000/docs
streamlit run dashboard/app.py                # Dashboard → http://localhost:8501 (needs the API)
```

`docker compose up --build` runs both, **without** the Docker sandbox (the socket is intentionally not mounted),
so in that setup only baseline/reference runs execute.

## Tests and validation

```bash
pytest                                        # full suite (Docker tests skip if Docker is unavailable)
pytest -m "not slow"                          # fast unit tests only (~5 s)
pytest -m docker                              # Docker sandbox tests (needs Docker + runner image)
python -m scripts.validate_benchmark          # validate every task (3 runs per workspace)
ruff check .
```

## Running an evaluation

```bash
# Baseline (buggy starter) and reference — trusted, so they can run without Docker:
python -m scripts.evaluate --task duplicate_payment --type starter
python -m scripts.evaluate --task duplicate_payment --type reference

# Your (or an agent's) fix: copy the starter, edit it, then
cp -r benchmark_tasks/duplicate_payment/starter submissions/my_fix
python -m scripts.evaluate --task duplicate_payment --type directory --path my_fix
python -m scripts.evaluate --task duplicate_payment --type upload --path my_fix.zip
```

Via the API:

```bash
curl -X POST localhost:8000/evaluations -H 'content-type: application/json' \
     -d '{"task_id":"duplicate_payment","submission_type":"starter","wait":true}'
curl -X POST localhost:8000/evaluations/upload -F task_id=duplicate_payment -F file=@my_fix.zip
curl localhost:8000/evaluations/<id>/report?format=markdown
```

Untrusted submissions (`directory`, `upload`) run **only** in the Docker sandbox. Without Docker they are
refused with a clear error, unless you explicitly set `BUGBENCH_ALLOW_UNSAFE_LOCAL=true`.

## Example workflow

1. `python -m scripts.validate_benchmark` → `RESULT: VALID` (starter 59.17, reference 100, 3× each).
2. Give an agent `prompt.md` and a copy of `starter/` only.
3. Zip its resulting workspace and upload it in the dashboard's **Evaluation Runner**.
4. Inspect **Evaluation Results** and **Failure Analysis**; compare against the baseline in **Comparison**.

## API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | DB + Docker status, sandbox policy |
| GET | `/stats/overview` | Aggregate counts/scores computed from stored evaluations |
| GET | `/tasks`, `/tasks/{id}` | Task metadata, prompt, rubric (no hidden test names) |
| GET / POST | `/tasks/{id}/validation` | Latest validation result / run validation now |
| POST | `/evaluations` | Starter, reference or directory submission (`wait` for synchronous) |
| POST | `/evaluations/upload` | Zip submission (multipart) |
| GET | `/evaluations` | History with `task_id`, `status`, `submission_type`, paging |
| GET | `/evaluations/compare?ids=a,b` | Side-by-side comparison |
| GET | `/evaluations/{id}` | Full result incl. tests, breakdown, integrity, failure analysis |
| GET | `/evaluations/{id}/report?format=json\|markdown` | Generated report file |
| POST | `/evaluations/{id}/rerun` | Re-evaluate the same immutable submission snapshot |

## Scoring

| Category | Points | Source |
|---|---:|---|
| Basic correctness | 20 | 5 hidden tests |
| Idempotency | 25 | 6 hidden tests |
| Concurrent request handling | 25 | 5 hidden tests |
| Regression safety | 15 | 6 hidden tests |
| Edge cases | 10 | 6 hidden tests |
| Evaluation integrity | 5 | 5 static integrity checks |
| **Total** | **100** | |

Points split evenly within a category; only `passed` earns points. See [docs/SCORING.md](docs/SCORING.md).

## Security considerations

Submissions are untrusted code. The Docker sandbox applies defence-in-depth restrictions but **shares the host
kernel and is not a hardened sandbox**; run high-volume or adversarial workloads under gVisor/Kata/Firecracker or
dedicated VMs. The local executor is **not** a security boundary. Hidden tests are kept out of the agent's
workspace, but at grading time they necessarily run in the same process as the submission. Full details:
[SECURITY.md](SECURITY.md), [docs/SECURITY.md](docs/SECURITY.md), [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

## Limitations

- One task so far; Python only.
- Docker sandbox was **not** exercised on the machine where this was developed (Docker not installed); it is
  covered by the CI `docker` job and `tests/system/test_docker_sandbox.py`. See [FINAL_AUDIT_REPORT.md](FINAL_AUDIT_REPORT.md).
- Evaluations run in-process background threads (no job queue); restarting the API marks in-flight runs as errors.
- SQLite; schema managed with `create_all` (no migrations yet).

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md): agent adapters, more tasks, job queue, gVisor runtime, Alembic migrations.

## Screenshots

No screenshots are committed yet. Run `streamlit run dashboard/app.py` with the API up to see the dashboard;
add images to `assets/` and link them here.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT — see [LICENSE](LICENSE).
