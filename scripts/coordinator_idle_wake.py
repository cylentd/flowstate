"""Forward actionable idle-check rows to the Orchestrator webhook, or only log them."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

LEDGER_SCRIPTS = Path("skills/flowstate/scripts")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / LEDGER_SCRIPTS))
from flowstate_core.constants import EXIT_IDLE_WITH_WORK  # noqa: E402
from flowstate_core.ledger_io import ledger_path  # noqa: E402
from flowstate_core.store import Fail, read_user_config, store_dir  # noqa: E402

CONFIG_KEY = "coordinator_wake_url"
CONFIG_KEYS = ("orchestrator_wake_url", CONFIG_KEY)
LEDGER_TIMEOUT_SECONDS = 30  # Bound a local CLI invocation within the job interval.
POST_TIMEOUT_SECONDS = 10  # One attempt should finish promptly even when the relay is down.
WAKE_USER_AGENT = "flowstate-coordinator-wake/1"
# The wire fields come from flowstate_core.idle_check. Eligibility stays in that producer.
COMMON_FIELDS = {"kind": (str,), "scope": (str,), "session": (str,)}
ROW_FIELDS = {
    "idle": {"queued": (int,), "items": (list,)},
    "answer": {"id": (int,), "title": (str,), "answered_via": (str,), "minutes": (int,)},
    "delivered": {"attempt": (str,), "id": (str, int), "stage": (str,), "minutes": (int,)},
    "unsettled": {"successor": (str,), "minutes": (int,), "call": (str,)},
    "rotation": {"id": (str,), "minutes": (int,)},
    "stuck": {"thread": (str,), "minutes": (int,), "source": (str,), "ask": (str,)},
}
ITEM_FIELDS = {"id": (int,), "priority": (int,), "title": (str,)}
# Detect-only pilot bounds (flowstate #2183).
RETENTION_DAYS = 14  # Two weeks of pilot review. A row unseen this long is logged again.
MAX_SEEN_KEYS = 500  # Far above the rows one ledger produces in the retention window.
MAX_LOG_LINES = 2000  # One run line each 20 minutes is 72 a day, so about 14 days plus rows.
AGE_FIELD = "minutes"  # Changes on every run, so it is not part of an observation's identity.
OBSERVATION_LABEL = "ledger-observation (not a confirmed missed delivery)"


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON object key")
    return obj


def has_fields(obj, fields):
    return (type(obj) is dict and obj.keys() == fields.keys()
            and all(type(obj[key]) in kinds for key, kinds in fields.items()))


def valid_row(row):
    if type(row) is not dict or type(row.get("kind")) is not str:
        return False
    kind = row["kind"]
    if kind not in ROW_FIELDS or not has_fields(row, COMMON_FIELDS | ROW_FIELDS[kind]):
        return False
    if kind == "idle":
        return bool(row["items"]) and all(has_fields(item, ITEM_FIELDS) for item in row["items"])
    return True


def valid_output(raw):
    try:
        rows = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        return False
    return isinstance(rows, list) and bool(rows) and all(valid_row(row) for row in rows)


def configured_webhook(home):
    try:
        config = read_user_config(home)
        value = next((config.get(key) for key in CONFIG_KEYS if isinstance(config.get(key), str)), None)
        if not isinstance(value, str):
            return None
        url = urlsplit(value)
        if url.scheme in ("https", "http") and url.hostname:
            return value
    except (Fail, ValueError, RecursionError):
        return None
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post_rows(url, raw):
    request = Request(url, data=raw, headers={"Content-Type": "application/json",
                                              "User-Agent": WAKE_USER_AGENT}, method="POST")
    with build_opener(NoRedirect()).open(request, timeout=POST_TIMEOUT_SECONDS) as response:
        return response.status


def lookup(home):
    """Return (code, message, rows bytes). Rows are set only for valid actionable output."""
    cli = home / ".agents" / LEDGER_SCRIPTS / "flowstate.py"
    try:
        result = subprocess.run([sys.executable, "-X", "utf8", str(cli), "idle-check", "--json"],
                                capture_output=True, timeout=LEDGER_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return 1, "could not run idle-check", None
    if result.returncode == 0:
        return 0, "no actionable rows", None
    if result.returncode != EXIT_IDLE_WITH_WORK:
        return 1, f"idle-check exited {result.returncode}", None
    if not valid_output(result.stdout):
        return 1, "idle-check returned invalid rows", None
    return 0, "actionable rows", result.stdout


def run_check(home):
    code, message, raw = lookup(home)
    if raw is None:
        return code, message
    url = configured_webhook(home)
    if not url:
        return 1, f"actionable rows require a valid {CONFIG_KEY} in ~/.flowstate/config.json"
    try:
        status = post_rows(url, raw)
    except HTTPError as error:
        status = error.code
        error.close()
    except (OSError, ValueError, HTTPException):
        return 1, "Orchestrator webhook request failed"
    if HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
        return 0, "posted actionable rows"
    return 1, f"Orchestrator webhook returned HTTP {status}"


def utc_now():
    return datetime.now(timezone.utc)


def observation_key(row):
    identity = {name: value for name, value in row.items() if name != AGE_FIELD}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def load_seen(path, now):
    """Return (keys still inside retention, whether an unreadable state file was dropped)."""
    oldest = now - timedelta(days=RETENTION_DAYS)
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        return {key: at for key, at in stored.items() if datetime.fromisoformat(at) >= oldest}, False
    except FileNotFoundError:
        return {}, False
    except (ValueError, TypeError, AttributeError, RecursionError):
        return {}, True


def replace_text(path, text):
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


def append_bounded(log, lines):
    try:
        kept = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        kept = []
    replace_text(log, "".join(line + "\n" for line in (kept + lines)[-MAX_LOG_LINES:]))


def new_observations(rows, seen, stamp):
    """Mark every row as seen now and return a log line for each one not seen before."""
    lines = []
    for row in rows:
        key = observation_key(row)
        if key not in seen:
            lines.append(f"{stamp} {OBSERVATION_LABEL}: {json.dumps(row, sort_keys=True)}")
        seen[key] = stamp
    return lines


def ledger_present():
    """idle-check reads a missing ledger as empty, which would pass for zero observations."""
    try:
        return ledger_path(store_dir()).is_file()
    except (Fail, OSError):
        return False


def observe(home, log):
    """Log each new idle-check row once. Never reads the webhook setting or sends anything."""
    now = utc_now()
    stamp = now.isoformat(timespec="seconds")
    if ledger_present():
        code, message, raw = lookup(home)
    else:
        code, message, raw = 1, "ledger file not found", None
    if code:
        append_bounded(log, [f"{stamp} lookup-unavailable: {message}"])
        return code, f"lookup unavailable: {message}"
    state = log.with_suffix(".seen.json")
    seen, reset = load_seen(state, now)
    rows = json.loads(raw) if raw else []
    fresh = new_observations(rows, seen, stamp)
    summary = f"observations={len(rows)} new={len(fresh)}" if rows else "observations=0 (not a clearance)"
    notes = [f"{stamp} state-reset: unreadable {state.name}"] if reset else []
    # Log before saving state: a failed save repeats a line, never loses one.
    append_bounded(log, notes + fresh + [f"{stamp} run: {summary}"])
    newest = sorted(seen.items(), key=lambda item: item[1])[-MAX_SEEN_KEYS:]
    replace_text(state, json.dumps(dict(newest)))
    return 0, summary


def report(code, message):
    print(message, file=sys.stderr if code else sys.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, help="append the run status to this file")
    parser.add_argument("--detect-only", action="store_true",
                        help="log new rows to --log and send nothing")
    args = parser.parse_args(argv)
    if args.detect_only and not args.log:
        parser.error("--detect-only requires --log")
    if not args.detect_only:
        code, message = run_check(Path.home())
        report(code, message)
    try:
        if args.log:
            args.log.parent.mkdir(parents=True, exist_ok=True)
        if args.detect_only:
            code, message = observe(Path.home(), args.log)
            report(code, message)
        elif args.log:
            with args.log.open("a", encoding="utf-8") as handle:
                handle.write(message + "\n")
    except OSError:
        print("could not write the Orchestrator wake job log", file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
