"""Claude Code UserPromptSubmit hook: hold the first prompt sent into a large, idle session.

A prompt sent after IDLE_MINUTES into a session whose context is over CONTEXT_LIMIT is
probably a new task carrying the old one's context, and every turn re-reads all of it.
The hook blocks that prompt once with a note saying /clear for a new task; sending again
passes, however long after. The hold is keyed to the last reply's time, so it re-arms
only after the session answers something. A prompt no person typed (UNATTENDED_MARKERS: another
agent, a scheduled task, a wake) is never held, because nobody is there to resend it.Conductor sessions (env CLAUDE_CONDUCTOR, or a T3 Code
thread the conductor ledger lists, its session holding t3:<thread id>) are never blocked: with no
idle test, once per 25k of growth from CHECKPOINT_LIMIT, the hook adds a note to the turn telling
the conductor to save state to the ledger and vision files. From CONTEXT_LIMIT (no running item
for the repo) or CONDUCTOR_HARD_LIMIT (running work) the note also tells it to end its reply
asking the user to /clear. autoCompactWindow stays their last backstop. A T3 conductor whose
registration holds rotate (conductor-ledger.py hello --rotate) is told at those lines to rotate
to a successor thread when the host permits the launch (adapters/t3-rotation.md).
A conductor registered before rotation existed keeps the clear note until it re-runs hello --rotate.
A rotating Lead on a COMPACT_FIRST_KEYS key (trial) is first told to queue /compact to its own
thread; it rotates at the next line, after one compaction.

Never fails a prompt by error: anything unexpected exits 0 with no output.
Test override: FRESH_START_STATE_DIR (where holds are recorded).
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"

from . import BUNDLED_CLI, TOKENS_PER_K  # noqa: E402
from .conductor_id import conductor_repo, read_ledger, retired_notice  # noqa: E402

# Usage analysis 2026-10-09: main-thread median context was 232k; 150k keeps most single
# tasks below the line while catching sessions that carried several tasks.
CONTEXT_LIMIT = 150_000
# The session's prompt cache lives 1 hour; past it the next turn re-writes the whole
# context at 2x input price, so the idle gap is also when a fresh start is cheapest.
IDLE_MINUTES = 60
# Conductors ran unchecked from 2026-11-14 to 11-19: one session cost 22% of a week's usage,
# median context 196k over 2870 turns (2026-11-19). Their state lives in the ledger and
# VISION.md, so a restart costs little. A conductor is held at CONTEXT_LIMIT when nothing runs.
# With running work a /clear strands its notifications, so the hold waits for this higher line.
# It sits under the launcher's 200k autocompact window, so the hold fires before a compaction.
# A compaction restarts at about 85k (measured on 9 compactions, 2026-11-19), a /clear at 64k.
CONDUCTOR_HARD_LIMIT = 190_000
# A conductor is held again each time its context grows by this much, not on every prompt.
# Under the gap between the two limits, so the running-work hold still fires after the clean one.
CONDUCTOR_BAND = 25_000
# A conductor restarts at 64k to 89k, so a note from 100k fires only after real growth. The
# checkpoint notes at 100k, 125k (and 150k when work is running) make the conductor write state
# down long before a clear, so a clear is always safe. The clear line is below.
CHECKPOINT_LIMIT = 100_000
# A running item untouched this long is a dead worker, not work in flight.
RUNNING_STALE_HOURS = 24
# Trial, Owner 2026-12-03: a Lead on these keys compacts once at its first rotate line, then
# rotates at the next. Audit of 72 Leads: a rotation cost 0.52M weighted (startup 0.30M, old
# thread 0.22M); a compaction restarts at about 85k, like a successor after startup. One
# compaction only, so a summary is never summarised again. Test override: same env name.
COMPACT_FIRST_KEYS = {k.strip() for k in os.environ.get("FLOWSTATE_COMPACT_FIRST", "demo-app").split(",")}

# #2216: the hold warns a person once, who resends. A prompt no person typed has nobody to
# resend it, so it is never held. Each pattern matches the start of the prompt only, so a person
# quoting one later in their own text is still held. Texts taken from real transcripts, 2026-12-24.
AGENT_SENT_MARKER = re.compile(r'\[T3 Code: the agent in T3 thread "[^"\n]+"(?: on linked environment '
                               r'"[^"\n]+")? sent this message, not the user\.\]')
T3_TOOLS_MARKER = re.compile(re.escape(
    "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]"))
SCHEDULED_TASK_MARKER = re.compile(
    r'\[T3 Code: scheduled task "[^"\n]+" sent this prompt, not the user typing in this chat\.\]')
DELEGATE_WAKE_MARKER = re.compile(r"Delegated task node:delegated-task:\S+ ")
PR_UPDATE_MARKER = re.compile(r"Update on pull request #\d+ \(\S+\), which T3 Code is watching for you:")
PR_CLOSED_MARKER = re.compile(r"Pull request #\d+ \(\S+\) was [^\n]*so T3 Code stopped watching it\.")
THREAD_ENDED_MARKER = re.compile(r"The thread you launched, \[[^\n]*\]\(t3-thread://\S+\), ended: ")
TASK_NOTIFICATION_MARKER = re.compile(r"<task-notification>")
UNATTENDED_MARKERS = (AGENT_SENT_MARKER, T3_TOOLS_MARKER, SCHEDULED_TASK_MARKER, DELEGATE_WAKE_MARKER,
                      PR_UPDATE_MARKER, PR_CLOSED_MARKER, THREAD_ENDED_MARKER, TASK_NOTIFICATION_MARKER)


def parse_ts(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def compactions(transcript):
    """How many times this session compacted. Parsed, not substring-matched: a tool result
    that prints the word must not count."""
    count = 0
    with open(transcript, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"compact_boundary"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            count += r.get("type") == "system" and r.get("subtype") == "compact_boundary"
    return count


def last_main_turn(transcript):
    """(context tokens, time) of the last main-thread reply, or None after a compact."""
    last = None
    with open(transcript, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("type") == "system" and r.get("subtype") == "compact_boundary":
                last = None
                continue
            if r.get("type") != "assistant" or r.get("isSidechain"):
                continue
            u = (r.get("message") or {}).get("usage")
            if not u or not r.get("timestamp"):
                continue
            ctx = (u.get("input_tokens", 0) + (u.get("cache_creation_input_tokens") or 0)
                   + (u.get("cache_read_input_tokens") or 0))
            last = (ctx, parse_ts(r["timestamp"]))
    return last


def unattended(prompt):
    """True when the prompt opens with a marker of a message no person typed."""
    return any(marker.match(prompt) for marker in UNATTENDED_MARKERS)


def state_file(session):
    root = Path(os.environ.get("FRESH_START_STATE_DIR")
                or Path.home() / ".claude" / "state" / "fresh-start")
    return root / f"{session}.held"


def already_held(path, last_reply):
    """True if this idle stretch (identified by the last reply's time) was held before.
    A time window failed: a resend after RESEND_MINUTES was held again, in a loop."""
    try:
        return parse_ts(path.read_text(encoding="utf-8").strip()) == last_reply
    except (OSError, ValueError):
        return False


def running_items(data, repo, now):
    """Ledger items for the repo that are running and were touched within RUNNING_STALE_HOURS."""
    count = 0
    for item in data.get("items") or []:
        if item.get("repo") != repo or item.get("state") != "running":
            continue
        try:
            fresh = now - parse_ts(item["updated"]) < dt.timedelta(hours=RUNNING_STALE_HOURS)
        except (KeyError, ValueError):
            fresh = True
        count += fresh
    return count


def rotating_token(data, repo):
    """t3:<thread id> when this session is the live T3 conductor of repo and its registration
    opted in with rotate; else None. An env-launched conductor has no thread, so it clears."""
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    entry = (data.get("conductors") or {}).get(repo) or {}
    token = f"t3:{thread}"
    if thread and entry.get("rotate") and token in str(entry.get("session", "")).split():
        return token
    return None


def persona_name(data, repo):
    """The scope's optional persona.name from flowstate.json in the registration's folder, else None."""
    path = ((data.get("conductors") or {}).get(repo) or {}).get("path")
    if not path:
        return None
    try:
        scopes = json.loads((Path(path).expanduser() / "flowstate.json").read_text(encoding="utf-8")).get("scopes")
        name = scopes[repo]["persona"]["name"]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    return name.strip() if isinstance(name, str) and name.strip() else None


def is_chained_lead(data, repo):
    """True when the repo's registration names a predecessor: a Lead a Coordinator launched or a
    successor. It reaches Owner through its Coordinator. A root registration may address him.
    Only the T3 thread that holds the registration counts: a terminal session on the same key
    (no thread, or another thread) keeps the root wording."""
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    entry = (data.get("conductors") or {}).get(repo) or {}
    held = bool(thread) and f"t3:{thread}" in str(entry.get("session", "")).split()
    return held and bool(entry.get("predecessor"))


def compact_note(k, rotate, save):
    """The once-per-session compaction a trial Lead runs instead of its first rotation."""
    thread = rotate.removeprefix("t3:")
    keep = ("scope key, each running item with its attempt id, checkout, brief "
            "and report paths, parked items, open decisions, the next 3 items")
    return (f"Lead at {k}k context: compact once instead of rotating (trial). Before you answer, "
            f"{save}. Answer, then in this same turn call t3_thread_send with threadId "
            f'"{thread}", mode "queue" and message "/compact Keep: {keep}." It runs after this '
            "turn. On your first turn after it, re-run takeover --repo <scope> and "
            "list --repo <scope> --running before acting. If the send is refused, rotate "
            "instead (continuous.md). Your next rotate line rotates.")


def conductor_note(session, ctx, running, rotate=None, lead=False, compacted=0, compact_first=False,
                   persona=None):
    """Text to inject into a conductor's turn, once per CONDUCTOR_BAND of growth, or None.
    Only the conductor can write the ledger and vision files, so the hook asks it to, in the
    same turn as the user's prompt, instead of blocking the prompt. From CHECKPOINT_LIMIT the
    note is a checkpoint; from the clear line it is a flush followed by a clear."""
    limit = CONDUCTOR_HARD_LIMIT if running else CONTEXT_LIMIT
    if ctx < CHECKPOINT_LIMIT:
        return None
    band = ctx // CONDUCTOR_BAND
    # Bands restart after a compaction: the old marker would silence every checkpoint below it.
    marker = state_file(f"{session}.c{compacted}" if compacted else session)
    try:
        if int(marker.read_text(encoding="utf-8").strip()) >= band:
            return None
    except (OSError, ValueError):
        pass
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(str(band), encoding="utf-8")
    k = ctx // TOKENS_PER_K
    save = ("make sure every ledger note is current, and write each decision the user gave that is "
            "not yet in a ledger item or the vision file as a vision line or ledger note")
    if ctx < limit:
        return f"Checkpoint at {k}k context. Before you answer, {save}. Then answer."
    if rotate and compact_first and not compacted:
        # Asked once only: if the queued /compact never ran, the next line rotates instead.
        asked = state_file(f"{session}.compact-asked")
        if not asked.exists():
            asked.write_text(str(ctx), encoding="utf-8")
            return compact_note(k, rotate, save)
    if rotate:
        # A conductor works continuously. It hands its scope to a successor
        # thread instead of stopping for a clear, so the running items go in the handoff.
        busy = f" with {running} running item(s), to name in the handoff" if running else ""
        # 2026-11-25: a Lead that followed this note without the settle step and the title left
        # its old thread active under a free-form name, so both are spelled out here. The T3
        # wording sits in this branch only: rotate is set for a T3 Lead registered with --rotate.
        return (f"Lead at {k}k context{busy}: rotate (continuous.md, adapters/t3-rotation.md). "
                f"Before you answer, {save} and write the handoff (15 lines or fewer). "
                'Launch only when the user has requested a new thread. If that request is missing, '
                'report the pending launch to the Orchestrator or user. With the request, launch '
                'a successor with t3_thread_launch using the Flowstate Lead route in '
                'shared/model-routing.md. Honor any explicit user override that applies to this launch. '
                'Set modelSelection.options using reasoningEffort: "low" for the Codex default '
                'or effort: "medium" for a Claude override without a specified effort. '
                f'Title it "Lead · {persona or "<scope>"} #<n+1>" (n is '
                f'your lead in who --json --all; message "Resume Flowstate Lead <scope>, '
                f'successor of {rotate}; read handoff <ref>. Read adapters/t3-successor.md."), run '
                f'`python "{BUNDLED_CLI}" handoff --from {rotate} --to t3:<new id> '
                f"--note <handoff or path>` (legacy: conductor-ledger.py handoff) yourself, "
                f"retire only legacy interval heartbeat tasks and keep wake tasks, including paused wakes. "
                f"Settle this thread with "
                f't3_thread_organize action "settle" and no threadId, and end the reply with the '
                f"successor link. The successor never takes the key itself.")
    if lead:
        # Item (c), 2026-11-26: a Lead that is not a chain root has no line to Owner. It records
        # the need in its ledger item note and the Coordinator asks (continuous.md).
        ask = ('record "clear needed" in your ledger item note so the Orchestrator asks the user '
               "to clear; do not address the user yourself")
        busy = f" with {running} running item(s)" if running else ", ledger clean"
        return f"Lead at {k}k context{busy}. Before you answer, {save}. Answer, then {ask}."
    if running:
        return (f"Lead at {k}k context with {running} running item(s). Before you answer, "
                f"{save}. Answer, name the running items, and say a clear strands their "
                f"notifications: clear when they land, or park them in the ledger first.")
    return (f"Lead at {k}k context, ledger clean. Before you answer, {save}. Answer, then "
            f"end the reply with: Next task: /clear first. The ledger and vision files restore.")


def decide(payload, now):
    """Return (kind, text): kind "block" holds the prompt, "context" adds text to the turn.
    None lets the prompt through."""
    data = read_ledger()
    if notice := retired_notice(data):
        return 'context', notice
    session = payload.get("session_id") or ""
    transcript = payload.get("transcript_path") or ""
    if not session or not os.path.isfile(transcript):
        return None
    turn = last_main_turn(transcript)
    if not turn:
        return None
    ctx, at = turn
    repo = conductor_repo(data)
    if repo:
        note = conductor_note(session, ctx, running_items(data, repo, now),
                              rotating_token(data, repo), is_chained_lead(data, repo),
                              compactions(transcript), repo in COMPACT_FIRST_KEYS,
                              persona_name(data, repo))
        return ("context", note) if note else None
    idle = now - at
    if unattended(str(payload.get("prompt") or "")):
        return None
    if ctx < CONTEXT_LIMIT or idle < dt.timedelta(minutes=IDLE_MINUTES):
        return None
    marker = state_file(session)
    if already_held(marker, at):
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(at.isoformat(), encoding="utf-8")
    return ("block", f"Held once: {ctx // TOKENS_PER_K}k context, idle {int(idle.total_seconds() // 60)} min. "
            f"New task: /clear, then send it. Same task: send it again.")


def main():
    payload = json.loads(sys.stdin.read())
    result = decide(payload, dt.datetime.now(dt.timezone.utc))
    if not result:
        return
    kind, text = result
    if kind == "block":
        print(json.dumps({"decision": "block", "reason": text}))
    else:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
