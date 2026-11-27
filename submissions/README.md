# submissions/

Place directory submissions here, e.g. `submissions/my_fix/payment_service/...`,
then evaluate with:

```bash
python -m scripts.evaluate --task duplicate_payment --type directory --path my_fix
```

or `POST /evaluations` with `{"submission_type": "directory", "submission_path": "my_fix"}`.

Paths outside this folder are rejected. BugBench snapshots the directory into
`data/submissions/<id>/` at submission time, so later edits here do not affect
recorded evaluations or re-runs. Contents of this folder are git-ignored.
