"""Lead reply guard, a Claude Code Stop hook: a live Lead parks a question with the ledger
`ask` command, never in chat (lead skill, continuous.md: no menus, no "reply X").

Fires only when T3CODE_THREAD_ID is a live, non-stale Lead a Coordinator launched (its
predecessor chain ends at a Coordinator); Owner's own thread and its successors are never
checked. It looks at the closing part of the reply (the last two paragraphs, after dropping
/clear and "Next task:" notices) and flags an ask addressed to the user: "want me to",
"should I", "which do you prefer", "reply `x`", "pick a or b", or a question to "you".
Quoted text and self-answered questions do not count. A reply that names an item (#n, or
`n a`) holding an open ledger ask is relaying a parked question and passes: each closing
paragraph is judged on its own, an ask naming items is covered only by its own parked item,
and a bare ask by a parked item in its own or the preceding paragraph; a bare reply/pick ask
("reply `a`") is also covered by one named anywhere in the reply. Precision over
recall: an ask buried earlier in the reply passes.

Before ENFORCE_FROM unparked asks and unstarted-next notices only warn (systemMessage); from then
they block once per reply. It also catches a silent turn end: closing prose that names an
unstarted next action ("Next: #n", "I will start...", "Ready to dispatch...") while the Lead's
repo has a queued item and no open attempt, no parked ask and no block/wait/rotation wording; and
ending idle with no running work while unblocked queued P1/P2 items exist in scope, which blocks
immediately. Only the ledger can hold a scope (a held/paused/hold flag, items set blocked); the
reply's words ("paused until the Codex reset") never do (#1498).
Rotation-handoff wording ("the Coordinator rotates this Lead", "to the successor") exempts a reply
only when the ledger shows the Coordinator was told: a terminal coordinator-report (item
coordinator_handoffs row) recorded within the last hour, or a successor transfer for this Lead.
When the closing prose names scope items (#n), the report must be on a named item or carry a
handoff ID the prose names: a report for one item never exempts a rotation reply about another.
Otherwise it warns until ROTATION_ENFORCE_FROM, then blocks, naming the coordinator-report command.
Hard-block and Owner-wait wording needs no report.
A scope ask parked within the last hour with no coordinator-report handoff recorded at or after it
blocks at once (#1485), naming that command: the report queues to the live Coordinator.
A Lead or Coordinator reply naming an open ask (#n) without that ask's looks link blocks at once
(#1499, looks_links.py); the Coordinator is checked for that rule only.
Never traps a session: stop_hook_active, a crash or an unreadable ledger exit 0 silently.
"""
import json
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"

from . import BUNDLED_CLI  # noqa: E402
from .clear_guard import last_reply_from_transcript  # noqa: E402
from .conductor_id import T3_WORKER_PREFIX, load_ledger  # noqa: E402
from .transcript_tasks import open_tasks  # noqa: E402
from .warn_log import append_event  # noqa: E402
from ..scripts.flowstate_core.conductor_registry import is_coordinator, live_scope  # noqa: E402
from ..scripts.flowstate_core.constants import MAX_REPORTED_ITEMS  # noqa: E402
from ..scripts.flowstate_core.ledger_brief import is_open_question  # noqa: E402
from ..scripts.flowstate_core.looks_links import (  # noqa: E402
    ITEM_REF, is_live_coordinator, looks_base, referenced_items, unlinked_reason)  # noqa: F401
from ..scripts.flowstate_core.self_pull import (  # noqa: E402
    eligible_queue, is_live_lead_token, is_runnable, scope_has_open_attempt, scope_has_running_work, scope_is_held,
    same_scope, scope_items)

