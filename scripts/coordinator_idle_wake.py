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
from coordinator_idle_wake_plan import (ARRIVED, MAX_SENDS, RESEND, UNREADABLE, WOKEN_SUFFIX,  # noqa: E402
                                        checkpoint_id, has_incident, keep_woken, load_woken, pending_claim,
                                        plan_wakes, recheck, send_count, send_hold, wake_lock, wake_message)
from flowstate_core.constants import EXIT_IDLE_WITH_WORK  # noqa: E402
from flowstate_core.coordinator_handoffs import idle_since, read_thread, send_handoff  # noqa: E402
from flowstate_core.idle_check import actionable_rows, quiet_leads  # noqa: E402
from flowstate_core.ledger_io import ledger_path, load as load_ledger  # noqa: E402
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
    "quiet": {"queued": (int,), "items": (list,), "id": (int,)},
    "answer": {"id": (int,), "title": (str,), "answered_via": (str,), "minutes": (int,)},
    "delivered": {"attempt": (str,), "id": (str, int), "stage": (str,), "minutes": (int,)},
    "unsettled": {"successor": (str,), "minutes": (int,), "call": (str,)},
    "rotation": {"id": (str,), "minutes": (int,)},
    "rotation-progress": {"id": (str,), "minutes": (int,), "phase": (str,)},
    "orchestrator-rotation": {"id": (str,), "minutes": (int,)},
    "stuck": {"thread": (str,), "minutes": (int,), "source": (str,), "ask": (str,)},
}
ITEM_FIELDS = {"id": (int,), "priority": (int,), "title": (str,)}
# Detect-only pilot bounds (flowstate #2183).
RETENTION_DAYS = 14  # Two weeks of pilot review. A row unseen this long is logged again.
MAX_SEEN_KEYS = 500  # Far above the rows one ledger produces in the retention window.
# Messages searched for a delivery id. A retry runs 20 minutes on, so this is many turns of margin.
READBACK_MESSAGES = 200
MAX_LOG_LINES = 2000  # One run line each 20 minutes is 72 a day, so about 14 days plus rows.
AGE_FIELD = "minutes"  # Changes on every run, so it is not part of an observation's identity.
OBSERVATION_LABEL = "ledger-observation (not a confirmed missed delivery)"
WAKE_LABEL = "wake-sent"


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
    if kind in ("idle", "quiet"):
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
    with part.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())  # A wake claim must be on disk before its send.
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


def send_wake(thread_id, text):
    try:
        return send_handoff(thread_id, text)
    except Fail as error:  # Raised while looking up the T3 CLI, so nothing was sent.
        return "unavailable", str(error)


def ledger_snapshot(now):
    """Read the ledger once, so routing sees exactly what the stall check saw."""
    if not ledger_present():
        raise ValueError("ledger file not found")
    data = load_ledger(ledger_path(store_dir()))
    rows = actionable_rows(data, now) + quiet_leads(data, now, idle_since)
    if not all(valid_row(row) for row in rows):
        raise ValueError("idle-check returned invalid rows")
    return data, rows


def save_woken(path, woken):
    replace_text(path, json.dumps(woken))


def read_recipient(thread_id):
    try:
        return read_thread(thread_id, READBACK_MESSAGES)
    except Fail:  # Raised while looking up the T3 CLI.
        return None


def settle_claims(woken, role, recipient, group, stamp):
    """Confirm or hold each unconfirmed claim. Returns (stalls to send, log notes, failed)."""
    due, notes, failed = {}, [], 0
    for key, items in group.items():
        outcome = recheck(woken[key], key, recipient, read_recipient) if key in woken else RESEND
        if outcome == RESEND and send_count(woken.get(key), recipient) >= MAX_SENDS:
            failed = 1
            checkpoint = checkpoint_id(items) or key
            notes.append(f"{stamp} wake-exhausted: {role} {recipient}: {checkpoint}")
        elif outcome == RESEND:
            due[key] = items
        elif outcome == ARRIVED:
            woken[key] = stamp
        else:
            failed |= outcome == UNREADABLE
            notes.append(f"{stamp} wake-unconfirmed: {role} {recipient}: earlier recipient {outcome}")
    return due, notes, failed


