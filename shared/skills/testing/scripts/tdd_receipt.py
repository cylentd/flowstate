#!/usr/bin/env python3
"""Runner-made TDD evidence: a red and a green for the same test file contents, checked at land.

    tdd_receipt.py [--repo PATH] red TARGET              the new test, before the code; must fail at an assertion
    tdd_receipt.py [--repo PATH] green TARGET            the same test, after the code; must pass
    tdd_receipt.py [--repo PATH] compile-red TARGET --reason WHY
                                                         a typed API that cannot compile yet; needs review

TARGET goes to the repo's `focused` lane. Identity is the test file's path and sha256. A green goes stale when
a source file the branch changed differs from what it tested; rerun green after a refactor, a red cannot be
rerun. Setup, import and fixture failures are not red. A compile-red counts only with a commit trailer
`TDD-Compile-Reviewed: <test file> <reason>`, because a compile error alone can be any typo.

The land gate's `tdd` check enforces this for sources matching `.testing.json` `tdd.scope`, so it starts on new
scoped behavior; outside a scope it reports gaps and passes. `Test-Exempt:` and `Test-External:` trailers are
recorded. No test retroactively gets evidence. A pair shows the test told wrong from right for one input. It
does not show the oracle is right, so every report says relevance is unreviewed.
"""
import argparse
import os
import pathlib
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import land_gate as gate  # noqa: E402
import lanes  # noqa: E402
import receipts  # noqa: E402

RUNNER = "lanes/focused"
LANE = "focused"
RED_PHASES = ("red", "compile-red")
ORACLE_GAP = "evidence gap: oracle relevance and fault detection are unreviewed by this check"
EXTERNAL = re.compile(r"\s*Test-External:[ \t]*(\S.*)$", re.IGNORECASE)
COMPILE_REVIEWED = re.compile(r"\s*TDD-Compile-Reviewed:[ \t]*(\S+)[ \t]+\S", re.IGNORECASE)
TEST_NAME = re.compile(r"(^|/)(test_[^/]*|[^/]*_test\.[^/]*|[^/]*\.(test|spec)\.[^/]*)$")


def _sources(root):
    """{path: sha256} of every tracked or new source file, by `.testing.json`'s globs."""
    cfg = gate.load_config(root)
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
                            capture_output=True, text=True, encoding="utf-8", check=True).stdout
    found = {}
    for rel in filter(None, listed.split("\0")):
        path = pathlib.Path(root) / rel
        if gate.classify(rel, cfg) == "source" and path.is_file():
            found[rel] = receipts.digest(path.read_bytes())
    return found


def _file_fp(root, rel):
    path = pathlib.Path(root) / rel
    return receipts.digest(path.read_bytes()) if path.is_file() else None


def fingerprints(root, target):
    """The test file's identity and the production inputs a phase saw."""
    rel = gate.normalise(target.split("::")[0])
    return {"test_file": rel, "test_fp": _file_fp(root, rel), "production": _sources(root)}


def _judge(phase, result, reason):
    """(accepted, why not)."""
    failing = [t for t in result["tests"] if t["outcome"] in ("failed", "error")]
    if phase == "green":
        return (True, None) if result["status"] == "passed" else (False, "green needs every selected test passing")
    if phase == "compile-red":
        if not reason:
            return False, "compile-red needs --reason"
        return (False, "compile-red needs a failing run") if result["status"] == "passed" else (True, None)
    if result["status"] == "passed":
        return False, "red needs a failing test; every selected test passed"
    if result["status"] != "failed":
        return False, f"lane incomplete: {result.get('reason')}"
    setup = [t["id"] for t in failing if t.get("phase") != "assertion"]
    if setup or not failing:
        return False, f"setup failure, not an assertion: {', '.join(setup) or 'the runner failed with no test'}"
    return True, None


