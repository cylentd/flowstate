#!/usr/bin/env python3
"""Summarize stored test receipts. Never starts a test: test-reporting.md is the contract.

    quality_report.py [--repo PATH] show [--json]
    quality_report.py [--repo PATH] import-junit FILE --lane NAME     a report a run already wrote (CI, a repo's own)
    quality_report.py [--repo PATH] import-history FILE               worker-app's runs.jsonl
    quality_report.py [--repo PATH] prune --keep-days N

Imported runs have unknown inputs, so they count toward runtime and never toward flake comparison. Same-input
disagreement is "suspected" until someone triages it. A cached run links its original and adds no samples. A
mutation result is a sample of one scope, never a repo-wide score. Pruning is a command, not a schedule.
"""
import argparse
import collections
import json
import os
import pathlib
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import receipts  # noqa: E402

MIN_PERCENTILE_RUNS = 20  # below this a p95 is one run's accident
P95 = 0.95
LAND_TARGET_S = 60  # strategy.md section 4
BACKLOG_CAP = 5  # a repair list longer than this does not get read
SLOWEST_SHOWN = 5
EXECUTED = ("passed", "failed")
OWNER = "repo owner"
NEXT_REVIEW = "next milestone"


def _lane_runs(records):
    return [r for r in records if r.get("kind") == "lane"]


def _is_tdd(record):
    return str(record.get("trigger", "")).startswith("tdd-")


def _runtime(runs):
    grouped = collections.defaultdict(list)
    for run in runs:
        if run.get("status") in EXECUTED and run.get("seconds") is not None:
            grouped[run["lane"]].append(run)
    out = {}
    for lane, items in grouped.items():
        times = sorted(r["seconds"] for r in items)
        prints = [r["fingerprint"] for r in items if r.get("fingerprint")]
        p95 = times[int(P95 * (len(times) - 1))] if len(times) >= MIN_PERCENTILE_RUNS else None
        out[lane] = {"n": len(times), "median": statistics.median(times), "p95": p95,
                     "duplicate_runs": len(prints) - len(set(prints))}
    return out


def _slowest(runs):
    tests = {t["id"]: t["seconds"] for r in runs for t in r.get("tests", []) if t.get("seconds")}
    return sorted(tests.items(), key=lambda kv: -kv[1])[:SLOWEST_SHOWN]


def _reliability(runs):
    groups = collections.defaultdict(list)
    for run in runs:
        if run.get("status") in EXECUTED and run.get("tree") and not _is_tdd(run):
            env = json.dumps(run.get("environment"), sort_keys=True)
            for test in run.get("tests", []):
                if test["outcome"] != "skipped":
                    groups[test["id"], run["tree"], env].append(test["outcome"])
    suspected = [{"test": key[0], "attempts": outcomes} for key, outcomes in groups.items()
                 if "passed" in outcomes and len(set(outcomes)) > 1]
    return {"comparable_executions": sum(map(len, groups.values())), "suspected": suspected,
            "first_attempt_failures": sum(o[0] != "passed" for o in groups.values())}


