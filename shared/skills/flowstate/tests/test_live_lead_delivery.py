"""#1037: reports reach the live Lead. lead-for names it, workers deliver onto their open receipt,
and the successor's takeover lists what is waiting."""
import json
import subprocess
from pathlib import Path

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief

SCRIPT = FLOWSTATE / "scripts" / "flowstate.py"
WORKER_THREAD = "thread:delegated-task:abc"


def make_repo(folder):
    env = sandbox_env(folder)
    for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                  "--allow-empty", "-m", "base"]):
        subprocess.run(["git", *args], cwd=folder, env=env, check=True)
    return folder


@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    return make_repo(tmp_path_factory.mktemp("checkout"))


@pytest.fixture
def other_checkout(tmp_path_factory):
    return make_repo(tmp_path_factory.mktemp("other"))


@pytest.fixture
def cli(tmp_path, checkout):
    """cli(*args, thread=ID) runs flowstate.py on a ledger under this test's temporary home."""
    def call(*args, thread=None):
        env = sandbox_env(tmp_path)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        return run([SCRIPT, *args], env, checkout)
    return call


def ledger_file(cli):
    return Path(cli("store-path").stdout.strip()) / "ledger.json"


def seed(cli, **data):
    path = ledger_file(cli)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(dict(items=[], conductors={}), **data)), encoding="utf-8")


def start(cli, attempt, scope="app"):
    brief = write_brief(ledger_file(cli).parent, attempt)
    done = cli("attempt-start", attempt, "--task", attempt, "--stage", "build", "--provider", "claude",
               "--model", "m", "--checkout", ".", "--scope", scope, "--brief", brief)
    assert done.returncode == 0, done.stderr


def checked(cli, attempt):
    """An attempt a worker has started and verified with attempt-check, as the brief requires."""
    start(cli, attempt)
    done = cli("attempt-check", attempt, "--checkout", ".", "--scope", "app")
    assert done.returncode == 0, done.stderr


def report_file(tmp_path, lines):
    path = tmp_path / "report.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def receipt(cli, attempt):
    return json.loads(ledger_file(cli).read_text(encoding="utf-8"))["attempts"][attempt]


@pytest.mark.parametrize("session,address", [("Lead Two t3:live", "t3:live"), ("app-lead", "app-lead")])
def test_lead_for_prints_live_token(cli, session, address):
    assert cli("hello", "--repo", "app", "--session", session).returncode == 0

    done = cli("lead-for", "--repo", "app")

    assert (done.returncode, done.stdout) == (0, address + "\n"), done.stderr


def test_lead_for_stale_is_none_exit_1(cli):
    seed(cli, conductors={"app": dict(session="t3:gone", seen="2026-01-01T00:00:00Z")})

    done = cli("lead-for", "--repo", "app")

    assert (done.returncode, done.stdout) == (1, "none\n"), done.stderr


def test_lead_for_unregistered_is_none_exit_1(cli):
    done = cli("lead-for", "--repo", "app")

    assert (done.returncode, done.stdout) == (1, "none\n"), done.stderr


def test_worker_may_deliver_without_flowstate_dir(cli, tmp_path):
    checked(cli, "a1")
    report = report_file(tmp_path, ["branch x", "tests 3 passed"])

    done = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(report), thread=WORKER_THREAD)

    assert (done.returncode, done.stderr) == (0, "")
    row = receipt(cli, "a1")
    assert (row["outcome"], row["report"]) == ("open", "branch x\ntests 3 passed")
    assert row["delivered"].endswith("Z")


@pytest.mark.parametrize("attempt", ["a1", "never-started"])
def test_deliver_on_closed_attempt_refused(cli, tmp_path, attempt):
    start(cli, "a1")
    assert cli("attempt-close", "a1", "failed").returncode == 0
    before = ledger_file(cli).read_bytes()

    done = cli("attempt-deliver", attempt, "--checkout", ".", "--report", str(report_file(tmp_path, ["late"])))

    assert done.returncode == 2 and "attempt missing or closed" in done.stderr
    assert ledger_file(cli).read_bytes() == before


