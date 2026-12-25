"""The live facts behind GET /__looks/live: per repo, who is running, what is asked and which alarms.

    {"generated", "keys": [{"key": repo, "lead": {"state": live|stale|none, "blocked"?: [why]}, "queued_count",
                            "running": [{"id", "state"}], "next_ask": {"id", "waiting"} | None,
                            "workers": [{"task", "stage", "started", "machine"?, "local"?, "delivered"?}]}],
     "alarms": [{"kind", "item_id"}]}  # po_observe.prioritize_alarms' order, most urgent first

No ledger text leaves here (#1721): looks_public names the repo, everything else is a number or a known word.
Read-only, no model call. Lead liveness comes from conductor_registry.is_stale, alarms from po_observe.
"""
import importlib
import os
from datetime import datetime, timezone
from pathlib import Path

import looks_api
import looks_public

LIVE_STATES = ("running", "blocked")  # work in flight; needs-david is the ask line, queued has not started
CLOSED_STATES = ("landed", "dropped")
# The registry's dispatch refusals as the words published for them; any other refusal reads OTHER_BLOCK.
DISPATCH_BLOCKS = {"Lead rotation is pending": "rotation pending", "rotation predecessor is retired": "retired",
                   "rotation successor has not restored the checkpoint": "checkpoint not restored"}
OTHER_BLOCK = "cannot dispatch"


def _module(name):
    looks_api.ledger()  # puts the flowstate scripts folder on sys.path
    return importlib.import_module(name)


def po_observe():
    return _module("po_observe")


def observer_sources():
    return _module("flowstate_core.observer_sources")


def registry():
    return _module("flowstate_core.conductor_registry")


def _t3_thread_map(conductors):
    threads = {key: next((token.removeprefix("t3:") for token in registry().session_tokens(entry)
                          if token.startswith("t3:")), None) for key, entry in (conductors or {}).items()}
    return {key: thread for key, thread in threads.items() if thread}


def lead_state(keys, data, now):
    """"live" if any of the repo's Leads is, else "stale" if it has one, else "none"."""
    entries = [(data.get("conductors") or {}).get(key) for key in keys]
    stale = [registry().is_stale(entry.get("seen"), now) for entry in entries if entry]
    if not stale:
        return "none"
    return "stale" if all(stale) else "live"


def dispatch_blocks(keys, data):
    """Why the registered Leads of these keys cannot dispatch, in the registry's own judgement."""
    words = set()
    for key in keys:
        for token in registry().session_tokens((data.get("conductors") or {}).get(key)):
            for check in (registry().require_unretired, registry().require_rotation_dispatch):
                try:
                    check(data, key, token)
                except registry().Fail as refusal:
                    words.add(DISPATCH_BLOCKS.get(str(refusal), OTHER_BLOCK))
    return sorted(words)


def lead_of(name, keys, data, now):
    if name == looks_public.UNKNOWN_REPO:
        return {"state": "none"}
    blocked = dispatch_blocks(keys, data)
    return {"state": lead_state(keys, data, now), **({"blocked": blocked} if blocked else {})}


def running_of(items):
    rows = [{"id": i["id"], "state": i["state"]} for i in items if i.get("state") in LIVE_STATES]
    return sorted(rows, key=lambda row: LIVE_STATES.index(row["state"]))  # running first, then blocked


def next_ask_of(items, now):
    waiting = [i for i in items if looks_api.is_open(i)]
    if not waiting:
        return None
    first = min(waiting, key=lambda i: looks_api.queue_order(i, looks_api.sort_time(i, "updated"), now))
    return {"id": first["id"], "waiting": len(waiting)}


def workers_of(attempts, keys, labels):
    """Open worker attempts scoped to one of `keys`, newest first; a delivered one stays until it closes."""
    rows = []
    for row in (attempts or {}).values():
        if not isinstance(row, dict) or row.get("outcome") != "open":
            continue
        if not keys.intersection(attempt_scopes(row)):
            continue
        stage = row.get("kind") or row.get("stage")
        # The row carries its own item and checkout: the page joins it to no other attempt.
        item = looks_public.number(row.get("item"))
        shown = {"task": looks_public.number(row.get("task")) if item is None else item,
                 "stage": stage if stage in looks_public.CANONICAL_STAGES else "",
                 "started": looks_public.epoch(row.get("started"))}
        environment = looks_public.recorded_environment(row)
        if environment:
            shown["machine"] = labels.get(environment, looks_public.UNKNOWN_MACHINE)
        if looks_public.local_checkout(row):
            shown["local"] = True
        if row.get("delivered"):
            shown["delivered"] = True
        rows.append(shown)
    return sorted(rows, key=lambda r: r["started"] or 0, reverse=True)