ENFORCE_FROM = date(2026, 12, 7)  # Owner 2026-11-29: warn 7 days, then block.
ROTATION_ENFORCE_FROM = date(2026, 12, 11)  # #1471: warn one day, then block unreported rotation.
# The reply's closing part: its last paragraphs, where a turn-ending ask sits.
CLOSING_PARAGRAPHS = 2
# A paragraph that only tells the user how to clear or resume is housekeeping, not an ask.
HOUSEKEEPING = re.compile(r"(?<![\w/.~-])/clear(?![\w/-])|^\W*next task:\s*\W*/clear\b", re.IGNORECASE)
# Quoted or backticked text is cited, not said: its words never count as an ask. Each span
# keeps its quote marks and a leading slash, so "reply `x`" and a quoted /command still read.
QUOTED = re.compile(r"`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”")
# A question the same sentence run answers ("...recur? No, 3 of 3 green.") is rhetorical.
# "Yes or no" after a question is the ask itself, so it is not an answer.
# Markup may sit before the answer ("**No**") and punctuation after it ("Yes, or no").
SELF_ANSWERED = re.compile(r"[^.?!\n]*\?[\s*_(]*(?:yes|no)\b(?![\s,;:*_)-]*or\b)", re.IGNORECASE)
# Where an imperative to the user starts: a line or sentence start, after a colon, or after
# "and"/"or"/"please"/"just"/"then". Markdown bullets and bold may sit in between.
IMPERATIVE = r"(?:^|[.!?:;]|\b(?:and|or|please|just|then))[\s*_>-]*"
# The two asks a parked item named far up the reply can still cover: a bare reply/pick line.
REPLY_ASKS = (
    # "reply `x`", "reply yes", "reply with" as an imperative, not the noun ("the reviewer reply
    # `PASS`"); a quoted slash command is a resume phrase.
    re.compile(IMPERATIVE + r"reply\b[\s:,]*(?:with\b|yes\b|no\b|[`\"“](?!/))",
               re.IGNORECASE | re.MULTILINE),
    # "Pick a or b." opening a line or sentence. After a colon ("Next: pick up #854") it is the
    # Lead naming its own next step, so a colon does not start one here.
    re.compile(r"(?:^|[.!?]\s+)[\s*_>-]*(?:please\s+)?(?:pick|choose)\b(?!\s+up\b)",
               re.IGNORECASE | re.MULTILINE),
)
DECISION_ASKS = (
    re.compile(r"\bwant me to\b", re.IGNORECASE),
    re.compile(r"\b(?:should|shall) I\b", re.IGNORECASE),
    re.compile(r"\b(?:do|would) you (?:want|like|prefer)\b", re.IGNORECASE),
    re.compile(r"\bwhich (?:\w+ )?(?:do|would) you\b", re.IGNORECASE),
    # "Is it OK to land?", "Is that fine?" and a bare "Your call." handing the decision over.
    # Only as a question: a sentence-initial "Is/Are", or a trailing "?" ("The upshot is that
    # good coverage..." is status prose).
    re.compile(r"(?:^|[.!?:;])[\s*_>-]*(?:is|are) (?:it|that|this|everything) (?:ok|okay|fine|alright|good)\b",
               re.IGNORECASE | re.MULTILINE),
    re.compile(r"\b(?:is|are) (?:it|that|this|everything) (?:ok|okay|fine|alright|good)\b[^.!\n]*\?",
               re.IGNORECASE),
    re.compile(r"(?:^|[.!?])[\s*_>-]*your (?:call|choice|decision)\s*[.!?]?\s*$",
               re.IGNORECASE | re.MULTILINE),
    re.compile(r"[^.?!\n]*\byour?\b[^.?!\n]*\?", re.IGNORECASE),
)
ASKS = REPLY_ASKS + DECISION_ASKS
# Closing prose naming a next action the Lead has not started.
NEXT_HEADING = re.compile(r"^[\s*_>-]*next(?: (?:step|action))?s?\b[^\n]*?:[\s*_]*(?P<body>[^\n]*)",
                          re.IGNORECASE | re.MULTILINE)
NEXT_PHRASE = re.compile(
    r"\bI(?:'ll| will) (?:start|begin|dispatch|pick up|queue|launch|run)\b"
    r"|\bready to (?:dispatch|start|launch)\b|\bnext (?:up|item) is\b"
    r"|\bnext,? I (?:start|begin|dispatch|pick up|queue|launch|run)\b", re.IGNORECASE)
# Negated "ready to ..." ("I am not ready to dispatch", "isn't ready to start") is not a promise.
NEGATED_READY = re.compile(
    r"(?:\b(?:not|never|no longer)|n['’]t)\s+(?:(?:yet|even|quite|really|be)\s+)*"
    r"ready to (?:dispatch|start|launch)\b", re.IGNORECASE)
