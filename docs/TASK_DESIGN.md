# Task design

## Anatomy of a task

```
benchmark_tasks/<task_id>/
  task.json             metadata, required/protected paths, allowed top-level entries, timeout,
                        expected_starter_failures (the tests that prove the bug is observable)
  prompt.md             the ticket given to the engineer/agent
  starter/              the workspace given to the engineer/agent (public tests included)
  hidden_tests/         private acceptance tests (never copied into the workspace)
  grader/grading.json   rubric (never staged into a run)
  grader/pytest.ini     pinned pytest configuration for hidden runs
  reference_solution/   complete known-good workspace
  integrity.lock.json   SHA-256 of every task file except README.md and the lock itself
```

## Duplicate Payment Bug

**Ticket (PAY-2187)** describes customer-visible symptoms — double charges on retries and double-taps, stray
records after gateway errors, re-charging after declines, wrong payment returned on key reuse — plus
constraints (backwards compatibility, multiple worker threads, no new dependencies, do not edit tests) and
acceptance criteria. It does not prescribe the implementation.

**The starter's bug** is a check-then-act race: it looks for an existing *succeeded* payment with the key,
otherwise inserts a `pending` payment and calls the (slow) gateway. Concurrent duplicates all pass the check;
retries after a decline/transient failure don't match `succeeded`; reused keys with different bodies silently
return the old payment; the key is optional and has no DB constraint. Sequential happy-path retries *do* work,
which is why the bug survives casual testing.

**A correct fix** needs a database-enforced atomic claim of the key before the side effect, a request
fingerprint for conflict detection (`422`), replay of final outcomes (`200` / `402`), `409` for in-flight
duplicates, release of the claim on transient failure, and key validation (`400`). The reference does this
with an `idempotency_records` table (primary key = idempotency key) plus a unique constraint on
`payments.idempotency_key`. An in-process lock alone would pass the threaded tests, which is why the ticket
explicitly rules it out; see LIMITATIONS.md.

**Hidden tests (28)** — basic correctness (5), idempotency (6), concurrency (5: 8–12 parallel requests through
the ASGI app with a 50 ms simulated gateway latency), regression (6), edge cases (6). They count charges via
the gateway's ledger table, so "returned the right JSON but charged twice" fails.

**Measured behaviour:** starter fails 12/28 hidden tests deterministically (3/3 runs); reference passes 28/28
(3/3 runs). Starter passes 5/6 public tests (missing-key test fails), reference 6/6.

## Adding a task

1. Create the directory layout above; make `task.json` `id` match the folder name.
2. Write hidden tests whose names you list in `grading.json`; make the fixture import the submission lazily
   (so unimportable code is graded 0 rather than crashing the run).
3. `python -m scripts.update_integrity_lock --task <id>`
4. `python -m scripts.validate_benchmark --task <id>` must print `RESULT: VALID`.
5. Add the task's requirements to `Dockerfile.runner`.
