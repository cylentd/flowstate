"""Record a completed full-suite run."""

import argparse
import errno
import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

RESULTS = ("pass", "fail")
# Allow up to one second of waits for overlapping Windows file handles to close.
WINDOWS_SHARING_RETRIES = 20
WINDOWS_SHARING_DELAY = 0.05
ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32


def _retry_windows_sharing(operation, *args):
    if os.name != "nt":
        return operation(*args)
    for retries_left in reversed(range(WINDOWS_SHARING_RETRIES + 1)):
        try:
            return operation(*args)
        except PermissionError as error:
            winerror = getattr(error, "winerror", None)
            # CRT file opens can report sharing conflicts as EACCES without a Win32 code.
            sharing_error = (
                error.errno == errno.EACCES if winerror is None
                else winerror in (ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION)
            )
            if not retries_left or not sharing_error:
                raise
            time.sleep(WINDOWS_SHARING_DELAY)


def utc_timestamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("timestamp must specify a UTC offset")
    return stamp.astimezone(timezone.utc)


@dataclass(frozen=True)
class Receipt:
    completed_at: datetime
    result: str
    land_count: int

    def __post_init__(self):
        if self.completed_at.utcoffset() is None:
            raise ValueError("completion time must specify a UTC offset")
        if self.result not in RESULTS:
            raise ValueError("result must be pass or fail")
        if type(self.land_count) is not int or self.land_count < 0:
            raise ValueError("land count must be a nonnegative integer")

    def to_dict(self) -> dict:
        stamp = self.completed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return dict(completed_at=stamp, result=self.result, land_count=self.land_count)


def read_receipt(path: Path) -> Receipt | None:
    try:
        payload = _retry_windows_sharing(path.read_bytes)
    except FileNotFoundError:
        return None
    try:
        data = json.loads(payload)
        return Receipt(utc_timestamp(data["completed_at"]), data["result"], data["land_count"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"invalid full-suite receipt at {path}: {error}") from error


def _replace_receipt(path: Path, receipt: Receipt) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(receipt.to_dict()) + "\n", encoding="utf-8")
        _retry_windows_sharing(temporary.replace, path)
    finally:
        temporary.unlink(missing_ok=True)


def record_receipt(path: Path, receipt: Receipt) -> bool:
    """Publish a newer run and return whether it replaced the stored receipt."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file so all publishers lock the same file, even after a crash.
    with path.with_name(path.name + ".lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(lock, fcntl.LOCK_EX)
        previous = read_receipt(path)
        if previous is not None and receipt.completed_at <= previous.completed_at:
            if receipt.completed_at == previous.completed_at and receipt != previous:
                raise ValueError("conflicting receipts for the same completion time")
            return False
        _replace_receipt(path, receipt)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--completed-at", type=utc_timestamp, required=True)
    parser.add_argument("--result", choices=RESULTS, required=True)
    parser.add_argument("--land-count", type=int, required=True)
    args = parser.parse_args()
    try:
        written = record_receipt(args.receipt, Receipt(args.completed_at, args.result, args.land_count))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("Full-suite receipt recorded." if written else "Full-suite receipt already up to date.")


if __name__ == "__main__":
    main()
