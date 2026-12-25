"""One decision reaches the user once (#2139).

A new ask is refused while another item in the same scope holds the same open ask. `--replaces` is the explicit
way to fold open asks into a bundled one; nothing is matched on similar wording.
"""
from .aliases import canon
from .authority import OWNER_HARD_GATE, authorize_decision, decision_class, identify, refuse
from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM
from .ledger_brief import one_line, open_questions
from .owner_relay import RELEASE

REPLACED_BY = "replaced_by"


def add_args(parser):
    parser.add_argument("--replaces", type=int, action="append", metavar="ID",
                        help="an open ask in this scope that this one covers; it leaves the user's list; repeatable")


def same_decision(other, item, question, decision, options, captures):
    old = other.get("decision") or {}
    kind, candidate = (decision or {}).get("kind"), (decision or {}).get("candidate")
    if (old.get("kind"), old.get("candidate")) != (kind, candidate):
        return False
    if kind == RELEASE:  # it approves one exact commit, however it is worded
        return True
    branches = {row.get("branch") for row in (item, other) if row.get("branch")}
    return (len(branches) < 2 and one_line(other["question"]) == one_line(question)
            and other.get("options", []) == options and other.get("captures", []) == captures)


def check_replaced(data, item, old, scope, decision):
    if old["id"] == item["id"]:
        raise Fail("an ask cannot replace itself", EXIT_INVALID_ITEM)
    if canon(data, old["repo"]) != scope:
        raise Fail(f"#{old['id']} belongs to {old['repo']}; an ask replaces asks in its own scope",
                   EXIT_INVALID_ITEM)
    if old.get("decision"):
        authorize_decision(data, old, scope, identify(data), "replace the ask")
    old_kind = (old.get("decision") or {}).get("kind")
    if old_kind != (decision or {}).get("kind"):
        what = f"an owner-hard-gate ({old_kind})" if decision_class(old) == OWNER_HARD_GATE else (
            f"a {old_kind} ask" if old_kind else "an ask with no approval kind")
        refuse(f"#{old['id']} is {what}; only an ask of the same approval kind replaces it")


def apply(data, item, question, decision, options, captures, replaced, stamp):
    """Refuse a repeated open ask, then take the replaced ones off the user's list. The caller saves."""
    scope = canon(data, item["repo"])
    pending = {row["id"]: row for row in open_questions(data["items"])}
    for number in replaced:
        if number not in pending:
            raise Fail(f"#{number} has no open ask to replace", EXIT_INVALID_ITEM)
        check_replaced(data, item, pending[number], scope, decision)
    for other in pending.values():
        if (other["id"] != item["id"] and other["id"] not in replaced and canon(data, other["repo"]) == scope
                and same_decision(other, item, question, decision, options, captures)):
            raise Fail(f"#{other['id']} already has this ask open, so #{item['id']} does not ask the user again. "
                       f"Use the answer on #{other['id']}. If the decision differs, say how in --question; "
                       f"if this ask takes over, add --replaces {other['id']}.", EXIT_INVALID_ITEM)
    for number in replaced:
        old, mark = pending[number], f"ask replaced by #{item['id']}"
        old.update({"state": "blocked", REPLACED_BY: item["id"], "updated": stamp,
                    "note": f"{old['note']}; {mark}" if old.get("note") else mark})
    item.pop(REPLACED_BY, None)
