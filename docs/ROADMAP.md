# Roadmap

Near term
- Observe the CI Docker job passing; add a multi-process (two uvicorn workers) concurrency test.
- Agent adapters: run an agent CLI against a fresh starter copy inside a container, then submit automatically.
- Persistent job queue (e.g. RQ/Arq) with cancellation and worker isolation.
- Alembic migrations; optional PostgreSQL.

Benchmark content
- More tasks: cache invalidation, N+1 queries, timezone bugs, pagination off-by-one, retry storms, migrations.
- Multiple hidden-test variants per task to reduce overfitting; mutation testing of hidden suites.

Security
- gVisor / Kata runtime option; per-run ephemeral VMs.
- Write JUnit reports from a separate trusted process instead of inside the sandbox.
- API authentication and per-user quotas.

Analytics
- Pass@k over repeated runs, cost/time tracking per agent, trend charts.
