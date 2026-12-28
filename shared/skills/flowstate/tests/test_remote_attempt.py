"""#1734: a worker on a linked host proves its own checkout and returns a receipt the PC imports.

Two temporary homes stand for the PC and the remote host, each with its own clone. Nothing is shared
but the assignment JSON and the receipt JSON, which is all a T3 brief and completion can carry.
"""
import argparse
import contextlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief

SCRIPT = FLOWSTATE / "scripts" / "flowstate.py"
# Hooks import the flowstate namespace package. Keep the CLI name and its search path local.
with pytest.MonkeyPatch.context() as imports:
    imports.syspath_prepend(str(SCRIPT.parent))
    from flowstate_core import remote_attempt, remote_attempt_ledger, remote_attempt_worker
    from flowstate_core.conductor_registry import Fail

    SPEC = importlib.util.spec_from_file_location("remote_attempt_cli", SCRIPT)
    flowstate = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(flowstate)

ENVIRONMENT = "env-mac-1"
THREAD = "thread:delegated-task:mac-worker"
LAUNCHED = "mcp:launch:mac-worker"
REQUESTER = "mcp:launch:requesting-lead"
SUCCESSOR = "mcp:launch:successor-lead"
PLAIN_MCP = "mcp:3f2b8c1e-5a47-4d9e-9b60-1c2d3e4f5a6b"
ATTEMPT = "a1"


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          env=sandbox_env(folder), capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(folder, message):
    git(folder, "commit", "-q", "--allow-empty", "-m", message)
    return git(folder, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("origin")
    git(folder, "init", "-q")
    commit(folder, "base")
    return folder


class Pilot:
    def __init__(self, root, origin):
        self.root, self.origin = root, origin
        self.pc_home, self.mac_home = root / "pc-home", root / "mac-home"
        for folder in (self.pc_home, self.mac_home):
            folder.mkdir()
        self.pc_clone = self.clone("pc-clone")
        self.mac_clone = self.clone("mac-clone")
        self.worktree = root / "mac-worktree"
        git(self.mac_clone, "worktree", "add", "-q", "--detach", str(self.worktree))
        self.store = root / "mac-store"
        self.assignment = root / "assignment.json"
        self.receipt = root / "receipt.json"

    def clone(self, name):
        folder = self.root / name
        git(self.origin, "clone", "-q", "--no-hardlinks", ".", str(folder))
        return folder

    def pc(self, *args, thread=""):
        return run([SCRIPT, *args], dict(sandbox_env(self.pc_home), T3CODE_THREAD_ID=thread), self.pc_clone)

    def mac(self, *args, thread=THREAD, cwd=None):
        env = sandbox_env(self.mac_home)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        return run([SCRIPT, *args], env, cwd or self.worktree)

    def ledger(self):
        return Path(self.pc("store-path").stdout.strip()) / "ledger.json"

    def row(self, attempt=ATTEMPT):
        return json.loads(self.ledger().read_text(encoding="utf-8"))["attempts"][attempt]

    def edit_row(self, **changes):
        data = json.loads(self.ledger().read_text(encoding="utf-8"))
        data["attempts"][ATTEMPT].update(changes)
        self.ledger().write_text(json.dumps(data), encoding="utf-8")

    def start(self, *flags, attempt=ATTEMPT, stage="build", checkout="."):
        done = self.pc("attempt-start", attempt, "--task", attempt, "--stage", stage, "--provider", "claude",
                       "--model", "m", "--checkout", str(checkout), "--scope", "app",
                       "--brief", str(write_brief(self.root, attempt)), *(flags or ("--isolated",)))
        assert done.returncode == 0, done.stderr

    def assign(self, thread=""):
        done = self.pc("attempt-remote-assign", ATTEMPT, "--environment", ENVIRONMENT, thread=thread)
        assert done.returncode == 0, done.stderr
        self.assignment.write_text(done.stdout, encoding="utf-8")
        return json.loads(done.stdout)

    def check(self, **changes):
        args = dict(assignment=self.assignment, store=self.store, checkout=".", assigned=self.worktree, scope="app")
        args.update(changes)
        return self.mac("attempt-remote-check", "--assignment", str(args["assignment"]), "--store",
                        str(args["store"]), "--checkout", str(args["checkout"]),
                        "--assigned-checkout", str(args["assigned"]), "--scope", args["scope"],
                        thread=changes.get("thread", THREAD),
                        cwd=changes.get("cwd"))

    def deliver(self, thread=THREAD, checkout=".", lines=("tests 3 passed",), raw=None):
        report = self.root / "report.txt"
        report.write_bytes(("\n".join(lines) + "\n").encode("utf-8") if raw is None else raw)
        done = self.mac("attempt-remote-deliver", "--assignment", str(self.assignment), "--store", str(self.store),
                        "--checkout", str(checkout), "--report", str(report), thread=thread)
        if done.returncode == 0:
            self.receipt.write_text(done.stdout, encoding="utf-8")
        return done

    def sent(self):
        return json.loads(self.receipt.read_text(encoding="utf-8-sig"))

    def import_receipt(self, attempt=ATTEMPT, delegated_from=None, caller="", **changes):
        values = dict(environment=ENVIRONMENT, thread=THREAD)
        values.update(changes)
        values.setdefault("path", str(self.worktree))
        delegation = () if delegated_from is None else ("--delegated-from", delegated_from)
        return self.pc("attempt-remote-import", attempt, "--receipt", str(self.receipt), "--environment",
                       values["environment"], "--thread", values["thread"], "--checkout-path", values["path"],
                       *delegation, thread=caller)


@pytest.fixture
def pilot(tmp_path, origin):
    return Pilot(tmp_path, origin)


@pytest.fixture
def assigned(pilot):
    pilot.start()
    pilot.assign()
    return pilot


@pytest.fixture
def delivered(assigned):
    assert assigned.check().returncode == 0
    done = assigned.deliver()
    assert done.returncode == 0, done.stderr
    return assigned


def test_remote_work_is_imported_reviewed_and_accepted(assigned):
    assert assigned.check().returncode == 0
    head = commit(assigned.worktree, "work")
    assert assigned.deliver().returncode == 0
    assert assigned.import_receipt().returncode == 0, "import"
    assert (assigned.pc("attempt-reviewed", ATTEMPT).returncode,
            bool(assigned.row().get("reviewed"))) == (0, True), "review stamped before close"
    assert assigned.pc("attempt-close", ATTEMPT, "accepted").returncode == 0
    row = assigned.row()
    assert (row["outcome"], row["report"], row["remote"]["head"], bool(row["reviewed"]),
            row["observed"]["revision"]) == ("accepted", "tests 3 passed", head, True,
                                             git(assigned.pc_clone, "rev-parse", "HEAD"))


def test_assignment_carries_only_the_minimum(pilot):
    pilot.start()

    sent = pilot.assign()

    assert set(sent) == {"version", "attempt", "scope", "repo_roots", "revision", "environment",
                         "correlation", "expires"}
    assert sent["revision"] == git(pilot.pc_clone, "rev-parse", "HEAD")
    lifetime = datetime.fromisoformat(sent["expires"]) - datetime.fromisoformat(pilot.row()["started"])
    assert lifetime == timedelta(hours=24)


def test_import_records_the_remote_path_without_a_pc_checkout_claim(delivered):
    assert delivered.import_receipt().returncode == 0

    row = delivered.row()

    assert row["observed"] == dict(scope="app", revision=row["expected"]["revision"],
                                   tree=str(delivered.worktree), environment=ENVIRONMENT, thread=THREAD)
    assert (row["outcome"], row["delivered_thread"], "git_metadata" in row) == ("open", THREAD, False)


def test_import_cannot_supply_local_builder_proof(delivered):
    assert delivered.import_receipt().returncode == 0
    args = ("attempt-verify", "--builder-attempt", ATTEMPT, "--checkout", ".")
    diagnostic = delivered.pc(*args)
    assert diagnostic.returncode == 0 and "Git metadata unverified" in diagnostic.stdout
    result = delivered.pc(*args, "--strict")
    assert result.returncode == 2
    assert "no builder Git metadata baseline" in result.stderr
    assert "git_metadata" not in delivered.row()


def test_remote_host_keeps_no_ledger(delivered):
    assert not (delivered.mac_home / ".agent-conductor").exists()


def test_ac1_launched_worker_checks_in_and_delivers_from_registered_worktree(assigned):
    checked = assigned.check(thread=LAUNCHED)
    assert checked.returncode == 0, checked.stderr

    done = assigned.deliver(thread=LAUNCHED)

    assert done.returncode == 0, done.stderr
    assert assigned.sent()["thread"] == LAUNCHED
    assert assigned.sent()["checkout"] == str(assigned.worktree)


def test_1942_a_plain_mcp_thread_id_checks_in_and_delivers(assigned):
    checked = assigned.check(thread=PLAIN_MCP)
    assert checked.returncode == 0, checked.stderr

    done = assigned.deliver(thread=PLAIN_MCP)

    assert done.returncode == 0, done.stderr
    assert assigned.sent()["thread"] == PLAIN_MCP


@pytest.mark.parametrize("thread", ["mcp:", "mcp:not-a-uuid", "MCP:" + PLAIN_MCP.removeprefix("mcp:"), PLAIN_MCP + "-x",
                                    "mcp:" + PLAIN_MCP.removeprefix("mcp:").upper()],
                         ids=["empty", "not-a-uuid", "case", "longer", "upper-hex"])
def test_1942_a_near_miss_mcp_thread_id_is_still_refused(assigned, thread):
    refused = assigned.check(thread=thread)

    assert refused.returncode == 2 and "no supported T3 thread ID" in refused.stderr, refused.stderr
    assert not assigned.store.exists()


@pytest.fixture
def launched_receipt(pilot):
    pilot.start()
    pilot.assign(thread=REQUESTER)
    assert pilot.check().returncode == 0
    assert pilot.deliver().returncode == 0
    pilot.receipt.write_text(json.dumps(dict(pilot.sent(), thread=LAUNCHED)), encoding="utf-8")
    return pilot


def test_ac2_successor_can_import_with_original_requester(launched_receipt):
    done = launched_receipt.import_receipt(thread=LAUNCHED, delegated_from=REQUESTER, caller=SUCCESSOR)

    assert done.returncode == 0, done.stderr
    assert launched_receipt.row()["delivered_thread"] == LAUNCHED


@pytest.mark.parametrize("delegated_from", [None, "", SUCCESSOR], ids=["missing", "empty", "different"])
def test_ac2_launch_import_requires_matching_delegator(launched_receipt, delegated_from):
    before = launched_receipt.ledger().read_bytes()

    done = launched_receipt.import_receipt(thread=LAUNCHED, delegated_from=delegated_from, caller=SUCCESSOR)

    assert done.returncode == 2 and "--delegated-from must match" in done.stderr, done.stderr
    assert launched_receipt.ledger().read_bytes() == before


@pytest.mark.parametrize("delegated_from", [None, "", SUCCESSOR], ids=["missing", "empty", "different"])
def test_1942_plain_mcp_import_requires_matching_delegator(launched_receipt, delegated_from):
    launched_receipt.receipt.write_text(json.dumps(dict(launched_receipt.sent(), thread=PLAIN_MCP)), encoding="utf-8")
    before = launched_receipt.ledger().read_bytes()

    done = launched_receipt.import_receipt(thread=PLAIN_MCP, delegated_from=delegated_from, caller=SUCCESSOR)

    assert done.returncode == 2 and "--delegated-from must match" in done.stderr, done.stderr
    assert launched_receipt.ledger().read_bytes() == before


def test_1942_plain_mcp_import_accepts_the_recorded_requester(launched_receipt):
    launched_receipt.receipt.write_text(json.dumps(dict(launched_receipt.sent(), thread=PLAIN_MCP)), encoding="utf-8")

    done = launched_receipt.import_receipt(thread=PLAIN_MCP, delegated_from=REQUESTER, caller=SUCCESSOR)

    assert done.returncode == 0, done.stderr
    assert launched_receipt.row()["delivered_thread"] == PLAIN_MCP


def test_ac2_legacy_assignment_cannot_import_launched_worker(launched_receipt):
    legacy_remote = {"assignment": launched_receipt.row()["remote"]["assignment"]}
    launched_receipt.edit_row(remote=legacy_remote)
    before = launched_receipt.ledger().read_bytes()

    done = launched_receipt.import_receipt(thread=LAUNCHED, delegated_from=REQUESTER, caller=REQUESTER)

    assert done.returncode == 2 and "no recorded requester" in done.stderr, done.stderr
    assert launched_receipt.ledger().read_bytes() == before


def test_ac3_launched_worker_still_needs_a_registered_worktree(assigned):
    done = assigned.check(thread=LAUNCHED, cwd=assigned.mac_clone, assigned=assigned.mac_clone)

    assert done.returncode == 2 and "registered Git worktree" in done.stderr, done.stderr
    assert not assigned.store.exists()


def test_close_accepted_is_refused_before_import(delivered):
    done = delivered.pc("attempt-close", ATTEMPT, "accepted")

    assert done.returncode == 2 and "starting checkout not verified" in done.stderr


def test_worker_refuses_a_moved_start_revision(assigned):
    commit(assigned.worktree, "early")

    done = assigned.check()

    assert done.returncode == 2 and "starting revision" in done.stderr


def test_worker_refuses_another_repository(assigned, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    commit(other, "unrelated")
    git(other, "worktree", "add", "-q", "--detach", str(tmp_path / "other-tree"))

    done = assigned.check(cwd=tmp_path / "other-tree", assigned=tmp_path / "other-tree")

    assert done.returncode == 2 and "another repository" in done.stderr


def test_remote_worker_cannot_check_another_directory_from_main(assigned):
    done = assigned.check(cwd=assigned.mac_clone, checkout=assigned.worktree)
    assert done.returncode == 2 and "checkout" in done.stderr
    assert not assigned.store.exists()


def test_worker_refuses_the_main_checkout(assigned):
    done = assigned.check(cwd=assigned.mac_clone, assigned=assigned.mac_clone)

    assert done.returncode == 2 and "registered Git worktree" in done.stderr


def test_worker_refuses_a_checkout_other_than_the_assigned_one(assigned):
    done = assigned.check(assigned=assigned.mac_clone)

    assert done.returncode == 2 and "assigned checkout" in done.stderr


def test_worker_refuses_a_session_without_a_thread(assigned):
    done = assigned.check(thread=None)

    assert done.returncode == 2 and "T3 thread" in done.stderr


def test_worker_refuses_a_store_inside_the_checkout(assigned):
    done = assigned.check(store=assigned.worktree / "store")

    assert done.returncode == 2 and "outside the checkout" in done.stderr
    assert not (assigned.worktree / "store").exists()


@pytest.mark.parametrize("change,message", [
    (dict(version=2), "unsupported assignment"),
    (dict(extra="x"), "unsupported assignment"),
    (dict(expires="2026-01-01T00:00:00Z"), "expired"),
    (dict(correlation="../escape"), "unsupported assignment"),
    (dict(version=True), "unsupported assignment"),
    (dict(version=1.0), "unsupported assignment"),
])
def test_worker_refuses_an_altered_assignment(assigned, change, message):
    sent = json.loads(assigned.assignment.read_text(encoding="utf-8"))
    assigned.assignment.write_text(json.dumps(dict(sent, **change)), encoding="utf-8")

    done = assigned.check()

    assert done.returncode == 2 and message in done.stderr


@pytest.mark.parametrize("damage,message", [
    (lambda path: path.write_text("{not json", encoding="utf-8"), "cannot read assignment"),
    (lambda path: path.unlink(), "cannot read assignment"),
    (lambda path: path.write_text(path.read_text(encoding="utf-8").replace('"scope"', '"skope"'), encoding="utf-8"),
     "unsupported assignment"),
    (lambda path: path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items()
                                              if k != "scope"}), encoding="utf-8"), "unsupported assignment"),
])
def test_worker_refuses_a_malformed_assignment_and_creates_no_state(assigned, damage, message):
    damage(assigned.assignment)

    done = assigned.check()

    assert done.returncode == 2 and message in done.stderr
    assert not assigned.store.exists()


