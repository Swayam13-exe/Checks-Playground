# Rollback rehearsal

A Chainguard Check for Python projects that save data. On each pull request it
installs the base version and the new version side by side and asks:

| scenario | written by | read by |
|---|---|---|
| upgrade | base | new |
| rollback | new | base |
| rollback-after-upgrade | base, then new on top | base |

It catches changes that pass your unit tests but break a rollback: a new field
format the old code misreads, a changed default file format, timestamps stored
differently. It catches crashes and also wrong values read without any error.

## Before you start

- A Python project at the repository root that `uv pip install -e .` can install
  (`pyproject.toml` or `setup.py`).
- Data it saves to local files, including SQLite.
- Chainguard Checks enabled on the repository.

## Install

Run these from your repository root. `SOURCE` is a checkout of the repository
you got this from.

**1. Copy the runner folder.** Copy the whole `rollback/` folder to your root.
It contains no `write.py` or `read.py`; you write those.

**2. Copy the check definition.** Which command depends on your `.chainguard/`
folder:

| you have | do this |
|---|---|
| `.chainguard/ci.yaml` | copy `rollback/rollback.yaml` to `.chainguard/rollback.yaml` |
| a `.chainguard/ci/` folder | copy it to `.chainguard/ci/rollback.yaml` instead |
| neither | copy it to `.chainguard/rollback.yaml` **and** create `.chainguard/ci.yaml` with the three lines below |

```yaml
version: 1
environment: {}
checks: {}
```

Without `ci.yaml` (or a `ci/` folder) the whole configuration is refused.
`rollback/rollback.yaml` is only a template: Chainguard does not run it from
there.

**Once the check is on your default branch, leave it where it is.** A pull
request that moves it to another file, renames it or removes it fails when the
run is created, with `this change narrows its own selection ... a change cannot
deselect itself`. The file name is part of the check's name.

**3. If you use setuptools and do not list your packages**, the new `rollback/`
folder makes installing your project fail with `Multiple top-level packages
discovered`. Name your package in `pyproject.toml`:

```toml
[tool.setuptools]
packages = ["mylib"]  # list subpackages too: ["mylib", "mylib.sub"]
```

or, if you use `packages.find`, limit it with `include = ["mylib*"]`.

**4. Write `rollback/write.py` and `rollback/read.py`** (below).

**5. Adjust `rollback.yaml`** if needed: `TZ` to your production timezone, and
the Python package version.

**6. Check your scripts** by comparing your current commit with itself. Commit
first: only committed code is installed. You need git and uv.

```sh
CHAINGUARD_BASE_REVISION=HEAD python3 rollback/check.py
```

PowerShell:

```powershell
$env:CHAINGUARD_BASE_REVISION = "HEAD"; python rollback/check.py
Remove-Item Env:CHAINGUARD_BASE_REVISION
```

It must end with `PASS: the base revision and HEAD read each other's data.`
Then run `chainctl checks validate .` and open a pull request.

## The two scripts

Both receive one argument, a data directory. Replace `mylib` and `Store` with
your own code, and use your application's real save and load functions.

`rollback/write.py`:

```python
import sys

from mylib import Store

# The directory may already contain data (the third scenario writes twice).
store = Store(sys.argv[1] + "/data.db")
store.save_user("alice", balance=12.50, tags=["a", "b"], note=None)
store.save_user("zoë", balance=0.0, tags=[], note="")
```

`rollback/read.py`:

```python
import sys

from mylib import Store

store = Store(sys.argv[1] + "/data.db")
for user in sorted(store.users(), key=lambda u: u.name):
    print(user.name, repr(user.balance), user.tags, repr(user.note))
```

What `read.py` prints under the writing version is the expected answer. The
other version must print exactly the same. So:

- Print values, not objects: no memory addresses, current time or version numbers.
  Timestamps *stored in the data* should be printed.
- Sort anything without a guaranteed order.
- Print the values your application uses, in the form it uses them.
- Use only calls that exist in both the base and the new version.
- `write.py` must work when data is already there.
- The scripts run with `python -I`: they cannot import files next to them.

## What counts as enough test data

The check only knows what `write.py` saves and `read.py` prints. Go through this:

- Every kind of record or file your application saves.
- Every field, including optional ones both set and unset.
- Every value of each enum, status or type field.
- Edge values: empty string and list, zero, negative, large numbers, decimals,
  non-ASCII text.
