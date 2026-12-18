"""Pure landing queue ticket and attempt rules."""
import re
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


MAX_ATTEMPTS = 3  # Initial push and two retries after losing a push race.
TICKET_VERSION = 1
# Canonical routing IDs. Provider aliases must be resolved before ticket creation.
PROVIDERS = ("claude", "codex")
VERDICTS = ("pass", "fail")
OBJECT_ID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
TICKET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
DIGEST = re.compile(r"[0-9a-f]{64}")
# Enqueue copies scope and attempt IDs from ledger receipts; the runner never writes them.
TICKET_FIELDS = {
    "version", "ticket_id", "created_at", "lead", "head", "base", "patch_id", "diff_sha256", "scope",
    "builder_attempt", "review_attempt", "builder_provider", "verdict",
}
# owner_yes names an answered ledger ask. Without it the runner never passes -Yes.
OPTIONAL_TICKET_FIELDS = {"owner_yes"}
VERDICT_FIELDS = {"verdict", "provider", "patch_id", "by"}


class AttemptResult(str, Enum):
    LANDED = "landed"
    LOST_PUSH_RACE = "lost_push_race"
    PUSH_RACE_EXHAUSTED = "push_race_exhausted"
    CONFLICT = "conflict"
    CHANGED_BYTES = "changed_bytes"
    GATE_FAILURE = "gate_failure"
    MISSING_VERDICT = "missing_verdict"
    INVALID_VERDICT = "invalid_verdict"
    OUTCOME_UNKNOWN = "outcome_unknown"  # Land ran or may have run and did not report success.


class Status(str, Enum):
    READY = "ready"
    RETRY = "retry"
    LANDED = "landed"
    BOUNCED = "bounced"


@dataclass(frozen=True)
class AttemptState:
    attempts: int = 0
    status: Status = Status.READY
    result: AttemptResult | None = None


def _fields(record, expected, label, optional=frozenset()):
    if not isinstance(record, dict):
        raise ValueError(f"{label} must be an object")
    missing = expected - record.keys()
    if missing:
        raise ValueError(f"{label} is missing {', '.join(sorted(missing))}")
    if record.keys() - expected - optional:
        raise ValueError(f"{label} contains unknown fields")


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def _timestamp(value):
    if _matches(UTC_TIMESTAMP, value):
        try:
            return datetime.fromisoformat(value.removesuffix("Z") + "+00:00")
        except ValueError as exc:
            raise ValueError("created_at must be a valid UTC timestamp") from exc
    raise ValueError("created_at must be a valid UTC timestamp")


def _validate_verdict(verdict):
    _fields(verdict, VERDICT_FIELDS, "verdict")
    if verdict["verdict"] not in VERDICTS:
        raise ValueError("verdict must be pass or fail")
    if verdict["provider"] not in PROVIDERS:
        raise ValueError("verdict provider must be a canonical provider ID")
    if not _matches(OBJECT_ID, verdict["patch_id"]):
        raise ValueError("verdict patch_id must be a full lowercase patch ID")
    if not _nonblank(verdict["by"]):
        raise ValueError("verdict by must identify the reviewer")


def validate_ticket(ticket):
    """Validate the versioned wire shape before admitting a ticket."""
    _fields(ticket, TICKET_FIELDS, "ticket", OPTIONAL_TICKET_FIELDS)
    if type(ticket["version"]) is not int or ticket["version"] != TICKET_VERSION:
        raise ValueError("unsupported ticket version")
    if not _matches(TICKET_ID, ticket["ticket_id"]):
        raise ValueError("ticket_id must be a single ref-safe component")
    _timestamp(ticket["created_at"])
    if not _nonblank(ticket["lead"]):
        raise ValueError("lead must identify the Lead to notify")
    for field in ("head", "base", "patch_id"):
        if not _matches(OBJECT_ID, ticket[field]):
            raise ValueError(f"{field} must be a full lowercase object or patch ID")
    if not _matches(DIGEST, ticket["diff_sha256"]):
        raise ValueError("diff_sha256 must be a full lowercase SHA-256 digest")
    for field in ("scope", "builder_attempt", "review_attempt"):
        if not _nonblank(ticket[field]):
            raise ValueError(f"{field} must name a ledger receipt value")
    if ticket["builder_provider"] not in PROVIDERS:
        raise ValueError("builder_provider must be a canonical provider ID")
    if "owner_yes" in ticket and (type(ticket["owner_yes"]) is not int or ticket["owner_yes"] < 1):
        raise ValueError("owner_yes must be a ledger item number")
    _validate_verdict(ticket["verdict"])


def queue_key(ticket):
    """Sort by enqueue time, then by the ticket ID unique within the queue."""
    return _timestamp(ticket["created_at"]), ticket["ticket_id"]


def review_failure(ticket, actual_patch_id, *, patch_bytes_unchanged):
    """Check review eligibility against the caller's recomputed patch evidence."""
    # The caller must take provider IDs from a receipt.
    try:
        validate_ticket(ticket)
    except ValueError:
        if isinstance(ticket, dict) and "verdict" not in ticket:
            return AttemptResult.MISSING_VERDICT
        return AttemptResult.INVALID_VERDICT
    review = ticket["verdict"]
    if (review["provider"] == ticket["builder_provider"] or review["verdict"] != "pass"
            or review["patch_id"] != ticket["patch_id"]):
        return AttemptResult.INVALID_VERDICT
    if patch_bytes_unchanged is not True or review["patch_id"] != actual_patch_id:
        return AttemptResult.CHANGED_BYTES
    return None


def advance(state, result):
    """Record one attempt outcome and bounce after the last lost push race."""
    if not isinstance(state, AttemptState) or type(state.attempts) is not int:
        raise ValueError("cannot advance an invalid attempt state")
    ready = state.status is Status.READY and state.attempts == 0 and state.result is None
    retry = (state.status is Status.RETRY and 0 < state.attempts < MAX_ATTEMPTS
             and state.result is AttemptResult.LOST_PUSH_RACE)
    if not (ready or retry):
        raise ValueError("cannot advance a terminal or invalid attempt state")
    result = AttemptResult(result)
    if result is AttemptResult.PUSH_RACE_EXHAUSTED:
        raise ValueError("push race exhaustion is a derived result")
    attempts = state.attempts + 1
    if result is AttemptResult.LANDED:
        return AttemptState(attempts, Status.LANDED, result)
    if result is AttemptResult.LOST_PUSH_RACE:
        if attempts < MAX_ATTEMPTS:
            return AttemptState(attempts, Status.RETRY, result)
        result = AttemptResult.PUSH_RACE_EXHAUSTED
    return AttemptState(attempts, Status.BOUNCED, result)