def test_worker_refuses_a_scope_other_than_the_brief_before_work(assigned):
    done = assigned.check(scope="other")

    assert done.returncode == 2 and "scope differs" in done.stderr
    assert not assigned.store.exists()


def test_the_assigned_path_keeps_its_spelling_through_import(assigned):
    alias = f"{assigned.worktree.parent}{os.sep}.{os.sep}{assigned.worktree.name}"
    assert assigned.check(assigned=alias).returncode == 0
    assert assigned.deliver().returncode == 0
    before = assigned.ledger().read_bytes()

    respelled = assigned.import_receipt()

    assert respelled.returncode == 2 and "receipt checkout differs" in respelled.stderr
    assert assigned.ledger().read_bytes() == before
    assert assigned.import_receipt(path=alias).returncode == 0
    assert assigned.row()["observed"]["tree"] == alias


def test_worker_refuses_a_relative_assigned_checkout(assigned):
    done = assigned.check(assigned=".")

    assert done.returncode == 2 and "absolute" in done.stderr
    assert not assigned.store.exists()


@pytest.mark.parametrize("thread", ["top-level", "delegated-task:near-miss"])
def test_only_a_delegated_thread_may_check_or_deliver(assigned, thread):
    refused = assigned.check(thread=thread)
    assert refused.returncode == 2 and "delegated" in refused.stderr
    assert not assigned.store.exists()

    assert assigned.check().returncode == 0
    refused = assigned.deliver(thread=thread)

    assert refused.returncode == 2 and "delegated" in refused.stderr
    assert assigned.deliver().returncode == 0


