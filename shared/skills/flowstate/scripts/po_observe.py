"""How the Leads are working: context cost per session, and work quality per key.

Read-only. Sources, all local files: Claude transcripts (token usage per turn),
the conductor ledger, and the reviewer verdicts verdict.py records.

    python po_observe.py <repo-root> [--hours 24] [--json]

Lead alarms are computed from the current snapshot when requested. JSON
returns the sorted alarm records for other status surfaces.

Context: one row per transcript touched in the window, tagged with the ledger key
it works for (the `--repo` it passes most to the ledger CLI), `ea` for the
Executive Assistant, `po` for an Orchestrator, or `worker`. ctx = the last main-thread turn, the measure
fresh-start-guard.py uses. cacheRd = total cached input re-read; the cost driver.

Work: per key, items landed in the window and their median start-to-land hours,
running items with no ledger update for STALE_HOURS, needs-david items and the
oldest one's age, and reviewer verdicts: branches reviewed, how many passed the
first review, and total fails. idle = at most IDLE_MAX_LIVE live items while more
wait on Owner.

Workers: closed attempt receipts by scope and provider, with routing flags from
the same rules as flowstate.py attempt-split.
"""
import json
import pathlib
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from flowstate_core.aliases import canon
from flowstate_core.attempt_receipts import started_at
from flowstate_core.constants import ATTEMPT_EXPIRY_HOURS
from flowstate_core.ledger_levels import EPIC, GOAL
from flowstate_core.model_fallback import DEFAULT_HOURS, SECONDS_PER_HOUR as HOUR, split
from flowstate_core.observer_sources import project_dir, read_verdicts, recent_transcripts
from flowstate_core.resume_state import PENDING, current_record
from flowstate_core.store import store_dir

STALE_HOURS = 3  # a running item silent this long has probably stalled (conductor loop is ~1 h)
# idle: this few live (running, not stale) items while more wait on Owner: the conductor
# is blocked on answers and not pulling board work (Owner, 2026-11-21: "they seem stalled")
IDLE_MAX_LIVE = 1
TOP_SESSIONS = 10  # rows in the context table; more is noise for a status line
REPO_FLAG = re.compile(r"(?:flowstate|conductor-ledger)\.py\b[^\n]*?--repo[ =]([\w.-]+)")
PO_MARKS = ("/orchestrator", "/coordinator")
PO_MARK = "/orchestrator"
DECLARED_ROLES = {"Flowstate role: Executive Assistant": "ea", "Flowstate role: Orchestrator": "po",
                  "Flowstate role: Coordinator": "po", "Flowstate role: Lead": "lead"}
MINUTE = 60  # seconds per minute
THOUSAND = 1000  # decimal k unit
MILLION = 1_000_000  # decimal M unit
ID_CHARS = 8  # short session id, as git shortens a hash
MODEL_CHARS = 16  # keep the model name aligned with the context report's column
MAX_FLAGGED = 5  # #744: cap worker detail lines for the whole section
CONTEXT_LIMIT = 150_000  # Coordinator playbook: flag a Lead above 150k current context
FIRST_PASS_FLOOR = 0.5  # Coordinator playbook: flag a first-review pass rate below half
REWORK_MIN_FAILURES = 2  # Two failures on the same branch establish repeated rework.
DEFAULT_ITEM_PRIORITY = 2  # Unranked ledger items sort between first and last priority.
UNAVAILABLE = "unavailable"

# Lower numbers appear first. Ready work and ownership go before efficiency.
IDLE_PRIORITY = 1
BLOCKED_PRIORITY = 2
UNOWNED_PRIORITY = 3
STALE_PRIORITY = 4
CONTEXT_PRIORITY = 5
REWORK_PRIORITY = 6
REVIEW_PRIORITY = 7


