#!/usr/bin/env python3
"""Count reviewer FAIL verdicts and file the top repeating category."""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from flowstate_core.constants import REVIEW_ROLLUP_DAYS
from flowstate_core.review_rollup import filing_args, summarise

LEDGER = Path(__file__).resolve().with_name("flowstate.py")


def positive_days(value):
    days = int(value)
    if days <= 0:
        raise argparse.ArgumentTypeError("days must be positive")
    return days


def text_report(result):
    counts = ", ".join(f"{category}: {count}" for category, count in result["counts"].items()) or "none"
    qualifying = ", ".join(result["qualifying"]) or "none"
    item = result["ledger_item"]
    status = result["ledger_status"]
    filing = f"Ledger item {status}: #{item}" if status else "No ledger item filed."
    return f"Reviewer FAILs over {result['days']} days: {counts}\nRepeating categories: {qualifying}\n{filing}"


def file_top(result, examples):
    for category in result["qualifying"]:
        args = filing_args(category, result["counts"][category], result["days"], examples[category])
        done = subprocess.run([sys.executable, str(LEDGER), *args], capture_output=True, encoding="utf-8")
        done.check_returncode()
        item = json.loads(done.stdout)
        filed = item["status"] == "filed"
        if filed or result["ledger_item"] is None:
            result["ledger_item"] = item["id"]
            result["ledger_status"] = item["status"]
        if filed:
            break


def append_log(path, now, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"time": now.isoformat(), **result}, ensure_ascii=False) + "\n")


def main(argv=None, *, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=positive_days, default=REVIEW_ROLLUP_DAYS)
    parser.add_argument("--dry-run", action="store_true", help="report without writing to the ledger or log")
    parser.add_argument("--json", action="store_true", help="report as JSON")
    parser.add_argument("--log", type=Path, help="append a JSON record for the scheduled job")
    args = parser.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    try:
        result, examples = summarise(now, args.days)
        if not args.dry_run and result["qualifying"]:
            file_top(result, examples)
        if not args.dry_run and args.log is not None:
            append_log(args.log, now, result)
    except subprocess.CalledProcessError as exc:
        print(f"review-rollup: {exc.stderr.strip() or 'ledger add failed'}", file=sys.stderr)
        return exc.returncode
    except (OSError, OverflowError, ValueError) as exc:
        print(f"review-rollup: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result) if args.json else text_report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
