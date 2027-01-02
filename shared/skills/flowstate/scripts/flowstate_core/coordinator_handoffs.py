"""Durable terminal notifications through the T3 thread-send boundary."""
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from .conductor_registry import Fail
from .store import read_user_config

HANDOFF_ID_CHARS = 256  # accommodates a host run ID or a Flowstate assignment ID
UNREADABLE = "unreadable"
WAITING = "waiting for user input"
DELIVERY_HOLDS = (WAITING, UNREADABLE)
SEND_TIMEOUT_SECONDS = 10  # queue the message without waiting for the Coordinator's turn
READ_TIMEOUT_SECONDS = 10  # a local read of one thread, bounded like the send
ABANDONED_AFTER_SECONDS = 30  # allow the send timeout and ledger acknowledgement to finish
ID_CHARS = re.compile(r"[A-Za-z0-9:._%-]+")
THREAD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_-]*")


def remember(item, identity, text, action, stamp, resolution):
    """The first terminal report for this assignment owns its notification and next action."""
    if len(identity) > HANDOFF_ID_CHARS or not ID_CHARS.fullmatch(identity):
        raise Fail("handoff must be a stable assignment or run ID", 2)
    rows = item.setdefault("coordinator_handoffs", {})
    if identity not in rows and resolution:
        raise Fail("cannot resolve a handoff that has not been recorded", 2)
    return rows.setdefault(identity, dict(text=text, next_action=action, recorded=stamp, status="pending"))


def resolve(row, resolution, stamp):
    """Recover a send only after the Lead has reconciled its outcome with the host."""
    if row["status"] == "sent":
        return
    if row["status"] == "sending":
        elapsed = datetime.fromisoformat(stamp) - datetime.fromisoformat(row["delivery_started"])
        if elapsed.total_seconds() < ABANDONED_AFTER_SECONDS:
            raise Fail("the current send may still be running", 2)
    elif row["status"] != "uncertain":
        raise Fail("this handoff has no uncertain send to resolve", 2)
    row["status"] = "sent" if resolution == "sent" else "pending"
    row.pop("detail", None)


def claim(row, recipient, caller, stamp, resolution):
    if resolution:
        resolve(row, resolution, stamp)
    if row["status"] != "pending":
        return None
    if not recipient or recipient == caller:
        row["detail"] = "no distinct live Orchestrator for this scope"
        return None
    thread_id = recipient.removeprefix("t3:")
    row.update(status="sending", thread_id=thread_id, delivery_started=stamp)
    row.pop("detail", None)
    return thread_id


def message(item, identity, row):
    return (f"Flowstate #{item} terminal handoff [{identity}]\n"
            f"{row['text']}\n\nNext action: {row['next_action']}")


def t3_cli():
    """The T3 CLI, or None. T3CODE_CLI_PATH exists only inside T3 sessions, so a scheduled process falls back to
    `t3_cli` in ~/.flowstate/config.json, then to the launcher the T3 desktop app writes in its home folder."""
    home = Path(os.path.expanduser("~"))
    configured = os.environ.get("T3CODE_CLI_PATH") or read_user_config(home).get("t3_cli")
    if configured:
        return configured
    launcher = Path(os.environ.get("T3CODE_HOME") or home / ".t3") / "bin" / ("t3.cmd" if os.name == "nt" else "t3")
    return str(launcher) if launcher.is_file() else None


def show_thread(thread_id, messages):
    """The parsed `thread show` reply, or None when the command cannot give one."""
    cli = t3_cli()
    if not cli or not THREAD_ID.fullmatch(thread_id):
        return None
    try:
        result = subprocess.run([cli, "thread", "show", "--json", "--messages", str(messages), thread_id],
                                capture_output=True, timeout=READ_TIMEOUT_SECONDS, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            return None
        return json.loads(result.stdout.decode("utf-8"))
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        return None


def read_thread(thread_id, messages):
    """(run active, waiting on a question or approval, latest message texts) from `thread show`, or None when
    unreadable."""
    view = show_thread(thread_id, messages)
    try:
        texts = [str(entry["text"]) for entry in view["messages"]]
        pending = view["thread"]["pendingRequestCount"]  # Questions and approvals alike.
        if type(pending) is not int:
            return None
        return bool(view["thread"]["activeRunId"]), pending > 0, texts
    except (KeyError, TypeError):
        return None


def idle_since(thread_id):
    """The thread's last activity stamp, only with positive evidence that it is idle and not set aside:
    nothing running or waiting, not snoozed, settled or archived. None otherwise, or when the reply is
    malformed, reports an error or is unreadable."""
    try:
        view = show_thread(thread_id, 1)
        thread = view["thread"]
        pending = thread["pendingRequestCount"]
        if (view["error"] is not None or thread["status"] != "completed"
                or any(thread[flag] is not False for flag in ("archived", "settled", "snoozed"))
                or thread["threadId"] != thread_id or thread["activeRunId"] is not None
                or type(pending) is not int or pending
                or thread.get("pendingBackgroundTasks") or thread.get("blockedOnThreadWait")):
            return None
        return thread["updatedAt"]
    except (Fail, KeyError, TypeError):
        return None


def send_hold(thread_id, read):
    """A send to a waiting thread answers its question. Require a known clear recipient."""
    view = read(thread_id)
    if view is None:
        return UNREADABLE
    return WAITING if view[1] else None


def delivery_hold(thread_id):
    try:
        return send_hold(thread_id, lambda thread: read_thread(thread, 1))
    except Fail:  # T3 CLI configuration could not be read.
        return UNREADABLE


def send_automated(thread_id, text):
    if reason := delivery_hold(thread_id):
        return "pending", reason
    return send_handoff(thread_id, text)


def send_handoff(thread_id, text):
    cli = t3_cli()
    if not cli:
        return "pending", "T3 CLI is unavailable in this session"
    if not THREAD_ID.fullmatch(thread_id):
        return "pending", "the Orchestrator thread ID is unsupported by the local T3 transport"
    try:
        # Windows may launch a .cmd shim. Only a validated thread ID goes in argv.
        result = subprocess.run([cli, "thread", "send", "--json", thread_id, "-"], input=text.encode("utf-8"),
                                capture_output=True, timeout=SEND_TIMEOUT_SECONDS, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return "pending", "the T3 send process could not start"
    except subprocess.TimeoutExpired:
        return "uncertain", "the T3 send timed out before acknowledgement"
    if result.returncode:
        return "uncertain", f"the T3 CLI exited {result.returncode} without a confirmed acknowledgement"
    return "sent", None
