#!/usr/bin/env python3
"""Run one named test lane: the repo's native command, an honest status, one receipt. Not a test runner.

    lanes.py [--repo PATH] [--trigger dev] [--target TESTS] LANE

A lane lives in `.testing.json`:

    "lanes": {"cheap": {"argv": ["python", "-m", "pytest", "--junitxml={junit}"], "timeout_s": 300,
                        "prerequisites": [["python", "-m", "pytest", "--version"]],
                        "allow_empty": "<why no test may run>",
                        "reuse": {"tools": [[...]], "deps": [[...]], "env": ["VAR"], "data": ["path"]}}}

`{junit}` is the native report path, `{target}` the --target value. Exit 0 passed or cached, 1 failed,
2 incomplete: a missing tool, a failed prerequisite, a timeout, no native report, an empty selection or an
undeclared lane. Incomplete evidence is never a pass. A lane reuses a pass only with a `reuse` block and
every fingerprint part known, so it runs again by default.
"""
import argparse
import contextlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deadline  # noqa: E402
import receipts  # noqa: E402

LANE_TIMEOUT_S = 1800  # the hard wall-time cap of a lane that declares none
FINGERPRINT_TIMEOUT_S = 60  # a version or freeze command that takes longer counts as unknown
EXIT_FAILED = 1
EXIT_INCOMPLETE = 2
EXIT_OF = {"passed": 0, "cached": 0, "failed": EXIT_FAILED, "incomplete": EXIT_INCOMPLETE}
OUTCOMES = ("passed", "failed", "error", "skipped")


def load(root):
    """The `lanes` block of the repo's `.testing.json`; {} when absent."""
    path = pathlib.Path(root) / ".testing.json"
    return json.loads(path.read_text(encoding="utf-8")).get("lanes", {}) if path.is_file() else {}


def _resolve_tool(argv):
    # Windows searches the running interpreter's directory before PATH, bypassing active venvs.
    if os.name == "nt" and not os.path.dirname(argv[0]):
        return [shutil.which(argv[0]) or argv[0], *argv[1:]]
    return argv


