# Task: Duplicate Payment Bug (`duplicate_payment`)

**Category:** concurrency / idempotency · **Difficulty:** medium

This directory is the *benchmark author's* view of the task. Only `starter/`
and `prompt.md` are given to the engineer or agent being evaluated.

| Path | Visible to evaluated agent? | Purpose |
|---|---|---|
| `prompt.md` | yes | The engineering ticket (PAY-2187) |
| `starter/` | yes (copied as the workspace) | Buggy payment service + public tests |
| `hidden_tests/` | **no** | 28 private acceptance tests, mounted only at grading time |
| `grader/` | **no** | `grading.json` (100-point rubric) and the grader's `pytest.ini` |
| `reference_solution/` | **no** | Known-good fix used to validate the benchmark |
| `task.json` | no | Task metadata, protected paths, expected starter failures |
| `integrity.lock.json` | no | SHA-256 lock of all task files |

## The bug

`service.create_payment` does a *check-then-act* on the idempotency key:
it looks for an existing payment with that key **and status `succeeded`**, and
otherwise inserts a new `pending` payment and calls the gateway. This means:

- concurrent duplicates all pass the check during the gateway round-trip → multiple charges;
- a retry after a decline or transient failure does not match `succeeded` → new payment / new charge;
- a reused key with a different body silently returns the wrong payment;
- the key is optional, and there is no database constraint backing it.

## What a correct fix needs

An atomic, database-backed claim on the key *before* the side effect
(e.g. a unique constraint plus insert-first), a request fingerprint for conflict
detection, replay of final outcomes, and release of the claim on transient failure.
See `reference_solution/payment_service/service.py`.

## Validation

```bash
python -m scripts.validate_benchmark --task duplicate_payment
```
