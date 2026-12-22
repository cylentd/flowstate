"""Disagree with evidence, without stalling.

One short challenge per decision, for a material conflict with measured repo evidence or VISION.md. It
never stops work: nothing here feeds the eligibility check. An override settles it in one round, and it
reopens only when the candidate commit or the evidence reference changes. An override answers no ask and
lifts no hold, so every gate still applies.
"""
import json

from .aliases import canon
from .authority import EA, LOCAL, ORCHESTRATOR, audit, bind_message, identify, owner_words, refuse, require_manager
from .conductor_registry import Fail
from .constants import CHALLENGE_FIELD_CHARS, EXIT_INVALID_ITEM
from .owner_relay import check_sha

FIELDS = ("conflict", "evidence", "alternative", "override_cost")
OPEN, OVERRIDDEN = "open", "override-confirmed"
OWNER = "owner"


def flag(field):
    return "--" + field.replace("_", "-")


def one_line(field, value):
    text = value.strip()
    if not text or len(text.splitlines()) > 1 or len(text) > CHALLENGE_FIELD_CHARS:
        raise Fail(f"{flag(field)} must be one line of 1 to {CHALLENGE_FIELD_CHARS} characters", EXIT_INVALID_ITEM)
    return text


def lines(row):
    """The challenge as it is sent: six lines at most."""
    return [f"Challenge {row['id']} on #{row['item']} (to {row['to']})", f"Conflict: {row['conflict']}",
            f"Measured evidence: {row['evidence']} [{row['evidence_ref']}]",
            f"Recommended alternative: {row['alternative']}", f"Override cost: {row['override_cost']}"]


def decided_commit(item, old, given):
    """The commit in dispute: the one the item's decision records, else the one given, else as before."""
    recorded = (item.get("decision") or {}).get("candidate")
    if recorded and given not in (None, recorded):
        raise Fail(f"#{item['id']} decides {recorded}, not {given}", EXIT_INVALID_ITEM)
    return recorded or given or (old or {}).get("candidate")


def challenge(data, item, caller, args, stamp):
    """(row, announce, changed). The same evidence and first known candidate retain the existing challenge.
    An Orchestrator challenges its EA, or the user when it has none; the EA challenges the user."""
    require_manager(data, caller, canon(data, item["repo"]), f"challenge {args.decision_id}", (ORCHESTRATOR, EA))
    decision_id = one_line("decision_id", args.decision_id)
    old = (data.get("challenges") or {}).get(decision_id)
    if old and old["item"] != item["id"]:
        raise Fail(f"decision {decision_id} belongs to #{old['item']}", EXIT_INVALID_ITEM)
    basis = {"candidate": decided_commit(item, old, check_sha(args.candidate)),
             "evidence_ref": one_line("evidence_ref", args.evidence_ref)}
    if old and old["evidence_ref"] == basis["evidence_ref"] and old["candidate"] in (None, basis["candidate"]):
        changed = old["candidate"] != basis["candidate"]
        old["candidate"] = basis["candidate"]
        return old, False, changed
    history = [*old["history"], {k: v for k, v in old.items() if k != "history"}] if old else []
    row = {"id": decision_id, "item": item["id"], "by": caller.token, "status": OPEN, "opened": stamp,
           "to": EA if caller.role == ORCHESTRATOR and caller.entry.get("reports_to") else OWNER, **basis,
           **{field: one_line(field, getattr(args, field)) for field in FIELDS}, "history": history}
    data.setdefault("challenges", {})[decision_id] = row
    return row, True, True


def override(data, row, item, caller, args, stamp):
    """Settle an open challenge at the tier it was addressed to. Returns False when already settled."""
    if row["status"] != OPEN:
        return False
    action = f"override {row['id']}"
    require_manager(data, caller, canon(data, item["repo"]), action)
    if row["to"] == EA and caller.role == ORCHESTRATOR:
        refuse(f"{caller.token} may not {action}: its Executive Assistant or the user decides")
    words = owner_words(caller, args.owner_quote, args.message, action) if row["to"] == OWNER else {}
    bind_message(data, words.get("message"), action, True)
    row.update(status=OVERRIDDEN,
               resolved={"at": stamp, "by": caller.token or LOCAL, "reason": args.reason, **words})
    audit(data, caller, f"overrode challenge {row['id']}", row["item"], args.reason, stamp)
    return True


def register(sub, locked, load, save, now, find_item):
    def run_challenge(args):
        with locked():
            data = load()
            row, announce, changed = challenge(data, find_item(data, args.item), identify(data), args, now())
            if changed:
                save(data)
        print("\n".join(lines(row)) if announce else f"{row['id']} already {row['status']}; continue unaffected work")

    def run_override(args):
        with locked():
            data = load()
            row = (data.get("challenges") or {}).get(args.decision_id)
            if row is None:
                raise Fail(f"no challenge {args.decision_id}", EXIT_INVALID_ITEM)
            if override(data, row, find_item(data, row["item"]), identify(data), args, now()):
                save(data)
        print(f"{OVERRIDDEN} {args.decision_id}")

    def run_list(args):
        rows = (load().get("challenges") or {}).values()
        print(json.dumps([row for row in rows if not args.open or row["status"] == OPEN], indent=2))

    raised = sub.add_parser("challenge", help="record one evidence-backed objection to a decision; work continues")
    raised.add_argument("item", type=int)
    raised.add_argument("--decision-id", required=True)
    for field in FIELDS:
        raised.add_argument(flag(field), required=True, help="one line")
    raised.add_argument("--evidence-ref", required=True, help="report path, commit or VISION.md line that was measured")
    raised.add_argument("--candidate", help="full SHA the decision concerns")
    raised.set_defaults(func=run_challenge)

    settled = sub.add_parser("override", help="confirm the original decision and settle its challenge")
    settled.add_argument("decision_id")
    settled.add_argument("--reason", required=True)
    settled.add_argument("--owner-quote", help="the user's exact words, when the challenge was put to the user")
    settled.add_argument("--message", help="host id of the message that holds those words")
    settled.set_defaults(func=run_override)

    listed = sub.add_parser("challenges", help="list challenges as JSON")
    listed.add_argument("--open", action="store_true")
    listed.set_defaults(func=run_list)
