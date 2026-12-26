# Checks-Playground

A tiny `ledger` package with a Chainguard Check that rehearses rollbacks: it
installs the base revision and HEAD separately and confirms each can read the
data the other writes.

- `rollback/write.py DIR` saves data, `rollback/read.py DIR` prints what it sees.
  Both run against both revisions. Without them the check passes.
- `rollback/check.py` is what the check runs; `rollback/rehearse.py` does the work.
- `examples/breaking-change.patch` passes the unit tests and breaks rollback.

Run it locally (needs git and uv):

```
python rollback/check.py
```

It compares `HEAD` with `CHAINGUARD_BASE_REVISION`, or `HEAD^1` if that is unset.
It tests committed code; uncommitted changes to the package are ignored.
