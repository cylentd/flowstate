"""Summarise the land-gate log: per-check failure rate, then the repos failing most.

Usage: gate_report.py [--days 30]
Computes only; it makes no judgement. A missing log prints one line, exit 0.
"""
import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gate_log import TIME_FORMAT, log_path  # noqa: E402

DEFAULT_DAYS = 30  # one month of land runs
TOP_REPOS = 5  # Owner's brief: the 5 repos with most failures
PERCENT = 100


def read_entries(path, cutoff):
    entries = []
    with open(path, "rb") as fh:
        for raw in fh:
            try:
                entry = json.loads(raw.decode("utf-8"))
                when = datetime.strptime(entry["time"], TIME_FORMAT).replace(tzinfo=timezone.utc)
                entry["checks"]  # noqa: B018 - shape check
            except (ValueError, KeyError, TypeError):
                continue
            if when >= cutoff:
                entries.append(entry)
    return entries


def summarise(entries):
    runs, fails, repo_fails = Counter(), Counter(), Counter()
    for entry in entries:
        for check in entry["checks"]:
            runs[check["name"]] += 1
            if check["code"]:
                fails[check["name"]] += 1
                repo_fails[entry.get("repo", "?")] += 1
    return runs, fails, repo_fails


def main(argv=None):
    ap = argparse.ArgumentParser(description="Summarise the land-gate log.")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS)
    args = ap.parse_args(argv)
    path = log_path()
    if not os.path.exists(path):
        print(f"no gate log at {path}")
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    runs, fails, repo_fails = summarise(read_entries(path, cutoff))
    print(f"check runs failures rate (last {args.days} days)")
    for name in sorted(runs):
        rate = round(PERCENT * fails[name] / runs[name])
        print(f"{name} {runs[name]} {fails[name]} {rate}%")
    print("repo failures")
    ranked = sorted(repo_fails.items(), key=lambda kv: (-kv[1], kv[0]))
    for repo, count in ranked[:TOP_REPOS]:
        print(f"{repo} {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