def test_unreadable_report_is_refused(cli, tmp_path):
    checked(cli, "a1")
    before = ledger_file(cli).read_bytes()

    done = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(tmp_path / "missing.txt"))

    assert done.returncode == 2 and "cannot read report" in done.stderr
    assert ledger_file(cli).read_bytes() == before


def test_report_clipped_to_15_lines(cli, tmp_path):
    checked(cli, "a1")
    lines = [f"line {number}" for number in range(1, 21)]

    done = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(report_file(tmp_path, lines)))

    assert done.returncode == 0, done.stderr
    assert receipt(cli, "a1")["report"].split("\n") == lines[:15]


def test_deliver_foreign_checkout_refused(cli, tmp_path, other_checkout):
    checked(cli, "a1")
    before = ledger_file(cli).read_bytes()

    done = cli("attempt-deliver", "a1", "--checkout", str(other_checkout),
               "--report", str(report_file(tmp_path, ["not mine"])))

    assert done.returncode == 2 and "not the checkout attempt-check verified" in done.stderr
    assert ledger_file(cli).read_bytes() == before


def test_deliver_without_attempt_check_refused(cli, tmp_path):
    start(cli, "a1")
    before = ledger_file(cli).read_bytes()

    done = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(report_file(tmp_path, ["early"])))

    assert done.returncode == 2 and "run attempt-check first" in done.stderr
    assert ledger_file(cli).read_bytes() == before


def test_second_delivery_refused_keeps_first(cli, tmp_path):
    checked(cli, "a1")
    first = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(report_file(tmp_path, ["first"])))
    assert first.returncode == 0, first.stderr
    before = ledger_file(cli).read_bytes()

    done = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(report_file(tmp_path, ["second"])))

    assert done.returncode == 2 and "already delivered" in done.stderr
    assert ledger_file(cli).read_bytes() == before
    assert receipt(cli, "a1")["report"] == "first"


@pytest.mark.parametrize("thread,recorded", [(WORKER_THREAD, WORKER_THREAD), (None, "")])
def test_delivery_records_the_delivering_thread(cli, tmp_path, thread, recorded):
    checked(cli, "a1")
    report = report_file(tmp_path, ["done"])

    done = cli("attempt-deliver", "a1", "--checkout", ".", "--report", str(report), thread=thread)

    assert done.returncode == 0, done.stderr
    assert receipt(cli, "a1")["delivered_thread"] == recorded


def last_error(done):
    return done.stderr.strip().splitlines()[-1]


def deliver_args(tmp_path, attempt="a1", checkout=".", report=None):
    return ("attempt-deliver", attempt, "--checkout", checkout,
            "--report", report or str(report_file(tmp_path, ["done"])))


@pytest.mark.parametrize("change,message,hint", [
    (dict(attempt="never-started"), "attempt missing or closed", "attempt ID from your brief"),
    (dict(report="missing.txt"), "cannot read report", "point --report at"),
    (dict(checkout="missing-folder"), "cannot identify worker checkout", "pass --checkout the folder"),
])
def test_delivery_refusal_ends_with_a_fix_hint(cli, tmp_path, change, message, hint):
    checked(cli, "a1")

    done = cli(*deliver_args(tmp_path, **change))

    assert done.returncode == 2 and message in done.stderr
    assert "; fix: " in last_error(done) and hint in last_error(done)


def test_unchecked_delivery_refusal_ends_with_a_fix_hint(cli, tmp_path):
    start(cli, "a1")

    done = cli(*deliver_args(tmp_path))

    assert last_error(done).endswith("run attempt-check first; fix: run attempt-check in the worker checkout, "
                                     "then deliver again")


