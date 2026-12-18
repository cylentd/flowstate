"""Shuffled flake run: the suite N times, each in a different seeded order, one run after another.

    python flake.py [--repo PATH] [--runs 5] [--seed-base N] [--timeout S] [--json] [-- <pytest args>]

A test that failed in some runs and passed in others is FLAKY; one that failed in every run is
BROKEN. Each report names the seeds of the failing runs: reproduce one with
`python -m pytest -p pytest_shuffle --shuffle <seed>` (this scripts dir on PYTHONPATH).
Runs are sequential on purpose: contention makes a test flaky for the wrong reason.

Config, `.testing.json` at the repo root: {"flake": {"runs": 5, "args": ["-n", "4"], "timeout_s": 900}}.
Pin the worker count to limit browser process growth and memory contention.
Arguments after `--` replace "args"; --runs and --timeout override the file.
No retries, no history and no notification here: the caller reads --json and posts it.
Exit 0 clean, 1 flaky or broken found, 2 usage error, a run that timed out, or no result.
"""
import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import land_gate  # noqa: E402
from process_tree import spawn_owned, stop_tree  # noqa: E402

DEFAULTS = {"runs": 5, "args": [], "timeout_s": 900}
FAILURE_OUTPUT_CHARS = 300  # Retain the existing diagnostic tail length.


def _run_pytest(cmd, repo, env, timeout_s):
    # File-backed capture lets us observe the pytest exit even when a worker kept stdout open.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as output:
        child = spawn_owned(cmd, cwd=repo, env=env, stdout=output, stderr=subprocess.STDOUT,
                            windows_new_process_group=False)
        try:
            code = child.wait(timeout=timeout_s)
        finally:
            stop_tree(child)
        output.seek(0)
        return code, output.read()


def run_once(repo, seed, args, timeout_s):
    """One shuffled pytest run: ({nodeid: 'pass'|'fail'}, seconds, error or None)."""
    fd, xml_path = tempfile.mkstemp(suffix=".xml", prefix="flake-")
    os.close(fd)
    cmd = [sys.executable, "-m", "pytest", "-p", "pytest_shuffle", "--shuffle", str(seed),
           "-p", "no:cacheprovider", "--junitxml", xml_path, *args]
    env = {**os.environ, "PYTHONPATH": HERE + os.pathsep + os.environ.get("PYTHONPATH", "")}
    started = time.monotonic()
    try:
        try:
            code, out = _run_pytest(cmd, repo, env, timeout_s)
        except subprocess.TimeoutExpired:
            return {}, time.monotonic() - started, f"timeout: seed {seed} gave no result in {timeout_s} s (a hung test is itself a finding)"
        seconds = time.monotonic() - started
        # exit 0 = all passed, 1 = some failed; anything else means pytest did not run the suite
        if code not in (0, 1):
            return {}, seconds, f"pytest exit {code} on seed {seed}: " + (out or "").strip()[-FAILURE_OUTPUT_CHARS:]
        try:
            return parse_junit(xml_path), seconds, None
        except (ET.ParseError, OSError) as exc:
            return {}, seconds, f"no junit result on seed {seed}: {exc}"
    finally:
        try:
            os.remove(xml_path)
        except OSError:
            pass


def parse_junit(path):
    """{nodeid: 'pass'|'fail'} from a junit file; skipped tests are left out (they did not run)."""
    outcomes = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        nodeid = f"{case.get('classname', '')}::{case.get('name', '')}"
        tags = {child.tag for child in case}
        if tags & {"failure", "error"}:
            outcomes[nodeid] = "fail"
        elif "skipped" not in tags:
            outcomes.setdefault(nodeid, "pass")
    return outcomes


def classify(runs):
    """(flaky, broken) from [(seed, outcomes)]: failed in some runs and passed in others, vs failed in all."""
    seen = {}
    for seed, outcomes in runs:
        for nodeid, outcome in outcomes.items():
            seen.setdefault(nodeid, []).append((seed, outcome))
    flaky, broken = [], []
    for nodeid in sorted(seen):
        failed = [s for s, o in seen[nodeid] if o == "fail"]
        passed = [s for s, o in seen[nodeid] if o == "pass"]
        if failed and passed:
            flaky.append({"nodeid": nodeid, "failed_seeds": failed, "passed_seeds": passed})
        elif failed:
            broken.append({"nodeid": nodeid, "failed_seeds": failed})
    return flaky, broken


def split_argv(argv):
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return argv, None


def render(report, error):
    lines = [f"flake: {len(report['runs'])} shuffled runs"]
    for r in report["runs"]:
        lines.append(f"  seed {r['seed']}: {r['passed']} passed, {r['failed']} failed, {r['seconds']} s")
    for label, items in (("FLAKY", report["flaky"]), ("BROKEN", report["broken"])):
        for item in items:
            seeds = " ".join(str(s) for s in item["failed_seeds"])
            lines.append(f"{label}  {item['nodeid']}  failed on seed {seeds}")
        if items:
            first = items[0]["failed_seeds"][0]
            lines.append(f"  reproduce: python -m pytest -p pytest_shuffle --shuffle {first}  "
                         f"(PYTHONPATH={HERE})")
    if error:
        lines.append(f"ERROR  {error}")
    if not (report["flaky"] or report["broken"] or error):
        lines.append("clean: no test changed outcome with order")
    return "\n".join(lines)


def main(argv=None):
    own, pytest_args = split_argv(list(sys.argv[1:] if argv is None else argv))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=".", help="the project to test (default: the current directory)")
    ap.add_argument("--runs", type=int, default=None)
    ap.add_argument("--seed-base", type=int, default=None, help="run i uses seed base+i (default: random)")
    ap.add_argument("--timeout", type=float, default=None, help="seconds per run")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    try:
        opts = ap.parse_args(own)
    except SystemExit:
        return 2

    repo = os.path.abspath(opts.repo)
    if not os.path.isdir(repo):
        print(f"flake: no such directory: {repo}", file=sys.stderr)
        return 2
    try:
        config = {**DEFAULTS, **land_gate.read_json(repo).get("flake", {})}
    except ValueError as exc:
        print(f"flake: {exc}", file=sys.stderr)
        return 2
    runs = opts.runs if opts.runs is not None else config["runs"]
    timeout_s = opts.timeout if opts.timeout is not None else config["timeout_s"]
    args = pytest_args if pytest_args else list(config["args"])
    base = opts.seed_base if opts.seed_base is not None else random.randrange(1, 1_000_000)
    if runs < 1:
        print("flake: --runs must be at least 1", file=sys.stderr)
        return 2

    report = {"runs": [], "flaky": [], "broken": [], "error": None}
    results = []
    for i in range(runs):
        seed = base + i
        outcomes, seconds, error = run_once(repo, seed, args, timeout_s)
        if error:
            report["error"] = error
            break
        results.append((seed, outcomes))
        report["runs"].append({"seed": seed, "seconds": round(seconds, 1),
                               "passed": sum(o == "pass" for o in outcomes.values()),
                               "failed": sum(o == "fail" for o in outcomes.values())})
    report["flaky"], report["broken"] = classify(results)

    print(json.dumps(report, indent=2) if opts.json else render(report, report["error"]))
    if report["error"]:
        return 2
    return 1 if report["flaky"] or report["broken"] else 0


if __name__ == "__main__":
    sys.exit(main())
