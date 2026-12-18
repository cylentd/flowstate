"""The land queue (SPEC 8, 13): one writer to main at a time, shared by every checkout of a repo.

A Python port of worker-app's scripts/land-queue.ps1 that writes and reads the same tickets, so old and new
clients interoperate (SPEC 8). The queue lives in `<git common dir>/land-queue/`. A ticket is a file named
`<UTC .NET ticks, 20 digits>-<pid>.ticket` holding `{"pid", "label", "since"}` (`since` as .NET's "o" format,
7 fraction digits and a Z). The oldest live ticket holds main until it is released or its process exits.
Unreadable tickets and invalid timestamps are removed, but elapsed time never evicts a live owner.

    ticket = queue.enter(repo, "land worktree-x")
    try: ...fetch, rebase, test, build, push...
    finally: queue.leave(ticket)
"""
import contextlib
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import time

from loadgate import procs, state
from testsched.gitproc import run_process

POLL_S = 3
UTC = dt.timezone.utc
_NET_EPOCH = dt.datetime(1, 1, 1, tzinfo=UTC)    # .NET ticks count 100 ns from here
_SINCE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?$")


def utcnow():
    return dt.datetime.now(UTC)


def ticks(when):
    """.NET DateTime.Ticks of a UTC time: 100 ns units since 0001-01-01."""
    return (when.astimezone(UTC) - _NET_EPOCH) // dt.timedelta(microseconds=1) * 10


def stamp(when):
    """`when` as PowerShell's ToString("o") renders a UTC time: 2026-10-07T12:00:00.1234560Z."""
    when = when.astimezone(UTC)
    return when.strftime("%Y-%m-%dT%H:%M:%S") + f".{when.microsecond:06d}0Z"


def parse_since(text):
    """A ticket's `since` as an aware UTC datetime, or None when it is not an ISO 8601 time."""
    m = _SINCE.match(str(text).strip())
    if not m:
        return None
    base, frac, zone = m.groups()
    when = dt.datetime.strptime(base, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)
    when += dt.timedelta(microseconds=int((frac or "0")[:6].ljust(6, "0")))
    if zone and zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        when -= sign * dt.timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
    return when


def queue_dir(repo):
    """`<git common dir>/land-queue` for `repo` (any checkout or worktree of it), created."""
    out = run_process(["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                      default=subprocess.run, capture_output=True, encoding="utf-8")
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"land queue: {repo} is not a git repo: {out.stderr.strip()[:200]}")
    d = pathlib.Path(out.stdout.strip()) / "land-queue"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write(path, pid, label, when):
    body = json.dumps({"pid": pid, "label": label, "since": stamp(when)}, separators=(",", ":"))
    state.atomic_write(path, body)


def _read(path):
    """The ticket as {path, name, pid, label, since}, or None when it cannot be read."""
    try:
        t = json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
        return {"path": pathlib.Path(path), "name": pathlib.Path(path).name, "pid": int(t["pid"]),
                "label": str(t.get("label", "")), "since": parse_since(t["since"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _live(d, now):
    """Live tickets in `d`, oldest first, after removing the dead ones."""
    live = []
    for f in sorted(d.glob("*.ticket"), key=lambda p: p.name):
        t = _read(f)
        if not t or t["since"] is None or not procs.alive(t["pid"]):
            print(f"land queue: clearing a stale ticket ({f.name})")
            with contextlib.suppress(OSError):
                f.unlink()
            continue
        live.append(t)
    return live


def live(repo, now=None):
    """Live tickets for `repo`, oldest first, as dicts with path, name, pid, label, since."""
    return _live(queue_dir(repo), now or utcnow())


def enter(repo, label="land", timeout_min=20, pid=None, clock=utcnow, sleep=time.sleep, say=print):
    """Join the queue and return the ticket's path once it is at the front. Raises TimeoutError after
    `timeout_min`, having left the queue, so a caller that gives up never blocks the next one."""
    d, pid, start = queue_dir(repo), pid or os.getpid(), clock()
    path = d / f"{ticks(start):020d}-{pid}.ticket"
    _write(path, pid, label, start)
    deadline = start + dt.timedelta(minutes=timeout_min)
    said = ""
    while True:
        queue = _live(d, clock())
        names = [t["name"] for t in queue]
        if path.name not in names:    # our own ticket was cleared (a clock jump): rejoin at the back
            _write(path, pid, label, clock())
            sleep(POLL_S)
            continue
        at = names.index(path.name)
        if at == 0:
            say("land queue: main is ours")
            return path
        msg = f"land queue: #{at + 1}, waiting on {queue[0]['label']} (pid {queue[0]['pid']})"
        if msg != said:
            say(msg)
            said = msg
        if clock() > deadline:
            leave(path)
            raise TimeoutError(f"land queue: waited {timeout_min:g} min behind {queue[0]['label']}"
                               " -- gave up, nothing landed")
        sleep(POLL_S)


def leave(ticket):
    """Remove the ticket; nothing happens for an empty or already removed one."""
    if ticket:
        with contextlib.suppress(OSError):
            pathlib.Path(ticket).unlink()
