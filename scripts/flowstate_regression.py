"""Read a full-suite receipt and evaluate regression due status."""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / "scripts"))
from full_suite_receipt import read_receipt, utc_timestamp


def regression_status(path: Path, *, now: datetime, land_count: int, max_lands: int,
                      max_age_days: int, milestone_at: datetime | None = None) -> dict:
    """Evaluate one repository against caller-supplied thresholds and time."""
    if type(land_count) is not int or land_count < 0:
        raise ValueError("land count must be a nonnegative integer")
    if type(max_lands) is not int or type(max_age_days) is not int or min(max_lands, max_age_days) < 1:
        raise ValueError("land and age thresholds must be positive integers")
    if now.utcoffset() is None or (milestone_at is not None and milestone_at.utcoffset() is None):
        raise ValueError("current and milestone times must specify a UTC offset")
    receipt = read_receipt(path)
    if receipt is None:
        return dict(completed_at=None, result=None, lands_since=None, due=True, reasons=["missing_receipt"])

    lands_since = land_count - receipt.land_count
    if lands_since < 0:
        raise ValueError("current land count is below the receipt's land count")
    if now < receipt.completed_at:
        raise ValueError("current time is before the receipt's completion time")
    triggers = (
        ("failed", receipt.result == "fail"),
        ("milestone_completed", milestone_at is not None and receipt.completed_at < milestone_at <= now),
        ("land_count", lands_since >= max_lands),
        ("age", (now - receipt.completed_at).days >= max_age_days),
    )
    reasons = [reason for reason, active in triggers if active]
    return dict(completed_at=receipt.to_dict()["completed_at"], result=receipt.result,
                lands_since=lands_since, due=bool(reasons), reasons=reasons)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--now", type=utc_timestamp, required=True)
    parser.add_argument("--land-count", type=int, required=True)
    parser.add_argument("--max-lands", type=int, required=True)
    parser.add_argument("--max-age-days", type=int, required=True)
    parser.add_argument("--milestone-at", type=utc_timestamp)
    args = parser.parse_args()
    try:
        status = regression_status(args.receipt, now=args.now, land_count=args.land_count,
                                   max_lands=args.max_lands, max_age_days=args.max_age_days,
                                   milestone_at=args.milestone_at)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(status))


if __name__ == "__main__":
    main()