def capture(root, phase, target, reason=None):
    """Run the focused lane and record the phase; a dict with accepted and reason."""
    result = lanes.run_lane(root, LANE, target, trigger=f"tdd-{phase}")
    accepted, why = _judge(phase, result, reason)
    record = {"kind": "tdd", "phase": phase, "accepted": accepted, "runner": RUNNER, "lane_run": result["run_id"],
              "reason": reason or why, "outcomes": {t["id"]: t["outcome"] for t in result["tests"]},
              "commit": receipts.head(root), **fingerprints(root, target)}
    receipts.write(root, record)
    return {"accepted": accepted, "reason": why}


def _trailers(root, base):
    log = gate.git(root, "log", f"{base}..HEAD", "--format=%B").splitlines()
    external = next((m.group(1).strip() for m in map(EXTERNAL.match, log) if m), None)
    reviewed = {m.group(1) for m in map(COMPILE_REVIEWED.match, log) if m}
    return external, reviewed


def _verdict(rel, records, source, current, reviewed):
    """None when `rel` has a valid pair, else the problem. `source` is the branch's changed source files."""
    test_fp = _file_fp(current["root"], rel)
    mine = [r for r in records if r.get("test_file") == rel and r.get("test_fp") == test_fp and r.get("accepted")]
    reds = [r for r in mine if r.get("phase") in RED_PHASES]
    greens = [r for r in mine if r.get("phase") == "green"]
    if not reds or not greens:
        return f"no red-to-green receipt: {rel}"
    green = greens[-1]

    def seen(record):
        return {p: record.get("production", {}).get(p) for p in source}
    if seen(green) != {p: current["production"].get(p) for p in source}:
        return f"stale green, production changed after it: {rel}"
    moved = [r for r in reds if seen(r) != seen(green)]
    if not moved:
        return f"no production change between red and green: {rel}"
    if all(r["phase"] == "compile-red" for r in moved) and rel not in reviewed:
        return f"compile-red needs review: {rel}"
    return None


def _evidence(root):
    """(usable records, how many were ignored as unsupported)."""
    records = [r for r in receipts.read_all(root)[0] if r.get("kind") == "tdd"]
    good = [r for r in records if r.get("runner") == RUNNER and "production" in r]
    return good, len(records) - len(good)


def gate_check(root, base, config):
    """The land gate's `tdd` check: (code, lines). Reports evidence gaps rather than claiming proof."""
    try:
        cfg = gate.parse_config(config)
        paths = gate.changed_paths(root, base)
        kinds = {p: gate.classify(p, cfg) for p in paths}
        source = [p for p, k in kinds.items() if k == "source"]
        if not source:
            return 0, ["no source changes"]
        exempt = gate.exemption(root, base)
        external, reviewed = _trailers(root, base)
    except gate.GitError as exc:
        return 2, [f"git error: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
    tests = [p for p, k in kinds.items() if k == "test" and TEST_NAME.search(p)]
    if exempt and not tests:  # an exemption covers the branch's untested change, not a test it did change
        return 0, [f"exempt: {exempt}", ORACLE_GAP]
    if external:
        return 0, [f"external limitation: {external}", ORACLE_GAP]
    records, unsupported = _evidence(root)
    current = {"root": root, "production": _sources(root)}
    problems = [v for v in (_verdict(t, records, source, current, reviewed) for t in tests) if v]
    scope = config.get("tdd", {}).get("scope", [])
    enforced = any(gate.glob_match(g, p) for g in scope for p in source)
    extra = [f"unsupported evidence ignored: {unsupported} receipt"] if unsupported else []
    extra.append(ORACLE_GAP)
    if problems and enforced:
        return 1, problems + extra
    if problems:
        return 0, [f"not enforced here; {p}" for p in problems] + extra
    return 0, [f"red-to-green: {len(tests)} of {len(tests)} changed test files"] + extra


def main(argv=None):
    ap = argparse.ArgumentParser(description="Record TDD evidence through the focused lane.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--reason", help="why this is a compile-red")
    ap.add_argument("phase", choices=("red", "green", "compile-red"))
    ap.add_argument("target")
    a = ap.parse_args(argv)
    result = capture(a.repo, a.phase, a.target, a.reason)
    print(f"{a.phase}: " + ("recorded" if result["accepted"] else f"refused ({result['reason']})"))
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