# A "Next:" body that says there is nothing to do ("Next: no action needed.") names no action.
# The phrase must be the whole clause: "none, then dispatch #5" or "done with QA, then..." is not.
NOTHING_TO_DO = re.compile(
    r"(?:none|no (?:further |more )?action(?: needed| required)?|no further(?: action)?(?: needed| required)?"
    r"|nothing(?: (?:left|runnable|more|further))?(?: to do)?|all done|done)\b"
    r"(?=[\s*_)]*(?:[.!;—–-]|$))", re.IGNORECASE)
# A reply that reports a hard block, a wait on the Owner or a rotation handoff is not silent.
# Only concrete Flowstate wording counts. A bare "rotation", "blocked" or "handoff" is a domain
# noun ("log rotation", "the blocked test", "the handoff doc"), so it never exempts a reply.
BLOCKED = re.compile(
    r"(?:^|[.!?:;\n])[\s*_>-]*(?:(?:now|still|currently)\s+)?blocked (?:on|by)\s+\w+\b"
    r"|\b(?:hard block|(?:I|we)(?:'m| am|'re| are)(?: now| still)? blocked|blocked (?:on|by) (?:the owner|owner)"
    r"|waiting on (?:the owner|owner))\b",
    re.IGNORECASE | re.MULTILINE)
# Rotation-handoff wording exempts a reply only when the ledger shows the Coordinator was told
# (rotation_reported). "The Coordinator rotates this Lead" with no report left a scope idle 40 min.
ROTATING = re.compile(
    r"\b(?:rotate-lead|freshContext|(?:orchestrator|coordinator) (?:rotates|will rotate)"
    r"|(?:lead|context|in-place) rotation|rotation checkpoint"
    r"|rotat(?:e|es|ing|ed) (?:this|the|my|our) (?:lead|thread|session)"
    r"|(?:to|for) (?:the|my|our) successor|successor (?:lead|thread|session)"
    r"|(?:rotation|lead|context|session|thread)[ -]hand-?off\s+(?:(?:is|has been|was)\s+)?"
    r"(?:written|complete[d]?|done|ready|sent|posted|prepared|saved|recorded|under ?way|in progress|started"
    r"|to (?:a |the |my |our )?successor)"
    r"|hand(?:ing|ed)? ?off (?:this|the|my|our) (?:lead|thread|session))\b",
    re.IGNORECASE)
# A terminal coordinator-report this recent counts as "this turn": a turn is far shorter.
REPORT_FRESH_SECONDS = 3600
# Explicit hold, pause or quota-wait wording that exempts a standing Lead from self-pulling.
HELD_OR_PAUSED = re.compile(
    r"\b(?:explicitly\s+(?:held|paused)|(?:is|are|remains?|stay(?:ing)?)\s+(?:held|paused|on hold)"
    r"|on hold|hold (?:is )?active|(?:quota|rate[- ]limit)\b)",
    re.IGNORECASE)
# Closing prose saying the Lead waits on something that will wake it (#1494).
WAIT_TARGET = (r"(?:worker|builder|reviewer|delegate|sub-?agent|attempt|orchestrator|coordinator|reports?|lands?"
               r"|landing|merge|CI|checks|QA|tests|run|build|review)")
WAITING_ON = re.compile(
    r"\b(?:waiting|awaiting|waits?|await)\s+(?:for|on)?\s*(?:the |a |an |my |its |their )?(?:[\w'’#-]+ ){0,3}?"
    + WAIT_TARGET + r"\b"
    r"|\bwill (?:report|come) back\b|\bonce (?:it|they|that|the \w+) (?:finish(?:es)?|complete[s]?|land[s]?|report[s]?)\b",
    re.IGNORECASE)
# Negated waiting ("Nothing is waiting for review", "Not waiting on anything", "No worker is pending")
# is not a wait. Same idea as NEGATED_READY: strip the phrase before WAITING_ON looks.
NEGATED_WAITING = re.compile(
    r"\b(?:nothing|nobody|none|not|never|no\s+\w+)\s+(?:\w+\s+){0,2}?(?:waiting|awaiting|waits?|await|pending)\b"
    r"|n['’]t\s+(?:\w+\s+){0,2}?(?:waiting|awaiting|await|pending)\b", re.IGNORECASE)
ASK_CMD = f'python "{BUNDLED_CLI}" ask <id> --question "<question>"'
REASON = ("Your reply ends by asking the user to decide or reply in chat, and no open ledger ask "
          f"covers it. A Lead parks questions: run `{ASK_CMD}`, then end on the next step you "
          "are taking, not on the question.")
