"""#798 U11: ticket commands. A ticket is one ledger item with a lease, an inbox and a root."""
import json
import subprocess
import sys
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
import ticket  # noqa: E402
from flowstate_core.conductor_registry import Fail  # noqa: E402
from flowstate_core.constants import EXIT_ALREADY_ANSWERED, EXIT_BUSY, EXIT_INVALID_ITEM  # noqa: E402

SESSION_A, SESSION_B, COORD = "t3:aaa", "t3:bbb", "t3:coord"
LEASE_SLACK_SECONDS = 30  # a wake's expiry is stamped moments before the test reads the clock
WAKE_MAX_LINES, WAKE_MAX_CHARS = 25, 2000  # the #798 U11 output contract
LEASE_CAP_SECONDS = 600  # P6: lease default at most 10 minutes
LONG_TEXT = "Verify the contract between model and view. " * 8
PAST = "2000-01-01T00:00:00Z"


class Tickets:
    """tk(*args) runs `ticket <args>`; tk.data() reads the ledger; tk.edit(fn) rewrites it.

    `authority` uses default store discovery and runs as the named thread in these fixtures.
    """

    def __init__(self, resolved, discovering, path):
        self.resolved, self.discovering, self.path = resolved, discovering, path

    def __call__(self, *args):
        if args[0] == "authority":
            session = args[args.index("--session") + 1]
            return self.discovering(session.removeprefix("t3:"), "ticket", *args)
        return self.resolved("ticket", *args)

    def data(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def edit(self, change):
        loaded = self.data()
        change(loaded)
        self.path.write_text(json.dumps(loaded), encoding="utf-8")


@pytest.fixture
def tk(ledger, installed_home, repo):
    # Default discovery creates the store; later ticket calls get its path and skip the Git lookups.
    assert ledger("coordinator", "--session", f"Coord {COORD}").returncode == 0
    store = repo / ".flowstate"
    script = installed_home / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
    env = dict(sandbox_env(installed_home), FLOWSTATE_DIR=str(store))
    def discover(thread, *args):
        return run([script, *args], dict(sandbox_env(installed_home), T3CODE_THREAD_ID=thread), repo)
    return Tickets(lambda *args: run([script, *args], env, repo), discover, store / "ledger.json")


@pytest.fixture
def tid(tk):
    done = tk("open", "--repo", "app", "--title", "Ship it", "--root", COORD, "--session", COORD,
              "--ac", "first", "--ac", "second")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def open_as(tk, installed_home, repo):
    """open_as(thread, *extra) runs `ticket open --root COORD` with T3CODE_THREAD_ID=thread (None: unset)."""
    script = installed_home / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"

    def call(thread, *extra):
        env = sandbox_env(installed_home)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        return run([script, "ticket", "open", "--repo", "app", "--title", "T", "--root", COORD, *extra], env, repo)
    return call


def wake(tk, tid, session, *extra):
    return tk("wake", tid, "--session", session, *extra)


def test_open_stores_the_ticket_fields(tk, tid):
    item = tk.data()["items"][0]
    assert [ac["text"] for ac in item["acs"]] == ["first", "second"]
    assert (item["workers"], item["inbox"], item["seen"], item["lock"]) == ([], [], [], None)
    assert item["authority"]["root"] == COORD


def test_open_refuses_a_root_that_is_not_a_live_registration(tk):
    done = tk("open", "--repo", "app", "--title", "T", "--root", "t3:nobody", "--session", "t3:nobody")
    assert done.returncode == 2 and "not a live orchestrator" in done.stderr


def test_open_by_the_root_thread_succeeds(tk, open_as):
    done = open_as("coord")  # env t3:coord equals --root
    assert done.returncode == 0, done.stderr
    assert tk.data()["items"][0]["authority"]["root"] == COORD


def test_open_by_a_session_flag_equal_to_root_succeeds_without_env(tk, open_as):
    done = open_as(None, "--session", COORD)
    assert done.returncode == 0, done.stderr
    assert len(tk.data()["items"]) == 1


@pytest.mark.parametrize("thread, extra", [("other", ()), ("other", ("--session", COORD)), (None, ()),
                                           (None, ("--session", SESSION_A))])
def test_open_refuses_a_caller_that_is_not_the_root(tk, open_as, thread, extra):
    before = tk.path.read_bytes()
    done = open_as(thread, *extra)
    assert done.returncode == 2 and "must be --root" in done.stderr
    assert len(done.stderr.strip().splitlines()) == 1
    assert tk.path.read_bytes() == before


def test_wake_takes_the_lease_and_the_same_session_renews_it(tk, tid):
    first = wake(tk, tid, SESSION_A)
    assert first.returncode == 0, first.stderr
    assert tk.data()["items"][0]["lock"]["holder"] == SESSION_A
    assert wake(tk, tid, SESSION_A).returncode == 0


def test_wake_by_another_session_is_busy_and_takes_nothing(tk, tid):
    wake(tk, tid, SESSION_A)
    loser = wake(tk, tid, SESSION_B)
    assert loser.returncode == EXIT_BUSY and "busy" in loser.stdout
    assert tk.data()["items"][0]["lock"]["holder"] == SESSION_A


def test_busy_wake_queues_its_event_in_the_inbox(tk, tid):
    wake(tk, tid, SESSION_A)
    wake(tk, tid, SESSION_B, "--task", "w1")
    assert [event["task"] for event in tk.data()["items"][0]["inbox"]] == ["w1"]


def test_a_winning_wake_with_a_task_records_the_event(tk, tid):
    won = wake(tk, tid, SESSION_A, "--task", "w1")
    assert won.returncode == 0, won.stderr
    assert [event["task"] for event in tk.data()["items"][0]["inbox"]] == ["w1"]
    assert "inbox 1" in won.stdout


def test_wake_sets_the_lease_expiry_to_now_plus_the_lease(tk, tid):
    wake(tk, tid, SESSION_A)
    expires = datetime.fromisoformat(tk.data()["items"][0]["lock"]["expires"].replace("Z", "+00:00"))
    remaining = (expires - datetime.now(timezone.utc)).total_seconds()
    assert abs(remaining - ticket.LEASE_SECONDS) <= LEASE_SLACK_SECONDS


def test_wake_takes_an_expired_lease(tk, tid):
    wake(tk, tid, SESSION_A)
    tk.edit(lambda d: d["items"][0]["lock"].update(expires=PAST))
    assert wake(tk, tid, SESSION_B).returncode == 0
    assert tk.data()["items"][0]["lock"]["holder"] == SESSION_B


def test_of_two_concurrent_wakes_exactly_one_wins(tk, tid, installed_home, repo):
    script = installed_home / ".claude/skills/flowstate/scripts/flowstate.py"
    args = [sys.executable, str(script), "ticket", "wake", tid, "--session"]
    env = sandbox_env(installed_home)
    procs = [subprocess.Popen([*args, who], cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True) for who in (SESSION_A, SESSION_B)]
    codes = {who: proc.wait() for who, proc in zip((SESSION_A, SESSION_B), procs)}
    for proc in procs:
        proc.stdout.close(), proc.stderr.close()
    assert sorted(codes.values()) == [0, EXIT_BUSY]
    winner = next(who for who, code in codes.items() if code == 0)
    assert tk.data()["items"][0]["lock"]["holder"] == winner


def test_a_duplicate_event_is_a_no_op(tk, tid):
    assert "queued" in tk("event", tid, "--task", "w1", "--kind", "done").stdout
    again = tk("event", tid, "--task", "w1", "--kind", "done")
    assert again.returncode == 0 and "duplicate" in again.stdout
    assert len(tk.data()["items"][0]["inbox"]) == 1


def test_an_event_already_processed_is_a_no_op(tk, tid):
    wake(tk, tid, SESSION_A)
    tk("event", tid, "--task", "w1", "--kind", "done")
    assert tk("ack", tid, "--session", SESSION_A, "--task", "w1").returncode == 0
    assert "duplicate" in tk("event", tid, "--task", "w1", "--kind", "done").stdout
    item = tk.data()["items"][0]
    assert (item["inbox"], item["seen"]) == ([], ["w1"])


def test_release_refuses_while_the_inbox_has_events(tk, tid):
    wake(tk, tid, SESSION_A)
    tk("event", tid, "--task", "w1", "--kind", "done")
    refused = tk("release", tid, "--session", SESSION_A)
    assert refused.returncode == 2 and "inbox" in refused.stderr
    tk("ack", tid, "--session", SESSION_A, "--task", "w1")
    assert tk("release", tid, "--session", SESSION_A).returncode == 0
    assert tk.data()["items"][0]["lock"] is None


def test_a_write_by_a_session_without_the_lease_is_refused(tk, tid):
    wake(tk, tid, SESSION_A)
    done = tk("update", tid, "--session", SESSION_B, "--next", "steal")
    assert done.returncode == 2 and "does not hold" in done.stderr


@pytest.mark.parametrize("command", [("ack", "--task", "w1"), ("release",)])
def test_ack_and_release_by_a_session_without_the_lease_are_refused(tk, tid, command):
    wake(tk, tid, SESSION_A)
    done = tk(command[0], tid, "--session", SESSION_B, *command[1:])
    assert done.returncode == 2 and "does not hold" in done.stderr
    assert tk.data()["items"][0]["lock"]["holder"] == SESSION_A


def test_event_on_an_item_that_is_not_a_ticket_is_refused(tk, ledger):
    plain = ledger("add", "--repo", "app", "--title", "Plain item").stdout.strip()
    done = tk("event", plain, "--task", "w1")
    assert done.returncode == 2 and "not a ticket" in done.stderr


@pytest.mark.parametrize("state", ["landed", "dropped"])
def test_event_on_a_closed_ticket_is_refused(tk, tid, state):
    tk.edit(lambda d: d["items"][0].update(state=state))
    done = tk("event", tid, "--task", "w1")
    assert done.returncode == 2 and state in done.stderr
    assert tk.data()["items"][0]["inbox"] == []


def test_update_sets_next_marks_an_ac_and_renews_the_lease(tk, tid):
    wake(tk, tid, SESSION_A)
    tk.edit(lambda d: d["items"][0]["lock"].update(expires="2001-01-01T00:00:00Z"))
    done = tk("update", tid, "--session", SESSION_A, "--next", "run the tests", "--done", "1")
    assert done.returncode == 0, done.stderr
    item = tk.data()["items"][0]
    assert item["next"] == "run the tests" and item["acs"][0]["done"] is True
    assert item["lock"]["expires"] > "2001-01-01T00:00:00Z" and item["acs"][1]["done"] is False


def test_a_closed_worker_attempt_in_the_ledger_is_a_done_event(tk, tid):
    wake(tk, tid, SESSION_A)
    assert tk("update", tid, "--session", SESSION_A, "--worker", "w9:build:sonnet").returncode == 0
    tk.edit(lambda d: d.setdefault("attempts", {}).update(
        {"w9-a1": {"task": "w9", "stage": "build", "outcome": "accepted"}}))
    text = wake(tk, tid, SESSION_A).stdout
    assert "done w9 accepted" in text
    assert tk.data()["items"][0]["inbox"] == []  # read from the ledger, never from a message


def test_an_open_worker_attempt_is_listed_as_running(tk, tid):
    wake(tk, tid, SESSION_A)
    tk("update", tid, "--session", SESSION_A, "--worker", "w9:build:sonnet")
    tk.edit(lambda d: d.setdefault("attempts", {}).update(
        {"w9-a1": {"task": "w9", "stage": "build", "outcome": "open"}}))
    text = wake(tk, tid, SESSION_A).stdout
    assert "running w9" in text and "done w9" not in text


def test_wake_output_stays_within_the_line_and_char_budget(tk, tid):
    def fill_wake_budget(data):
        item = data["items"][0]
        for number in range(1, 30):
            ticket.add_event(item, f"w{number}", "done", LONG_TEXT)
        item.update(acs=[{"text": LONG_TEXT, "done": False}] * 30, next=LONG_TEXT)
    wake(tk, tid, SESSION_A)
    with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launches:
        event = tk("event", tid, "--task", "w0", "--kind", "done", "--note", LONG_TEXT)
        assert event.returncode == 0, event.stderr
        tk.edit(fill_wake_budget)
    out = wake(tk, tid, SESSION_A).stdout
    assert len(out.splitlines()) <= WAKE_MAX_LINES and len(out) <= WAKE_MAX_CHARS
    assert "more" in out
    assert "inbox 30" in out.splitlines() and out.endswith("  ... 25 more\n")
    assert launches.call_count == 1


def test_authority_passes_for_the_live_holder_with_a_live_root(tk, tid):
    wake(tk, tid, SESSION_A)
    done = tk("authority", tid, "--session", SESSION_A)
    assert done.returncode == 0 and COORD in done.stdout


@pytest.mark.parametrize(("thread", "message"), [
    (None, "caller must be exactly one t3:<thread id> token"),
    ("bbb", "runtime thread does not match --session"),
])
@pytest.mark.parametrize("landing", [False, True])
def test_authority_refuses_unverified_runtime_identity(monkeypatch, thread, message, landing):
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    if thread is not None:
        monkeypatch.setenv("T3CODE_THREAD_ID", thread)
    args = SimpleNamespace(id=1, session=SESSION_A, landing=landing)
    with pytest.raises(Fail, match=message) as refusal:
        ticket.cmd_authority(args, dict, lambda *_: pytest.fail("read ticket before verifying caller"))
    assert refusal.value.code == EXIT_INVALID_ITEM


@pytest.mark.parametrize(("scope", "code"), [("flowstate", 0), ("app", 2)])
def test_AC_1329_3_landing_authority_requires_canonical_authorized_scope(tk, tid, scope, code):
    assert wake(tk, tid, SESSION_A).returncode == 0
    def move(data):
        data["items"][0]["repo"] = scope
        data["aliases"] = {"agent-config": "flowstate"}
    tk.edit(move)

    assert tk("authority", tid, "--session", SESSION_A, "--landing").returncode == code


def test_authority_refuses_an_expired_lock(tk, tid):
    wake(tk, tid, SESSION_A)
    tk.edit(lambda d: d["items"][0]["lock"].update(expires=PAST))
    done = tk("authority", tid, "--session", SESSION_A)
    assert done.returncode == 2 and "expired" in done.stderr


def test_authority_refuses_another_holder(tk, tid):
    wake(tk, tid, SESSION_A)
    done = tk("authority", tid, "--session", SESSION_B)
    assert done.returncode == 2 and "does not hold" in done.stderr


def test_authority_refuses_a_ticket_nobody_woke(tk, tid):
    done = tk("authority", tid, "--session", SESSION_A)
    assert done.returncode == 2 and "no lock" in done.stderr


def test_authority_refuses_a_dead_root(tk, tid):
    wake(tk, tid, SESSION_A)
    tk.edit(lambda d: d["coordinators"].pop(COORD))
    done = tk("authority", tid, "--session", SESSION_A)
    assert done.returncode == 2 and "root" in done.stderr


def test_authority_refuses_a_settled_root(tk, tid):
    wake(tk, tid, SESSION_A)
    tk.edit(lambda d: d.setdefault("settled", {}).update({COORD: {}}))
    assert tk("authority", tid, "--session", SESSION_A).returncode == 2


def test_authority_refuses_a_landed_ticket(tk, tid):
    wake(tk, tid, SESSION_A)
    tk.edit(lambda d: d["items"][0].update(state="landed"))
    assert tk("authority", tid, "--session", SESSION_A).returncode == 2


def test_stale_lists_a_ticket_whose_lease_expired_with_events_waiting(tk, tid):
    wake(tk, tid, SESSION_A)
    tk("event", tid, "--task", "w1", "--kind", "done")
    assert tk("stale").stdout.strip() == ""
    tk.edit(lambda d: d["items"][0]["lock"].update(expires=PAST))
    assert tk("stale").stdout.split()[0] == f"#{tid}"


def test_the_busy_exit_is_distinct_from_the_already_answered_exit():
    assert EXIT_BUSY != EXIT_ALREADY_ANSWERED


def test_the_lease_default_is_ten_minutes_or_less():
    assert 0 < ticket.LEASE_SECONDS <= LEASE_CAP_SECONDS