def attempt_scopes(row):
    snapshots = (row.get("expected"), row.get("observed"))
    return [s["scope"] for s in snapshots if isinstance(s, dict) and isinstance(s.get("scope"), str)]


def ledger_keys(data):
    """Every key with a registered Lead or an open item."""
    open_keys = (i.get("repo") for i in data["items"] if i.get("state") not in CLOSED_STATES)
    return list(dict.fromkeys(k for k in [*(data.get("conductors") or {}), *open_keys] if isinstance(k, str)))


def repo_blocks(data, now):
    name_of, labels = looks_public.repo_namer(data), looks_public.machine_labels()
    grouped = {}
    for key in ledger_keys(data):
        grouped.setdefault(name_of(key), set()).add(key)
    blocks = []
    for name, keys in grouped.items():
        items = [i for i in data["items"] if name_of(i.get("repo")) == name]
        blocks.append({"key": name, "lead": lead_of(name, keys, data, now),
                       "queued_count": sum(i.get("state") == "queued" for i in items),
                       "running": running_of(items), "next_ask": next_ask_of(items, now),
                       "workers": workers_of(data.get("attempts"), keys, labels)})
    return sorted(blocks, key=lambda b: (b["lead"]["state"] != "live", b["key"]))


def project_keys(data):
    """{project: (root or None, [keys])}: po_observe reads verdicts and transcripts per project folder."""
    projects = {}
    for key in ledger_keys(data):
        root = looks_api.repo_root(key, data)
        name = os.path.basename(os.path.normpath(root)) if root else key
        if name not in projects:
            declared = po_observe().load_keys(Path(root)) if root else None
            projects[name] = (root, list(declared or [key]))
        if key not in projects[name][1]:
            projects[name][1].append(key)
    return projects


def readable(items, now):
    """po_observe parses `updated` and `started` strictly; one bad stamp must not blank the whole view."""
    def stamp(value):
        return looks_api.iso(looks_api.parse_time(value) or now)

    return [{**i, "updated": stamp(i.get("updated")), "started": stamp(i.get("started"))} for i in items]


def project_alarms(name, root, keys, data, now):
    observe = po_observe()
    stamp = now.timestamp()
    verdicts = (observer_sources().read_verdicts(Path(root)) if root else None) or []
    work_keys = list(dict.fromkeys([*keys, name]))
    work = observe.work_rows(data["items"], verdicts, work_keys, name, observe.DEFAULT_HOURS, stamp)
    context = []
    if root:
        transcripts = observer_sources().project_dir(Path(root))
        context = observe.context_rows(transcripts, keys, observe.DEFAULT_HOURS, stamp, limit=None) or []
    # On-demand only: po_observe owns every threshold; this reads them each request and starts no timer.
    return observe.prioritize_alarms(data, work, context, stamp)


# The kinds po_observe raises; anything else is never copied into the public feed.
ALARM_KINDS = frozenset({"blocked_running", "unowned_running", "stale_running", "idle_ready_work",
                         "high_context", "repeated_rework", "low_first_review_pass"})


def quiet_alarms(rows, items, now):
    """po_observe raises one running alarm per item, and an unfinished prerequisite wins. Ask it again without
    the prerequisite, so ownerless or silent work still shows."""
    observe, by_id = po_observe(), {i["id"]: i for i in items}
    for row in rows:
        if row.get("kind") != "blocked_running" or row.get("item_id") not in by_id:
            continue
        quiet = observe.running_alarm(row["key"], by_id[row["item_id"]], False, now.timestamp())
        if quiet:
            yield quiet


def alarms_of(data, now):
    safe = {**data, "items": readable(data["items"], now)}
    rows = [row for name, (root, keys) in project_keys(safe).items()
            for row in project_alarms(name, root, keys, safe, now)]
    rows += list(quiet_alarms(rows, safe["items"], now))
    ordered = sorted(rows, key=lambda row: (row["priority"], str(row["key"]), row.get("item_id") or 0))
    return [{"kind": row["kind"], "item_id": row.get("item_id")} for row in ordered if row.get("kind") in ALARM_KINDS]


def build_status(now=None):
    now = now or datetime.now(timezone.utc)
    data = looks_api.ledger().load()
    data = {**data, "items": [i for i in data.get("items") or () if type(i.get("id")) is int]}
    return {"generated": looks_api.iso(now), "keys": repo_blocks(data, now), "alarms": alarms_of(data, now)}