UNSTARTED_REASON = ("Your reply ends naming a next action you have not started, while no delegate, "
                    "parked ask or block is active. Start it now (dispatch the work), or park the "
                    f"blocker with `{ASK_CMD}`, or report the hard block or rotation handoff.")
IDLE_QUEUED_REASON = ("Your reply ends idle while unblocked queued P1/P2 items exist in your scope "
                      "({items}) and no work is running. A wake task, a parked ask or a wait on one "
                      "provider's quota is not running work. Continuous mode: start #{first} now (self-pull "
                      "it and dispatch it). A real hold is recorded on the ledger, not in your reply: set "
                      "the items blocked with a note: `set <id> --state blocked --note \"<why and until "
                      "when>\"`, then end the turn.")
REPORT_CMD = (f'python "{BUNDLED_CLI}" orchestrator-report <item> --text "<result>" '
              '--handoff <run-id> --next-action "<launch the successor with handoff <path>>"')
ROTATION_REASON = ("Your reply says the Lead is rotating, but the ledger has no terminal handoff to the "
                   "Orchestrator and no successor transfer, so nobody knows. Before ending the turn run "
                   f"`{REPORT_CMD}`, naming the successor launch and the handoff path.")
WAKE_CMD = (f'python "{BUNDLED_CLI}" orchestrator-report {{item}} --text "<the decision needed>" '
            '--handoff <run-id> --next-action "<answer #{item} with answer {item} --via orchestrator>"')
WAKE_REASON = ("You parked ask #{item}, but the ledger shows no handoff that woke the live Orchestrator, so "
               "nobody will answer it. Before ending the turn run `{cmd}`.")
WAITING_REASON = ("Your reply ends waiting on a worker or a next step, but no background task, delegate or "
                  "t3_background_wait in this thread can wake you, so nothing will. Poll or read the worker "
                  "thread now, or start the next unblocked item now, or park the blocker with "
                  f"`{ASK_CMD}`.")
BLOCK_NOW_RULES = ("idle_with_queued", "ask_not_woken", "waiting_untracked")
WARNING = f"Lead reply guard (warn only until {ENFORCE_FROM.isoformat()}): {REASON}"


