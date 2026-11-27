# Security design

BugBench executes code it did not write. This document describes the defences that exist and — just as
importantly — their limits. It is **not** a certified or hardened sandbox.

## Execution policy

- `BUGBENCH_SANDBOX_MODE=auto` (default): Docker if the daemon and `bugbench-runner` image are available.
  Otherwise only *trusted* code (the task's own starter/reference) runs locally, labelled `local-unsandboxed`.
  Untrusted submissions are **refused**.
- `docker`: Docker or nothing — never falls back, even for trusted code.
- `local`: never Docker. Untrusted code still refused unless `BUGBENCH_ALLOW_UNSAFE_LOCAL=true`.

## Docker sandbox restrictions

`--network none` · `--memory`/`--memory-swap` (default 1g) · `--cpus` (2) · `--pids-limit` (256) ·
`--read-only` root FS with a 256 MB `/tmp` tmpfs · `--cap-drop ALL` · `--security-opt no-new-privileges` ·
`--user 65534:65534` · workspace and grader mounted **read-only**, only `output/` writable · no Docker socket,
no host env vars, no secrets mounted · `--rm` plus `docker rm -f` in a `finally` · wall-clock timeout with kill.

## Local executor (trusted code / explicit opt-in only)

Timeout with process-tree kill (`taskkill /T` on Windows, process group on POSIX), scrubbed environment
(only PATH/system vars; verified by a test that a secret env var is not visible), throwaway HOME/TMP. It has the
same OS privileges as BugBench: **not a security boundary**.

## Input handling

- Zip uploads: size limit before extraction, expanded-size and file-count limits, rejection of absolute paths,
  `..`, drive prefixes, symlink entries, and members larger than declared.
- Directory submissions must resolve inside `submissions/` (no traversal, no symlinks).
- Task ids are regex-validated before touching the filesystem.
- JUnit XML is parsed with `defusedxml` and size-capped (it is written by a process running untrusted code).
- Report download paths are checked to be inside the reports directory.

## Hidden material

Hidden tests, the rubric and the reference solution are never copied into submission snapshots. At grading time
only `pytest.ini` and the hidden tests are staged. Because tests must import the submission, **submission code
runs in the same process as the hidden tests and can read them during grading.** Hidden tests are protected from
the agent *while it solves the task* (they are not in its workspace), not from code executed during grading.

## Integrity monitoring

See `app/integrity/checks.py`. Detects task-file changes (hash lock), modified public tests and dependency
manifests, harness-override files (`conftest.py` outside `tests/`, `pytest.ini`, `tox.ini`, `setup.cfg`,
`sitecustomize.py`, `usercustomize.py`, `*.pth`), unexpected top-level modules (e.g. a `pytest.py` that would
shadow pytest), symlinks, oversized workspaces, and files written into the workspace during a local run.

It **cannot** detect runtime gaming: code that special-cases test inputs, inspects the call stack, monkeypatches
pytest or the gateway from application code, or rewrites the JUnit report from inside the run. Treat integrity
results as tripwires that warrant human review.

## Recommendations for hostile workloads

Use gVisor (`--runtime=runsc`), Kata Containers or Firecracker microVMs, run workers on dedicated hosts with
no credentials, write reports from a separate trusted process, and rotate the hidden suite.
