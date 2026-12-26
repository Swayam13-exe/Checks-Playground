# Checks-Playground

A demo of **rollback rehearsal**, a Chainguard Check that confirms the old and
new version of a Python project can read each other's data.

**To add it to your own repository, follow [rollback/README.md](rollback/README.md).**

## The demo

| path | what it is | copy it? |
|---|---|---|
| `rollback/` | the check and the `rollback.yaml` template | yes, then copy the template into `.chainguard/` |
| `.chainguard/ci.yaml` | this demo's checks, including a copy of the template | no |
| `ledger/`, `tests/`, `pyproject.toml` | a tiny demo package | no |
| `examples/write.py`, `examples/read.py` | the demo's scripts | no, write your own |
| `.rollback-scripts` | tells the check to use `examples/` | no |

`examples/breaking-change.patch` passes the unit tests and breaks rollback: apply
it on a branch and open a pull request.

Run the check locally (needs git and uv):

```sh
python rollback/check.py
```
