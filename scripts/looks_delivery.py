"""Get a page answer to its Lead and its Orchestrator, keep what failed, and try again (#2116).

Each leg goes to the thread's bound wake URL, else through the T3 send. The outcome is stored on the
ledger item as `delivery`, so the page can show a failure and a restarted server still retries it.
This carries notices only: it records no answer and grants no approval.
"""
import contextlib
import os
import sys
import threading
from datetime import datetime, timedelta, timezone

import looks_api

LEAD, ORCHESTRATOR = "lead", "orchestrator"
NAMES = {LEAD: "Lead", ORCHESTRATOR: "Orchestrator"}
RETRY_POLL_S = 60        # how often the server looks for failed deliveries; the page's own refresh interval
RETRY_FIRST_S = 60       # wait after the first failure; doubles each time, so an uncertain send does not spam a thread
RETRY_MAX_S = 30 * 60    # longest wait: a rebound wake is picked up within half an hour
NO_LEAD = "no live Lead is registered"
NOT_T3 = "its registration is not a T3 thread"
NO_ROUTE = "no wake is bound to its thread and the direct T3 send did not go through"
RELAY_DOWN = "the wake relay could not be reached"
RELAY_STATUS = "the wake relay answered {status}"
PROBLEM = "Not delivered to the {name}: {reason}. Retrying."
PENDING = "pending"  # a leg stored with the answer, whose send result is not saved yet
UNCONFIRMED = "Delivery to the {name} is not confirmed yet. Retrying; it may arrive twice."
UNBOUND = "No wake is bound to the current {name} thread: an answer may not start its turn."
_lock = threading.Lock()  # a Send and a retry must not post the same leg twice
# Results whose save failed, so this process does not send them again. A restart loses them: it resends.
_unsaved = {}             # {(item id, answered_at): delivery record}


def log(text):
    print(f"looks: {text}", file=sys.stderr)


def orchestrator_of(data, scope):
    if not data.get("conductors"):
        return None
    notify = looks_api.ledger().answer_notify
    token = notify.coordinator_for(data, scope) or notify.launch_coordinator(data, scope)
    return None if token in (data.get("settled") or {}) else token


def verified_orchestrator(data, scope):
    """The scope's Orchestrator thread when it is registered, live and a T3 thread, else None."""
    token = orchestrator_of(data, scope)
    if not token or not token.startswith("t3:"):
        return None
    from flowstate_core.conductor_registry import is_stale
    entry = (data.get("coordinators") or {}).get(token)
    return token if entry and not is_stale(entry.get("seen")) else None


def recipients(data, scope):
    """{leg: token or None}. A scope with no Orchestrator has no Orchestrator leg."""
    found = {LEAD: looks_api.ledger().answer_notify.live_lead(data, scope)}
    if orchestrator := orchestrator_of(data, scope):
        found[ORCHESTRATOR] = orchestrator
    return found


def wake_key(leg, scope, token):
    if leg == LEAD:
        return scope
    from flowstate_core.wake_binding import orchestrator_key
    return orchestrator_key(token)


def post_wake(url, scope, count):
    """None when the relay took it, else the reason. The URL holds a token, so it is never logged."""
    try:
        status = looks_api.wake_post(url, {"repo": scope, "count": count})
    except Exception as err:  # an HTTPError carries the relay's status in .code
        code = getattr(err, "code", None)
        log(f"wake {scope} failed: {code or type(err).__name__}")
        return RELAY_STATUS.format(status=code) if code else RELAY_DOWN
    if looks_api.STATUS_OK <= status < looks_api.STATUS_REDIRECT:
        return None
    log(f"wake {scope} got status {status}")
    return RELAY_STATUS.format(status=status)


def push(leg, scope, token, items):
    """Start a turn in one recipient's thread. None on success, else why not."""
    if not token:
        return NO_LEAD
    if not token.startswith("t3:"):
        return NOT_T3
    thread = token.removeprefix("t3:")
    try:  # best effort: the answer is already recorded, so an unreadable wake file is only a failed leg
        url = looks_api.wake_url(wake_key(leg, scope, token), thread=thread, repo=scope)
        if url:
            return post_wake(url, scope, len(items))
        notify = looks_api.ledger().answer_notify
        text = (f"Flowstate page answers arrived for {scope}. Check the ledger for unacted answers."
                if leg == LEAD else "\n\n".join(notify.notice(item) for item in items))
        status, detail = notify.send_handoff(thread, text)
    except Exception as err:
        log(f"wake {scope} failed: {type(err).__name__}")
        return NO_ROUTE
    if status == "sent":
        return None
    log(f"wake {scope} {NAMES[leg]} unavailable ({status}): {detail}")
    return NO_ROUTE


def record_of(item):
    """The stored delivery of this item's current answer; a re-asked item's old record does not count."""
    record = _unsaved.get((item["id"], item.get("answered_at"))) or item.get("delivery") or {}
    return record if record.get("answered_at") == item.get("answered_at") else {}


def pending_record(data, item):
    """Stored in the same ledger save as the answer, so a lost outcome save still leaves something to retry."""
    scope = looks_api.ledger().canon(data, item["repo"])
    item["delivery"] = {"answered_at": item["answered_at"], "legs": {leg: PENDING for leg in recipients(data, scope)},
                        "tries": 0, "last": item["answered_at"]}


