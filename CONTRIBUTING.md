# Contributing

1. Create a virtualenv and `pip install -r requirements.txt`.
2. Make your change with tests. Keep the rules that make BugBench trustworthy:
   - never award points for tests that did not run;
   - never report fabricated data in the API, dashboard or reports;
   - never run untrusted code on the host by default.
3. Run, and make sure all pass:
   ```bash
   ruff check .
   pytest
   python -m scripts.validate_benchmark
   ```
4. If you intentionally changed task files, regenerate the lock and review its diff:
   `python -m scripts.update_integrity_lock --task <id>`.
5. Adding a task: follow docs/TASK_DESIGN.md; a task is only accepted when validation prints `RESULT: VALID`.

Report security issues privately — see SECURITY.md.