- Timestamps and dates, if you store any.
- More than one record, and enough data to fill more than one chunk, page or
  file if your format splits it.
- Each storage backend or file format you support.
- Updating, deleting and adding records when data already exists, not only
  appending: the second run of `write.py` is your "after upgrade" traffic.

A quick test of your scripts: on a scratch branch, change how one field is saved
and confirm the check fails.

## When a pull request adds something new

**This is the easiest way to get a false pass.** A new field, status value or
record type is only tested if `write.py` writes it. Because `write.py` also runs
on the base version, which does not have the new thing, guard it:

```python
# Only the version that has BACKORDERED writes it.
if hasattr(Status, "BACKORDERED"):
    inv.put(Item("late", status=Status.BACKORDERED))
```

Make that edit in the same pull request that adds the feature. If old code cannot
read the new value, rollback then fails, as it should. Keep `read.py` to
attributes that exist in both versions, or read new ones with
`getattr(item, "name", None)`; note that a base version without the attribute
will print `None`, which is reported as a difference.

## Warnings on a pass

A passing run records which lines the new code executed and warns about changed
lines it cannot vouch for:

- **never ran**: nothing in `write.py` or `read.py` reached the line. Extend them.
- **is a declaration that runs on import**: an enum member, field or constant.
  It always "runs", so check that `write.py` actually saves it. This warning
  stays even after it does, because lines cannot show that.

**No warning does not mean the change is covered.** This cannot detect:

- a branch inside one statement (`a / 100 if v == 2 else a`, `x or default`):
  the line ran, one side may not have;
- a line that ran but with other values than the ones that break;
- output of a line that `read.py` never prints;
- a new value or field whose declaration lines did not change (built from a list,
  a string literal, a schema file, a database migration);
- removed lines, such as a field no longer saved;
- changes outside `.py` files: dependency versions, SQL, YAML, settings;
- code run in subprocesses or compiled extensions (these show as "never ran").

Lines run by either script in any scenario count, including reading old data,
which the old code never has to read back.

## Reading a result

| result | meaning |
|---|---|
| `PASS: ... read each other's data` | no difference for the data your scripts wrote |
| `PASS (nothing was tested)` | scripts missing, or the base has nothing to install |
| `INCOMPATIBLE` | one version crashed on, or misread, the other's data |
| `NOT TESTED` (fails) | a script failed before anything could be compared |
| `SETUP FAILED` | a version could not be installed |

On failure there is an annotation on a changed line. It is where to start
looking, not a proven cause. The diff in the log shows `-` what the writing
version reads and `+` what the other one reads.

**`rollback: INCOMPATIBLE` means that if you deploy and then roll back, the old
code will fail or silently use wrong data.** The usual fix takes two releases:
first ship code that reads the new format but still writes the old one; switch
the writer in a later release. If the break is intended, a person should decide
how to merge it and how you would recover.

`NOT TESTED` on "write.py failed on new on top of existing data" can be a real
upgrade bug: the new code cannot write over old data.

## Troubleshooting

| symptom | fix |
|---|---|
| `Multiple top-level packages discovered` | step 3 |
| version detection error (`setuptools_scm`, `hatch-vcs`) | the check's clone has no tags; add `SETUPTOOLS_SCM_PRETEND_VERSION: "0.0.0"` under `vars` |
| scripts need another package or an extra | `cmd: python3 rollback/check.py --install requests --install ".[sql]"` |
| a package compiles from source and fails | change the `python-3.x` package to a version it ships wheels for |
| download refused | add the host to `network.egress` |
| `a change cannot deselect itself` | the pull request moved, renamed or removed a check; put it back under its old file and name |

## Network hosts

The check has no network access beyond:

- `pypi.org:443`
- `files.pythonhosted.org:443`

A private index or a git dependency needs its hosts added, and may need
credentials, which this setup does not handle.

## Limits

- **Python only.**
- **New features are not tested until you add them to `write.py`** (see above).
- **It passes when the scripts are missing.** Deleting or misplacing them turns
  the check off while it stays green. Look for `PASS (nothing was tested)`.
- **A pull request can weaken it.** The scripts and `check.py` come from the pull
  request being tested. Require review for `rollback/` and `.chainguard/`, for
  example with CODEOWNERS and branch protection.
- A pass covers only what your scripts write and print.
- A version that misreads its *own* data is not detected.
- No database servers or object stores, and no old and new writing at the same
  time (rolling deploys).
- It compares with the pull request's base branch, which may not be what is
  deployed.