def forget_unsaved():
    _unsaved.clear()


def handled(data, item):
    from flowstate_core.self_pull import is_handled_answer
    return is_handled_answer(data, item)


def problems(data, item):
    """One line per leg that has not got through, until someone acts on the answer."""
    if handled(data, item):
        return []
    legs = record_of(item).get("legs", {})
    return [UNCONFIRMED.format(name=NAMES[leg]) if reason == PENDING else
            PROBLEM.format(name=NAMES[leg], reason=reason) for leg, reason in legs.items() if reason]


def wake_note(data, repo):
    """Said on an open card when a rotation or launch left a wake unbound and no T3 send can replace it."""
    if os.environ.get("T3CODE_CLI_PATH"):
        return ""
    try:  # one card's unreadable wake must not take the whole feed down
        return unbound_note(data, repo)
    except Exception as err:
        log(f"wake check for {repo} failed: {type(err).__name__}")
        return UNBOUND.format(name=NAMES[LEAD])


def unbound_note(data, repo):
    scope = looks_api.ledger().canon(data, repo)
    notes = []
    for leg, token in recipients(data, scope).items():
        if token and token.startswith("t3:") and not looks_api.wake_url(
                wake_key(leg, scope, token), thread=token.removeprefix("t3:"), repo=scope):
            notes.append(UNBOUND.format(name=NAMES[leg]))
    return " ".join(notes)


def save(outcomes):
    led = looks_api.ledger()
    with led.locked():
        data = led.load()
        for item in data["items"]:
            record = outcomes.get((item["id"], item.get("answered_at")))
            if record:
                item["delivery"] = record
        led.save(data)


def keep(outcomes):
    """Save the results; on failure warn and hold them in memory for the next retry."""
    try:
        save(outcomes)
    except Exception as err:
        log(f"delivery results not saved, will retry: {type(err).__name__}")
        _unsaved.update(outcomes)
        return
    for key in outcomes:
        _unsaved.pop(key, None)


def still_waiting(answers):
    """Those of `answers` ({(id, answered_at)}) no one has acted on, read from the ledger now."""
    data = looks_api.ledger().load()
    return [i for i in data["items"] if (i["id"], i.get("answered_at")) in answers and not handled(data, i)]


def send_scope(data, scope, answers, now, outcomes):
    """Send the legs still owed for one scope's answers into `outcomes`. Returns the repos whose Lead took it."""
    woken = []
    for leg, token in recipients(data, scope).items():
        due = [i for i in still_waiting(answers) if record_of(i).get("legs", {}).get(leg) != ""]
        if not due:
            continue
        reason = push(leg, scope, token, due)
        for item in due:
            key = (item["id"], item["answered_at"])
            if key not in outcomes:
                before = record_of(item)
                outcomes[key] = {"answered_at": item["answered_at"], "legs": dict(before.get("legs", {})),
                                 "tries": before.get("tries", 0) + 1, "last": looks_api.iso(now)}
            outcomes[key]["legs"][leg] = reason or ""
        if leg == LEAD and not reason:
            woken += [repo for repo in dict.fromkeys(i["repo"] for i in due) if repo not in woken]
    return woken


def deliver(ids, now=None):
    """Send every leg of these answers not yet delivered. Returns the repos whose Lead took its wake."""
    now = now or datetime.now(timezone.utc)
    with _lock:
        data = looks_api.ledger().load()
        groups = {}
        for item in data["items"]:
            if item["id"] in ids and item.get("answer"):
                scope = looks_api.ledger().canon(data, item["repo"])
                groups.setdefault(scope, set()).add((item["id"], item.get("answered_at")))
        wanted = set().union(*groups.values())
        outcomes = {key: record for key, record in _unsaved.items() if key in wanted}
        woken = []
        for scope, answers in groups.items():
            woken += [repo for repo in send_scope(data, scope, answers, now, outcomes) if repo not in woken]
        if outcomes:
            keep(outcomes)
    return woken


def is_due(data, item, now):
    record = record_of(item)
    owed = (item["id"], item.get("answered_at")) in _unsaved or any(record.get("legs", {}).values())
    if not owed or not looks_api.is_recently_answered(item, now):
        return False
    last = looks_api.parse_time(record.get("last"))
    wait = min(RETRY_FIRST_S * 2 ** max(record.get("tries", 1) - 1, 0), RETRY_MAX_S)
    return not handled(data, item) and (last is None or now - last >= timedelta(seconds=wait))


def retry(now=None):
    """Try the failed legs that are due again."""
    now = now or datetime.now(timezone.utc)
    data = looks_api.ledger().load()
    ids = {item["id"] for item in data["items"] if item.get("answered_via") == looks_api.VIA and is_due(data, item, now)}
    return deliver(ids, now) if ids else []


def retry_forever(stop):
    while not stop.wait(RETRY_POLL_S):
        with contextlib.suppress(Exception):  # a lock timeout or bad file waits for the next round
            retry()


def start_retries():
    threading.Thread(target=retry_forever, args=(threading.Event(),), daemon=True, name="looks-retry").start()
