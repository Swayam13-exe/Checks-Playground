"""CI wrapper: rehearse a rollback from the base revision to HEAD.

Extra arguments are passed to rehearse.py (for example --install REQ).
Exit 0: compatible, or nothing to check. Anything else fails the check.
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from uncovered import blocks, classify

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# write.py and read.py live next to this file, unless a .rollback-scripts file at the
# repository root names another folder.
POINTER = ROOT / ".rollback-scripts"
SCRIPTS = ROOT / POINTER.read_text(encoding="utf-8").strip() if POINTER.is_file() else HERE
WRITE, READ = SCRIPTS / "write.py", SCRIPTS / "read.py"
NOT_APPLICATION = [":(exclude)rollback", ":(exclude)tests", ":(exclude,glob)**/test_*.py",
                   f":(exclude){SCRIPTS.relative_to(ROOT).as_posix()}"]


def git(*args):
    p = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, encoding="utf-8")
    return p.stdout.strip() if p.returncode == 0 else None


def base_revision():
    base = os.environ.get("CHAINGUARD_BASE_REVISION")
    if base:
        return base
    parent = git("rev-parse", "--verify", "HEAD^1")
    if parent:
        print("CHAINGUARD_BASE_REVISION is not set; comparing with HEAD^1")
    return parent


def changed_locations(base):
    """(file, first changed line) for every hunk of application code since base."""
    diff = git("diff", "-U0", "--no-renames", base, "HEAD", "--", "*.py", *NOT_APPLICATION) or ""
    found, path = [], None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None  # None: deleted file
        elif line.startswith("@@") and path:
            new = line.split()[2].lstrip("+").split(",")[0]
            found.append((path, max(int(new), 1)))
    return found


def changed_lines(base):
    """{file: [line numbers added or modified]} for application code since base."""
    diff = git("diff", "-U0", "--no-renames", base, "HEAD", "--", "*.py", *NOT_APPLICATION,
               ":(exclude,glob)**/conftest.py", ":(exclude)setup.py") or ""
    found, path = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@") and path:
            start, _, count = line.split()[2].lstrip("+").partition(",")
            added = range(int(start), int(start) + int(count or 1))
            found.setdefault(path, []).extend(added)
    return found


def warn_unexercised(base, executed, limit=20):
    """Print a ::warning for changed lines this pass says nothing about. Returns their count."""
    notes, total = [], 0
    for path, changed in changed_lines(base).items():
        source = git("show", f"HEAD:{path}")
        if source is None or not changed:
            continue
        try:
            never, declared = classify(source + "\n", changed, set(executed.get(path, ())))
        except SyntaxError:
            notes.append((path, 1, 1, "could not be analyzed, so it is unknown whether the "
                                      "rehearsal exercised the changes in this file."))
            continue
        total += len(never) + len(declared)
        for first, last in blocks(never):
            notes.append((path, first, last,
                          "never ran while write.py and read.py used the new code. The rehearsal "
                          "did not exercise this change, so this pass does not cover it."))
        for first, last in blocks(declared):
            notes.append((path, first, last,
                          "is a declaration that runs on import, so running it shows nothing. If "
                          "it adds a field or value that gets saved, this pass does not cover it "
                          "unless write.py writes it (guard with hasattr)."))
    if not executed:
        print("::warning title=Rollback rehearsal::No project lines were traced (compiled or "
              "non-editable install?), so line warnings below may be wrong.")
    for path, first, last, message in notes[:limit]:
        where = f"Line {first}" if first == last else f"Lines {first}-{last}"
        annotate(path, first, "Not covered by rollback rehearsal", f"{where} {message}",
                 level="warning")
    if len(notes) > limit:
        print(f"{len(notes) - limit} more uncovered blocks were not annotated.")
    return total


def annotate(path, line, title, message, level="error"):
    def esc(text):
        return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    prop = lambda t: esc(t).replace(":", "%3A").replace(",", "%2C")
    print(f"::{level} file={prop(path)},line={line},title={prop(title)}::{esc(message)}")


def explain(base, results, locations):
    bad = {n: r for n, r in results.items() if r["verdict"] != "OK"}
    broken = any(r["verdict"] == "INCOMPATIBLE" for r in bad.values())
    lines = [f"Base revision {base[:12]} (old) and HEAD (new)."]
    for name, r in bad.items():
        lines.append(f"{name}: {r['verdict']}: {r['why']}")
    detail = next(iter(bad.values()))["detail"]
    lines += ["", "\n".join(detail.splitlines()[-20:]), ""]
    if locations:
        where = ", ".join(f"{p}:{n}" for p, n in locations[:10])
        lines.append(f"Application code changed at: {where}. These are places to inspect, "
                     "not a proven cause.")
    if broken:
        lines += [
            "Required: the base revision must be able to read data that HEAD writes, "
            "and HEAD must read data the base wrote.",
            "Fix: split the format change into two releases. In this one, teach the reader "
            "the new format but keep WRITING the old format. Switch the writer in a later "
            "change, once the reader is deployed everywhere.",
            "Do not edit write.py, read.py or the check definition to hide "
            "the difference. If the break is intended, a person has to decide that.",
        ]
    else:
        lines.append("Nothing was compared: a script failed. Make write.py and "
                     "read.py run on both revisions, using calls that exist in each, "
                     "and check that HEAD can write over data the base wrote.")
    lines.append(f"Reproduce: CHAINGUARD_BASE_REVISION={base[:12]} python3 rollback/check.py")
    return "\n".join(lines)


def main():
    present = [p for p in (WRITE, READ) if p.is_file()]
    where = SCRIPTS.relative_to(ROOT).as_posix()
    if not present and POINTER.is_file():
        annotate(POINTER.name, 1, "Rollback rehearsal",
                 f"{POINTER.name} points at {where}/, which has no write.py or read.py.")
        return 2
    if not present:
        print(f"PASS (nothing was tested): no {where}/write.py or {where}/read.py. "
              "Add both to turn this check on; see rollback/README.md.")
        return 0
    if len(present) == 1:
        missing = READ if present[0] == WRITE else WRITE
        name = missing.relative_to(ROOT).as_posix()
        annotate(present[0].relative_to(ROOT).as_posix(), 1, "Rollback rehearsal",
                 f"{name} is missing. Add it, or remove both scripts to turn the check off.")
        return 2

    base = base_revision()
    if not base:
        print("PASS: HEAD has no base revision, so there is nothing to compare.")
        return 0
    if git("cat-file", "-e", f"{base}^{{commit}}") is None:
        annotate("rollback/check.py", 1, "Rollback rehearsal",
                 f"base revision {base} is not in this clone; fetch it and rerun.")
        return 2
    manifests = ("pyproject.toml", "setup.py")
    if not any(git("cat-file", "-e", f"{base}:{f}") is not None for f in manifests):
        if not any(git("cat-file", "-e", f"HEAD:{f}") is not None for f in manifests):
            annotate(WRITE.relative_to(ROOT).as_posix(), 1, "Rollback rehearsal could not run",
                     "There is no pyproject.toml or setup.py at the repository root, so the "
                     "project cannot be installed. See rollback/README.md.")
            return 2
        print(f"PASS (nothing was tested): base revision {base[:12]} has no pyproject.toml "
              "or setup.py, so there is no old version to roll back to.")
        return 0

    offset = datetime.now().astimezone().strftime("%z")
    print(f"timezone: TZ={os.environ.get('TZ', '(unset)')}, UTC offset {offset}")
    work = Path(tempfile.mkdtemp(prefix="rehearsal-",
                                 dir="/var/tmp" if Path("/var/tmp").is_dir() else None))
    code = subprocess.run(
        ["uv", "run", str(HERE / "rehearse.py"), "--repo", str(ROOT), "--old", base,
         "--new", "HEAD", "--write", str(WRITE), "--read", str(READ),
         "--workdir", str(work), *sys.argv[1:]]).returncode
    sys.stdout.flush()
    report = work / "report.json"
    locations = changed_locations(base)
    path, line = locations[0] if locations else ("pyproject.toml", 1)
    if code == 0:
        executed = json.loads(report.read_text(encoding="utf-8"))["executed_new"]
        uncovered = warn_unexercised(base, executed)
        print("PASS: the base revision and HEAD read each other's data."
              + (f" {uncovered} changed line(s) are NOT covered; see the warnings."
                 if uncovered else ""))
    elif report.is_file():
        results = json.loads(report.read_text(encoding="utf-8"))["results"]
        if not locations:  # no application change: point at a script that failed, if one did
            for r in results.values():
                script = r["why"].split()[0]
                if r["verdict"] == "NOT TESTED" and script in ("write.py", "read.py"):
                    path = (SCRIPTS / script).relative_to(ROOT).as_posix()
                    break
        annotate(path, line, "Rollback rehearsal failed", explain(base, results, locations))
    else:
        annotate(path, line, "Rollback rehearsal could not run",
                 f"Setting up base {base[:12]} or HEAD failed; see SETUP FAILED in the log. "
                 "Check that both revisions install with 'uv pip install -e .' and that any "
                 "host they need is listed under network.egress in the check definition under .chainguard/.")
    return code


if __name__ == "__main__":
    sys.exit(main())
