# Verification notes

What I've actually run, what passed, and what hasn't been checked yet.

Machine: Windows 11, Python 3.12. Docker is **not** installed on it, so anything Docker-related is only
covered by CI.

## Benchmark validation

`python -m scripts.validate_benchmark --runs 3`, all 15 checks pass:

- task config valid, rubric adds up to 100, task files match `integrity.lock.json`
- reference passes 6/6 public tests; starter passes 5/6 (the missing-key test fails, as intended)
- starter scores 59.17 on all 3 runs and fails all 7 tests listed in `expected_starter_failures`
- reference scores 100 on all 3 runs
- the same tests pass and fail on every run (no flakiness seen)
- a submission that can't even be imported gets 0 test points
- starter/reference folders are byte-identical after all runs

This ran with the local executor, because there's no Docker here and starter/reference are trusted code.

## Test suite

`pytest`: 119 tests, **115 passed, 4 skipped**. The 4 skipped tests are in `tests/system/test_docker_sandbox.py`
and need Docker. In the CI `docker` job, `BUGBENCH_REQUIRE_DOCKER=1` turns those skips into failures.

What the suites cover:

- **unit**: scoring rules, JUnit parsing (including hostile XML), integrity lock and submission checks,
  config and task loading, DB models, reports, sandbox selection, local timeout, env scrubbing, IST formatting
- **integration**: every API endpoint with real evaluations
- **security**: zip/path traversal, upload limits, timeouts, temp-dir cleanup, tampered task files,
  edited public tests, workspace writes during a run, a submission `pytest.ini` trying to skip tests
- **system**: the CLI scripts, plus the Streamlit dashboard driven against a live API server

`ruff check .` is clean.

## Manual checks

- Ran the API with uvicorn and hit the endpoints with curl: starter 59.17, reference 100, compare,
  Markdown report, rerun (same score), untrusted folder refused without Docker, path traversal → 422.
- Started the dashboard headless and checked it responds. Page rendering is covered by the AppTest tests.
  I haven't taken screenshots yet.

## Bugs found along the way

- SQLite drops timezones, so `created_at` came back different on GET than on POST. Fixed by storing naive UTC.
- A submission with a syntax error crashed the whole pytest run (and was marked as an infra error) because
  the hidden conftest imported it at module level. It now imports lazily, so this is graded as 0.
- Editing a SQLAlchemy JSON column in place after a commit doesn't get saved, so the "workspace modified
  during run" flag was silently lost. Fixed by assigning a new dict.
- JUnit XML was parsed with plain `xml.etree` even though code under test writes it. Switched to
  `defusedxml` with a size cap.
- `mkdtemp` makes a 0700 directory, which the container's `nobody` user can't read. Fixed with a chmod.
  This is untested until CI runs.
- Git on Windows would check files out with CRLF line endings and break the hash lock. Added `.gitattributes`.

## Not verified yet

- The Docker sandbox itself: the 4 Docker tests and the CI `docker` job.
- That CI passes on GitHub at all.
- The dashboard in an actual browser, including file upload through the widget.
