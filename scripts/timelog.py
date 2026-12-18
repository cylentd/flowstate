#!/usr/bin/env python3
"""git timelog: branch age or elapsed run time from the land log.

    python timelog.py [--runs] [--kind K] [--repo R] [--last N] [--log PATH]

One row per (repo, kind): n, median minutes, p25-p75 over the last N lands of that group
(default 10). A group under MIN_N lands prints "no data yet" instead of numbers, because a
median of three branches is a guess that looks like a measurement.
With --runs, group by repo and lane. Report elapsed seconds (median and inclusive
p90), failures, kills, and the stage with the highest median on successful runs.
With --runs --kind, failures and kills without a known kind remain in the totals.
Log: ${AGENT_TIMELOG:-~/.agent-timelog/lands.jsonl}, one JSON object per line.
"""
import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import statistics
import sys
import time

MIN_N = 5
DEFAULT_LAST = 10
P90_CUTS = 10  # The ninth decile is the 90th percentile.
REQUIRED = ("landed", "repo", "kind", "minutes")
RUN_SECONDS = "run_s"
RESULT = "result"
LANDED = "landed"
FAILED = "failed"
KILLED = "killed"
ORPHAN_SUITE_GLOB = "land-*.run.suite-*"
DEFAULT_ORPHAN_AGE_S = 3600


def default_log():
    return os.environ.get("AGENT_TIMELOG") or os.path.join(
        os.path.expanduser("~"), ".agent-timelog", "lands.jsonl")


def sweep_orphaned_suite_files(directory=None, *, max_age_s=DEFAULT_ORPHAN_AGE_S, now=None):
    """Remove stale orphaned land-*.run.suite-* temp files older than max_age_s."""
    target = Path(default_log()).parent if directory is None else Path(directory)
    if not target.is_dir():
        return []
    cutoff = (time.time() if now is None else now) - max_age_s
    removed = []
    for entry in target.glob(ORPHAN_SUITE_GLOB):
        with suppress(OSError):
            if entry.is_symlink() or not entry.is_file():
                continue
            if entry.stat().st_mtime <= cutoff:
                entry.unlink(missing_ok=True)
                removed.append(entry)
    return removed


def branch_row(row):
    return all(key in row for key in REQUIRED) and isinstance(row["minutes"], (int, float))


def timed_row(row):
    duration = row.get(RUN_SECONDS)
    return (type(duration) is int and duration >= 0 and isinstance(row.get("repo"), str)
            and row.get(RESULT, LANDED) in (LANDED, FAILED, KILLED))


def load(path):
    """Return (rows, skipped): every readable land, and how many lines were not."""
    rows, skipped = [], 0
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                ok = isinstance(r, dict) and (branch_row(r) or timed_row(r))
            except ValueError:
                ok = False
            if ok:
                rows.append(r)
            else:
                skipped += 1
    return rows, skipped


def summarize(rows, kind, repo, last):
    """One dict per (repo, kind), sorted by name. Stats use that group's newest `last` rows."""
    groups = {}
    for r in rows:
        if not branch_row(r) or (kind and r["kind"] != kind) or (repo and r["repo"] != repo):
            continue
        groups.setdefault((r["repo"], r["kind"]), []).append(r)
    out = []
    for (g_repo, g_kind), members in sorted(groups.items()):
        members.sort(key=lambda r: r["landed"])
        mins = [float(r["minutes"]) for r in members[-last:]]
        g = {"repo": g_repo, "kind": g_kind, "n": len(mins),
             "median": None, "p25": None, "p75": None}
        if len(mins) >= MIN_N:
            q = statistics.quantiles(mins, n=4, method="inclusive")
            g.update(median=statistics.median(mins), p25=q[0], p75=q[2])
        out.append(g)
    return out


def render(groups):
    table = [("repo", "kind", "n", "median min", "p25-p75")]
    for g in groups:
        if g["median"] is None:
            table.append((g["repo"], g["kind"], str(g["n"]), f"no data yet (n={g['n']})", ""))
        else:
            table.append((g["repo"], g["kind"], str(g["n"]), f"{g['median']:.1f}",
                          f"{g['p25']:.1f}-{g['p75']:.1f}"))
    return render_table(table)


def render_table(table):
    widths = [max(map(len, column)) for column in zip(*table)]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in table)


def slowest_stage(landed):
    stages = {}
    for row in landed:
        durations = row.get("stages")
        if not isinstance(durations, dict):
            continue
        for name, value in durations.items():
            if type(value) in (int, float) and value >= 0:
                stages.setdefault(name, []).append(value)
    medians = [(statistics.median(values), name) for name, values in stages.items()]
    if not medians:
        return "-"
    seconds, name = max(medians)
    return f"{name} ({seconds:.1f}s)"


def runtime_cells(members, last):
    recent = sorted(members, key=lambda row: row.get(LANDED) or row.get("finished", ""))[-last:]
    landed = [row for row in recent if row.get(RESULT, LANDED) == LANDED]
    seconds = [row[RUN_SECONDS] for row in landed]
    median = statistics.median(seconds) if seconds else None
    p90 = statistics.quantiles(seconds, n=P90_CUTS, method="inclusive")[-1] if len(seconds) > 1 else median
    outcomes = [row.get(RESULT) for row in recent]
    return (str(len(landed)), f"{median:.1f}" if median is not None else "-",
            f"{p90:.1f}" if p90 is not None else "-", str(outcomes.count(FAILED)),
            str(outcomes.count(KILLED)), slowest_stage(landed))


def render_runs(rows, kind, repo, last):
    groups = {}
    for row in rows:
        if not timed_row(row) or (repo and row["repo"] != repo):
            continue
        unknown_outcome_kind = row.get("kind") is None and row.get(RESULT) in (FAILED, KILLED)
        if kind and row.get("kind") != kind and not unknown_outcome_kind:
            continue
        lane = row.get("lane")
        groups.setdefault((row["repo"], lane if isinstance(lane, str) and lane else "-"), []).append(row)
    if not groups:
        return "no timed land runs match."
    table = [("repo", "lane", "landed", "median s", "p90 s", "failed", "killed", "slowest stage")]
    table.extend((*group, *runtime_cells(members, last)) for group, members in sorted(groups.items()))
    return render_table(table)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Time-to-land stats per repo and kind.")
    ap.add_argument("--kind", help="filter by kind (e.g. code, docs, tests); --runs keeps unknown-kind failures and kills")
    ap.add_argument("--repo", help="only this repo")
    ap.add_argument("--runs", action="store_true", help="show elapsed run times per repo and lane")
    ap.add_argument("--last", type=int, default=DEFAULT_LAST, metavar="N",
                    help=f"use the N most recent lands per group (default {DEFAULT_LAST})")
    ap.add_argument("--log", default=None, help="log file (default: $AGENT_TIMELOG or ~/.agent-timelog/lands.jsonl)")
    args = ap.parse_args(argv)
    path = args.log or default_log()
    sweep_orphaned_suite_files(Path(path).parent)
    if not os.path.isfile(path):
        print(f"no land log at {path} yet. `git land` writes it.")
        return 0
    rows, skipped = load(path)
    if skipped:
        print(f"timelog: {skipped} unreadable line(s) skipped.", file=sys.stderr)
    last = max(args.last, 1)
    if args.runs:
        print(render_runs(rows, args.kind, args.repo, last))
    else:
        groups = summarize(rows, args.kind, args.repo, last)
        print(render(groups) if groups else "no lands match.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
