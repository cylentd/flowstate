"""Tell the scope's Coordinator when a question is answered, and list recent answers (#1520).

The page records `answer --via page`; only the Lead's wake used to hear of it, so the Coordinator's
sweep ran behind. The notice is best effort: a failed send never loses the recorded answer.
"""
from datetime import datetime, timezone

from .aliases import canon
from .conductor_registry import Fail, coordinator_for, launch_coordinator, lead_for
from .coordinator_handoffs import send_handoff, t3_cli  # noqa: F401  (t3_cli: looks_delivery reads it here)

OWN_ANSWERS = frozenset({"orchestrator", "coordinator"})  # the Orchestrator typed it, so it already knows


def notice(item):
    return (f"Flowstate #{item['id']} answered via {item.get('answered_via', '')}\n"
            f"Question: {item.get('title', '')}\nAnswer: {item.get('answer', '')}")


def answer_line(row):
    return (f"#{row['id']} {row['answered_at']} via {row.get('answered_via', '')}: "
            f"{row.get('title', '')} -> {row['answer']}")


def live_lead(data, scope):
    """Resolve the current Lead for answer delivery and exclude settled threads."""
    token = lead_for(data, scope)
    return None if token in (data.get("settled") or {}) else token


def notify_coordinator(data, item, replaced=False):
    """Send the answer notice to the scope's Coordinator, and to its Lead when the answer `replaced` one the
    Lead may be acting on (#2203). Returns warning lines, or None when sent or skipped."""
    if item.get("answered_via") in OWN_ANSWERS:
        return None
    scope = canon(data, item["repo"])
    lead = live_lead(data, scope)
    if item.get("answered_via") == "page" and not lead:
        return f"warning: no live Lead for {scope}. Answer to #{item['id']} recorded."
    recipients, warnings = {}, []  # keyed by thread, so one holding both roles is told once
    if replaced:
        if str(lead).startswith("t3:"):
            recipients[lead] = "Lead"
        else:
            warnings.append(f"warning: no live Lead thread to notify of the answer to #{item['id']}")
    if orchestrator := coordinator_for(data, scope) or launch_coordinator(data, scope):
        recipients.setdefault(orchestrator, "Orchestrator")
    else:
        warnings.append(f"warning: no Orchestrator to notify of the answer to #{item['id']}")
    for token, name in recipients.items():
        status, detail = send_handoff(token.removeprefix("t3:"), notice(item))
        if status != "sent":
            warnings.append(f"warning: {name} not notified of the answer to #{item['id']} ({status}): {detail}")
    return "\n".join(warnings) or None


def moment(text):
    """An ISO stamp as an aware UTC datetime; None when empty or unparseable."""
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def answers_since(items, since):
    """Answered items whose `answered_at` is at or after `since` (an ISO stamp), oldest first."""
    floor = moment(since)
    if floor is None:
        raise Fail(f"--since must be an ISO time such as 2026-12-11T06:40:00Z, got {since!r}", 2)
    floor = floor.replace(microsecond=0)  # `answered_at` has whole-second precision, so compare at it (#1936)
    rows = [(moment(item.get("answered_at")), item) for item in items if item.get("answer")]
    return [item for when, item in sorted((r for r in rows if r[0] and r[0] >= floor),
                                          key=lambda r: (r[0], r[1]["id"]))]