def iso(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def k(n):
    return f"{n / THOUSAND:.0f}k" if n < MILLION else f"{n / MILLION:.1f}M"


# ---- context -----------------------------------------------------------------

def summarise_session(lines, keys):
    """Token totals and the ledger key of one transcript, from its JSONL lines."""
    s = dict(ctx=0, peak=0, turns=0, cache_read=0, agents=0, model="", role="worker")
    repos = Counter()
    seen_messages, seen_tools = set(), set()
    declared = None
    legacy_po = False
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("isSidechain"):
            continue
        msg = r.get("message") or {}
        content = msg.get("content")
        if r.get('type') == 'assistant' and isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get('type') == 'text':
                    marker = block.get('text')
                    if isinstance(marker, str) and marker in DECLARED_ROLES:
                        declared = DECLARED_ROLES[marker]
        if r.get("type") == "user" and isinstance(content, str) and any(m in content for m in PO_MARKS):
            legacy_po = True
        u = msg.get("usage")
        if r.get("type") != "assistant" or not u:
            continue
        size = ((u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                + (u.get("cache_read_input_tokens") or 0))
        if not size:  # an API error or rate-limit stub: no request was billed
            continue
        message_id = msg.get("id")
        if not message_id or message_id not in seen_messages:
            seen_messages.add(message_id)
            s["turns"] += 1
            s["ctx"] = size
            s["peak"] = max(s["peak"], size)
            s["cache_read"] += u.get("cache_read_input_tokens") or 0
        if msg.get("model", "").startswith("claude"):
            s["model"] = msg["model"]
        for p in content or []:
            if not isinstance(p, dict) or p.get("type") != "tool_use":
                continue
            tool_id = p.get("id")
            if tool_id and tool_id in seen_tools:
                continue
            seen_tools.add(tool_id)
            if p.get("name") in ("Agent", "Task"):
                s["agents"] += 1
            cmd = str((p.get("input") or {}).get("command", ""))
            repos.update(m for m in REPO_FLAG.findall(cmd) if m in keys)
    if declared in ("ea", "po"):
        s["role"] = declared
    elif declared is None and legacy_po:
        s["role"] = "po"
    elif repos:
        s["role"] = repos.most_common(1)[0][0]
    return s


def context_rows(project_dir, keys, hours, now, *, limit=TOP_SESSIONS):
    """Latest transcript first, each with the last billed context sample."""
    transcripts = recent_transcripts(project_dir, now - hours * HOUR, limit,
                                     lambda lines: summarise_session(lines, keys))
    if transcripts is None:
        return None
    rows = []
    for name, modified, row in transcripts:
        row["id"] = name[:ID_CHARS]
        row["age_min"] = int((now - modified) / MINUTE)
        rows.append(row)
    return rows


# ---- work quality --------------------------------------------------------------

def branch_key(branch, items, keys, repo_key):
    """The ledger key a branch belongs to: an item naming it, else a key word in its name."""
    for i in items:
        if i.get("repo") in keys and branch and (i.get("branch") == branch or branch in i.get("note", "")):
            return i["repo"]
    for key in keys:
        if key != repo_key and key.split("-")[-1] in branch:
            return key
    return repo_key


def stale(updated, now):
    return now - updated > STALE_HOURS * HOUR


def work_rows(items, verdicts, keys, repo_key, hours, now):
    cut = now - hours * HOUR
    rows = {key: dict(landed=0, cycle=[], running=0, stale=0, waiting=0, oldest_h=0.0,
                      reviewed=0, first_pass=0, fails=0, reworked=0) for key in keys}
    for i in items:
        r = rows.get(i.get("repo"))
        if r is None:
            continue
        upd = iso(i["updated"])
        if i["state"] == "landed" and upd >= cut:
            r["landed"] += 1
            r["cycle"].append((upd - iso(i["started"])) / HOUR)
        elif i["state"] == "running":
            r["running"] += 1
            r["stale"] += stale(upd, now)
        elif i["state"] == "needs-david":
            r["waiting"] += 1
            r["oldest_h"] = max(r["oldest_h"], (now - upd) / HOUR)
    by_branch = {}  # every reviewer verdict, so a re-review in the window still sees its first review
    for v in verdicts:
        if v.get("by") == "reviewer" and v.get("branch"):
            by_branch.setdefault(v["branch"], []).append(v)
    for branch, recs in by_branch.items():
        recent = [v for v in recs if iso(v["time"]) >= cut]
        if not recent:
            continue
        r = rows[branch_key(branch, items, keys, repo_key)]
        r["reviewed"] += 1
        r["first_pass"] += min(recs, key=lambda v: v["time"])["verdict"] == "pass"
        failures = sum(v["verdict"] == "fail" for v in recent)
        r["fails"] += failures
        r["reworked"] += failures >= REWORK_MIN_FAILURES
    for r in rows.values():
        r["median_h"] = statistics.median(r["cycle"]) if r["cycle"] else None
        r["live"] = r["running"] - r["stale"]
        r["idle"] = r["live"] <= IDLE_MAX_LIVE and r["waiting"] > r["live"]
    return rows


# ---- Lead alarms ---------------------------------------------------------------

def alarm(key, priority, kind, summary, next_action, item_id=None):
    return dict(severity="urgent" if priority < STALE_PRIORITY else "warning", priority=priority,
                kind=kind, key=key, item_id=item_id, summary=summary, next_action=next_action)


def unmet_prerequisite(item, by_id):
    parent = by_id.get(item.get("parent"), {})
    prerequisites = [item.get("pair"), parent.get("pair"),
                     *item.get("depends_on", ()), *parent.get("depends_on", ())]
    return any(dep and by_id.get(dep, {}).get("state") != "landed" for dep in prerequisites)


def active_delegate_keys(ledger, now):
    keys = set()
    for receipt in (ledger.get("attempts") or {}).values():
        if receipt.get("outcome") != "open" or receipt.get("delivered"):
            continue
        started = started_at(receipt)
        if started is None or now - ATTEMPT_EXPIRY_HOURS * HOUR <= started.timestamp() <= now:
            keys.add(canon(ledger, (receipt.get("expected") or {}).get("scope")))
    return keys


def running_alarm(key, item, blocked, now):
    number = item["id"]
    if blocked:
        return alarm(key, BLOCKED_PRIORITY, "blocked_running",
                     f"Item #{number} is running with an unfinished prerequisite.",
                     f"Check the prerequisite and record item #{number} as blocked if it cannot proceed.", number)
    if not item.get("owner"):
        return alarm(key, UNOWNED_PRIORITY, "unowned_running", f"Running item #{number} has no recorded owner.",
                     f"Assign an owner or return item #{number} to the queue.", number)
    if stale(iso(item["updated"]), now):
        return alarm(key, STALE_PRIORITY, "stale_running",
                     f"Running item #{number} has had no ledger update for over {STALE_HOURS} hours.",
                     f"Check the owner and record the next step for item #{number}.", number)
    return None


def lead_has_work(items, running, key, delegates):
    if key in delegates:
        return True
    waiting = any(item["state"] == "blocked" or (item["state"] == "needs-david" and not item.get("answer"))
                  for item in items)
    # An owned, recent running item is evidence of activity unless a Stop was recorded.
    return waiting or any(not (record.get("state") == PENDING and record.get("stop_observed"))
                          for record in running)


def work_alarms(key, items, by_id, delegates, now):
    ready = []
    running = []
    for item in items:
        if item.get("kind") in (EPIC, GOAL) or type(item.get("id")) is not int:
            continue
        state = item["state"]
        if state == "running":
            if row := running_alarm(key, item, unmet_prerequisite(item, by_id), now):
                yield row
            else:
                running.append(current_record(item) or {})
        elif state == "queued" and not unmet_prerequisite(item, by_id):
            ready.append(item)
    if ready and not lead_has_work(items, running, key, delegates):
        first = min(ready, key=lambda item: (item.get("priority") or DEFAULT_ITEM_PRIORITY, item["id"]))
        number = first["id"]
        yield alarm(key, IDLE_PRIORITY, "idle_ready_work",
                    f"Item #{number} is ready and the Lead has no recorded work in motion.",
                    f"Confirm the Lead is idle, then start item #{number}.", number)


def current_context(key, context):
    return next((session["ctx"] for session in context if session["role"] == key), 0)


def low_first_pass(row):
    return row["reviewed"] and row["first_pass"] / row["reviewed"] < FIRST_PASS_FLOOR


def efficiency_alarms(key, row, context):
    current = current_context(key, context)
    if current > CONTEXT_LIMIT:
        yield alarm(key, CONTEXT_PRIORITY, "high_context", f"The Lead is using {k(current)} context tokens.",
                    "Record the current work and prepare a fresh Lead session.")
    if row["reworked"]:
        yield alarm(key, REWORK_PRIORITY, "repeated_rework", "The same branch failed review more than once.",
                    "Check the failed reviews and fix their findings before requesting another review.")
    elif low_first_pass(row):
        yield alarm(key, REVIEW_PRIORITY, "low_first_review_pass", "Fewer than half of first reviews passed.",
                    "Check recent review findings and run the affected checks before the next review.")


def build_alarms(ledger, keys, repo_key, context, verdicts, hours, now):
    """Build JSON-safe alarms from caller-owned snapshots, newest context first.

    Priority ascends from most urgent. Item IDs are null for scope-wide alarms.
    Readiness and activity reflect the ledger, with live host checks left to the caller.
    """
    items = ledger["items"]
    work = work_rows(items, verdicts or [], keys, repo_key, hours, now)
    return prioritize_alarms(ledger, work, context or [], now)


def prioritize_alarms(ledger, work, context, now):
    items_by_key = defaultdict(list)
    by_id = {}
    for item in ledger["items"]:
        items_by_key[item.get("repo")].append(item)
        if "id" in item:
            by_id[item["id"]] = item
    delegates = active_delegate_keys(ledger, now)
    alarms = []
    for key, row in work.items():
        alarms.extend(work_alarms(key, items_by_key[key], by_id, delegates, now))
        alarms.extend(efficiency_alarms(key, row, context))
    return sorted(alarms, key=lambda row: (row["priority"], row["key"], row["item_id"] or 0))


def alarm_line(row):
    key = row["key"]
    # Keys are normally labels. Never echo a path supplied as a misconfigured key.
    label = "Lead" if any(char in key for char in "/\\:\r\n") else key
    return f"{label} | {row['summary']} {row['next_action']}"


# ---- io ------------------------------------------------------------------------

def load_keys(root):
    """A missing config means one key; unreadable or malformed config means unknown keys."""
    for name in ("flowstate.json", "conductor-scopes.json"):
        try:
            config = json.loads((root / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return None
        if not isinstance(config, dict):
            return None
        if "scopes" in config:
            scopes = config["scopes"]
            if not isinstance(scopes, dict):
                return None
            return list(dict.fromkeys([root.name, *scopes]))
    return [root.name]


def load_ledger(repo):
    path = store_dir(cwd=repo) / "ledger.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"items": []}


def print_workers(attempts, keys, hours, cutoff):
    counts = split(attempts, cutoff)
    print(f"\nWorkers, last {hours:g} h")
    if not any(key in counts for key in keys):
        print("no closed worker attempts")
        return
    print(f"{'key':13} {'claude':>6} {'codex':>6} {'gpt%':>5} {'flagged':>7}")
    details = []
    for key in keys:
        if key not in counts:
            continue
        row = counts[key]
        claude, codex = row['claude'], row['codex']
        total = claude + codex
        percent = f"{codex / total:.0%}" if total else "-"
        flagged = row['flagged']
        print(f"{key:13} {claude:>6} {codex:>6} {percent:>5} {len(flagged):>7}")
        details.extend(flagged[:MAX_FLAGGED - len(details)])
    for row in details:
        print(f"  {row['attempt']} {row['stage']} {row['kind']} {row['model']}")


def print_context(root, keys, hours, now):
    print_context_rows(context_rows(project_dir(root), keys, hours, now), hours)


def print_context_rows(rows, hours):
    print(f"Context, sessions touched in the last {hours:g} h")
    if rows is None:
        print(UNAVAILABLE)
        return
    print(f"{'who':13} {'session':8} {'age':>5} {'model':16} {'ctx':>5} {'peak':>5} {'turns':>5} {'cacheRd':>7} {'agents':>6}")
    for s in rows[:TOP_SESSIONS]:
        print(f"{s['role']:13} {s['id']:8} {str(s['age_min']) + 'm':>5} {s['model'][:MODEL_CHARS]:16} {k(s['ctx']):>5} "
              f"{k(s['peak']):>5} {s['turns']:>5} {k(s['cache_read']):>7} {s['agents']:>6}")


def print_work(rows, hours, *, verdicts_available):
    print(f"\nWork, last {hours:g} h")
    if not verdicts_available:
        print(f"Reviewer verdicts: {UNAVAILABLE}")
    print(f"{'key':13} {'landed':>6} {'median':>6} {'running':>7} {'stale':>5} {'waiting':>7} {'oldest':>6} "
          f"{'reviewed':>8} {'1st pass':>8} {'fails':>5} {'idle':>4}")
    for key, r in rows.items():
        med = f"{r['median_h']:.0f}h" if r["median_h"] is not None else "-"
        old = f"{r['oldest_h']:.0f}h" if r["waiting"] else "-"
        reviewed, passed, failed = (r['reviewed'], r['first_pass'], r['fails']) if verdicts_available else ('-', '-', '-')
        print(f"{key:13} {r['landed']:>6} {med:>6} {r['running']:>7} {r['stale']:>5} {r['waiting']:>7} {old:>6} "
              f"{reviewed:>8} {passed:>8} {failed:>5} {'IDLE' if r['idle'] else '-':>4}")


def observe(root, keys, ledger, hours, now):
    """Read the local telemetry once for this observation."""
    verdicts = read_verdicts(root)
    context = context_rows(project_dir(root), keys, hours, now, limit=None)
    work = work_rows(ledger["items"], verdicts or [], keys, root.name, hours, now)
    return dict(context=context, work=work, verdicts_available=verdicts is not None,
                alarms=prioritize_alarms(ledger, work, context or [], now))


def greeting_observation(root, keys, ledger):
    now = time.time()
    snapshot = observe(root, keys, ledger, DEFAULT_HOURS, now)
    workers = split(ledger.get("attempts", {}), now - DEFAULT_HOURS * HOUR)
    flags = quality_flags(snapshot["context"], snapshot["work"], workers, snapshot["verdicts_available"])
    return snapshot["alarms"], flags


def quality_lines(root, keys, ledger):
    """Compact flags for greet, with missing and observed-zero sources kept apart."""
    return greeting_observation(root, keys, ledger)[1]


def quality_flags(context, work, workers, verdicts_available):
    lines = [f"Telemetry: {UNAVAILABLE}"] if context is None else []
    if context == []:
        lines.append("Telemetry: 0 recent sessions")
    if not verdicts_available:
        lines.append(f"Reviewer verdicts: {UNAVAILABLE}")
    for key, row in work.items():
        flags = flags_for_key(key, row, context or [], workers)
        if low_first_pass(row):
            flags.append(f"first-review pass rate {row['first_pass']}/{row['reviewed']}")
        if flags:
            lines.append(f"{key}: {', '.join(flags)}")
    if verdicts_available:
        lines.extend(f"{key}: 0 reviewed" for key, row in work.items() if not row['reviewed'])
    return lines


def flags_for_key(key, row, context, workers):
    flags = []
    current = current_context(key, context)
    if current > CONTEXT_LIMIT:
        flags.append(f"context {k(current)}")
    if row['stale']:
        flags.append(f"{row['stale']} stale")
    if row['idle']:
        flags.append("IDLE")
    flagged = workers.get(key, {}).get('flagged', [])
    if flagged:
        flags.append(f"{len(flagged)} worker routing flags")
    return flags


def main(argv):
    root = pathlib.Path(argv[0]).resolve() if argv and not argv[0].startswith("--") else pathlib.Path.cwd()
    hours = float(argv[argv.index("--hours") + 1]) if "--hours" in argv else DEFAULT_HOURS
    now = time.time()
    keys = load_keys(root)
    json_output = "--json" in argv
    if keys is None:
        print(json.dumps(dict(alarms=[], scopes_available=False)) if json_output
              else f"{root.name}: flags {UNAVAILABLE}")
        return
    ledger = load_ledger(root)
    snapshot = observe(root, keys, ledger, hours, now)
    alarms = snapshot["alarms"]
    if json_output:
        print(json.dumps(dict(alarms=alarms, scopes_available=True)))
        return
    if alarms:
        print("Lead alarms", *(alarm_line(row) for row in alarms), "", sep="\n")
    print_context_rows(snapshot["context"], hours)
    print_work(snapshot["work"], hours, verdicts_available=snapshot["verdicts_available"])
    print_workers(ledger.get('attempts', {}), keys, hours, now - hours * HOUR)


if __name__ == "__main__":
    main(sys.argv[1:])
