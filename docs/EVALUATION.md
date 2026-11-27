# Evaluation and benchmark validation

## Submission types

| Type | Source | Trusted? | Runs without Docker? |
|---|---|---|---|
| `starter` | task's buggy starter (baseline) | yes | yes, labelled `local-unsandboxed` |
| `reference` | task's reference solution | yes | yes, labelled `local-unsandboxed` |
| `directory` | a folder under `submissions/` | **no** | only with `BUGBENCH_ALLOW_UNSAFE_LOCAL=true` |
| `upload` | zip archive (≤5 MB, ≤20 MB expanded, ≤500 files) | **no** | only with `BUGBENCH_ALLOW_UNSAFE_LOCAL=true` |

A workspace must contain the task's `required_paths`. Zip archives with a single wrapper folder are accepted.

## What is recorded

ID, task, submission (type, label, content SHA-256, file count), timestamps, status, resolved flag, total and
per-category scores with explanations, every expected test's outcome/duration/message, unexpected tests and
collection errors, integrity results, sandbox description, stdout/stderr tails, errors, report paths.

## Failure handling

| Situation | Result |
|---|---|
| Hidden tests time out | `timeout`; the process tree / container is killed and removed |
| pytest produces no report | `error` with exit code and output tail |
| Corrupt / hostile / oversized JUnit XML | treated as no report → `error` |
| Submission can't be imported | Tests error individually → graded 0 test points, `completed` |
| Some expected tests never ran | `incomplete`; they earn 0 |
| Task files changed since lock | `error`, not graded |
| Docker required but unavailable | `error` with the reason, not graded |
| Unexpected exception | `error` with traceback tail; never `completed` |
| Dependencies | Not installed at evaluation time (network disabled). The runner image pre-installs the task's pinned requirements; changing `requirements.txt` fails an integrity check. |

## Benchmark validation (`python -m scripts.validate_benchmark`)

| Check | Meaning |
|---|---|
| `task_config` | task.json valid; all directories/files exist |
| `rubric_total` | rubric sums to max score = 100 |
| `integrity_lock` | task files match `integrity.lock.json` |
| `sandbox_available` | an executor is available (reports which) |
| `reference_passes_public_tests` | every public test passes on the reference |
| `starter_public_tests_executable` | public tests run on the starter (5/6 pass; the missing-key test fails by design) |
| `starter_passes_integrity_checks` / `reference_passes_integrity_checks` | unmodified workspaces get the 5 integrity points |
| `tests_executable` | every hidden run produced a complete report |
| `rubric_matches_executed_tests` | executed hidden tests == rubric manifest, exactly |
| `reference_scores_max` | reference scores 100 on every run (so it preserves existing behaviour) |
| `bug_observable_in_starter` | every `expected_starter_failures` test fails on every run; starter < 100 |
| `reproducible_outcomes` | per-test outcomes identical across N runs (default 3) |
| `grader_negative_control` | an unimportable submission is graded and earns 0 test points |
| `benchmark_resettable` | starter and reference trees are byte-identical afterwards |

The command exits non-zero if any check fails. Results are written to `reports/validation/<task>.json`, stored
in the `validation_runs` table, and shown in the dashboard.
