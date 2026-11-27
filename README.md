# BugBench

[![tests](https://github.com/suryadixit2107/BUG-BENCH/actions/workflows/tests.yml/badge.svg)](https://github.com/suryadixit2107/BUG-BENCH/actions/workflows/tests.yml)

> Test the code. Not the claims.

BugBench is a small benchmark harness for checking whether a coding agent (or a person) actually fixed a bug.
You hand over a buggy repo and a ticket, take back their changes, and BugBench runs a private test suite
against it in a sandbox and gives a score out of 100, with a report of exactly which tests passed or failed.

I built it because most "the agent fixed it" demos stop at the agent saying so. Here the only thing that counts
is what the code does when the hidden tests run.

## The first task: duplicate payments

The included task is a FastAPI + SQLAlchemy payment service for an Indian merchant (amounts in paise, INR).
Customers on flaky mobile networks retry checkout, double-tap "Pay", or retry after a gateway timeout, and
the service sometimes charges them twice. The ticket ([`prompt.md`](benchmark_tasks/duplicate_payment/prompt.md))
describes the symptoms. It doesn't hand over the fix.

The bug is a check-then-insert race on the idempotency key, plus a few related gaps (declines aren't replayed,
failed attempts leave junk rows, a reused key with a different amount silently returns the old payment). The
hidden suite has 28 tests, including concurrent requests, and they count actual gateway charges, so returning
the right JSON while charging twice still fails.

| | Hidden tests | Score |
|---|---:|---:|
| Buggy starter | 16 / 28 | 59.17 |
| Reference fix | 28 / 28 | 100 |

Both numbers are the same on every run. `scripts.validate_benchmark` checks this.

## How it works

1. A submission (zip or folder) is copied into its own snapshot.
2. Before grading, task files are checked against a SHA-256 lock (`integrity.lock.json`). If someone edited
   the hidden tests or the rubric, grading refuses to run.
3. Some cheap static checks run on the submission: were the public tests edited, were dependencies changed,
   is there a sneaky `conftest.py` / `pytest.ini` / `sitecustomize.py` / `.pth` file, etc.
4. The hidden tests run in a Docker container: no network, memory/CPU/PID limits, read-only filesystem,
   non-root user, all capabilities dropped.
5. JUnit output is parsed and mapped onto the rubric. Tests that never ran get zero, and the run is marked
   `incomplete`, never silently "passed".
6. Results go into SQLite, and a JSON + Markdown report is written for every run.

If Docker isn't available, only the task's own starter and reference code can run (locally, and labelled as
unsandboxed). Uploaded submissions are refused unless you explicitly set `BUGBENCH_ALLOW_UNSAFE_LOCAL=true`.

## Scoring

| Category | Points |
|---|---:|
| Basic correctness | 20 |
| Idempotency | 25 |
| Concurrent requests | 25 |
| Regression safety | 15 |
| Edge cases | 10 |
| Evaluation integrity (static checks) | 5 |

The rubric is plain JSON (`benchmark_tasks/duplicate_payment/grader/grading.json`). More in [docs/SCORING.md](docs/SCORING.md).

## Running it

```bash
git clone https://github.com/suryadixit2107/BUG-BENCH.git
cd BUG-BENCH
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

python -m scripts.validate_benchmark      # should end with RESULT: VALID
pytest                                    # Docker tests are skipped if Docker isn't installed
```

API and dashboard:

```bash
uvicorn app.main:app --reload          # http://127.0.0.1:8000/docs
streamlit run dashboard/app.py         # in a second terminal
```

Times in the reports and dashboard are shown in IST. Set `BUGBENCH_DISPLAY_UTC_OFFSET=+00:00` and
`BUGBENCH_DISPLAY_TZ_NAME=UTC` if you want UTC instead. Everything is stored in UTC either way.

Evaluating something:

```bash
python -m scripts.evaluate --task duplicate_payment --type starter      # baseline
python -m scripts.evaluate --task duplicate_payment --type reference

# your own fix (needs Docker):
docker build -f Dockerfile.runner -t bugbench-runner:latest .
cp -r benchmark_tasks/duplicate_payment/starter submissions/my_fix      # then edit it
python -m scripts.evaluate --task duplicate_payment --type directory --path my_fix
```

Or upload a zip from the dashboard's "Evaluation Runner" page, or `POST /evaluations/upload`.

There's no built-in agent integration. To test an agent, give it `prompt.md` and a copy of `starter/`, then
submit whatever it produces.

## Layout

```
app/                FastAPI app: engine, sandbox, grading, integrity checks, reports
benchmark_tasks/    tasks (starter, hidden tests, reference fix, rubric, lock file)
dashboard/          Streamlit UI (talks to the API only)
scripts/            validate_benchmark, evaluate, init_db, update_integrity_lock
tests/              unit / integration / system / security tests for BugBench itself
docs/               architecture, scoring, task design, security notes, limitations
```

## Things to know

- I couldn't run the Docker sandbox on my own machine (no Docker on it), so the Docker path is tested in CI
  (`docker` job) rather than locally. Everything else was run locally. See [docs/VERIFICATION.md](docs/VERIFICATION.md).
- Docker isn't a hardened sandbox. It shares the host kernel. For genuinely hostile code, use gVisor or VMs.
- Hidden tests are kept out of the workspace you hand to an agent, but during grading they run in the same
  process as the submission, so a determined submission could read them.
- The concurrency tests use threads in a single process. A plain `threading.Lock` would get past those
  particular tests. The ticket rules that out, and other tests still need a real fix.
- Single task, SQLite, no auth, no job queue. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md) and [docs/ROADMAP.md](docs/ROADMAP.md).

## Docs

[Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md) · [Scoring](docs/SCORING.md) ·
[Task design](docs/TASK_DESIGN.md) · [Security](docs/SECURITY.md) · [Limitations](docs/LIMITATIONS.md) ·
[Roadmap](docs/ROADMAP.md) · [Verification notes](docs/VERIFICATION.md) · [Contributing](CONTRIBUTING.md)

## License

MIT. See [LICENSE](LICENSE).
