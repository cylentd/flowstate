"""Record an incident in the source ledger before handing off or reporting it.

The emitter allocates and retains one UUID per occurrence. Replaying a previously
recorded payload is a no-op, including after a newer update. Keep the same UUID
when evidence, impact, or mitigation changes. Omit event_at for immediate capture;
for delayed capture supply the original UTC event time. Reported source and worker
provenance are kept separately from the running checkout observed by this process.
"""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import git_metadata, ledger_io
from .conductor_registry import ORCHESTRATOR, Fail, is_stale, t3_tokens
from .constants import EXIT_INVALID_ITEM
from .remote_attempt import OBJECT_ID
from .store import project_identity, store_dir

COMMANDS = ("incident-record", "incident-export")
UNKNOWN = "unknown"
REVIEW_HOURS = 24  # EA review window for new incidents and updates.
GIT_TIMEOUT_SECONDS = 5  # A local checkout probe must not indefinitely delay recording.
DETAILS = ("affected_ids", "evidence", "impact", "mitigation", "owning_issue")
REPORTED = ("source_provenance", "worker_provenance")
INPUT = {"incident_id", "project", "event_at", *DETAILS, *REPORTED}
CANONICAL_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
ZONED_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
TIMESTAMP_ERROR = "incident timestamp must be ISO 8601 with a timezone"


def instant(value):
    if not isinstance(value, str) or not ZONED_TIMESTAMP.fullmatch(value):
        raise Fail(TIMESTAMP_ERROR, EXIT_INVALID_ITEM)
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc)
    except (ValueError, OverflowError) as err:
        raise Fail(TIMESTAMP_ERROR, EXIT_INVALID_ITEM) from err


