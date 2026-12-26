"""Store Lead checkpoints and deliver terminal handoffs to the current Coordinator."""
import json
import os
import sys

from .aliases import canon
from .conductor_registry import (
    Fail, coordinator_for, is_coordinator, launch_coordinator, lead_for, one_thread_token, with_fix)
from .coordinator_handoffs import DELIVERY_HOLDS, UNREADABLE, claim, message, remember, send_automated as send_handoff

UNDELIVERED = ("pending", "uncertain")  # statuses where the Coordinator has not confirmed receipt
REPORT_CHARS = 1000  # a short checkpoint, with longer evidence linked from the item
RECENT_REPORTS = 10  # bound the read when a Coordinator resumes after several Leads reported


def note_fallback(row, launcher):
    """Keep the launch-time Coordinator thread on an undelivered row, so the Lead can send it directly."""
    if row["status"] in UNDELIVERED and launcher:
        row["fallback_thread"] = launcher.removeprefix("t3:")


def fallback_line(item, handoff, row):
    if row.get("detail") in DELIVERY_HOLDS:
        guidance = ("Check that the T3 CLI runs and can read the recipient with thread show."
                    if row["detail"] == UNREADABLE else "Wait for the user to respond.")
        return (f"DELIVERY PENDING for #{item} [{handoff}]: recipient {row['detail']}. {guidance} "
                "Retry the same handoff ID only after confirming the thread is clear.")
    thread = row.get("fallback_thread")
    if not thread:
        return (f"DELIVERY PENDING for #{item} [{handoff}]: no launch Orchestrator thread is recorded for this "
                "scope; ask the user which Orchestrator thread to send this report to.")
    if row["status"] == "uncertain":
        return (f"DELIVERY UNCERTAIN for #{item} [{handoff}]: first check Orchestrator thread {thread} for {handoff}; "
                "only if it is absent, send the report there with t3_thread_send (mode queue); then run "
                f"orchestrator-report with --resolve-delivery sent (found or sent) or unsent (confirmed absent, retry).")
    return (f"DELIVERY PENDING for #{item} [{handoff}]: in this turn call t3_thread_send to thread {thread} "
            f"(mode queue) with the report text and next action: {row['text']} Next action: {row['next_action']}")


def caller():
    return one_thread_token(f't3:{os.environ.get("T3CODE_THREAD_ID", "")}', "caller")


def record(data, item, text, token, now):
    scope = canon(data, item["repo"])
    if lead_for(data, scope) != token:
        raise with_fix(f"only the current Lead for {scope} can record this report",
                       f"only if the item is yours and was filed under the wrong key, run move {item['id']} --repo YOUR_SCOPE")
    if not text or len(text) > REPORT_CHARS:
        raise Fail(f"report must contain 1 to {REPORT_CHARS} characters", 2)
    if (item.get("coordinator_report") or {}).get("text") == text:
        return False
    item["coordinator_report"] = {"text": text, "recorded": now()}
    return True


def recent(data, token):
    if not is_coordinator(data, token):
        raise Fail("caller is not a registered Orchestrator", 2)
    scoped = [(canon(data, item["repo"]), item) for item in data["items"] if item.get("coordinator_report")]
    reports = [(scope, item) for scope, item in scoped if coordinator_for(data, scope) == token]
    reports.sort(key=lambda pair: (pair[1]["coordinator_report"]["recorded"], pair[1]["id"]), reverse=True)
    summaries = [report_summary(scope, item) for scope, item in reports]
    pending = [summary for summary in summaries if "pending_handoffs" in summary]
    routine = [summary for summary in summaries if "pending_handoffs" not in summary]
    return pending + routine[:RECENT_REPORTS]


def report_summary(scope, item):
    summary = dict(item=item["id"], scope=scope, text=item["coordinator_report"]["text"])
    pending = [dict(row, handoff=identity) for identity, row in item.get("coordinator_handoffs", {}).items()
               if row["status"] != "sent"]
    if pending:
        summary["pending_handoffs"] = pending
    return summary


def register(sub, locked, load, save, now, find_item):
    def write(args):
        token = caller()
        text = args.text.strip()
        action = (args.next_action or "").strip()
        if args.handoff is None and args.next_action is None and not args.resolve_delivery:
            with locked():
                data = load()
                if record(data, find_item(data, args.item), text, token, now):
                    save(data)
            return
        if args.handoff is None or not action or len(action) > REPORT_CHARS:
            raise Fail(f"a terminal report needs --handoff and --next-action (1 to {REPORT_CHARS} characters)", 2)
        terminal(args, token, text, action)

    def terminal(args, token, text, action):
        stamp = now()
        with locked():
            data = load()
            item = find_item(data, args.item)
            changed = record(data, item, text, token, now)
            prior = (item.get("coordinator_handoffs", {}).get(args.handoff) or {}).copy()
            row = remember(item, args.handoff, text, action, stamp, args.resolve_delivery)
            scope = canon(data, item["repo"])
            launcher = launch_coordinator(data, scope)
            recipient = coordinator_for(data, scope)
            thread = claim(row, recipient, token, stamp, args.resolve_delivery)
            if not thread:
                note_fallback(row, launcher)
            if changed or row != prior:
                save(data)
        if thread:
            status, detail = send_handoff(thread, message(args.item, args.handoff, row))
            with locked():
                data = load()
                row = find_item(data, args.item)["coordinator_handoffs"][args.handoff]
                if row["status"] == "sending" and row["delivery_started"] == stamp:
                    row["status"] = status
                    if detail:
                        row["detail"] = detail
                    note_fallback(row, launcher)
                    save(data)
        print(json.dumps(dict(row, handoff=args.handoff)))
        if row["status"] in UNDELIVERED:
            print(fallback_line(args.item, args.handoff, row), file=sys.stderr)

    report = sub.add_parser("orchestrator-report", aliases=["coordinator-report"],
                            help="save a Lead checkpoint or deliver a terminal handoff")
    report.add_argument("item", type=int)
    report.add_argument("--text", required=True)
    report.add_argument("--handoff", help="stable assignment or run ID for a terminal notification")
    report.add_argument("--next-action", help="the Orchestrator's next action at this terminal handoff")
    report.add_argument("--resolve-delivery", choices=("sent", "unsent"),
                        help="reconcile a previous uncertain send after checking the addressed thread")
    report.set_defaults(func=write)

    reports = sub.add_parser("orchestrator-reports", aliases=["coordinator-reports"],
                             help="read recent checkpoints for this Orchestrator's current keys")
    reports.set_defaults(func=lambda args: print(json.dumps(recent(load(), caller()))))