@pytest.mark.parametrize("thread,code", [("top-level", 2), (THREAD, 0)])
def test_worker_commands_never_open_a_ledger_even_through_batch(assigned, thread, code):
    ledger = assigned.mac_home / ".agent-conductor" / "ledger.json"
    ledger.parent.mkdir()
    ledger.write_text("{broken", encoding="utf-8")
    line = " ".join(["attempt-remote-check", "--assignment", f'"{assigned.assignment.as_posix()}"', "--store",
                     f'"{assigned.store.as_posix()}"', "--checkout", ".", "--scope", "app",
                     "--assigned-checkout", f'"{assigned.worktree.as_posix()}"'])

    done = assigned.mac("batch", line, thread=thread)

    assert done.returncode == code, done.stderr
    assert "last-seen" not in done.stderr
    assert ledger.read_text(encoding="utf-8") == "{broken"


def test_a_successful_worker_command_skips_lease_renewal(assigned, monkeypatch, capsys):
    monkeypatch.chdir(assigned.worktree)
    calls = []
    monkeypatch.setattr(flowstate.coordinator_seen, "renew", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setenv("T3CODE_THREAD_ID", THREAD)

    code = flowstate.main(["attempt-remote-check", "--assignment", str(assigned.assignment), "--store",
                           str(assigned.store), "--checkout", str(assigned.worktree), "--scope", "app",
                           "--assigned-checkout", str(assigned.worktree)])

    assert (code, calls) == (0, []), capsys.readouterr().err


@pytest.fixture
def in_process(assigned, monkeypatch):
    """A checked-in assignment and the arguments for calling deliver() inside this process."""
    assert assigned.check().returncode == 0
    monkeypatch.setenv("T3CODE_THREAD_ID", THREAD)
    report = assigned.root / "report.txt"
    report.write_text("tests 3 passed\n", encoding="utf-8")
    return SimpleNamespace(assignment=str(assigned.assignment), store=str(assigned.store),
                           checkout=str(assigned.worktree), report=str(report))


@pytest.fixture
def both_validated(monkeypatch):
    """Hold each delivery after its checks until two have passed them, so both reach the claim."""
    barrier = threading.Barrier(2, timeout=60)
    original = remote_attempt_worker.delivery_head

    def meet(state, args):
        head = original(state, args)
        barrier.wait()
        return head

    monkeypatch.setattr(remote_attempt_worker, "delivery_head", meet)


def freeze(monkeypatch, module, moment):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(module, "datetime", Clock)


def test_concurrent_deliveries_emit_exactly_one_receipt(in_process, both_validated, capsys):
    with ThreadPoolExecutor(2) as pool:
        deliveries = [pool.submit(remote_attempt_worker.deliver, in_process) for _ in range(2)]

    refusals = [str(done.exception()) for done in deliveries if done.exception()]

    assert len(refusals) == 1 and "already delivered" in refusals[0]
    assert capsys.readouterr().out.count('"report"') == 1


def test_a_check_valid_assignment_is_refused_once_expired_at_delivery(in_process, monkeypatch, capsys):
    expires = datetime.fromisoformat(json.loads(Path(in_process.assignment).read_text(encoding="utf-8"))["expires"])

    freeze(monkeypatch, remote_attempt, expires)
    with pytest.raises(Fail, match="assignment expired"):
        remote_attempt_worker.deliver(in_process)
    freeze(monkeypatch, remote_attempt, expires - timedelta(seconds=1))
    remote_attempt_worker.deliver(in_process)

    assert capsys.readouterr().out.count('"report"') == 1


@pytest.mark.parametrize("age,usable", [(timedelta(hours=23, minutes=59, seconds=59), True),
                                        (timedelta(hours=24, seconds=1), False)])
def test_import_window_closes_24_hours_after_start(monkeypatch, age, usable):
    started = datetime(2030, 1, 1, tzinfo=timezone.utc)
    rows = {ATTEMPT: dict(outcome="open", started=started.isoformat())}
    freeze(monkeypatch, remote_attempt_ledger, started + age)

    if usable:
        assert remote_attempt_ledger.open_row(rows, ATTEMPT) is rows[ATTEMPT]
    else:
        with pytest.raises(Fail, match="expired"):
            remote_attempt_ledger.open_row(rows, ATTEMPT)


EXPIRY_BOUNDARY = pytest.mark.parametrize("offset,usable", [
    (timedelta(seconds=-1), True), (timedelta(0), False), (timedelta(seconds=1), False),
], ids=["before", "at", "after"])


@pytest.fixture
def remote_files(tmp_path):
    """An assignment started 2030-01-01 and its receipt, saved as the two hosts exchange them."""
    started = datetime(2030, 1, 1, tzinfo=timezone.utc)
    expires = started + timedelta(hours=24)
    assignment = dict(version=1, attempt=ATTEMPT, scope="app", repo_roots=["a" * 40], revision="b" * 40,
                      environment=ENVIRONMENT, correlation="c" * 32, expires=expires.isoformat().replace("+00:00", "Z"))
    receipt, sent = tmp_path / "receipt.json", tmp_path / "assignment.json"
    receipt.write_text(json.dumps(dict(assignment, thread=THREAD, checkout="/mac/worktree", head="d" * 40,
                                       report="tests 3 passed")), encoding="utf-8")
    sent.write_text(json.dumps(assignment), encoding="utf-8")
    return SimpleNamespace(started=started, expires=expires, assignment=assignment, receipt=receipt, sent=sent)


@pytest.fixture
def remote_row(remote_files):
    """The assigned row in an in-memory ledger; args runs the real import command over it."""
    row = dict(outcome="open", started=remote_files.started.isoformat(), isolated=True, observed=None,
               remote=dict(assignment=remote_files.assignment))
    ledger = dict(bytes=json.dumps(dict(attempts={ATTEMPT: row})).encode("utf-8"), saves=0)
    save = lambda data: ledger.update(bytes=json.dumps(data).encode("utf-8"), saves=ledger["saves"] + 1)  # noqa: E731
    parser = argparse.ArgumentParser()
    remote_attempt_ledger.register(parser.add_subparsers(dest="command"), contextlib.nullcontext,
                                   lambda: json.loads(ledger["bytes"]), save)
    args = parser.parse_args(["attempt-remote-import", ATTEMPT, "--receipt", str(remote_files.receipt),
                              "--environment", ENVIRONMENT, "--thread", THREAD, "--checkout-path", "/mac/worktree"])
    return SimpleNamespace(expires=remote_files.expires, args=args, ledger=ledger, assignment=remote_files.sent)


GIT_BASH_ROOT = "C:/Program Files/Git"  # What Git Bash prefixes to a POSIX argument given to a Windows program.


@pytest.fixture
def git_bash(remote_row, monkeypatch):
    """A PC import run from Git Bash, whose cygpath is the only thing that knows the rewritten spelling."""
    freeze(monkeypatch, remote_attempt_ledger, remote_row.expires - timedelta(hours=1))
    monkeypatch.setenv("MSYSTEM", "MINGW64")

    def cygpath(command, **_kwargs):
        assert command[:3] == ["cygpath", "-m", "--"]
        return subprocess.CompletedProcess(command, 0, stdout=f"{GIT_BASH_ROOT}{command[3]}\n", stderr="")

    monkeypatch.setattr(subprocess, "run", cygpath)
    return remote_row


def test_import_accepts_the_checkout_path_git_bash_rewrote(git_bash):
    git_bash.args.checkout_path = f"{GIT_BASH_ROOT}/mac/worktree"

    git_bash.args.func(git_bash.args)

    assert json.loads(git_bash.ledger["bytes"])["attempts"][ATTEMPT]["observed"]["tree"] == "/mac/worktree"


@pytest.mark.parametrize("path", [f"{GIT_BASH_ROOT}/mac/other", "C:/elsewhere/mac/worktree", "/mac/other"])
def test_import_from_git_bash_still_refuses_a_different_checkout(git_bash, path):
    git_bash.args.checkout_path = path

    with pytest.raises(Fail, match="receipt checkout differs"):
        git_bash.args.func(git_bash.args)

    assert git_bash.ledger["saves"] == 0


def test_import_outside_git_bash_refuses_the_rewritten_spelling(git_bash, monkeypatch):
    monkeypatch.delenv("MSYSTEM")
    git_bash.args.checkout_path = f"{GIT_BASH_ROOT}/mac/worktree"

    with pytest.raises(Fail, match="receipt checkout differs"):
        git_bash.args.func(git_bash.args)


@EXPIRY_BOUNDARY
def test_pc_import_of_a_remote_row_closes_at_its_assignment_expiry(remote_row, monkeypatch, capsys, offset, usable):
    before = remote_row.ledger["bytes"]
    freeze(monkeypatch, remote_attempt_ledger, remote_row.expires + offset)

    if usable:
        remote_row.args.func(remote_row.args)
        assert json.loads(remote_row.ledger["bytes"])["attempts"][ATTEMPT]["report"] == "tests 3 passed"
    else:
        with pytest.raises(Fail, match="attempt expired"):
            remote_row.args.func(remote_row.args)
        assert (remote_row.ledger["bytes"], remote_row.ledger["saves"]) == (before, 0)


@EXPIRY_BOUNDARY
def test_the_worker_draws_the_same_expiry_line(remote_row, monkeypatch, offset, usable):
    freeze(monkeypatch, remote_attempt, remote_row.expires + offset)

    if usable:
        assert remote_attempt.read_assignment(remote_row.assignment)["attempt"] == ATTEMPT
    else:
        with pytest.raises(Fail, match="assignment expired"):
            remote_attempt.read_assignment(remote_row.assignment)


def test_an_ordinary_row_keeps_its_local_expiry_at_exactly_24_hours(monkeypatch):
    started = datetime(2030, 1, 1, tzinfo=timezone.utc)
    rows = {ATTEMPT: dict(outcome="open", started=started.isoformat())}
    freeze(monkeypatch, remote_attempt_ledger, started + timedelta(hours=24))

    assert remote_attempt_ledger.open_row(rows, ATTEMPT) is rows[ATTEMPT]


@pytest.mark.parametrize("report,allowed", [
    ("\n".join(["x"] * 15), True), ("\n".join(["x"] * 16), False),
    ("\n".join(["x"] * 15) + "\n", True), ("\n".join(["x"] * 14) + "\nx y", False),
], ids=["15", "16", "15-trailing-newline", "line-separator-counts-as-the-worker-does"])
def test_both_hosts_refuse_a_report_over_the_worker_line_limit(report, allowed):
    if allowed:
        remote_attempt.check_report(report)
    else:
        with pytest.raises(Fail, match="report is over 15 lines"):
            remote_attempt.check_report(report)


@pytest.mark.parametrize("raw,message", [
    (b"", "report is empty"), (b" \n\t\n", "report is empty"), (b"\xff\xfe x", "UTF-8"),
    (b"a\x00b", "control"), (b"x" * 4001, "report is over"), (("\u6f22" * 3000).encode("utf-8"), "too large"),
], ids=["empty", "blank", "not-utf8", "control", "over-characters", "over-wire-bytes"])
def test_an_unusable_report_is_refused_without_spending_the_delivery(assigned, raw, message):
    assert assigned.check().returncode == 0

    done = assigned.deliver(raw=raw)

    assert (done.returncode, done.stdout) == (2, "") and message in done.stderr, done.stderr
    assert assigned.deliver().returncode == 0


def test_a_large_escaped_receipt_that_delivers_also_imports(assigned):
    assert assigned.check().returncode == 0
    assert assigned.deliver(raw=("\u6f22" * 2500).encode("utf-8")).returncode == 0
    saved = assigned.receipt.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    assigned.receipt.write_bytes(b"\xef\xbb\xbf" + saved)

    done = assigned.import_receipt()

    assert done.returncode == 0, done.stderr


def test_a_remote_land_attempt_needs_an_import_even_after_its_checkout_is_gone(pilot, tmp_path):
    git(pilot.pc_clone, "update-ref", "refs/remotes/origin/main", "HEAD")
    tree = tmp_path / "pc-land"
    git(pilot.pc_clone, "worktree", "add", "-q", "--detach", str(tree))
    pilot.start(stage="land", checkout=tree)
    pilot.assign()
    git(pilot.pc_clone, "worktree", "remove", str(tree))
    before = pilot.ledger().read_bytes()

    done = pilot.pc("attempt-close", ATTEMPT, "accepted")

    assert done.returncode == 2 and "starting checkout not verified" in done.stderr
    assert pilot.ledger().read_bytes() == before


def test_a_second_check_is_refused_as_a_replay(assigned):
    assert assigned.check().returncode == 0

    done = assigned.check()

    assert done.returncode == 2 and "already checked" in done.stderr


def test_a_second_delivery_is_refused(delivered):
    done = delivered.deliver(lines=("again",))

    assert done.returncode == 2 and "already delivered" in done.stderr


def test_delivery_without_a_check_is_refused(assigned):
    done = assigned.deliver()

    assert done.returncode == 2 and "attempt-remote-check first" in done.stderr


def test_delivery_from_another_thread_is_refused(assigned):
    assert assigned.check().returncode == 0

    done = assigned.deliver(thread="thread:delegated-task:other")

    assert done.returncode == 2 and "another thread" in done.stderr


def test_delivery_from_another_checkout_is_refused(assigned):
    assert assigned.check().returncode == 0

    done = assigned.deliver(checkout=assigned.mac_clone)

    assert done.returncode == 2 and "not the checkout" in done.stderr


def test_delivery_of_unrelated_history_is_refused(assigned):
    assert assigned.check().returncode == 0
    git(assigned.worktree, "checkout", "-q", "--orphan", "rewritten")
    commit(assigned.worktree, "replaced")

    done = assigned.deliver()

    assert done.returncode == 2 and "does not contain the starting revision" in done.stderr


MISMATCH = "does not match the assignment: "
FORM = "wrong type or form"
FIELDS = "expected version 1 with fields"


@pytest.mark.parametrize("change,message", [
    (dict(attempt="a2"), MISMATCH + "attempt"), (dict(scope="other"), MISMATCH + "scope"),
    (dict(revision="0" * 40), MISMATCH + "revision"), (dict(correlation="f" * 32), MISMATCH + "correlation"),
    (dict(environment="env-other"), MISMATCH + "environment"),
    (dict(repo_roots=["0" * 40]), MISMATCH + "repo_roots"),
    (dict(thread="thread:other"), "receipt thread differs"), (dict(checkout="/elsewhere"), "receipt checkout differs"),
    (dict(head="main"), "bad head revision"), (dict(report=7), FORM), (dict(report=""), FORM),
    (dict(report=" \n "), "report is empty"), (dict(report="a\ud800"), "control"),
    (dict(report="x" * 5000), "report is over"), (dict(outcome="accepted"), FIELDS),
    (dict(version=2), FIELDS), (dict(version=True), FIELDS), (dict(version=1.0), FIELDS),
    ("head", FIELDS), ("report", FIELDS), ("version", FIELDS),
])
def test_import_refuses_an_altered_receipt_and_writes_nothing(delivered, change, message):
    sent = delivered.sent()
    altered = {k: v for k, v in sent.items() if k != change} if isinstance(change, str) else dict(sent, **change)
    delivered.receipt.write_text(json.dumps(altered), encoding="utf-8")
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt()

    assert done.returncode == 2 and message in done.stderr, (done.returncode, done.stderr)
    assert delivered.ledger().read_bytes() == before


@pytest.mark.parametrize("trusted", [
    dict(environment="env-other"), dict(thread="thread:other"), dict(path="/elsewhere"),
])
def test_import_refuses_what_the_lead_did_not_observe(delivered, trusted):
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt(**trusted)

    assert done.returncode == 2 and "trusted" in done.stderr
    assert delivered.ledger().read_bytes() == before


@pytest.mark.parametrize("thread", [
    "thread:top-level-lead", "thread:delegated-task", "thread:delegated-tasks:x", "Thread:delegated-task:x",
    " thread:delegated-task:x", "delegated-task:x",
], ids=["top-level", "no-separator", "longer-kind", "case", "leading-space", "no-thread-kind"])
def test_import_refuses_a_matching_thread_that_is_not_a_delegated_worker(delivered, thread):
    delivered.receipt.write_text(json.dumps(dict(delivered.sent(), thread=thread)), encoding="utf-8")
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt(thread=thread)

    assert done.returncode == 2 and "not a delegated worker thread" in done.stderr, done.stderr
    assert delivered.ledger().read_bytes() == before


def test_import_refuses_a_report_over_15_lines_and_accepts_15(delivered):
    sent = delivered.sent()
    delivered.receipt.write_text(json.dumps(dict(sent, report="\n".join(["x"] * 16))), encoding="utf-8")
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt()

    assert done.returncode == 2 and "report is over 15 lines" in done.stderr, done.stderr
    assert delivered.ledger().read_bytes() == before
    delivered.receipt.write_text(json.dumps(dict(sent, report="\n".join(["x"] * 15))), encoding="utf-8")
    assert delivered.import_receipt().returncode == 0
    assert delivered.row()["report"] == "\n".join(["x"] * 15)


def test_a_worker_report_of_16_lines_is_clipped_to_15_and_imports(assigned):
    assert assigned.check().returncode == 0
    assert assigned.deliver(lines=[f"line {n}" for n in range(16)]).returncode == 0

    assert assigned.import_receipt().returncode == 0
    assert assigned.row()["report"] == "\n".join(f"line {n}" for n in range(15))


@pytest.mark.parametrize("text", ["not json", "[]", " " * 20000])
def test_import_refuses_a_malformed_or_oversized_file(delivered, text):
    delivered.receipt.write_text(text, encoding="utf-8")
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt()

    assert done.returncode == 2 and ("cannot read receipt" in done.stderr or "unsupported receipt" in done.stderr)
    assert delivered.ledger().read_bytes() == before


def test_import_accepts_a_receipt_saved_with_a_byte_order_mark(delivered):
    delivered.receipt.write_text(delivered.receipt.read_text(encoding="utf-8"), encoding="utf-8-sig")

    done = delivered.import_receipt()

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("changes,message", [
    (dict(outcome="cancelled"), "missing or closed"),
    (dict(started="2026-01-01T00:00:00Z"), "expired"),
])
def test_import_refuses_a_closed_or_expired_row(delivered, changes, message):
    delivered.edit_row(**changes)
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt()

    assert done.returncode == 2 and message in done.stderr
    assert delivered.ledger().read_bytes() == before


def test_a_second_import_is_refused(delivered):
    assert delivered.import_receipt().returncode == 0
    before = delivered.ledger().read_bytes()

    done = delivered.import_receipt()

    assert done.returncode == 2 and "already" in done.stderr
    assert delivered.ledger().read_bytes() == before


def test_import_into_a_local_attempt_is_refused(delivered):
    delivered.start("--isolated", attempt="a2")

    done = delivered.import_receipt(attempt="a2")

    assert done.returncode == 2 and "not remote" in done.stderr


@pytest.mark.parametrize("command", ["attempt-check", "attempt-deliver"])
def test_local_commands_refuse_a_remote_attempt(assigned, tmp_path, command):
    extra = {"attempt-check": ["--scope", "app", "--assigned-checkout", str(assigned.mac_clone)],
             "attempt-deliver": ["--report", str(assigned.assignment)]}[command]
    before = assigned.ledger().read_bytes()

    done = assigned.pc(command, ATTEMPT, "--checkout", ".", *extra)

    assert done.returncode == 2 and "remote attempt" in done.stderr
    assert assigned.ledger().read_bytes() == before


def test_assign_refuses_a_shared_checkout_attempt(pilot):
    pilot.start("--kind", "build")

    done = pilot.pc("attempt-remote-assign", ATTEMPT, "--environment", ENVIRONMENT)

    assert done.returncode == 2 and "--isolated" in done.stderr


def test_assign_is_issued_once(assigned):
    done = assigned.pc("attempt-remote-assign", ATTEMPT, "--environment", ENVIRONMENT)

    assert done.returncode == 2 and "already" in done.stderr


def test_assign_refuses_a_locally_checked_attempt(pilot, tmp_path):
    pilot.start()
    tree = tmp_path / "pc-tree"
    git(pilot.pc_clone, "worktree", "add", "-q", "--detach", str(tree))
    done = run([SCRIPT, "attempt-check", ATTEMPT, "--checkout", ".", "--scope", "app",
                "--assigned-checkout", str(tree)], sandbox_env(pilot.pc_home), tree)
    assert done.returncode == 0, done.stderr

    done = pilot.pc("attempt-remote-assign", ATTEMPT, "--environment", ENVIRONMENT)

    assert done.returncode == 2 and "already" in done.stderr


def test_bridge_runs_from_a_copy_of_the_scripts_folder(assigned, tmp_path):
    staged = tmp_path / "staged"
    shutil.copytree(FLOWSTATE / "scripts", staged, ignore=shutil.ignore_patterns("test_*", "__pycache__"))
    env = dict(sandbox_env(assigned.mac_home), T3CODE_THREAD_ID=THREAD)

    done = run([staged / "flowstate.py", "attempt-remote-check", "--assignment", str(assigned.assignment),
                "--store", str(assigned.store), "--checkout", ".", "--scope", "app",
                "--assigned-checkout", str(assigned.worktree)],
               env, assigned.worktree)

    assert done.returncode == 0, done.stderr