def send_claimed(state, woken, role, recipient, due, stamp):
    """Persist the attempt before sending. A CLI lookup failure uses no send budget."""
    previous = {key: woken.get(key) for key in due}
    woken.update({key: pending_claim(recipient, stamp, previous[key], items) for key, items in due.items()})
    save_woken(state, woken)
    status, detail = send_wake(recipient.removeprefix("t3:"), wake_message(role, due))
    if status == "sent":
        woken.update(dict.fromkeys(due, stamp))
        save_woken(state, woken)
        rows = sum(len(items) for items in due.values())
        return status, f"{stamp} {WAKE_LABEL}: {role} {recipient} rows={rows}"
    if status in {"pending", "unavailable"}:
        for key, items in due.items():
            # Both statuses mean nothing was launched, so an incident keeps only its earlier sends.
            unsent = status == "unavailable" or (has_incident(items) and not checkpoint_id(items))
            if unsent and previous[key]:
                woken[key] = previous[key]
            elif unsent or "sends" not in woken[key]:
                del woken[key]
        save_woken(state, woken)
    label = "wake-uncertain" if status == "uncertain" else "wake-failed"
    return status, f"{stamp} {label}: {role} {recipient}: {detail}"


def dispatch_wakes(state, woken, pending, stamp):
    """Send every stall that has no confirmed or possibly delivered wake."""
    notes, sent, failed = [], 0, 0
    for (role, recipient), group in sorted(pending.items()):
        due, held, unreadable = settle_claims(woken, role, recipient, group, stamp)
        notes += held
        failed |= unreadable
        save_woken(state, woken)
        if not due:
            continue
        if hold := send_hold(recipient, read_recipient):  # No claim is written, so a later run sends it.
            notes.append(f"{stamp} wake-held: {role} {recipient}: {hold}")
            failed |= hold == UNREADABLE
            continue
        status, note = send_claimed(state, woken, role, recipient, due, stamp)
        notes.append(note)
        sent += status == "sent"
        failed |= status != "sent"
    return notes, sent, failed


def wake_stalled(log):
    now = utc_now()
    stamp = now.isoformat(timespec="seconds")
    state = log.with_suffix(WOKEN_SUFFIX)
    try:
        woken = load_woken(state, unique_object)
    except (OSError, ValueError, RecursionError) as error:
        message = f"woken-state-unreadable: {state.name} ({type(error).__name__}), nothing sent"
        append_bounded(log, [f"{stamp} {message}"])
        return 1, message
    try:
        data, rows = ledger_snapshot(now)
        active, pending = plan_wakes(data, rows, woken, now)
    except (Fail, OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        append_bounded(log, [f"{stamp} lookup-unavailable: {error}"])
        return 1, f"lookup unavailable: {error}"
    woken = keep_woken(woken, active, now, RETENTION_DAYS, MAX_SEEN_KEYS)
    save_woken(state, woken)
    notes, sent, failed = dispatch_wakes(state, woken, pending, stamp)
    summary = f"observations={len(rows)} woken={sent}"
    append_bounded(log, notes + [f"{stamp} run: {summary}"])
    return failed, summary


def wake_owners(log):
    """Notify the project Orchestrator of stalls and new incidents, or the EA if the Orchestrator is stale."""
    with wake_lock(log) as owned:
        return wake_stalled(log) if owned else (0, "wake already running")


def report(code, message):
    print(message, file=sys.stderr if code else sys.stdout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, help="append the run status to this file")
    parser.add_argument("--detect-only", action="store_true",
                        help="log new rows to --log and send nothing")
    parser.add_argument("--wake", action="store_true",
                        help="notify the owning Orchestrator or EA of stalls, quiet items and delivered attempts")
    args = parser.parse_args(argv)
    if args.detect_only and args.wake:
        parser.error("--wake and --detect-only cannot be combined")
    if (args.detect_only or args.wake) and not args.log:
        parser.error("--detect-only and --wake require --log")
    if not args.detect_only and not args.wake:
        code, message = run_check(Path.home())
        report(code, message)
    try:
        if args.log:
            args.log.parent.mkdir(parents=True, exist_ok=True)
        if args.detect_only:
            code, message = observe(Path.home(), args.log)
            report(code, message)
        elif args.wake:
            code, message = wake_owners(args.log)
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
