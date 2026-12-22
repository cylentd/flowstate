"""Keep a Coordinator's or Executive Assistant's registration live while its own thread calls the ledger (#1531)."""
import sys
from datetime import datetime, timezone

from .conductor_registry import CONDUCTOR_STALE, WORKER_PREFIX, Fail
from .constants import COORDINATOR_RENEW_SECONDS


def utc_stamp(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def age_seconds(stamp, seen):
    try:
        then = utc_stamp(seen)
    except ValueError:
        return COORDINATOR_RENEW_SECONDS + 1  # An unreadable stamp counts as old.
    return (stamp - then).total_seconds()


def caller_token(env):
    thread = (env.get("T3CODE_THREAD_ID") or "").strip()
    if not thread or thread.startswith(WORKER_PREFIX):
        return None
    return f"t3:{thread}"


def renewable(data, token, stamp):
    """The registered, unsettled entry whose last-seen is due for a restamp; None for a missing, settled,
    recent or already-stale one (a stale Coordinator must register again, never revive itself)."""
    if not isinstance(data, dict):
        return None
    entry = (data.get("coordinators") or {}).get(token) or (data.get("executives") or {}).get(token)
    if entry is None or token in (data.get("settled") or {}):
        return None
    age = age_seconds(stamp, entry.get("seen"))
    return entry if COORDINATOR_RENEW_SECONDS <= age <= CONDUCTOR_STALE else None


def renew(locked, load, save, now, env, err=sys.stderr, *, fast_load=None):
    """Stamp last-seen on the calling thread's registration when it is older than the renewal interval.
    Never raises: a renewal problem must not fail the command that triggered it."""
    token = caller_token(env)
    if token is None:
        return
    try:
        stamp = utc_stamp(now())
        probe = fast_load or load
        if renewable(probe(), token, stamp) is None:  # Read first: most calls need no lock and no write.
            return
        with locked():
            data = load()
            entry = renewable(data, token, stamp)
            if entry is None:
                return
            entry["seen"] = stamp.isoformat(timespec="seconds").replace("+00:00", "Z")
            save(data)
    except (Fail, OSError, ValueError) as error:
        print(f"conductor-ledger: could not renew Orchestrator last-seen: {error}", file=err)
