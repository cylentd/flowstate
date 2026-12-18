"""Tests for the land queue (SPEC 8, 13): tickets in land-queue.ps1's exact format.
Run: python -m pytest testsched/tests/test_queue.py"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from testsched import queue  # noqa: E402

NOW = dt.datetime(2026, 10, 7, 12, 0, 0, 123456, tzinfo=dt.timezone.utc)
NET_EPOCH = dt.datetime(1, 1, 1)    # .NET ticks count 100 ns from here


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """A clone of a bare origin: the repo clients pass in."""
    git("init", "--bare", "-b", "main", str(tmp_path / "origin.git"), cwd=tmp_path)
    git("clone", str(tmp_path / "origin.git"), str(tmp_path / "clone"), cwd=tmp_path)
    git("checkout", "-b", "work", cwd=tmp_path / "clone")    # the global pre-commit hook refuses main
    git("commit", "--allow-empty", "-m", "first", cwd=tmp_path / "clone")
    return tmp_path / "clone"


@pytest.fixture
def qdir(repo):
    return queue.queue_dir(repo)


class Clock:
    """A fake UTC clock: sleeping advances it, and runs an optional hook, so no test waits."""

    def __init__(self, start=NOW, on_sleep=None):
        self.t, self.on_sleep, self.sleeps = start, on_sleep, 0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps += 1
        self.t += dt.timedelta(seconds=seconds)
        if self.on_sleep:
            self.on_sleep(self)


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def ps_ticket(qdir, when, pid, label="other", since=None):
    """A ticket as land-queue.ps1 writes it: ticks by the .NET definition, `since` as ToString("o")."""
    ticks = (when.replace(tzinfo=None) - NET_EPOCH) // dt.timedelta(microseconds=1) * 10
    name = f"{ticks:020d}-{pid}.ticket"
    stamp = (since or when).strftime("%Y-%m-%dT%H:%M:%S") + ".1234567Z"
    (qdir / name).write_text(json.dumps({"pid": pid, "label": label, "since": stamp}, separators=(",", ":")),
                             encoding="utf-8")
    return qdir / name


# ---- where the queue lives ----

def test_queue_dir_is_land_queue_in_the_git_common_dir(repo):
    d = queue.queue_dir(repo)
    assert d == (repo / ".git" / "land-queue").resolve() and d.is_dir()


def test_a_linked_worktree_shares_the_queue_dir(repo, tmp_path):
    git("worktree", "add", "-b", "feat", str(tmp_path / "wt"), cwd=repo)
    assert queue.queue_dir(tmp_path / "wt") == queue.queue_dir(repo)


# ---- the ticket a Python client writes ----

def test_enter_writes_a_ticket_named_by_net_ticks_and_pid(repo, qdir):
    path = queue.enter(repo, "land x", pid=os.getpid(), clock=Clock().now)
    ticks = (NOW.replace(tzinfo=None) - NET_EPOCH) // dt.timedelta(microseconds=1) * 10
    assert path.name == f"{ticks:020d}-{os.getpid()}.ticket"
    assert path.parent == qdir


def test_ticket_carries_exactly_pid_label_since(repo):
    path = queue.enter(repo, "land worktree-x", pid=os.getpid(), clock=Clock().now)
    body = json.loads(path.read_text(encoding="utf-8"))
    assert body == {"pid": os.getpid(), "label": "land worktree-x", "since": "2026-10-07T12:00:00.1234560Z"}


def test_ticket_since_has_seven_fraction_digits_and_a_z(repo):
    path = queue.enter(repo, "l", pid=os.getpid(), clock=Clock(NOW.replace(microsecond=0)).now)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{7}Z", json.loads(path.read_text())["since"])


def test_ticket_is_one_line_without_a_bom(repo):
    raw = queue.enter(repo, "l", pid=os.getpid(), clock=Clock().now).read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and raw.count(b"\n") <= 1


def test_enter_defaults_the_pid_to_this_process(repo):
    assert queue.enter(repo, "l", clock=Clock().now).name.endswith(f"-{os.getpid()}.ticket")


# ---- a ticket in the PowerShell format is read ----

def test_a_powershell_ticket_is_live_and_listed(repo, qdir):
    ps_ticket(qdir, NOW - dt.timedelta(minutes=1), os.getpid(), "land ps")
    got = queue.live(repo, now=NOW)
    assert [(t["label"], t["pid"]) for t in got] == [("land ps", os.getpid())]


def test_a_ticket_with_a_bom_is_read(repo, qdir):
    p = ps_ticket(qdir, NOW - dt.timedelta(minutes=1), os.getpid(), "bom")
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    assert [t["label"] for t in queue.live(repo, now=NOW)] == ["bom"]


# ---- order ----

def test_live_tickets_are_oldest_first(repo, qdir):
    ps_ticket(qdir, NOW - dt.timedelta(minutes=1), os.getpid(), "second")
    ps_ticket(qdir, NOW - dt.timedelta(minutes=5), os.getppid(), "first")
    ps_ticket(qdir, NOW - dt.timedelta(minutes=3), os.getpid(), "middle")
    assert [t["label"] for t in queue.live(repo, now=NOW)] == ["first", "middle", "second"]


def test_enter_returns_at_once_when_alone(repo):
    clock = Clock()
    queue.enter(repo, "l", clock=clock.now, sleep=clock.sleep)
    assert clock.sleeps == 0


def test_enter_waits_behind_the_oldest_live_ticket_then_goes(repo, qdir):
    blocker = ps_ticket(qdir, NOW - dt.timedelta(minutes=2), os.getpid(), "blocker")
    clock = Clock(on_sleep=lambda c: blocker.unlink(missing_ok=True) if c.sleeps == 3 else None)
    path = queue.enter(repo, "mine", clock=clock.now, sleep=clock.sleep)
    assert clock.sleeps == 3 and path.exists() and not blocker.exists()


def test_enter_says_whose_it_is_waiting_behind_once(repo, qdir):
    blocker = ps_ticket(qdir, NOW - dt.timedelta(minutes=2), os.getpid(), "land other")
    said = []
    clock = Clock(on_sleep=lambda c: blocker.unlink(missing_ok=True) if c.sleeps == 3 else None)
    queue.enter(repo, "mine", clock=clock.now, sleep=clock.sleep, say=said.append)
    assert said == [f"land queue: #2, waiting on land other (pid {os.getpid()})", "land queue: main is ours"]


def test_enter_gives_up_after_the_timeout_and_leaves_the_queue(repo, qdir):
    ps_ticket(qdir, NOW - dt.timedelta(minutes=2), os.getpid(), "land other")
    clock = Clock()
    with pytest.raises(TimeoutError, match=r"land queue: waited 20 min behind land other -- gave up, nothing landed"):
        queue.enter(repo, "mine", clock=clock.now, sleep=clock.sleep, timeout_min=20)
    assert [t["label"] for t in queue.live(repo, now=clock.t)] == ["land other"]
    assert clock.t >= NOW + dt.timedelta(minutes=20)


def test_enter_rejoins_at_the_back_when_its_ticket_is_cleared(repo, qdir):
    blocker = ps_ticket(qdir, NOW - dt.timedelta(minutes=2), os.getpid(), "blocker")

    def hook(c):
        mine = [p for p in qdir.glob("*.ticket") if p != blocker]
        if c.sleeps == 1:
            mine[0].unlink()    # a clock jump cleared our own ticket
        if c.sleeps == 3:
            blocker.unlink()
    clock = Clock(on_sleep=hook)
    path = queue.enter(repo, "mine", clock=clock.now, sleep=clock.sleep)
    assert path.exists() and json.loads(path.read_text())["label"] == "mine"


# ---- reaping ----

def test_a_ticket_whose_process_is_gone_is_reaped(repo, qdir):
    gone = ps_ticket(qdir, NOW - dt.timedelta(minutes=1), dead_pid(), "ghost")
    assert queue.live(repo, now=NOW) == [] and not gone.exists()


def test_a_ticket_older_than_30_minutes_stays_while_its_process_lives(repo, qdir):
    old = ps_ticket(qdir, NOW - dt.timedelta(minutes=31), os.getpid(), "stuck")
    assert [ticket["label"] for ticket in queue.live(repo, now=NOW)] == ["stuck"]
    assert old.exists()


def test_a_ticket_29_minutes_old_stays(repo, qdir):
    ps_ticket(qdir, NOW - dt.timedelta(minutes=29), os.getpid(), "slow")
    assert [t["label"] for t in queue.live(repo, now=NOW)] == ["slow"]


def test_an_old_since_stamp_does_not_override_a_live_owner(repo, qdir):
    p = ps_ticket(qdir, NOW - dt.timedelta(minutes=1), os.getpid(), "rejoined",
                  since=NOW - dt.timedelta(minutes=45))
    assert [ticket["label"] for ticket in queue.live(repo, now=NOW)] == ["rejoined"]
    assert p.exists()


def test_a_waiter_preserves_the_old_owner_until_its_process_dies(tmp_path, monkeypatch):
    owner_pid, waiter_pid = 101, 202
    alive = {owner_pid, waiter_pid}
    monkeypatch.setattr(queue, "queue_dir", lambda repo: tmp_path)
    monkeypatch.setattr(queue.procs, "alive", lambda pid: pid in alive)
    blocker = ps_ticket(tmp_path, NOW - dt.timedelta(minutes=31), owner_pid, "owner")
    clock = Clock(on_sleep=lambda tick: alive.discard(owner_pid))
    said = []
    ticket = queue.enter("repo", "mine", pid=waiter_pid, clock=clock.now, sleep=clock.sleep, say=said.append)
    assert clock.sleeps == 1 and ticket.exists() and not blocker.exists()
    assert said == [f"land queue: #2, waiting on owner (pid {owner_pid})", "land queue: main is ours"]


def test_an_unreadable_ticket_is_reaped(repo, qdir):
    junk = qdir / f"{1:020d}-{os.getpid()}.ticket"
    junk.write_text("{not json", encoding="utf-8")
    assert queue.live(repo, now=NOW) == [] and not junk.exists()


@pytest.mark.parametrize("since", ["not a timestamp", None])
def test_an_invalid_since_stamp_is_reaped_even_with_a_live_pid(tmp_path, monkeypatch, since):
    monkeypatch.setattr(queue.procs, "alive", lambda pid: True)
    ticket = tmp_path / "00000000000000000001-101.ticket"
    ticket.write_text(json.dumps({"pid": 101, "label": "invalid", "since": since}), encoding="utf-8")
    assert queue._live(tmp_path, NOW) == []
    assert not ticket.exists()


def test_other_files_in_the_queue_dir_are_left_alone(repo, qdir):
    (qdir / "notes.txt").write_text("x", encoding="utf-8")
    queue.live(repo, now=NOW)
    assert (qdir / "notes.txt").exists()


def test_a_reaped_head_lets_the_next_ticket_go_ahead(repo, qdir):
    ps_ticket(qdir, NOW - dt.timedelta(minutes=2), dead_pid(), "ghost")
    clock = Clock()
    queue.enter(repo, "mine", clock=clock.now, sleep=clock.sleep)
    assert clock.sleeps == 0


# ---- leaving ----

def test_leave_removes_the_ticket(repo):
    path = queue.enter(repo, "l", clock=Clock().now)
    queue.leave(path)
    assert not path.exists()


@pytest.mark.parametrize("ticket", ["", None])
def test_leave_with_no_ticket_does_nothing(ticket):
    assert queue.leave(ticket) is None


def test_leave_twice_is_quiet(repo):
    path = queue.enter(repo, "l", clock=Clock().now)
    queue.leave(path)
    assert queue.leave(path) is None and not path.exists()
