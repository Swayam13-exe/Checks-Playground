"""Run a script and record which lines of files under ROOT were executed.

    python tracer.py OUT.json ROOT SCRIPT DATA_DIR

Lines run in subprocesses or in compiled extensions are not seen.
"""
import json
import os
import runpy
import sys
import threading

out, root, script, data = sys.argv[1:5]
root = os.path.normcase(os.path.realpath(root)) + os.sep
files = {}  # co_filename -> set of lines, or None for files outside root


def lines_for(filename):
    if filename not in files:
        full = os.path.normcase(os.path.realpath(filename))
        files[filename] = set() if full.startswith(root) else None
    return files[filename]


def trace(frame, event, arg):
    seen = lines_for(frame.f_code.co_filename)
    if seen is None:
        return None

    def local(frame, event, arg):
        if event == "line":
            seen.add(frame.f_lineno)
        return local

    return local


sys.argv = [script, data]
threading.settrace(trace)
sys.settrace(trace)
try:
    runpy.run_path(script, run_name="__main__")
finally:
    sys.settrace(None)
    executed = {}
    for filename, seen in files.items():
        if seen:
            relative = os.path.relpath(os.path.realpath(filename), root).replace(os.sep, "/")
            executed[relative] = sorted(seen)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(executed, f)
