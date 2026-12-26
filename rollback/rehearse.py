# /// script
# requires-python = ">=3.10"
# dependencies = ["tqdm"]
# ///
"""Rollback rehearsal: can two git refs of a project read each other's data?

    uv run rehearse.py --repo PATH --old REF --new REF --write write.py --read read.py
"""
import argparse
import difflib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from tqdm import tqdm

MARKER = ".rehearsal-workdir"
SIDES = ("old", "new")
# `uv run` sets these for this process. Passed on, they break builds and venvs.
LEAKED = ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "UV_INTERNAL__PYTHONHOME")
# name -> (who writes, in order), who reads. The last writer's own read is the reference.
SCENARIOS = {
    "upgrade": (("old",), "new"),
    "rollback": (("new",), "old"),
    "rollback-after-upgrade": (("old", "new"), "old"),
}


class SetupError(Exception):
    pass


class Runner:
    def __init__(self, args):
        self.args = args
        self.repo = Path(args.repo).resolve()
        self.work = Path(args.workdir).resolve()
        self.scripts = {"write": Path(args.write).resolve(), "read": Path(args.read).resolve()}
        self.py = {}
        self.executed = {}  # file -> lines of the new code that ran

    def run(self, cmd, cwd=None):
        """Run a command, append everything to log.txt, never raise on failure."""
        cmd = [str(c) for c in cmd]
        try:
            p = subprocess.run(cmd, cwd=cwd, capture_output=True, encoding="utf-8",
                               errors="replace", timeout=self.args.timeout, stdin=subprocess.DEVNULL,
                               env={k: v for k, v in os.environ.items() if k not in LEAKED})
            code, out, err = p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired:
            code, out, err = -1, "", f"timed out after {self.args.timeout}s"
        with open(self.work / "log.txt", "a", encoding="utf-8") as log:
            log.write(f"\n$ {' '.join(cmd)}\n[exit {code}]\n{out}{err}")
        return code, out, err

    def must(self, cmd, cwd=None):
        code, out, err = self.run(cmd, cwd)
        if code:
            raise SetupError(f"command failed: {' '.join(map(str, cmd))}\n{tail(err or out, 25)}")
        return out

    def prepare_workdir(self):
        if self.work.exists() and any(self.work.iterdir()):
            if not (self.work / MARKER).exists():
                raise SetupError(f"{self.work} is not empty and was not made by this tool")
            shutil.rmtree(self.work, onerror=force_remove)
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / MARKER).touch()
        (self.work / "cwd").mkdir()
        (self.work / "trace").mkdir()

    def setup(self, bar):
        for tool in ("git", "uv"):
            if not shutil.which(tool):
                raise SetupError(f"'{tool}' is not on PATH")
        self.prepare_workdir()
        self.must(["git", "-C", self.repo, "worktree", "prune"])
        shas = {}
        for side in SIDES:
            ref = getattr(self.args, side)
            shas[side] = self.must(["git", "-C", self.repo, "rev-parse", "--verify",
                                    f"{ref}^{{commit}}"]).strip()
        envs = {}
        for side in SIDES:
            tree, venv = self.work / side / "src", self.work / side / "venv"
            bar.set_description(f"{side}: worktree")
            self.must(["git", "-C", self.repo, "worktree", "add", "--detach", tree, shas[side]])
            bar.update()

            bar.set_description(f"{side}: venv")
            pyflag = ["--python", self.args.python] if self.args.python else []
            # cwd=tree lets uv honour the project's requires-python.
            self.must(["uv", "venv", *pyflag, venv], cwd=tree)
            self.py[side] = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            bar.update()

            bar.set_description(f"{side}: install")
            self.must(["uv", "pip", "install", "--python", self.py[side], "-e", tree,
                       *self.args.install], cwd=tree)
            bar.update()

            frozen = self.must(["uv", "pip", "freeze", "--python", self.py[side]])
            envs[side] = {
                "ref": getattr(self.args, side),
                "commit": shas[side],
                "python": self.must([self.py[side], "-c",
                                     "import platform;print(platform.python_version())"]).strip(),
                "packages": dict(l.split("==", 1) for l in frozen.splitlines() if "==" in l),
            }
        return envs

    def script(self, side, kind, data):
        # -I keeps the script's folder and PYTHON* variables off sys.path.
        command = [self.py[side], "-I", "-X", "utf8"]
        if side == "new":  # record what the new code runs
            out = self.work / "trace" / f"{len(list((self.work / 'trace').iterdir()))}.json"
            command += [Path(__file__).with_name("tracer.py"), out, self.work / side / "src"]
        result = self.run([*command, self.scripts[kind], data], cwd=self.work / "cwd")
        if side == "new" and out.is_file():
            for name, lines in json.loads(out.read_text(encoding="utf-8")).items():
                self.executed.setdefault(name, set()).update(lines)
        return result

    def read(self, side, data):
        """Read a pristine copy each time: opening data may migrate or touch it."""
        backup = data.with_name(data.name + ".bak")
        shutil.copytree(data, backup)
        try:
            return self.script(side, "read", data)
        finally:
            shutil.rmtree(data, onerror=force_remove)
            backup.rename(data)

    def scenario(self, name, bar):
        writers, reader = SCENARIOS[name]
        author = writers[-1]
        data = self.work / "data" / name
        data.mkdir(parents=True)

        def result(verdict, why, detail=""):
            return {"verdict": verdict, "why": why, "detail": detail}

        for i, side in enumerate(writers):
            bar.set_description(f"{name}: {side} writes")
            code, out, err = self.script(side, "write", data)
            bar.update()
            if code:
                on_top = " on top of existing data" if i else ""
                return result("NOT TESTED", f"write.py failed on {side}{on_top}", tail(err or out))

        bar.set_description(f"{name}: {author} reads (reference)")
        code, expected, err = self.read(author, data)
        bar.update()
        if code or not expected.strip():
            why = "failed" if code else "printed nothing"
            return result("NOT TESTED", f"read.py {why} on {author}, the version that wrote",
                          tail(err or expected))

        bar.set_description(f"{name}: {reader} reads")
        code, actual, err = self.read(reader, data)
        bar.update()
        if code:
            return result("INCOMPATIBLE", f"{reader} cannot read data written by {author}",
                          tail(err or actual))
        if actual != expected:
            diff = difflib.unified_diff(expected.splitlines(), actual.splitlines(),
                                        f"{author} reads", f"{reader} reads", lineterm="", n=1)
            return result("INCOMPATIBLE", f"{reader} reads {author}'s data differently, without error",
                          "\n".join(list(diff)[:40]))
        return result("OK", f"{reader} reads the same as {author}")


