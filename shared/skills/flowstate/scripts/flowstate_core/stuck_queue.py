"""#1841: flag a Lead stuck behind an unanswered ask, and hint when an Orchestrator should rotate.

`greet`, `idle-check` and `brief` call this while they already run; nothing here polls or schedules.
Pure and read-only on the ledger dict.

A Lead's thread cannot be read offline, so the evidence is the ledger plus a pluggable `reader`
(token -> {"role", "text", "at"} or None). Without a reader, an open ask or a blocked item whose note
states an input is needed counts as the ask, and the Lead's `last_activity` stamp (else its `seen`)
says whether it has stirred since. An Orchestrator's context size is not in the ledger, so the hint
counts the runs and items its bound scopes gained since its `registered` stamp (pluggable `counts`).
"""
from .conductor_registry import bound_coordinator, is_coordinator, is_stale, t3_tokens
from .constants import (
    ORCHESTRATOR_ROTATE_ITEMS, ORCHESTRATOR_ROTATE_RUNS, STUCK_ASK_MINUTES, STUCK_ASK_WIDTH, STUCK_INPUT_MARKERS)
from .ledger_brief import clip, is_open_question, one_line
from .self_pull import (
    _minutes_since, _parse_utc, item_is_held, is_live_lead_token, same_scope, scope_has_running_work, scope_is_held,
    scope_items)

SOURCE_PHRASES = {"ask": "on open ask", "blocked": "after stating it is blocked",
                  "thread": "with its last message unanswered"}
STUCK_LINE = "flag: {scope} Lead thread {thread} stuck {minutes} min {phrase}: {ask}"
ROTATE_LINE = ("rotate Orchestrator {session}: {runs} runs, {items} items (rotate at {max_runs} runs or "
               "{max_items} items); checkpoint with `rotate-orchestrator prepare`")


def needs_input(text):
    return any(marker in str(text or "").casefold() for marker in STUCK_INPUT_MARKERS)


def thread_asks(text):
    """True when a thread's last message ends in a question or says it needs an input."""
    return str(text or "").strip().endswith("?") or needs_input(text)


def ledger_asks(data, scope):
    """(source, text, stamp) per open ask, or blocked item whose note states an input is needed, in the scope."""
    asks = []
    for item in scope_items(data, scope):
        if item_is_held(data, item):
            continue
        stamp = item.get("updated") or item.get("started")
        note = str(item.get("note") or "")
        if is_open_question(item):
            asks.append(("ask", item["question"], stamp))
        elif item.get("state") == "blocked" and needs_input(note):
            asks.append(("blocked", note, stamp))
    return asks


def ask_minutes(stamp, activity, now):
    """Minutes the Lead has sat since the ask: the shorter of the ask's age and the age of its last
    activity. None when the ask carries no readable stamp."""
    asked = _minutes_since(stamp, now)
    active = _minutes_since(activity, now)
    return asked if asked is None or active is None else min(asked, active)


def lead_evidence(data, scope, entry, token, now, reader):
    """(source, text, minutes) for the Lead's open ask, or None."""
    message = reader(token) if reader else None
    if isinstance(message, dict):
        if message.get("role") != "assistant" or not thread_asks(message.get("text")):
            return None
        return "thread", message["text"], _minutes_since(message.get("at"), now)
    activity = entry.get("last_activity") or entry.get("seen")
    found = [(source, text, ask_minutes(stamp, activity, now)) for source, text, stamp in ledger_asks(data, scope)]
    found = [row for row in found if row[2] is not None]
    return max(found, key=lambda row: row[2], default=None)


def stuck_leads(data, now, reader=None, scopes=None):
    """One row per live Lead idle for STUCK_ASK_MINUTES behind an unanswered ask. A Lead with running
    work, or whose scope is on hold, is not stuck. Row: scope, session, thread id, minutes, source and the ask text."""
    rows = []
    for scope, entry in sorted((data.get("conductors") or {}).items()):
        if scopes is not None and scope not in scopes:
            continue
        token = next((t for t in sorted(t3_tokens(entry.get("session", ""))) if is_live_lead_token(data, t)), None)
        if token is None or scope_is_held(data, scope) or scope_has_running_work(data, scope):
            continue
        found = lead_evidence(data, scope, entry, token, now, reader)
        if found and found[2] is not None and found[2] >= STUCK_ASK_MINUTES:
            source, text, minutes = found
            rows.append({"kind": "stuck", "scope": scope, "session": entry["session"],
                         "thread": token.removeprefix("t3:"), "minutes": int(minutes), "source": source,
                         "ask": clip(one_line(str(text)), STUCK_ASK_WIDTH)})
    return rows


def ledger_counts(data, token, scopes):
    """(runs, items) the Orchestrator's bound scopes gained since it registered; None without a `registered` stamp."""
    start = _parse_utc((data.get("coordinators") or {}).get(token, {}).get("registered"))
    if start is None:
        return None

    def after(stamp):
        moment = _parse_utc(stamp)
        return moment is not None and moment >= start

    runs = sum(1 for row in (data.get("attempts") or {}).values()
               if isinstance(row, dict) and after(row.get("started"))
               and any(same_scope((row.get("expected") or {}).get("scope"), scope) for scope in scopes))
    items = sum(1 for scope in scopes for item in scope_items(data, scope) if after(item.get("started")))
    return runs, items


def rotation_hints(data, now, counts=None, scopes=None):
    """One row per live Orchestrator whose bound scopes passed ORCHESTRATOR_ROTATE_RUNS or _ITEMS since it registered."""
    counts = counts or ledger_counts
    rows = []
    for token, entry in sorted((data.get("coordinators") or {}).items()):
        if not is_coordinator(data, token) or token in (data.get("settled") or {}) or is_stale(entry.get("seen"), now):
            continue
        bound = [s for s in sorted(data.get("conductors") or {}) if bound_coordinator(data, s) == token]
        if scopes is not None and not set(bound) & set(scopes):
            continue
        found = counts(data, token, bound)
        if found and (found[0] >= ORCHESTRATOR_ROTATE_RUNS or found[1] >= ORCHESTRATOR_ROTATE_ITEMS):
            rows.append({"kind": "rotate", "scope": "", "session": token, "runs": found[0], "items": found[1]})
    return rows


def stuck_line(row):
    return STUCK_LINE.format(scope=row["scope"], thread=row["thread"], minutes=row["minutes"],
                             phrase=SOURCE_PHRASES[row["source"]], ask=row["ask"])


def rotate_line(row):
    return ROTATE_LINE.format(session=row["session"], runs=row["runs"], items=row["items"],
                              max_runs=ORCHESTRATOR_ROTATE_RUNS, max_items=ORCHESTRATOR_ROTATE_ITEMS)


def flag_lines(data, now, scopes=None, reader=None, counts=None):
    """The stuck-Lead flags then the rotation hints, one line each, for `greet` and `brief`."""
    return ([stuck_line(row) for row in stuck_leads(data, now, reader, scopes)]
            + [rotate_line(row) for row in rotation_hints(data, now, counts, scopes)])
