"""#951 installed-entry tests and proposed durable resume boundary contract.

The Claude case drives the installed manifest with documented Stop fields. The
Codex/T3 case runs only the portable CLI. Neither launches a live host. Core
tests double host calls only: the work record, attempt receipts and claims
must use the same disk store used by the CLI.

The proposed CLI extends ledger set with checkpoint, expected preview, and
durable authorization. Structured greet/brief expose status and whether a
host Stop was observed. Pending preserves the work across processes. It does
not itself establish host liveness or grant permission to dispatch.
"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from hashlib import sha256
import importlib
import json
from pathlib import Path
import shlex
import subprocess
import sys
from threading import Barrier, Event, Lock

import pytest
from _fresh_helpers import sandbox_env


TIMEOUT = 10
REPLY = "Coordination update sent. Next step is to capture the preview."
SESSION = "b1652206-0547-4663-818f-603bde26a679"


@dataclass(frozen=True)
class Work:
    item: int
    scope: str
    owner: str
    checkpoint: str
    preview: Path

    @property
    def key(self):
        return self.item, self.checkpoint


class InstalledLedger:
    def __init__(self, home, repo):
        self.repo = repo
        self.env = sandbox_env(home)
        self.env["AGENT_LAND_HOME"] = str(repo / "land-evidence")
        self.install = home / ".claude" / "skills" / "flowstate"
        self.store = Path(self.cli("store-path").strip())

    def execute(self, argv, *, payload=None, env=None):
        return subprocess.run([sys.executable, *map(str, argv)], input=payload,
                              env=self.env if env is None else env, cwd=self.repo,
                              capture_output=True, encoding="utf-8", timeout=TIMEOUT)

    def cli(self, *args, expected_exit=0):
        done = self.execute([self.install / "scripts" / "flowstate.py", *args])
        if done.returncode != expected_exit and done.returncode == 2:
            new_options = {"--checkpoint", "--resume-authorization", "--json"}
            supplied = new_options.intersection(map(str, args))
            if "unrecognized arguments:" in done.stderr and any(option in done.stderr for option in supplied):
                pytest.fail(f"Installed ledger lacks the #951 {args[0]} contract: {done.stderr.splitlines()[-1]}")
        assert done.returncode == expected_exit, done.stderr
        return done.stdout

    def start(self, scope, owner, checkpoint):
        self.cli("hello", "--repo", scope, "--session", owner, "--path", self.repo)
        item = int(self.cli("add", "--repo", scope, "--owner", owner,
                            "--title", f"Capture {scope} preview"))
        self.cli("set", item, "--state", "running")
        return Work(item, scope, owner, checkpoint, self.repo / f"{scope}.png")

    def checkpoint(self, work, *, checkpoint=None, authorization="granted"):
        self.cli("set", work.item, "--checkpoint", checkpoint or work.checkpoint,
                 "--expected-preview", work.preview, "--resume-authorization", authorization)

    def status(self, view, scope=None):
        args = ("--repo", scope) if scope else ()
        return {row["id"]: (row["checkpoint"], row["classification"], row["resume_state"],
                            row["stop_observed"])
                for row in json.loads(self.cli(view, *args, "--json"))["items"]}

    def hashes(self):
        return {path.relative_to(self.store): sha256(path.read_bytes()).hexdigest()
                for path in self.store.rglob("*") if path.is_file()}

    def disable_claude_hooks(self):
        config = self.repo / "disabled-claude"
        config.mkdir()
        (config / "settings.json").write_text('{"disableAllHooks":true}', encoding="utf-8")
        self.env["CLAUDE_CONFIG_DIR"] = str(config)

    def stop(self, *, message=REPLY, active=False):  # shape: allow helper replays every installed Stop hook in order from one transcript and payload, a single end-to-end sequence
        transcript = self.repo / "claude.jsonl"
        transcript.write_text(json.dumps({
            "type": "assistant", "message": {"content": [{"type": "text", "text": message}]},
        }) + "\n", encoding="utf-8")
        payload = json.dumps({
            "hook_event_name": "Stop", "session_id": SESSION, "cwd": str(self.repo),
            "transcript_path": str(transcript), "permission_mode": "default",
            "stop_hook_active": active, "last_assistant_message": message,
        })
        manifest = json.loads((self.install / "hooks" / "settings.snippet.json").read_text(encoding="utf-8"))
        env = dict(self.env, CLAUDE_CONDUCTOR="project", CLAUDE_CONDUCTOR_PATH=str(self.repo))
        decisions = []
        for group in manifest["hooks"]["Stop"]:
            for hook in group["hooks"]:
                argv = shlex.split(hook["command"].replace("$HOME/.claude", self.install.parents[1].as_posix()))
                assert argv[0] == "python"
                done = self.execute(argv[1:], payload=payload, env=env)
                assert (done.returncode, done.stderr) == (0, "")
                if done.stdout.strip():
                    decisions.append(json.loads(done.stdout))
        return decisions


@pytest.fixture
def default_store_install(installed_home, repo):
    return InstalledLedger(installed_home, repo)


@pytest.fixture
def installed(default_store_install):
    # Core cases share the resolved on-disk ledger with the CLI and resume store.
    # The installed entry tests still exercise default Git-based store discovery.
    default_store_install.env["FLOWSTATE_DIR"] = str(default_store_install.store)
    return default_store_install


def test_951_documented_claude_stop_payload_has_working_block_and_reentry_control(default_store_install):
    # Existing clear guard is an independent positive control for the installed Stop path.
    installed = default_store_install
    installed.start("project", "conductor-project", "capture-project")
    message = "After /clear, reply `not saved`."
    assert [row["decision"] for row in installed.stop(message=message)] == ["block"]
    assert installed.stop(message=message, active=True) == []


def test_951_claude_stop_records_only_the_registered_session_checkpoint(default_store_install):  # shape: allow integration test drives the installed Stop hook end to end, then checks the ledger before and after, one sequence
    installed = default_store_install
    # SessionStart registers terminal conductors as conductor-<repo>, independently
    # of the Claude session UUID in the Stop payload.
    primary = installed.start("project", "conductor-project", "capture-project")
    other = installed.start("other", "conductor-other", "capture-other")
    for work in (primary, other):
        installed.checkpoint(work)
    other.preview.write_bytes(b"physical preview")
    assert {item: row[3] for item, row in installed.status("greet").items()} == {
        primary.item: False, other.item: False,
    }
    assert installed.stop() == []
    before = installed.hashes()

    expected = {
        primary.item: (primary.checkpoint, "unverified", "pending", True),
        other.item: (other.checkpoint, "finished", "none", False),
    }
    assert installed.status("greet") == expected
    assert installed.stop(active=True) == []
    assert installed.status("greet") == expected
    assert installed.hashes() == before


@pytest.mark.parametrize("view", ["greet", "brief"])
def test_951_hookless_fresh_process_reads_exact_item_status_without_mutation(default_store_install, view):  # shape: allow integration test runs the installed CLI in a fresh process with no hooks, then asserts the ledger is unchanged, one sequence
    installed = default_store_install
    installed.disable_claude_hooks()
    installed.env["T3CODE_THREAD_ID"] = SESSION
    primary = installed.start("project", f"t3:{SESSION}", "capture-project")
    installed.env["T3CODE_THREAD_ID"] = "other"
    other = installed.start("other", "t3:other", "capture-other")
    installed.env["T3CODE_THREAD_ID"] = SESSION
    for work in (primary, other):
        installed.checkpoint(work)
    other.preview.write_bytes(b"physical preview")
    before = installed.hashes()

    expected = {
        primary.item: (primary.checkpoint, "unverified", "pending", False),
        other.item: (other.checkpoint, "finished", "none", False),
    }
    for _ in range(2):
        if view == "greet":
            assert installed.status(view) == expected
        else:
            for work in (primary, other):
                assert installed.status(view, work.scope) == {work.item: expected[work.item]}
    assert installed.hashes() == before


def load_resume(monkeypatch, installed):
    monkeypatch.syspath_prepend(str(installed.install / "scripts"))
    try:
        return importlib.import_module("flowstate_core.resume")
    except ModuleNotFoundError as exc:
        if exc.name != "flowstate_core.resume":
            raise
        pytest.fail("Missing #951 durable claim/dispatch implementation (flowstate_core.resume)", pytrace=False)


class Host:
    """Test double for host lookup, send and dispatch receipt lookup."""

    def __init__(self, *, owners=(), lookup_error=None):
        self.owners = owners
        self.lookup_error = lookup_error
        self.requests = []
        self.accepted = []
        self.lock = Lock()

    def lookup(self, scope, owner):
        if self.lookup_error:
            raise self.lookup_error
        return self.owners

    def accept(self, request):
        with self.lock:
            self.requests.append(request)
            self.accepted.append(request)
        return request["dispatch_id"]

    def receipt(self, dispatch_id):
        return next((row for row in self.accepted if row["dispatch_id"] == dispatch_id), None)

    def assert_dispatches(self, *keys):
        for rows in (self.requests, self.accepted):
            assert [(row["item_id"], row["checkpoint"]) for row in rows] == list(keys)


def open_resume(module, installed, host):
    return module.open_store(installed.store, lookup_owners=host.lookup)


def candidate(store, work):
    event = store.pending(work.item)
    assert (event["item_id"], event["checkpoint"], event["state"]) == (*work.key, "pending")
    return event


def assert_record(store, work, state):
    record = store.read(work.item, work.checkpoint)
    assert (record["item_id"], record["checkpoint"], record["state"]) == (*work.key, state)


def active_child(work):
    # The host resolves the delegated thread to its ledger item before reporting it.
    return {"item_id": work.item, "thread_id": f"thread:delegated-task:preview-{work.item}"}


@pytest.fixture
def committed_repo(installed):
    result = subprocess.run(["git", "-c", "user.name=Flowstate test", "-c",
                             "user.email=flowstate@example.invalid", "commit", "--allow-empty",
                             "-m", "Test checkout"], cwd=installed.repo, env=installed.env,
                            capture_output=True, timeout=TIMEOUT)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return installed


@pytest.mark.parametrize(("owners", "lookup_error", "classification"), [
    ((), None, "stalled"),
    (("t3:project-lead",), None, "active"),
    ((), OSError("host unavailable"), "unverified"),
])
def test_951_lookup_evidence_is_item_scoped(monkeypatch, installed, owners, lookup_error, classification):  # shape: allow integration test sets up owner lookup through the installed ledger, then checks item-scoped evidence, one sequence
    project = installed.start("project", "t3:project-lead", "capture-project")
    other = installed.start("other", "t3:other-lead", "capture-other")
    module = load_resume(monkeypatch, installed)
    for work in (project, other):
        installed.checkpoint(work)
    other.preview.write_bytes(b"physical preview")
    probes = []

    def lookup(scope, owner):
        probes.append((scope, owner))
        if scope == project.scope:
            return Host(owners=owners, lookup_error=lookup_error).lookup(scope, owner)
        return (other.owner,)

    before = installed.hashes()
    store = module.open_store(installed.store, lookup_owners=lookup)
    for _ in range(2):
        rows = {row["id"]: (row["checkpoint"], row["classification"]) for row in store.status()}
        assert rows == {project.item: (project.checkpoint, classification),
                        other.item: (other.checkpoint, "finished")}
    assert (project.scope, project.owner) in probes
    assert set(probes) <= {(project.scope, project.owner), (other.scope, other.owner)}
    assert installed.hashes() == before


def test_951_active_child_owns_only_its_linked_item(monkeypatch, installed):
    stalled = installed.start("project", "t3:project-lead", "capture-project")
    other = replace(installed.start(stalled.scope, stalled.owner, "capture-other"),
                    preview=installed.repo / "other.png")
    installed.checkpoint(stalled)
    installed.checkpoint(other)
    host = Host(owners=(active_child(other),))
    store = open_resume(load_resume(monkeypatch, installed), installed, host)

    rows = {row["id"]: row["classification"] for row in store.status()}
    assert rows == {stalled.item: "stalled", other.item: "active"}
    store.dispatch(candidate(store, other), send=host.accept)
    assert store.dispatch(candidate(store, stalled), send=host.accept)["decision"] == "accepted"
    host.assert_dispatches(stalled.key)


def brief(folder, attempt):
    path = folder / f"{attempt}-brief.md"
    path.write_text(f"Attempt {attempt}: fixture brief.\n", encoding="utf-8")
    return str(path)


def exhaust_fallback(installed, work):
    checkout = ("--checkout", installed.repo, "--scope", work.scope)
    logical = ("--task", work.item, "--stage", work.checkpoint, "--kind", "build")
    installed.cli("attempt-start", "first", *logical, *checkout,
                  "--provider", "codex", "--model", "gpt-6.2-sol", "--brief", brief(installed.repo.parent, "first"))
    installed.cli("attempt-check", "first", *checkout)
    switched = json.loads(installed.cli("attempt-fallback", "first", "--error", "quota"))
    assert (switched["action"], switched["provider"]) == ("switch", "claude")
    installed.cli("attempt-start", "fallback", *logical, *checkout,
                  "--provider", switched["provider"], "--model", switched["model"], "--brief", brief(installed.repo.parent, "fallback"))
    installed.cli("attempt-check", "fallback", *checkout)
    installed.cli("attempt-close", "fallback", "limit")
    rejected = json.loads(installed.cli("attempt-fallback", "fallback", "--error", "quota", expected_exit=3))
    assert rejected["action"] == "already-switched"
    attempts = json.loads(installed.cli("attempt-report", work.item))["attempts"]
    assert [(row["attempt"], row["outcome"]) for row in attempts] == [("first", "limit"), ("fallback", "limit")]


def test_951_provider_receipt_control_records_real_fallback_ceiling(committed_repo):
    work = committed_repo.start("project", "t3:project-lead", "capture-project")

    exhaust_fallback(committed_repo, work)


def test_984_grant_reopens_checkpoint_and_requires_a_fresh_candidate(monkeypatch, installed):
    work = installed.start("project", "t3:project-lead", "capture-project")
    installed.cli("set", work.item, "--checkpoint", work.checkpoint, "--expected-preview", work.preview)
    host = Host()
    store = open_resume(load_resume(monkeypatch, installed), installed, host)
    stale = candidate(store, work)
    assert store.dispatch(stale, send=host.accept)["decision"] == "denied"
    assert_record(store, work, "parked")

    installed.cli("set", work.item, "--resume-authorization", "granted")

    assert_record(store, work, "pending")
    assert store.dispatch(stale, send=host.accept)["decision"] == "denied"
    assert store.dispatch(candidate(store, work), send=host.accept)["decision"] == "accepted"
    host.assert_dispatches(work.key)


@pytest.mark.parametrize("change", [("--resume-authorization", "revoked"), ("--state", "blocked")])
def test_984_grant_refuses_checkpoint_parked_after_revocation_or_state_change(monkeypatch, installed, change):
    work = installed.start("project", "t3:project-lead", "capture-project")
    installed.cli("set", work.item, "--checkpoint", work.checkpoint, "--expected-preview", work.preview)
    host = Host()
    store = open_resume(load_resume(monkeypatch, installed), installed, host)
    store.dispatch(candidate(store, work), send=host.accept)
    installed.cli("set", work.item, *change)
    command = installed.install / "scripts" / "flowstate.py"

    done = installed.execute([command, "set", work.item, "--resume-authorization", "granted"])

    assert done.returncode == 2
    assert "use a new --checkpoint name" in done.stderr
    assert_record(store, work, "parked")


@pytest.mark.parametrize("change", ["revoke", "blocked", "needs-david", "replace", "limit"])
def test_951_stale_candidate_cannot_dispatch_after_current_ledger_changes(monkeypatch, committed_repo, change):  # shape: allow integration test changes the ledger, then checks the stale candidate is refused before and after, one sequence
    installed = committed_repo
    work = installed.start("project", "t3:project-lead", "capture-project")
    control = installed.start("other", "t3:other-lead", "capture-other")
    module = load_resume(monkeypatch, installed)
    host = Host()
    for item in (work, control):
        installed.checkpoint(item)
    store = open_resume(module, installed, host)
    stale = candidate(store, work)

    if change == "revoke":
        installed.checkpoint(work, authorization="revoked")
    elif change == "replace":
        installed.checkpoint(work, checkpoint="replacement")
    elif change == "limit":
        exhaust_fallback(installed, work)
    else:
        installed.cli("set", work.item, "--state", change)

    assert store.dispatch(stale, send=host.accept)["decision"] == "denied"
    restarted = open_resume(module, installed, host)
    assert_record(restarted, work, "parked")
    before = installed.hashes()
    assert restarted.dispatch(stale, send=host.accept)["decision"] == "denied"
    assert installed.hashes() == before
    host.assert_dispatches()
    assert store.dispatch(candidate(store, control), send=host.accept)["decision"] == "accepted"
    assert_record(open_resume(module, installed, host), control, "accepted")
    host.assert_dispatches(control.key)


@pytest.mark.parametrize("arrival", ["preview", "child"])
def test_951_stale_candidate_never_sends_after_new_evidence(monkeypatch, installed, arrival):  # shape: allow keep both dispatch attempts and the ledger reopen in one test
    work = installed.start("project", "t3:project-lead", "capture-project")
    module = load_resume(monkeypatch, installed)
    installed.checkpoint(work)
    host = Host()
    store = open_resume(module, installed, host)
    stale = candidate(store, work)
    if arrival == "preview":
        work.preview.write_bytes(b"physical preview")
    else:
        host.owners = (active_child(work),)

    store.dispatch(stale, send=host.accept)
    host.assert_dispatches()
    installed.cli("set", work.item, "--state", "dropped")
    installed.cli("set", work.item, "--state", "running")
    open_resume(module, installed, host).dispatch(stale, send=host.accept)
    host.assert_dispatches()


def test_951_two_claimants_dispatch_one_request_for_same_checkpoint(monkeypatch, installed):  # shape: allow integration test races two claimants through the installed ledger, then counts dispatches, one sequence
    work = installed.start("project", "t3:project-lead", "capture-project")
    module = load_resume(monkeypatch, installed)
    installed.checkpoint(work)
    host = Host()
    event = candidate(open_resume(module, installed, host), work)
    ready = Barrier(2, timeout=TIMEOUT)
    sending = Event()
    release = Event()

    def send(request):
        receipt = host.accept(request)
        sending.set()
        assert release.wait(TIMEOUT)
        return receipt

    def claim():
        store = open_resume(module, installed, host)
        ready.wait()
        return store.dispatch(event, send=send)["decision"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = [pool.submit(claim) for _ in range(2)]
        try:
            assert sending.wait(TIMEOUT)
            completed, _ = wait(claims, timeout=TIMEOUT, return_when=FIRST_COMPLETED)
            assert len(completed) == 1
            assert next(iter(completed)).result() == "already-claimed"
        finally:
            release.set()
        assert sorted(claim.result(timeout=TIMEOUT) for claim in claims) == ["accepted", "already-claimed"]
    host.assert_dispatches(work.key)
    assert_record(open_resume(module, installed, host), work, "accepted")


class Interruption(BaseException):
    pass


def interrupt():
    raise Interruption()


@pytest.mark.parametrize("boundary", ["before-send", "after-acceptance"])
def test_951_restart_distinguishes_unsent_from_unacknowledged_dispatch(monkeypatch, installed, boundary):  # shape: allow integration test interrupts a dispatch, restarts through the installed ledger, then checks recovery state, one sequence
    work = installed.start("project", "t3:project-lead", "capture-project")
    module = load_resume(monkeypatch, installed)
    installed.checkpoint(work)
    host = Host()
    store = open_resume(module, installed, host)
    event = candidate(store, work)

    def accept_then_interrupt(request):
        host.accept(request)
        interrupt()

    with pytest.raises(Interruption):
        if boundary == "before-send":
            # Before the durable send-intent transition, so restart can prove it was unsent.
            store.dispatch(event, send=host.accept, before_send=interrupt)
        else:
            store.dispatch(event, send=accept_then_interrupt)

    restarted = open_resume(module, installed, host)
    if boundary == "before-send":
        host.assert_dispatches()
        assert_record(restarted, work, "pending")
        assert restarted.dispatch(event, send=host.accept)["decision"] == "accepted"
    else:
        host.assert_dispatches(work.key)
        assert_record(restarted, work, "reconcile")
        assert restarted.dispatch(event, send=host.accept)["decision"] == "reconcile"
        host.assert_dispatches(work.key)
        assert restarted.reconcile(work.item, work.checkpoint, receipt=host.receipt)["decision"] == "accepted"
    assert_record(open_resume(module, installed, host), work, "accepted")
    host.assert_dispatches(work.key)