def paragraphs_of(reply: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", reply.strip()) if p.strip()]


def closing_indexes(paragraphs: list[str]) -> list[int]:
    """Indexes of the closing paragraphs: the last few that are not clear/resume housekeeping."""
    kept = [i for i, p in enumerate(paragraphs) if not HOUSEKEEPING.search(p)]
    return kept[-CLOSING_PARAGRAPHS:]


def mask_quotes(match: re.Match) -> str:
    span = match.group(0)
    return span[0] + ("/" if span[1:2] == "/" else "") + "_" + span[-1]


def asks_user(text: str, patterns: tuple = ASKS) -> bool:
    said = SELF_ANSWERED.sub(" ", QUOTED.sub(mask_quotes, text))
    return any(pattern.search(said) for pattern in patterns)


def check(reply: str, items: list[dict]) -> str | None:
    """Return the block reason, or None. items: the ledger's items."""
    parked = {str(i.get("id")) for i in items if is_open_question(i)}
    paragraphs = paragraphs_of(reply)
    relayed = referenced_items(reply) & parked  # a parked item named anywhere in the reply
    for index in closing_indexes(paragraphs):
        paragraph = paragraphs[index]
        if not asks_user(paragraph):
            continue
        named = referenced_items(paragraph)
        if named & parked:
            continue  # an ask naming items is covered only by its own parked item
        if named:
            return REASON
        # A bare ask is covered by a parked item in its own or the preceding paragraph. A parked
        # item named further up covers only a reply/pick ask, never a should-I / want-me-to question.
        near = referenced_items("\n\n".join(paragraphs[max(index - 1, 0):index]))
        if not (near & parked or (relayed and not asks_user(paragraph, DECISION_ASKS))):
            return REASON
    return None


def names_next_action(text: str) -> bool:
    """True when the prose names a next action: a non-empty "Next:" heading whose body is not
    "nothing to do", or a non-negated start/dispatch promise."""
    if NEXT_PHRASE.search(NEGATED_READY.sub(" ", text)):
        return True
    return any(re.search(r"\w", m.group("body")) and not NOTHING_TO_DO.match(m.group("body"))
               for m in NEXT_HEADING.finditer(text))


def recent_stamp(stamp, now: datetime) -> bool:
    try:
        then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return False
    return 0 <= (now - then).total_seconds() <= REPORT_FRESH_SECONDS


def rotation_reported(data: dict, scope: str, token: str, now: datetime | None = None,
                      said: str = "") -> bool:
    """True when the ledger shows the Coordinator was told: a fresh terminal coordinator-report on
    an item in this scope, or a successor transfer recorded for this Lead. When `said` names scope
    items (#n), only a report on a named item, or one whose handoff ID `said` names, counts."""
    now = now or datetime.now(timezone.utc)
    transferred = any(r.get("old") == token and same_scope(r.get("scope"), scope) and r.get("new")
                      for r in (data.get("lead_rotations") or {}).values())
    items = list(scope_items(data, scope))
    named = referenced_items(said) & {str(i.get("id")) for i in items}
    return transferred or any(
        recent_stamp(row.get("recorded"), now)
        for item in items
        for identity, row in (item.get("coordinator_handoffs") or {}).items()
        if not named or str(item.get("id")) in named or identity in said)


def rotation_unreported(reply: str, data: dict, scope: str, token: str) -> str | None:
    """Block reason when the closing prose says the Lead is rotating but nothing tells the Coordinator.
    A held or paused scope is exempt."""
    if scope_is_held(data, scope):
        return None
    paragraphs = paragraphs_of(reply)
    closing = "\n\n".join(paragraphs[i] for i in closing_indexes(paragraphs))
    if not ROTATING.search(QUOTED.sub(mask_quotes, closing)) or rotation_reported(
            data, scope, token, said=closing):
        return None
    return ROTATION_REASON


def parse_stamp(stamp) -> datetime | None:
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def ask_not_woken(data: dict, scope: str, now: datetime | None = None) -> str | None:
    """Block reason when this scope parked an ask in the last hour and no coordinator-report handoff
    was recorded at or after it, so the live Coordinator was never woken (#1485)."""
    now = now or datetime.now(timezone.utc)
    for item in scope_items(data, scope):
        if not is_open_question(item) or not recent_stamp(item.get("asked_at"), now):
            continue
        asked = parse_stamp(item.get("asked_at"))
        woke = [parse_stamp(r.get("recorded")) for r in (item.get("coordinator_handoffs") or {}).values()]
        if not any(t and t >= asked for t in woke):
            return WAKE_REASON.format(item=item.get("id"), cmd=WAKE_CMD.format(item=item.get("id")))
    return None


def exempt_from_silence(said: str, data: dict, scope: str, token: str) -> bool:
    """A hard block, an Owner wait, or a rotation the Coordinator was told about."""
    return bool(BLOCKED.search(said) or (ROTATING.search(said) and rotation_reported(data, scope, token, said=said)))


def unstarted_next(reply: str, data: dict, scope: str, token: str = "") -> str | None:
    """Block reason when the closing prose names an unstarted next action and nothing is active."""
    items = list(scope_items(data, scope))
    if not any(is_runnable(data, i) for i in items):
        return None  # nothing runnable
    if any(is_open_question(i) for i in items):
        return None  # a parked Owner ask
    if scope_has_open_attempt(data, scope):
        return None  # a delegate or open attempt
    paragraphs = paragraphs_of(reply)
    closing = "\n\n".join(paragraphs[i] for i in closing_indexes(paragraphs))
    said = QUOTED.sub(mask_quotes, closing)
    if exempt_from_silence(said, data, scope, token) or not names_next_action(said):
        return None
    return UNSTARTED_REASON


def idle_with_queued(reply: str, data: dict, scope: str, token: str = "") -> str | None:
    """Block reason when a standing Lead ends idle while unblocked queued P1/P2 items wait. A hold
    comes only from the ledger (scope_is_held, an item's own flag, a blocked item), never from the
    reply's words (#1498); only a hard block, an Owner wait or a reported rotation exempts it."""
    if scope_is_held(data, scope) or scope_has_running_work(data, scope):
        return None
    eligible = eligible_queue(data, scope)
    if not eligible:
        return None
    if HOUSEKEEPING.search(reply):
        return None
    paragraphs = paragraphs_of(reply)
    closing = "\n\n".join(paragraphs[i] for i in closing_indexes(paragraphs))
    said = QUOTED.sub(mask_quotes, closing)
    if exempt_from_silence(said, data, scope, token):
        return None
    top = "; ".join(f"#{i['id']} {i.get('title', '')}".rstrip() for i in eligible[:MAX_REPORTED_ITEMS])
    return IDLE_QUEUED_REASON.format(items=top, first=eligible[0]["id"])


def waiting_untracked(reply: str, data: dict, scope: str, token: str, transcript_path: str) -> str | None:
    """Block reason when the closing prose waits on something, or names an unstarted next step, and
    this thread's own transcript shows no running task that could wake it (#1494). Silent on a
    hard block, Owner wait, rotation, hold or pause, a parked ask, and an unreadable transcript."""
    if scope_is_held(data, scope) or any(is_open_question(i) for i in scope_items(data, scope)):
        return None
    paragraphs = paragraphs_of(reply)
    said = QUOTED.sub(mask_quotes, "\n\n".join(paragraphs[i] for i in closing_indexes(paragraphs)))
    if exempt_from_silence(said, data, scope, token) or ROTATING.search(said) or HELD_OR_PAUSED.search(said):
        return None
    runnable = any(is_runnable(data, i) for i in scope_items(data, scope))
    if not (WAITING_ON.search(NEGATED_WAITING.sub(" ", said)) or (runnable and names_next_action(said))):
        return None
    if open_tasks(transcript_path) != set():  # None: unreadable, fail open; non-empty: a task will wake us
        return None
    return WAITING_REASON


def is_live_lead(data: dict, thread: str) -> bool:
    """A live, non-stale Lead a Coordinator launched: its predecessor chain ends at a
    Coordinator. Owner's own `hello --david` thread and its rotation successors end at a
    conductor root instead, so they are never checked; a broken chain is not checked either."""
    if not thread or thread.startswith(T3_WORKER_PREFIX):
        return False
    return is_live_lead_token(data, f"t3:{thread}")


def decide(payload: dict, thread: str, today: date) -> dict | None:
    """The hook's JSON output for this Stop event, or None to stay silent."""
    if payload.get("stop_hook_active"):
        return None
    try:
        data = load_ledger()
    except Exception:  # an unreadable ledger must never trap a session
        return None
    coordinator = is_live_coordinator(data, thread.strip())
    if not (coordinator or is_live_lead(data, thread.strip())):
        return None
    reply = payload.get("last_assistant_message")
    if reply is None:
        reply = last_reply_from_transcript(payload.get("transcript_path") or "")
    if links := unlinked_reason(reply, data.get("items", []), looks_base()):  # #1499
        append_event("lead_reply", "block", "ask_unlinked", thread.strip() or payload.get("session_id"), reply, tail=True)
        return {"decision": "block", "reason": links}
    if coordinator:
        return None  # the other rules judge a Lead's reply only
    scope = live_scope(data, f"t3:{thread.strip()}")
    token = f"t3:{thread.strip()}"
    reason, rule = check(reply, data.get("items", [])), "unparked_ask"
    if not reason:
        reason, rule = ask_not_woken(data, scope), "ask_not_woken"
    if not reason:
        reason, rule = rotation_unreported(reply, data, scope, token), "rotation_unreported"
    if not reason:
        reason, rule = unstarted_next(reply, data, scope, token), "unstarted_next"
    if not reason:
        reason, rule = idle_with_queued(reply, data, scope, token), "idle_with_queued"
    if not reason:
        reason, rule = waiting_untracked(reply, data, scope, token, payload.get("transcript_path") or ""), "waiting_untracked"
    if not reason:
        return None
    start = ROTATION_ENFORCE_FROM if rule == "rotation_unreported" else ENFORCE_FROM
    blocked = rule in BLOCK_NOW_RULES or today >= start
    append_event("lead_reply", "block" if blocked else "warn", rule,
                 thread.strip() or payload.get("session_id"), reply, tail=True)
    if blocked:
        return {"decision": "block", "reason": reason}
    return {"systemMessage": WARNING if rule == "unparked_ask"
            else f"Lead reply guard (warn only until {start.isoformat()}): {reason}"}


def main() -> None:
    out = decide(json.load(sys.stdin), os.environ.get("T3CODE_THREAD_ID", ""), date.today())
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
