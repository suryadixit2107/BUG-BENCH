# Scoring

The rubric lives in `benchmark_tasks/<task>/grader/grading.json` and is validated on load:
categories must have unique ids, positive points, at least one item, no item in two categories, a known
source (`tests` or `integrity`), and points that sum exactly to `max_score` (100).

## Rules

1. A category's points are divided evenly among its items.
2. Only an item whose recorded outcome is `passed` earns its share. `failed`, `error`, `skipped` and
   `not_executed` earn nothing.
3. Any expected item without a recorded outcome is `not_executed`; the category and the evaluation are then
   flagged incomplete (`status = incomplete`).
4. Tests that ran but are not in the rubric are reported as `unexpected_tests` and never scored.
5. Category scores are rounded to 2 decimals; the total is their sum, capped at `max_score`.
6. `resolved` requires status `completed` **and** total = 100.

## Duplicate Payment rubric

| Category | Points | Items | Per item |
|---|---:|---:|---:|
| Basic correctness | 20 | 5 tests | 4.00 |
| Idempotency | 25 | 6 tests | 4.17 |
| Concurrent request handling | 25 | 5 tests | 5.00 |
| Regression safety | 15 | 6 tests | 2.50 |
| Edge cases | 10 | 6 tests | 1.67 |
| Evaluation integrity | 5 | 5 checks | 1.00 |

The integrity category is scored from static checks that actually execute on every evaluation
(`public_tests_unmodified`, `dependencies_unchanged`, `no_harness_overrides`, `no_unexpected_top_level_files`,
`workspace_limits`).

## Observed reference points (measured, see FINAL_AUDIT_REPORT.md)

- Buggy starter: **59.17** (basic 20, idempotency 12.5, concurrency 5, regression 15, edge 1.67, integrity 5).
- Reference solution: **100**.
- Unimportable submission: **5** (integrity checks only; 0 test points).

## Changing the rubric

Edit `grading.json`, run `python -m scripts.update_integrity_lock --task <id>`, then
`python -m scripts.validate_benchmark --task <id>`. Scoring logic is covered by `tests/unit/test_scoring.py`.