def _counts(runs):
    tests = {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    quarantined = 0
    for run in runs:
        for test in [] if _is_tdd(run) else run.get("tests", []):
            if test.get("quarantined"):
                quarantined += 1
            else:
                tests[test["outcome"]] += 1
    statuses = collections.Counter(r.get("status") for r in runs)
    return {"runs_executed": statuses["passed"] + statuses["failed"], "runs_cached": statuses["cached"],
            "runs_failed": statuses["failed"], "runs_incomplete": statuses["incomplete"],
            "tests": tests, "quarantined": quarantined}


def _mutation_row(record):
    fields = ("base", "head", "seed", "sampled", "eligible", "killed", "mutants", "status")
    return {**{k: record.get(k) for k in fields}, "survivors": len(record.get("survivors", []))}


def _effectiveness(records):
    tdd = [r for r in records if r.get("kind") == "tdd" and r.get("accepted")]
    reds = {r["test_file"] for r in tdd if r.get("phase") in ("red", "compile-red")}
    greens = {r["test_file"] for r in tdd if r.get("phase") == "green"}
    mutation = [_mutation_row(r) for r in records if r.get("kind") == "mutation"]
    pairs = sorted(reds & greens)
    status = "unmeasured"
    if pairs:
        status = "red-to-green observed"
    if any(m["killed"] for m in mutation):
        status = "fault detection observed"
    return {"status": status, "red_to_green": pairs, "mutation": mutation}


def _completeness(records):
    passed = [r for r in records if r.get("kind") == "milestone" and r.get("status") == "passed"]
    open_runs = [r for r in records if r.get("kind") in ("lane", "mutation") and r.get("status") == "incomplete"]
    rows = {(r.get("lane", r["kind"]), r.get("reason")) for r in open_runs}
    return {"last_milestone": passed[-1]["head"] if passed else None,
            "incomplete": [{"lane": lane, "reason": reason} for lane, reason in sorted(rows, key=str)]}


def _item(text):
    return {"item": text, "owner": OWNER, "next_review": NEXT_REVIEW}


def _backlog(out, runs):
    items = [_item(f"triage suspected instability: {s['test']}") for s in out["reliability"]["suspected"]]
    items += [_item(f"{r['lane']}: {r['reason']}") for r in out["completeness"]["incomplete"]]
    land = collections.defaultdict(list)
    for run in runs:
        if run.get("trigger") == "land" and run.get("seconds") is not None and run.get("status") in EXECUTED:
            land[run["lane"]].append(run["seconds"])
    for lane, times in land.items():
        if statistics.median(times) > LAND_TARGET_S:
            items.append(_item(f"{lane} median {statistics.median(times):.0f} s is over the {LAND_TARGET_S} s land target"))
    items += [_item(f"unreadable receipt: {p}") for p in out["problems"]]
    return items[:BACKLOG_CAP]


def summarize(records, problems):
    """Everything the report shows, from records alone."""
    runs = _lane_runs(records)
    out = {"runtime": _runtime(runs), "slowest": _slowest(runs), "reliability": _reliability(runs),
           "counts": _counts(runs), "effectiveness": _effectiveness(records),
           "completeness": _completeness(records), "problems": problems, "records": len(records)}
    out["backlog"] = _backlog(out, runs)
    return out


def _runtime_lines(runtime):
    lines = []
    for lane, row in sorted(runtime.items()):
        p95 = f", p95 {row['p95']:.1f} s" if row["p95"] is not None else ""
        repeat = f", {row['duplicate_runs']} input-identical repeats" if row["duplicate_runs"] else ""
        lines.append(f"- {lane}: median {row['median']:.1f} s{p95} (n={row['n']}){repeat}")
    return lines


def render(out):
    if not out["records"] and not out["problems"]:
        return "no receipts yet: nothing is measured. Run a lane, or import a native report."
    counts, rel, eff, done = out["counts"], out["reliability"], out["effectiveness"], out["completeness"]
    tests = counts["tests"]
    lines = [f"Runs: {counts['runs_executed']} executed, {counts['runs_cached']} cached, {counts['runs_failed']} failed, "
             f"{counts['runs_incomplete']} incomplete",
             f"Tests: {tests['passed']} passed, {tests['failed']} failed, {tests['error']} error, "
             f"{tests['skipped']} skipped, {counts['quarantined']} quarantined",
             f"Reliability: {len(rel['suspected'])} suspected of {rel['comparable_executions']} comparable executions, "
             f"{rel['first_attempt_failures']} first-attempt failures",
             f"Effectiveness: {eff['status']}; {len(eff['red_to_green'])} red-to-green test files",
             f"Last milestone: {done['last_milestone'] or 'none'}", *_runtime_lines(out["runtime"])]
    lines += [f"- mutation {m['base']}..{m['head']}: {m['killed']}/{m['mutants']} killed of {m['sampled']} sampled, "
              f"{m['eligible']} eligible, seed {m['seed']}, {m['survivors']} survivors ({m['status']}); sample of this "
              "scope, not the repo" for m in eff["mutation"]]
    lines += [f"- missing: {r['lane']}: {r['reason']}" for r in done["incomplete"]]
    if out["backlog"]:
        lines.append("Repair backlog:")
        lines += [f"- {b['item']} (owner: {b['owner']}, review: {b['next_review']})" for b in out["backlog"]]
    return "\n".join(lines)


def import_junit(root, path, lane):
    """Store a report some run already wrote; its run id. The same file imported twice is one run."""
    tests = receipts.parse_junit(path)
    executed = [t for t in tests if t["outcome"] != "skipped"]
    bad = any(t["outcome"] in ("failed", "error") for t in tests)
    status = "failed" if bad else "passed" if executed else "incomplete"
    record = {"kind": "lane", "lane": lane, "trigger": "import", "status": status, "tree": None, "seconds": None,
              "reason": None if executed else "empty selection: no test executed", "tests": tests}
    return receipts.write(root, record, source_digest=receipts.digest(pathlib.Path(path).read_bytes()))


def import_history(root, path):
    """Store each line of a worker-app runs.jsonl; (imported, skipped)."""
    imported, skipped = 0, 0
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        try:
            run = json.loads(line)
            outcomes = run["outcomes"]
            status = "failed" if outcomes["failed"] or outcomes["error"] else "passed"
            record = {"kind": "lane", "lane": run["kind"], "trigger": "import", "status": status, "tree": None,
                      "commit": run["sha"], "ended": run["at"], "seconds": run["wall"], "counts": outcomes, "tests":
                      [{"id": t, "outcome": "failed", "seconds": None} for t in run["failed"]]}
        except (ValueError, KeyError, TypeError):
            skipped += 1
            continue
        receipts.write(root, record, source_digest=receipts.digest(line))
        imported += 1
    return imported, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(description="Report on stored test receipts.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("show").add_argument("--json", action="store_true")
    junit = sub.add_parser("import-junit")
    junit.add_argument("file")
    junit.add_argument("--lane", required=True)
    sub.add_parser("import-history").add_argument("file")
    sub.add_parser("prune").add_argument("--keep-days", type=int, required=True)
    a = ap.parse_args(argv)
    if a.command == "import-junit":
        print(import_junit(a.repo, a.file, a.lane))
    elif a.command == "import-history":
        print("imported %d, skipped %d" % import_history(a.repo, a.file))
    elif a.command == "prune":
        print(f"removed {receipts.prune(a.repo, a.keep_days)}")
    else:
        out = summarize(*receipts.read_all(a.repo))
        print(json.dumps(out, indent=1) if a.json else render(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
