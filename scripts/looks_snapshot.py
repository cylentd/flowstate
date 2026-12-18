"""GET /__looks/snapshot and /__looks/live: the dashboard's read-only view of the ledger.

No free-text ledger field leaves (#1721): item numbers, known statuses, known repo names, numbers and dates.

looks_api.py imports this on first use. devserver.ps1 copies it next to devserver.py.
"""
import json
import platform
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import looks_api
import looks_public
from looks_dashboard import build_dashboard, verified_landing_times
from looks_status import _t3_thread_map, build_status

RECENT_FILES = 20            # Codex rollout files read for a quota reading; missing ones stay unknown
TAIL_BYTES = 512 * 1024      # read only the recent tail of each rollout
PERCENT = 100
T3_DB = (".t3", "userdata", "statev2.sqlite")
REVIEW_COUNTS = ("count", "sample_count", "unknown_count")


LIVE_TTL_SECONDS = 10  # the dashboard polls on a longer beat, so ten seconds of age is invisible there (#1962)
_slots = {}
_slot_lock = threading.Lock()


def clear_cache():
    with _slot_lock:
        _slots.clear()


def cached(key, build, ttl=LIVE_TTL_SECONDS, clock=time.monotonic):
    """build() for key, reusing a result younger than ttl. A failure is never stored."""
    with _slot_lock:  # one lock keeps concurrent requests from each paying for the same build
        slot = _slots.get(key)
        if slot and clock() - slot[0] < ttl:
            return slot[1]
        value = build()
        _slots[key] = (clock(), value)
        return value


GOAL_REF = re.compile(r"#?([0-9]+)")  # a goal held as an item number; any other goal is text


def timestamp(value):
    try:
        moment = datetime.fromisoformat(value)
        return int(moment.timestamp()) if moment.tzinfo else None
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def when(item, dates):
    if item["state"] == "landed":
        return timestamp(dates.get(item["id"]))
    asked = item.get("asked_at") if item["state"] == "needs-david" else None
    return timestamp(asked or item.get("updated"))


def pending_handoff(item):
    handoffs = item.get("coordinator_handoffs") or {}
    return any(h.get("status") in ("pending", "uncertain") for h in handoffs.values())


def project(item, dates, name_of):
    row = {"id": item["id"], "scope": name_of(item.get("repo")), "state": item["state"], "at": when(item, dates)}
    if item["state"] == "needs-david" and not item.get("answer"):
        row.update(updated=timestamp(item.get("updated")), asked=timestamp(item.get("asked_at")))
    if item.get("kind") in ("epic", "goal"):
        row["kind"] = item["kind"]
    if type(item.get("parent")) is int:
        row["parent"] = item["parent"]
    goal = GOAL_REF.fullmatch(str(item.get("goal")))
    if goal:
        row["goal"] = int(goal.group(1))
    if pending_handoff(item):
        row["pending"] = True
    return row


def worker(attempt, name_of):
    """An open attempt. `local` only when its tree is a Windows folder that exists on this machine."""
    observed = attempt.get("observed") or {}
    scope = observed.get("scope") or (attempt.get("expected") or {}).get("scope") or ""
    tree = observed.get("tree")
    local = isinstance(tree, str) and re.match(r"^[a-zA-Z]:[\\/]", tree) and Path(tree).is_dir()
    return {"id": attempt["item"], "started": timestamp(attempt.get("started")),
            "scope": name_of(scope) if scope else None, "local": bool(local),
            "delivered": timestamp(attempt.get("delivered"))}


def machines(threads, db, system, name_of):
    """{repo: "PC"} for Leads whose T3 thread is open here. Anything else stays unknown."""
    if system != "Windows":
        return {}
    query = ("SELECT 1 FROM orchestration_v2_projection_threads "
             "WHERE thread_id = ? AND archived_at IS NULL AND deleted_at IS NULL")
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0)) as conn:
            found = {name_of(key) for key, thread in threads.items() if conn.execute(query, (thread,)).fetchone()}
            return {name: "PC" for name in sorted(found - {looks_public.UNKNOWN_REPO})}
    except sqlite3.Error:
        return {}


def window(data):
    """[remaining percent, reset epoch, window minutes], or None without a usable reading."""
    used = data.get("used_percent")
    if type(used) not in (int, float) or not 0 <= used <= PERCENT:
        return None
    reset, minutes = data.get("resets_at"), data.get("window_minutes")
    return [round(PERCENT - used, 2), reset if type(reset) is int else None,
            minutes if type(minutes) is int else None]


def observation(line):
    try:
        event = json.loads(line)
        payload = event.get("payload") or {}
        if event.get("type") != "event_msg" or payload.get("type") != "token_count":
            return None
        rates = payload.get("rate_limits") or {}
        if rates.get("limit_id") not in (None, "codex"):
            return None
        windows = [w for w in (window(rates.get(k) or {}) for k in ("primary", "secondary")) if w]
    except (ValueError, AttributeError):
        return None
    stamp = timestamp(event.get("timestamp"))
    return {"at": stamp, "windows": windows} if stamp and windows else None


def observations(path):
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - TAIL_BYTES))
        for line in stream:
            found = b'"rate_limits"' in line and observation(line)
            if found:
                yield found


def quota(home):
    paths = (home / ".codex" / "sessions").glob("*/*/*/rollout-*.jsonl")
    try:
        files = sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)[:RECENT_FILES]
        return max((q for p in files for q in observations(p)), key=lambda q: q["at"], default=None)
    except OSError:
        return None


def build_snapshot(now=None):
    now = now or datetime.now(timezone.utc)
    led = looks_api.ledger()
    data = led.load()
    home = Path(looks_api.HOME_DIR)
    store = led.store_dir() if hasattr(led, "store_dir") else None
    listed = [i for i in data.get("items") or () if i.get("state") in looks_public.STATES and type(i.get("id")) is int]
    dates = verified_landing_times(listed, timestamp, store_dir=store)
    name_of = looks_public.repo_namer(data)
    workers = [worker(a, name_of) for a in (data.get("attempts") or {}).values()
               if a.get("outcome") == "open" and type(a.get("item")) is int]
    leads = machines(_t3_thread_map(data.get("conductors")), home.joinpath(*T3_DB), platform.system(), name_of)
    return {"at": int(now.timestamp()), "items": [project(i, dates, name_of) for i in listed],
            "workers": workers, "machines": leads, "quota": quota(home)}


def count(value):
    """A review count is published only as a non-negative integer; anything else reads as 0."""
    return value if type(value) is int and value >= 0 else 0


def build_live(now=None, *, verdicts=None):
    """GET /__looks/live: what the dashboard checks asks, alarms and Leads against."""
    now = now or datetime.now(timezone.utc)
    status = build_status(now)
    data = looks_api.ledger().load()
    name_of = looks_public.repo_namer(data)
    items = [i for i in data.get("items") or () if type(i.get("id")) is int]
    first = build_dashboard(now, verdicts=verdicts)["metrics"]["review"].get("first_pass") or {}
    opened = [{"id": i["id"], "repo": name_of(i.get("repo")), "updated": timestamp(i.get("updated")),
               "stale": looks_api.is_stale(looks_api.build_age(i, now))} for i in items if looks_api.is_open(i)]
    return {**status, "open": opened,
            "answered": [{"id": i["id"]} for i in items if looks_api.is_recently_answered(i, now)],
            "review": {k: count(first.get(k)) for k in REVIEW_COUNTS} if first else None}