def tail(text, n=8):
    return "\n".join(text.strip().splitlines()[-n:])


def force_remove(func, path, _):
    """git marks some files read-only, which stops rmtree on Windows."""
    Path(path).chmod(0o700)
    func(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="local clone of the project")
    ap.add_argument("--old", required=True, help="git ref you run today")
    ap.add_argument("--new", required=True, help="git ref you are about to deploy")
    ap.add_argument("--write", required=True, help="script: write.py DATA_DIR")
    ap.add_argument("--read", required=True, help="script: read.py DATA_DIR, prints what it sees")
    ap.add_argument("--install", action="append", default=[], metavar="REQ",
                    help="extra requirement for both environments (repeatable)")
    ap.add_argument("--python", help="Python version for both (default: uv picks)")
    ap.add_argument("--workdir", default=".rehearsal", help="scratch folder, wiped on each run")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per command")
    r = Runner(ap.parse_args())

    total = len(SIDES) * 3 + sum(len(w) + 2 for w, _ in SCENARIOS.values())
    results = {}
    try:
        for script in r.scripts.values():
            if not script.is_file():
                raise SetupError(f"no such script: {script}")
        with tqdm(total=total, unit="step") as bar:
            envs = r.setup(bar)
            for name in SCENARIOS:
                results[name] = r.scenario(name, bar)
                tqdm.write(f"{name}: {results[name]['verdict']}")
            bar.set_description("done")
    except SetupError as e:
        print(f"\nSETUP FAILED: {e}", file=sys.stderr)
        return 2

    old, new = envs["old"]["packages"], envs["new"]["packages"]
    deps = {k: [old.get(k), new.get(k)] for k in sorted({*old, *new}) if old.get(k) != new.get(k)}
    report = {"envs": envs, "dependency_differences": deps, "results": results,
              "executed_new": {name: sorted(lines) for name, lines in r.executed.items()}}
    (r.work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\nold = {r.args.old} (Python {envs['old']['python']})"
          f"   new = {r.args.new} (Python {envs['new']['python']})")
    for name, res in results.items():
        print(f"\n[{res['verdict']}] {name}: {res['why']}")
        if res["detail"]:
            print("    " + res["detail"].replace("\n", "\n    "))
    if deps:
        print("\nPackages that differ (a difference above could come from these):")
        for pkg, (a, b) in deps.items():
            print(f"    {pkg}: {a} -> {b}")
    print(f"\nFull log and report.json: {r.work}")

    verdicts = {res["verdict"] for res in results.values()}
    return 1 if "INCOMPATIBLE" in verdicts else 2 if "NOT TESTED" in verdicts else 0


if __name__ == "__main__":
    sys.exit(main())