def utc(stamp):
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def read_report(raw):
    if not isinstance(raw, dict) or raw.keys() - INPUT:
        raise Fail("incident report must be a JSON object with supported fields", EXIT_INVALID_ITEM)
    incident_id = raw.get("incident_id")
    if not isinstance(incident_id, str) or not CANONICAL_UUID.fullmatch(incident_id):
        raise Fail("incident_id must be a lowercase hyphenated UUID allocated once per occurrence", EXIT_INVALID_ITEM)
    for key in ("project", "evidence", "impact", "mitigation"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise Fail(f"{key} must be nonempty text", EXIT_INVALID_ITEM)
    if type(raw.get("owning_issue")) is not int or raw["owning_issue"] <= 0:
        raise Fail("owning_issue must be a positive issue number", EXIT_INVALID_ITEM)
    affected = raw.get("affected_ids")
    if not isinstance(affected, list) or any(not (type(v) is int or isinstance(v, str) and v.strip())
                                             for v in affected):
        raise Fail("affected_ids must be a list of integers or nonempty strings", EXIT_INVALID_ITEM)
    for key in REPORTED:
        if key in raw and not isinstance(raw[key], dict):
            raise Fail(f"{key} must be a JSON object", EXIT_INVALID_ITEM)
    return raw


def running_checkout(script):
    """Probe the worktree containing the actual executable, independent of cwd and Git overrides."""
    result = {"sha": UNKNOWN, "dirty": UNKNOWN}
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        source = Path(script).resolve(strict=True)
        tree = git_metadata.discover_tree(source.parent)
    except (OSError, RuntimeError, ValueError):
        return result

    def git(*args):
        try:
            done = subprocess.run(["git", "--no-optional-locks", "--literal-pathspecs", "-C", str(tree), *args],
                                  env=env, capture_output=True, timeout=GIT_TIMEOUT_SECONDS,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout if done.returncode == 0 else None

    if git("ls-files", "--error-unmatch", "--", source.relative_to(tree).as_posix()) is None:
        return result
    head = git("rev-parse", "--verify", "HEAD^{commit}")
    status = git("status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=none")
    if not head or head != git("rev-parse", "--verify", "HEAD^{commit}"):
        return result
    sha = head.decode("ascii", errors="replace").strip()
    return {"sha": sha if OBJECT_ID.fullmatch(sha) else UNKNOWN,
            "dirty": bool(status) if status is not None else UNKNOWN}


def owner_at(data, project, event):
    candidates = []
    active = data.get("coordinators") or {}
    settled = data.get("settled") or {}
    for token, entry in {**settled, **active}.items():
        if entry.get("project_binding") != project:
            continue
        if token not in active and not (entry.get("role") == ORCHESTRATOR or entry.get("coordinator_successor")):
            continue
        try:
            registered = instant(entry.get("registered"))
            if registered > event or (token not in active and event >= instant(entry.get("settled"))):
                continue
            seen = instant(entry.get("seen"))
        except Fail:
            continue
        # A later heartbeat does not prove the registration was fresh at an earlier event.
        if not is_stale(seen if seen <= event else registered, event):
            session = entry.get("session") or token
            label = " ".join(word for word in session.split() if word not in t3_tokens(session))
            candidates.append({"name": entry.get("name") or label or token, "session": session})
    return candidates[0] if len(candidates) == 1 else {"name": UNKNOWN, "session": UNKNOWN}


def reconcile(data, report, reported_event, observed, runtime):
    incident_id = report["incident_id"]
    rows = data.setdefault("incidents", {})
    previous = rows.get(incident_id)
    event = reported_event if reported_event is not None else (instant(previous["event_at"]) if previous else observed)
    if event > observed:
        raise Fail("incident event_at is after observation time", EXIT_INVALID_ITEM)
    identity = {"incident_id": incident_id, "project": report["project"], "event_at": utc(event)}
    if previous and any(previous[key] != value for key, value in identity.items()):
        raise Fail("incident ID already belongs to a different project or event time", EXIT_INVALID_ITEM)

    submitted = {key: report[key] for key in (*DETAILS, *REPORTED) if key in report}
    history = previous["history"] if previous else []
    if previous:
        prior = {key: previous[key] for key in (*DETAILS, *REPORTED, "observed_at", "observation_provenance")}
        if any(all(version[key] == value for key, value in submitted.items()) for version in (*history, prior)):
            return previous, False
        history = [*history, prior]
    retained = {key: previous[key] if previous else {} for key in REPORTED}
    row = {**identity, **retained, **submitted, "observed_at": utc(observed), "observation_provenance": runtime,
           "event_runtime": previous["event_runtime"] if previous else (
               runtime if event == observed else {"sha": UNKNOWN, "dirty": UNKNOWN}),
           "orchestrator": previous["orchestrator"] if previous else owner_at(data, report["project"], event),
           "history": history}
    rows[incident_id] = row
    return row, True


def capture(directory, report, *, observed_at, runtime):
    report = read_report(report)
    reported_event = instant(report["event_at"]) if "event_at" in report else None
    path = ledger_io.ledger_path(directory)
    with ledger_io.locked(directory):
        data = ledger_io.load(path)
        row, changed = reconcile(data, report, reported_event, observed_at, runtime)
        if changed:
            ledger_io.save(data, path, expire_attempts=False)
    return row


def export(data, since):
    """Share an allowlisted review index. Arbitrary prose can contain unlabelled secrets."""
    recent = []
    for row in (data.get("incidents") or {}).values():
        activity = max(instant(row["event_at"]), *(instant(v["observed_at"]) for v in [*row["history"], row]))
        if activity >= since:
            recent.append((activity, row["incident_id"], row))
    return [
        {**{key: row[key] for key in ("incident_id", "event_at", "observed_at", "owning_issue")},
         "affected_item_ids": [value for value in row["affected_ids"] if type(value) is int],
         "affected_count": len(row["affected_ids"]), "updates": len(row["history"])}
        for _, _, row in sorted(recent, reverse=True)
    ]


def register(sub, script):
    def record(args):
        try:
            report = json.loads(args.report.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            raise Fail("cannot read incident report JSON", EXIT_INVALID_ITEM) from err
        if isinstance(report, dict) and "project" not in report:
            report["project"] = project_identity()
        observed = datetime.now(timezone.utc)
        row = capture(store_dir(create=True), report, observed_at=observed, runtime=running_checkout(script))
        print(json.dumps({"incident_id": row["incident_id"]}))

    def review(args):
        since = (instant(args.since) if args.since is not None
                 else datetime.now(timezone.utc) - timedelta(hours=REVIEW_HOURS))
        path = ledger_io.ledger_path(store_dir())
        print(json.dumps(export(ledger_io.load(path), since)))

    recorder = sub.add_parser(COMMANDS[0], help="record or reconcile an incident in the source ledger",
                              description="Keep one UUID per occurrence. Submit before handoff. "
                                          "Project defaults to this repository's canonical Git common directory.")
    recorder.add_argument("report", type=Path, help="JSON file with incident_id, affected_ids, evidence, impact, "
                          "mitigation and numeric owning_issue. Optional project, event_at (zoned ISO 8601), "
                          "source_provenance and worker_provenance (objects).")
    recorder.set_defaults(func=record)
    reviewer = sub.add_parser(COMMANDS[1], help="print the EA's redacted incident index")
    reviewer.add_argument("--since", help="inclusive zoned ISO 8601 cutoff for events or updates (default 24 hours)")
    reviewer.set_defaults(func=review)