def test_foreign_checkout_refusal_ends_with_a_fix_hint(cli, tmp_path, other_checkout):
    checked(cli, "a1")

    done = cli(*deliver_args(tmp_path, checkout=str(other_checkout)))

    assert "; fix: " in last_error(done) and "the folder attempt-check ran in" in last_error(done)


def test_second_delivery_refusal_ends_with_a_fix_hint(cli, tmp_path):
    checked(cli, "a1")
    assert cli(*deliver_args(tmp_path)).returncode == 0

    done = cli(*deliver_args(tmp_path))

    assert "; fix: " in last_error(done) and "send the correction" in last_error(done)


@pytest.mark.parametrize("seeded", [{}, dict(conductors={"app": dict(session="t3:gone",
                                                                      seen="2026-01-01T00:00:00Z")})])
def test_lead_for_without_a_live_lead_gives_a_fix_hint(cli, seeded):
    seed(cli, **seeded)

    done = cli("lead-for", "--repo", "app")

    assert (done.returncode, done.stdout) == (1, "none\n")
    assert last_error(done).startswith("no live Lead for app; fix: ")


def registered(session="t3:new", **entry):
    return dict(conductors={"app": dict(session=session, seen="old", **entry)})


ROOTED = dict(settled={"t3:old": {"root": "--david"[2:]}})


@pytest.mark.parametrize("ledger,thread,extra,message,hint", [
    ({}, None, (), "exactly one t3:", "from the successor Lead's T3 thread"),
    ({}, "new", (), "not a known registration", "handoff or launch"),
    (registered(), "new", (), "did not mark", "handoff or launch"),
    (dict(registered(), **ROOTED), "old", (), "not the successor live registration", "handoff or launch named"),
    (dict(registered(predecessor="t3:old"), **ROOTED), "new", ("--session", "x t3:else"),
     "names another T3 thread", "leave out --session"),
])
def test_takeover_refusal_ends_with_a_fix_hint(cli, ledger, thread, extra, message, hint):
    seed(cli, **ledger)

    done = cli("takeover", "--repo", "app", *extra, thread=thread)

    assert done.returncode == 2 and message in done.stderr
    assert "; fix: " in last_error(done) and hint in last_error(done)


def delivery(scope, outcome="open", **extra):
    return dict(task="7", stage="build", outcome=outcome, expected=dict(scope=scope), **extra)


def successor(cli, attempts):
    seed(cli, conductors={"app": dict(session="t3:new", seen="old", predecessor="t3:old")},
         settled={"t3:old": {"root": "--david"[2:]}}, attempts=attempts, aliases={"old-app": "app"})
    done = cli("takeover", "--repo", "app", thread="new")
    assert done.returncode == 0, done.stderr
    return [line for line in done.stdout.splitlines() if line.startswith("delivered: ")]


def test_takeover_lists_delivered_open_attempts(cli):
    sent = dict(delivered="2026-12-02T10:00:00Z", report="branch x\nmore")

    lines = successor(cli, {"waiting": delivery("app", **sent), "renamed": delivery("old-app", **sent),
                            "closed": delivery("app", "accepted", **sent), "silent": delivery("app"),
                            "foreign": delivery("other", **sent)})

    assert lines == ["delivered: waiting task=7 build: branch x", "delivered: renamed task=7 build: branch x"]


def test_takeover_lists_delivered_expired_attempts_in_scope(cli):
    expired = dict(outcome="expired", closed="2026-12-02T10:00:00Z")
    sent = dict(delivered="2026-12-02T11:00:00Z", report="late report\nmore")

    lines = successor(cli, {"late": delivery("old-app", **expired, **sent),
                            "silent": delivery("app", **expired),
                            "foreign": delivery("other", **expired, **sent)})

    assert lines == ["delivered: late task=7 build: late report"]


def test_takeover_without_deliveries_prints_no_delivered_line(cli):
    assert successor(cli, {"silent": delivery("app")}) == []