def _command_identity(argv):
    """A digest of what `argv` prints, or None when that cannot be known."""
    try:
        done = subprocess.run(_resolve_tool(argv), capture_output=True, timeout=FINGERPRINT_TIMEOUT_S, check=False,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return receipts.digest(done.stdout + done.stderr) if done.returncode == 0 else None


def _file_identity(path):
    try:
        return receipts.digest(pathlib.Path(path).read_bytes())
    except OSError:
        return None


def fingerprint(root, lane, target=None):
    """A digest of everything the lane's result depends on; None means unknown, so no reuse."""
    reuse = lane.get("reuse")
    if not reuse:
        return None
    parts = {"tree": receipts.tree_identity(root), "selection": [lane["argv"], target],
             "environment": receipts.environment(),
             "tools": [_command_identity(c) for c in reuse.get("tools", [])],
             "deps": [_command_identity(c) for c in reuse.get("deps", [])],
             "data": [_file_identity(p) for p in reuse.get("data", [])],
             "env": {k: receipts.digest(os.environ.get(k, "")) for k in reuse.get("env", [])}}
    if not reuse.get("tools") or not reuse.get("deps") or None in (*parts["tools"], *parts["deps"], *parts["data"]):
        return None
    return receipts.digest(json.dumps(parts, sort_keys=True))


def _reusable(root, name, fp):
    if fp is None:
        return None
    matches = [r for r in receipts.read_all(root)[0]
               if r.get("kind") == "lane" and r.get("lane") == name and r.get("status") == "passed"
               and r.get("fingerprint") == fp]
    return matches[-1] if matches else None


def _missing_prerequisite(lane):
    """The reason a lane cannot start, or None."""
    tool = lane["argv"][0]
    if shutil.which(tool) is None:
        return f"missing tool: {tool}"
    for argv in lane.get("prerequisites", []):
        try:
            code = subprocess.run(_resolve_tool(argv), capture_output=True, stdin=subprocess.DEVNULL, check=False).returncode
        except OSError:
            code = None
        if code != 0:
            return f"prerequisite failed: {' '.join(argv)}"
    return None


def _judge(lane, code, tests, report_problem):
    """(status, reason) from what the runner did and what its report says."""
    executed = sum(t["outcome"] != "skipped" for t in tests)
    if report_problem:
        return ("failed", None) if code != 0 else ("incomplete", report_problem)
    if not executed and not lane.get("allow_empty"):  # pytest exits 5 here, other runners 0: same fact
        return "incomplete", "empty selection: no test executed"
    return ("failed", None) if code != 0 else ("passed", None)


def _read_report(path):
    """(tests, the problem with the report or None)."""
    if not path.is_file():
        return [], "no native report written"
    try:
        return receipts.parse_junit(path), None
    except receipts.ReceiptError:
        return [], "unreadable native report"


def _record(root, name, lane, trigger, target, fp, **fields):
    tests = fields.pop("tests", [])
    record = {"kind": "lane", "lane": name, "trigger": trigger, "target": target, "fingerprint": fp,
              "tree": receipts.tree_identity(root), "commit": receipts.head(root), "branch": receipts.branch(root),
              "environment": receipts.environment(), "allow_empty": lane.get("allow_empty"),
              "tests": tests, "counts": {k: sum(t["outcome"] == k for t in tests) for k in OUTCOMES},
              "timing": {"queue": None, "collection": None, "setup": None, "execution": None, "teardown": None},
              **fields}
    return {**fields, "run_id": receipts.write(root, record), "tests": tests}


def _execute(root, name, lane, target, on_record):
    report = receipts.store_dir(root).parent / "junit" / f"{uuid.uuid4().hex}.xml"
    report.parent.mkdir(parents=True, exist_ok=True)
    argv = [a.replace("{junit}", str(report)).replace("{target}", target or "") for a in lane["argv"]
            if target or a != "{target}"]
    try:
        done = deadline.run_bounded(_resolve_tool(argv), lane.get("timeout_s", LANE_TIMEOUT_S), cwd=root,
                                    grace_s=lane.get("grace_s", deadline.GRACE_S))
    except KeyboardInterrupt:
        on_record(status="incomplete", reason="interrupted", exit=None, seconds=None)
        raise
    if done.missing:
        return on_record(status="incomplete", reason=f"missing tool: {argv[0]}", exit=done.code, seconds=done.seconds)
    if done.timed_out:
        return on_record(status="incomplete", reason=f"timed out after {done.seconds:.0f} s", exit=done.code,
                         seconds=done.seconds)
    tests, problem = _read_report(report)
    status, reason = _judge(lane, done.code, tests, problem)
    artifact = str(report) if status == "failed" and report.is_file() else None
    if artifact is None:
        with contextlib.suppress(OSError):
            report.unlink()
    return on_record(status=status, reason=reason, exit=done.code, seconds=done.seconds, tests=tests,
                     artifact=artifact, output=done.output)


def run_lane(root, name, target=None, trigger="dev"):
    """Run or reuse lane `name`; a dict with status, reason, exit, run_id and tests. Always leaves one receipt."""
    root = str(root)
    declared = load(root)
    if name not in declared:
        lane = {"argv": []}

        def gap(**fields):
            return _record(root, name, lane, trigger, target, None, **fields)
        return gap(status="incomplete", reason=f"lane '{name}' is not declared in .testing.json", exit=None)
    lane = declared[name]
    fp = fingerprint(root, lane, target)

    def record(output=None, **fields):
        result = _record(root, name, lane, trigger, target, fp, **fields)
        return {**result, "output": output}
    found = _reusable(root, name, fp)
    if found:
        return record(status="cached", reason=None, exit=0, seconds=0.0, cached_from=found["run_id"])
    blocked = _missing_prerequisite(lane)
    if blocked:
        return record(status="incomplete", reason=blocked, exit=None, seconds=0.0)
    return _execute(root, name, lane, target, record)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run one test lane from .testing.json.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--trigger", default="dev", help="why this run happened: dev, land, milestone, diagnostic")
    ap.add_argument("--target", help="the tests a focused lane runs")
    ap.add_argument("lane")
    a = ap.parse_args(argv)
    # A runner's output may hold characters the console cannot encode (vitest's check mark on cp1252):
    # print a stand-in rather than crash after the lane already ran and wrote its receipt.
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(errors="replace")
    result = run_lane(a.repo, a.lane, a.target, a.trigger)
    if result.get("output"):
        print(result["output"], end="")
    print(f"lane {a.lane}: {result['status']}" + (f" ({result['reason']})" if result.get("reason") else ""))
    return EXIT_OF[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
