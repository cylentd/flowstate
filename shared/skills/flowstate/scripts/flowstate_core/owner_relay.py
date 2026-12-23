"""Decision kinds on asks, and the receipt for a decision the user gave in an agent thread.

`relay-owner` stores the user's exact words against one item, one question and one candidate commit.
`owner-approval` is the downstream check. It passes only for that commit, so a new candidate needs a
new decision. The CLI records who relayed which message; it cannot read the host to confirm the words.
"""
import json
import re

from .aliases import canon
from .authority import (
    DECISION_KINDS, EA, LOCAL, OPERATIONAL, ORCHESTRATOR, OWNER_CHANNELS, OWNER_HARD_GATE, audit, authorize_answer,
    authorize_decision, bind_message, decision_class, identify, owner_words, refuse, require_manager)
from .conductor_registry import Fail
from .constants import EXIT_ALREADY_ANSWERED, EXIT_INVALID_ITEM

APPROVE, REJECT = VERDICTS = ("approve", "reject")
RELAYED = "owner-relay"
RELEASE = "prod-release"
NEEDS_CANDIDATE = (RELEASE, "limit-change")  # Each approves one exact diff.
FULL_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
# A bare yes, or a picked option as the page writes it: "approve: <option text>".
DIRECT_YES = re.compile(r"\s*(?:(?:yes|approved?)\s*[.!]?\s*$|approve:)", re.IGNORECASE)


def check_sha(value):
    if value is not None and not FULL_SHA.fullmatch(value):
        raise Fail(f"--candidate must be a full lowercase commit SHA, got {value!r}", EXIT_INVALID_ITEM)
    return value


def add_ask_args(parser):
    parser.add_argument("--decision", choices=sorted(DECISION_KINDS), help="what is being decided; sets who may answer")
    parser.add_argument("--candidate", help="full SHA of the commit being decided")


def ask_decision(data, item, args):
    """The decision record a new ask stores, or None. A hard gate is never asked again as less, answered
    or not. `round` tells two asks of the same commit apart."""
    if item.get("decision") or args.decision:
        authorize_decision(data, item, canon(data, item["repo"]), identify(data), "set the decision")
    kind, candidate = args.decision, check_sha(args.candidate)
    if DECISION_KINDS.get(kind) == OPERATIONAL:
        raise Fail(f"{kind} is decided by the Lead or Orchestrator: record it with `set {item['id']} --note`, "
                   "do not park it", EXIT_INVALID_ITEM)
    if decision_class(item) == OWNER_HARD_GATE and kind != item["decision"]["kind"] and not (
            item.get("answer") and DECISION_KINDS.get(kind) == OWNER_HARD_GATE):
        refuse(f"#{item['id']} is an owner-hard-gate ({item['decision']['kind']}) and never becomes a weaker ask; "
               "file a new item for another question")
    if kind in NEEDS_CANDIDATE and not candidate:
        raise Fail(f"--decision {kind} needs --candidate with the full commit SHA", EXIT_INVALID_ITEM)
    if candidate and not kind:
        raise Fail("--candidate needs --decision", EXIT_INVALID_ITEM)
    earlier = (item.get("decision") or {}).get("round", 0)
    return {"kind": kind, "candidate": candidate, "round": earlier + 1} if kind else None


def ask_options(decision, options):
    """A release ask always offers `approve`, so a direct answer can be checked by machine."""
    if (decision or {}).get("kind") != RELEASE:
        return options
    if options and APPROVE not in [option["key"] for option in options]:
        raise Fail(f"a {RELEASE} ask needs an option with key {APPROVE}", EXIT_INVALID_ITEM)
    blank = {"cost": "", "recommended": False, "why": ""}
    return options or [{"key": APPROVE, "text": "Release this commit", "effect": "It goes live", **blank},
                       {"key": REJECT, "text": "Do not release it", "effect": "The live version stays", **blank}]


def already_answered(item):
    """True when the ask holds an answer. Fails when the item has no question."""
    if item.get("answer") and (item.get("question") or item["state"] == "needs-david"):
        return True
    if item["state"] != "needs-david":
        raise Fail(f"item {item['id']} has no open question", EXIT_INVALID_ITEM)
    return False


def store_answer(item, text, via, stamp):
    item["question"] = item.get("question") or item["title"]
    item.update({"answer": text, "answered_via": via, "answered_at": stamp, "state": "queued", "updated": stamp})
    item.pop("acted_at", None)


