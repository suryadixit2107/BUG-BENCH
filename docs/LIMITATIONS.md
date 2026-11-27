# Known limitations

1. **Docker sandbox not verified on the development machine.** Docker was not installed there, so every local
   evaluation and validation ran with the labelled `local-unsandboxed` executor (trusted code only). Docker
   behaviour is covered by `tests/system/test_docker_sandbox.py` and the CI `docker` job, which have not yet been
   observed passing (the repository has not been pushed).
2. **Container isolation is not a hardened boundary** — shared kernel; see docs/SECURITY.md.
3. **Hidden tests are readable by submission code at grading time** (same process).
4. **Runtime gaming is not detected** — integrity checks are static tripwires.
5. **An in-process lock could pass the concurrency tests.** Tests run threads inside one process; a
   `threading.Lock` around the handler would serialise them. The ticket forbids this and the transient-failure,
   decline-replay and conflict tests still require real idempotency logic, but a multi-process test (e.g. two
   uvicorn workers sharing the DB) would be stronger.
6. **Concurrency tests rely on a 50 ms simulated gateway latency.** They were deterministic across all observed
   runs, but on an extremely overloaded machine a buggy submission could, in principle, avoid the race in one run.
   Validation's reproducibility check is designed to surface this.
7. **One task, Python only.**
8. **No job queue.** Evaluations run in API worker threads; a restart marks in-flight runs as `error`.
9. **SQLite with `create_all`** — no migrations; schema changes need a fresh database.
10. **No authentication** on the API or dashboard; run them on trusted networks only.
11. **No external AI-agent integration.** Agent output must be submitted manually.
12. `docker compose` deployment cannot use the Docker sandbox (socket intentionally not mounted).