def answer(data, item, args, stamp, env=None):
    """Record a direct or steering answer after checking who may give it."""
    caller = identify(data, env)
    authorize_answer(data, item, canon(data, item["repo"]), args.via, caller)
    store_answer(item, args.text, args.via, stamp)
    audit(data, caller, "answered", item["id"], args.text, stamp)
    if stage := getattr(args, "stage", None):  # the look page records its pending delivery in the caller's save
        stage(data, item)


def relay(data, item, caller, args, stamp):
    """Record the user's words as this ask's answer, from the thread the user talks to."""
    action = f"relay the user's answer to #{item['id']}"
    require_manager(data, caller, canon(data, item["repo"]), action, (EA, ORCHESTRATOR))
    words = owner_words(caller, args.quote, args.message, action)
    decision = item.get("decision") or {}
    candidate = check_sha(args.candidate)
    if candidate != decision.get("candidate"):
        raise Fail(f"#{item['id']} asks about candidate {decision.get('candidate') or 'none'}, not "
                   f"{candidate or 'none'}; ask again for the new commit", EXIT_INVALID_ITEM)
    bind_message(data, args.message, f"#{item['id']}", decision_class(item) == OWNER_HARD_GATE, **decision,
                 quote=args.quote, verdict=args.verdict)
    store_answer(item, args.quote, RELAYED, stamp)
    item["owner_relay"] = {**words, "verdict": args.verdict, "by": caller.token, "kind": decision.get("kind"),
                           "candidate": candidate, "round": decision.get("round"), "recorded": stamp}
    audit(data, caller, f"relayed {args.verdict}", item["id"], args.quote, stamp)


def relay_problem(item, candidate):
    receipt = item.get("owner_relay") or {}
    expected = {"round": item["decision"].get("round"), "candidate": candidate, "kind": item["decision"]["kind"],
                "quote": item["answer"]}
    if item.get("answered_via") != RELAYED or any(receipt.get(key) != value for key, value in expected.items()):
        return "no relay receipt matches this ask"
    return None if receipt.get("verdict") == APPROVE else "the user rejected it"


def approval_problem(item, candidate, kind=None):
    """Why this item holds no approval from the user for this commit, or None when it does."""
    decision = item.get("decision") or {}
    if decision_class(item) != OWNER_HARD_GATE:
        return "its ask is not an owner-hard-gate"
    if kind and decision["kind"] != kind:
        return f"its ask is about {decision['kind']}, not {kind}"
    if decision.get("candidate") != candidate:
        return f"its ask is about {decision.get('candidate') or 'no commit'}, not {candidate}"
    if not item.get("answer"):
        return "the user has not answered"
    if item.get("answered_via") in OWNER_CHANNELS:
        return None if DIRECT_YES.match(item["answer"]) else f"the answer is not a plain approval: {item['answer']}"
    return relay_problem(item, candidate)


def register(sub, locked, load, save, now, find_item, notify):
    def run_relay(args):
        with locked():
            data = load()
            item = find_item(data, args.id)
            if already_answered(item):
                print(f"already answered via {item.get('answered_via', '')}: {item['answer']}")
                return EXIT_ALREADY_ANSWERED
            caller = identify(data)
            relay(data, item, caller, args, now())
            save(data)
        print(json.dumps(item["owner_relay"]))
        if caller.role == EA:  # An Orchestrator that relayed it already knows.
            notify(data, item)
        return 0

    def run_approval(args):
        item = find_item(load(), args.id)
        if problem := approval_problem(item, check_sha(args.candidate), args.decision):
            refuse(f"#{args.id} is not approved: {problem}")
        print(f"approved #{args.id} {item['decision']['kind']} {args.candidate}")

    told = sub.add_parser("relay-owner", help="record the user's exact words as the answer to one ask")
    told.add_argument("id", type=int)
    told.add_argument("--quote", required=True, help="the user's exact words")
    told.add_argument("--message", required=True, help="host id of the message that holds those words")
    told.add_argument("--verdict", required=True, choices=VERDICTS)
    told.add_argument("--candidate", help="the full SHA the ask names; required when it names one")
    told.set_defaults(func=run_relay)

    check = sub.add_parser("owner-approval", help="exit 0 only when the user approved this item for this commit")
    check.add_argument("id", type=int)
    check.add_argument("--candidate", required=True)
    check.add_argument("--decision", choices=sorted(k for k, v in DECISION_KINDS.items() if v == OWNER_HARD_GATE))
    check.set_defaults(func=run_approval)
