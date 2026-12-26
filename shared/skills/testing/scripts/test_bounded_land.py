"""The shared landing entrypoint fails early without replacing repository gates."""
import contextlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

import psutil
import pytest

import bounded_land as subject
import process_tree


def test_success_releases_process_without_stopping_descendants(monkeypatch, tmp_path):
    process = type("Process", (), {"wait": lambda self, timeout: 0})()
    released = []
    stopped = []
    monkeypatch.setattr(subject, "start_process", lambda *_: process)
    monkeypatch.setattr(subject, "release_tree", released.append, raising=False)
    monkeypatch.setattr(subject, "stop_tree", stopped.append)
    assert subject.run_step("land", ["git", "land"], tmp_path, subject.Checkpoint()) == 0
    assert released == [process]
    assert stopped == []


@pytest.mark.parametrize("repo", [Path("~/Projects/example"), Path("~/Github/example")])
def test_failed_preflight_never_starts_repository_land(repo, monkeypatch):
    calls = []
    monkeypatch.setattr(subject, "preflight", lambda *args: 1)
    monkeypatch.setattr(subject, "run_step", lambda *args: calls.append(args))

    assert subject.land(repo, "origin/main", ["powershell", "-File", "scripts/land.ps1"]) == 1
    assert calls == []


def test_existing_command_arguments_and_failure_are_preserved(monkeypatch):
    calls = []
    command = ["powershell", "-File", "scripts/land.ps1", "-Yes"]
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)
    monkeypatch.setattr(subject, "run_step", lambda *args: calls.append(args) or 2)

    assert subject.land(Path("repo"), "origin/main", command) == 2
    assert calls[0][1] == command
    assert calls[0][2] == Path("repo")


@pytest.fixture(autouse=True)
def private_land_slots(monkeypatch, tmp_path):
    monkeypatch.setenv("LAND_SLOTS_HOME", str(tmp_path / "slots"))


def test_repository_landing_runs_inside_a_land_slot(monkeypatch):
    events = []

    @contextlib.contextmanager
    def holding(repo=None):
        events.append(("in", repo))
        yield
        events.append("out")

    monkeypatch.setattr(subject.land_slot, "holding", holding)
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)
    monkeypatch.setattr(subject, "run_step", lambda *args: events.append("run") or 0)

    assert subject.land(Path("repo"), "origin/main", ["land"]) == 0
    assert events == [("in", Path("repo")), "run", "out"]


def test_a_failed_preflight_never_waits_for_a_slot(monkeypatch):
    monkeypatch.setattr(subject.land_slot, "holding", lambda repo=None: pytest.fail("took a slot"))
    monkeypatch.setattr(subject, "preflight", lambda *args: 1)
    assert subject.land(Path("repo"), "origin/main", ["land"]) == 1


class PendingProcess:
    pid = 42

    def __init__(self):
        self.timeouts = []

    def wait(self, timeout):
        self.timeouts.append(timeout)
        if len(self.timeouts) == 1:
            raise subprocess.TimeoutExpired("required-tests", timeout)
        return 1


class InterruptedProcess:
    pid = 42

    def wait(self, timeout):
        raise KeyboardInterrupt


@pytest.fixture
def configured_git(monkeypatch):
    def fake_git(repo, *args):
        if args[0] == "branch":
            return "feature"
        if args[0] == "ls-tree":
            return ".testing.json"
        return ""

    monkeypatch.setattr(subject, "git_output", fake_git)


@pytest.mark.parametrize("message", ["checkpoint", "repository landing", "42", "not completed", "No gate is waived"])
def test_checkpoint_reports_running_phase_without_waiving_failure(monkeypatch, capsys, message):

    process = PendingProcess()
    monkeypatch.setattr(subject, "start_process", lambda *args: process, raising=False)
    monkeypatch.setattr(subject, "stop_tree", lambda process: None)
    monkeypatch.setattr(subject, "clock", lambda: 0, raising=False)

    assert subject.run_step("repository landing", ["required-tests"], Path("repo"), subject.Checkpoint()) == 1
    assert process.timeouts == [300, 300]
    output = capsys.readouterr().out
    assert message in output


def test_checkpoint_budget_spans_preflight_and_repository_command(monkeypatch):
    elapsed = iter([0, 120, 240])
    monkeypatch.setattr(subject, "clock", lambda: next(elapsed), raising=False)

    checkpoint = subject.Checkpoint()

    assert checkpoint.remaining() == 180
    assert checkpoint.remaining() == 60


@pytest.mark.parametrize("branch,dirty,reason", [("main", "", "task branch"), ("master", "", "task branch"), ("", "", "task branch"), ("feature", " M source.py", "uncommitted")])
def test_unsafe_worktree_is_rejected_before_gate(branch, dirty, reason, monkeypatch, capsys):
    def fake_git(repo, *args):
        if args == ("branch", "--show-current"):
            return branch
        if args == ("status", "--porcelain"):
            return dirty
        return ""

    calls = []
    monkeypatch.setattr(subject, "git_output", fake_git, raising=False)
    monkeypatch.setattr(subject, "run_step", lambda *args: calls.append(args))

    assert subject.preflight(Path("repo"), "origin/main", None) == 1
    assert calls == []
    assert reason in capsys.readouterr().out


def test_configured_gate_runs_before_expensive_repository_steps(monkeypatch, configured_git):
    calls = []
    monkeypatch.setattr(subject, "run_step", lambda *args: calls.append(args) or 1)

    assert subject.preflight(Path("repo"), "origin/main", None) == 1
    assert len(calls) == 1
    assert calls[0][0] == "early land gate"
    assert calls[0][1][-2:] == ["--base", "origin/main"]
    assert Path(calls[0][1][1]).name == "land_gate.py"
    assert "--skip" not in calls[0][1]


def test_repository_without_shared_config_still_keeps_its_own_command(monkeypatch):
    calls = []
    monkeypatch.setattr(subject, "git_output", lambda repo, *args: "feature" if args[0] == "branch" else "", raising=False)
    monkeypatch.setattr(subject, "run_step", lambda *args: calls.append(args) or 0)

    assert subject.land(Path("repo"), "origin/main", ["git", "land"]) == 0
    assert len(calls) == 1
    assert calls[0][1] == ["git", "land"]


def test_cli_requires_explicit_repository_command(monkeypatch, tmp_path, capsys):
    calls = []
    monkeypatch.setattr(subject, "preflight", lambda *args: calls.append(args))

    assert subject.main(["run", "--repo", str(tmp_path)]) == 1
    assert calls == []
    assert "explicit repository landing command" in capsys.readouterr().err


def test_cli_preflight_does_not_accept_a_landing_command(tmp_path):
    with pytest.raises(SystemExit) as failure:
        subject.main(["preflight", "--repo", str(tmp_path), "--", "git", "land"])

    assert failure.value.code == 2


def test_cli_reports_missing_base_and_never_starts_land(monkeypatch, tmp_path, capsys):
    def fake_git(repo, *args):
        if args[0] == "branch":
            return "feature"
        if args[0] == "rev-parse":
            raise subprocess.CalledProcessError(1, ["git", *args], stderr="unknown revision")
        return ""

    calls = []
    monkeypatch.setattr(subject, "git_output", fake_git)
    monkeypatch.setattr(subject, "run_step", lambda *args: calls.append(args))

    assert subject.main(["run", "--repo", str(tmp_path), "--", "git", "land"]) == 1
    assert calls == []
    assert "landing blocked" in capsys.readouterr().err


def test_cli_preserves_literal_arguments_without_shell_interpretation(monkeypatch, tmp_path):
    calls = []
    command = ["powershell", "-File", "scripts/land.ps1", "-Yes", "a path with spaces"]
    monkeypatch.setattr(subject, "land", lambda *args: calls.append(args) or 0)

    assert subject.main(["run", "--repo", str(tmp_path), "--", *command]) == 0
    assert calls == [(tmp_path.resolve(), "origin/main", command)]


@pytest.mark.parametrize("branch,base,default_ref", [("develop", "origin/develop", ""), ("release/stable", "origin/main", "refs/remotes/origin/release/stable")])
def test_actual_default_and_base_branches_are_protected(branch, base, default_ref, monkeypatch, capsys):
    def fake_git(repo, *args):
        if args[0] == "branch":
            return branch
        if args[0] == "for-each-ref":
            return default_ref
        if args[:2] == ("rev-parse", "--symbolic-full-name"):
            return "refs/remotes/" + base
        return ""

    monkeypatch.setattr(subject, "git_output", fake_git)

    assert subject.preflight(Path("repo"), base, None) == 1
    assert "task branch" in capsys.readouterr().out


def test_interruption_stops_owned_child_and_reports_unknown_land_outcome(monkeypatch, capsys):
    process = InterruptedProcess()
    stopped = []
    monkeypatch.setattr(subject, "start_process", lambda *args: process)
    monkeypatch.setattr(subject, "stop_process", lambda owned: stopped.append(owned), raising=False)

    assert subject.run_step("repository landing", ["git", "land"], Path("repo"), subject.Checkpoint()) == 130
    assert stopped == [process]
    output = capsys.readouterr().out
    assert "interrupted" in output
    assert "verify repository and remote refs" in output


def test_real_phase_handoff_uses_one_checkpoint_budget(monkeypatch, configured_git):
    class FinishedProcess:
        def wait(self, timeout):
            timeouts.append(timeout)
            return 0

    timeouts = []
    elapsed = iter([0, 120, 240])
    monkeypatch.setattr(subject, "clock", lambda: next(elapsed))
    monkeypatch.setattr(subject, "start_process", lambda *args: FinishedProcess())
    monkeypatch.setattr(subject, "release_tree", lambda process: None)

    assert subject.land(Path("repo"), "origin/main", ["git", "land"]) == 0
    assert timeouts == [180, 60]


def test_posix_cleanup_kills_surviving_group_after_parent_exits(monkeypatch):
    signals = []
    process = process_tree.OwnedProcess(InterruptedProcess())
    term, kill = process_tree.signal.SIGTERM, object()
    monkeypatch.setattr(process_tree, "_signal_group", lambda pid, sig: signals.append((pid, sig)) or True)
    monkeypatch.setattr(process_tree, "_wait_while_active", lambda *args: False)
    monkeypatch.setattr(process_tree.signal, "SIGKILL", kill, raising=False)

    process_tree._stop_posix(process, grace_s=1)

    assert signals == [(42, term), (42, kill)]


def test_cleanup_failure_still_reports_pid_and_unknown_remote_outcome(monkeypatch, capsys):
    def cleanup_failure(process):
        raise OSError("termination denied")

    monkeypatch.setattr(subject, "start_process", lambda *args: InterruptedProcess())
    monkeypatch.setattr(subject, "stop_process", cleanup_failure)

    with pytest.raises(OSError, match="termination denied"):
        subject.run_step("repository landing", ["git", "land"], Path("repo"), subject.Checkpoint())

    output = capsys.readouterr().out
    assert "PID=42" in output
    assert "outcome is unknown" in output
    assert "verify repository and remote refs" in output


@pytest.fixture(autouse=True)
def isolated_land_log(tmp_path, monkeypatch):
    log = tmp_path / "lands.jsonl"
    monkeypatch.setenv("AGENT_TIMELOG", str(log))
    monkeypatch.delenv("AGENT_LAND_RUN", raising=False)
    return log


@pytest.fixture
def landing_checkout(tmp_path, monkeypatch):  # shape: allow disposable launcher, imports and Git identity
    """The landing entry points in a detached checkout with its own Git identity."""
    source = Path(__file__).resolve().parents[4]
    repo = tmp_path / "flowstate"
    for relative in ("scripts/land.ps1", "scripts/land.py", "scripts/land_github.py", "scripts/land_worktree.py",
                     "shared/skills/testing/scripts/land_run.py", "shared/skills/testing/scripts/gate_log.py"):
        destination = repo / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, destination)
    for relative in ("testsched/testsched", "testsched/loadgate"):
        shutil.copytree(source / relative, repo / relative, ignore=shutil.ignore_patterns("__pycache__"))
    git = ["git", "-C", str(repo), "-c", "user.name=Landing Fixture", "-c", "user.email=fixture@example.test",
           "-c", f"core.hooksPath={tmp_path / 'no-hooks'}", "-c", "commit.gpgSign=false"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "fixture"], check=True)
    subprocess.run([*git, "switch", "-q", "--detach", "HEAD"], check=True)
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent), prepend=os.pathsep)
    return repo


@pytest.mark.parametrize(("exit_code", "result"), [(9, "failed"), (130, "killed")])
def test_ac1_ac2_bounded_run_records_one_terminal_row(exit_code, result, monkeypatch, isolated_land_log, landing_checkout):
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)
    monkeypatch.setattr(subject, "run_step", lambda *args: exit_code)
    monkeypatch.setenv("AGENT_LAND_LANE", "cheap")
    earlier = {"result": "failed", "repo": "flowstate", "branch": "HEAD"}
    isolated_land_log.write_text(json.dumps(earlier) + "\n", encoding="utf-8")

    assert subject.land(landing_checkout, "origin/main", ["git", "land"]) == exit_code
    history, line = map(json.loads, isolated_land_log.read_text(encoding="utf-8").splitlines())
    assert history == earlier
    assert line["result"] == result
    assert (line["repo"], line["branch"]) == ("flowstate", "HEAD")
    assert line["stage"] == "repository landing" and line["lane"] == "cheap"
    assert isinstance(line["run_s"], int)


def test_ac1_child_inherits_run_state(monkeypatch, tmp_path):
    marker = tmp_path / "marker.json"
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)
    child = ("import os, sys; from pathlib import Path; "
             "Path(sys.argv[1]).write_bytes(Path(os.environ['AGENT_LAND_RUN']).read_bytes())")

    assert subject.land(Path.cwd(), "origin/main", [sys.executable, "-c", child, str(marker)]) == 0
    assert isinstance(json.loads(marker.read_bytes())["started"], (int, float))
    assert "AGENT_LAND_RUN" not in os.environ


def test_command_waits_for_published_child_identity(monkeypatch, tmp_path):  # shape: allow spawn and publication probes
    marker = tmp_path / "started"
    spawned = []
    start = subject.start_process
    publish = subject.land_recovery.track_child

    def capture(*args, **kwargs):
        process = start(*args, **kwargs)
        spawned.append(process)
        return process

    def register(path, *args):
        with pytest.raises(subprocess.TimeoutExpired):
            spawned[-1].wait(timeout=2)
        publish(path, *args)

    monkeypatch.setattr(subject, "start_process", capture)
    monkeypatch.setattr(subject.land_recovery, "track_child", register)
    child = "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()"
    with subject.land_run.recording(Path.cwd(), recovery_log=subject.land_run.log_path()) as path:
        checkpoint = subject.Checkpoint()
        checkpoint.state = path
        assert subject.run_step("land", [sys.executable, "-c", child, str(marker)], tmp_path, checkpoint) == 0
    assert marker.exists()


def test_bounded_land_fails_closed_without_a_recovery_journal(monkeypatch, tmp_path):
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)
    monkeypatch.setattr(subject.land_run, "begin", lambda *args, **kwargs: None)
    monkeypatch.setattr(subject, "spawn_owned", lambda *args, **kwargs: pytest.fail("spawned without a journal"))

    with pytest.raises(OSError, match="could not start landing without a recovery journal"):
        subject.land(tmp_path, "origin/main", ["unused"])


BLOCKED_PROBE = ("import os, sys; sys.path.insert(0, sys.argv[1]); import bounded_land as land; "
             "land.preflight = lambda *_: (print('ready', os.getpid(), flush=True), sys.stdin.read()); "
             "land.land(land.Path.cwd(), 'origin/main', ['unused'])")


@pytest.fixture
def blocked_runner(landing_checkout):
    command = [sys.executable, "-c", BLOCKED_PROBE, str(Path(subject.__file__).resolve().parent)]
    with subprocess.Popen(command, cwd=landing_checkout,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as runner:
        owner = runner
        try:
            # A Windows venv Popen can refer to the redirector, not the journal owner.
            status, pid = runner.stdout.readline().split()
            assert status == "ready"
            owner = runner if runner.pid == int(pid) else psutil.Process(int(pid))
            yield owner
        finally:
            with contextlib.suppress(psutil.NoSuchProcess):
                if runner.poll() is None:
                    owner.kill()
            runner.wait(timeout=10)


def test_next_land_recovers_one_hard_kill(monkeypatch, blocked_runner, isolated_land_log, landing_checkout):
    blocked_runner.kill()
    blocked_runner.wait(timeout=10)
    monkeypatch.setattr(subject, "preflight", lambda *_: 0)
    monkeypatch.setattr(subject, "run_step", lambda *_: 0)

    subject.land(landing_checkout, "origin/main", ["unused"])
    subject.land(landing_checkout, "origin/main", ["unused"])

    assert isolated_land_log.exists(), "hard termination must leave a recoverable outcome"
    (row,) = map(json.loads, isolated_land_log.read_bytes().splitlines())
    assert (row["result"], row["branch"], row["stage"]) == ("killed", "HEAD", "preflight")
    assert row["reconciled_at"] and "finished" not in row


def test_reconcile_leaves_another_live_land_alone(blocked_runner, isolated_land_log):
    (state,) = isolated_land_log.parent.glob("land-*.run")
    before = state.read_bytes()

    subject.main(["reconcile"])

    assert not isolated_land_log.exists()
    assert state.read_bytes() == before


def test_reconcile_preserves_outcome_after_torn_log_tail(blocked_runner, isolated_land_log):
    (state,) = isolated_land_log.parent.glob("land-*.run")
    existing = b'{"result": "landed"}\n{'
    isolated_land_log.write_bytes(existing)
    blocked_runner.kill()
    blocked_runner.wait(timeout=10)

    subject.land_recovery.reconcile()
    subject.land_recovery.reconcile()

    history, damage, recovered = isolated_land_log.read_bytes().splitlines()
    assert history + b"\n" + damage == existing
    assert (json.loads(recovered)["run_id"], json.loads(recovered)["result"]) == (state.name, "killed")
    assert not state.exists()


@pytest.mark.parametrize("outcome", ["killed", "failed"])
def test_reconcile_keeps_journal_when_outcome_sync_fails(blocked_runner, isolated_land_log, outcome):
    (state,) = isolated_land_log.parent.glob("land-*.run")
    blocked_runner.kill()
    blocked_runner.wait(timeout=10)
    if outcome == "failed":
        journal = subject.land_run.read_state(state)
        journal["terminal"] = {"result": outcome, "time": journal["started"]}
        subject.land_run.write_state(state, journal)
    with pytest.MonkeyPatch.context() as faults:
        faults.setattr(subject.land_run.os, "fsync", mock.Mock(side_effect=OSError("sync failed")))
        subject.land_recovery.reconcile()
        subject.land_recovery.reconcile()
        assert state.exists()
    subject.land_recovery.reconcile()
    assert {"run_id": state.name, "result": outcome}.items() <= json.loads(isolated_land_log.read_bytes()).items()
    assert not state.exists()


@pytest.mark.parametrize("identifier", ["run_id", "parent_run_id"])
def test_reconcile_preserves_a_completed_row_after_owner_dies(identifier, blocked_runner, isolated_land_log):
    (state,) = isolated_land_log.parent.glob("land-*.run")
    recorded = json.dumps({identifier: state.name, "result": "landed", "run_s": 8}) + "\n"
    isolated_land_log.write_text(recorded, encoding="utf-8")
    blocked_runner.kill()
    blocked_runner.wait(timeout=10)

    subject.main(["reconcile"])

    assert isolated_land_log.read_text(encoding="utf-8") == recorded
    assert not state.exists()


def test_unrelated_same_branch_outcome_does_not_hide_a_kill(blocked_runner, isolated_land_log):
    (state,) = isolated_land_log.parent.glob("land-*.run")
    prior = {**json.loads(state.read_bytes()), "run_id": "another.run", "result": "failed"}
    isolated_land_log.write_text(json.dumps(prior) + "\n", encoding="utf-8")
    blocked_runner.kill()
    blocked_runner.wait(timeout=10)

    subject.main(["reconcile"])

    earlier, recovered = map(json.loads, isolated_land_log.read_bytes().splitlines())
    assert earlier == prior
    assert (recovered["run_id"], recovered["result"]) == (state.name, "killed")


def test_interrupt_while_waiting_for_slot_records_killed(monkeypatch, isolated_land_log, landing_checkout):
    def interrupt(repo=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(subject, "preflight", lambda *_: 0)
    monkeypatch.setattr(subject.land_slot, "holding", interrupt)

    result = subject.land(landing_checkout, "origin/main", ["unused"])

    assert result == 130
    assert json.loads(isolated_land_log.read_bytes())["result"] == "killed"


def test_ac3_stage_marks_survive_until_failure(monkeypatch, isolated_land_log):
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)
    timer = Path(__file__).with_name("land_run.py")
    child = ("import subprocess, sys; "
             "subprocess.run([sys.executable, sys.argv[1], 'stage', 'suites'], check=True); sys.exit(9)")

    assert subject.land(Path.cwd(), "origin/main", [sys.executable, "-c", child, str(timer)]) == 9
    (line,) = map(json.loads, isolated_land_log.read_bytes().splitlines())
    assert line["stage"] == "suites"
    assert isinstance(line["stages"]["suites"], int)


def test_ac2_land_ps1_logs_its_detached_checkout_refusal(monkeypatch, isolated_land_log, landing_checkout):
    monkeypatch.setenv("LOADGATE", "off")
    script = landing_checkout / "scripts/land.ps1"

    result = subprocess.run(["powershell" if os.name == "nt" else "pwsh", "-NoProfile", "-File", str(script)], capture_output=True, text=True)

    (line,) = map(json.loads, isolated_land_log.read_bytes().splitlines())
    assert result.returncode == 1 and "use a task branch in a linked worktree" in result.stderr
    assert line["result"] == "failed"
    assert (line["repo"], line["branch"]) == ("flowstate", "HEAD")
    assert line["stage"] == "preflight"
    assert isinstance(line["run_s"], int)


def test_direct_land_ps1_starts_fresh_and_restores_inherited_values(monkeypatch, isolated_land_log, tmp_path, landing_checkout):
    script = landing_checkout / "scripts/land.ps1"
    stale = tmp_path / "stale.run"
    stale.write_text('{"started": 1, "stage": "tests", "stage_started": 1, "stages": {}}')
    monkeypatch.setenv("LOADGATE", "off")
    monkeypatch.setenv("AGENT_LAND_RUN", str(stale))
    monkeypatch.setenv("AGENT_LAND_TIMER", "prior-timer")
    command = f"try {{ & '{script}' }} finally {{ Write-Output $env:AGENT_LAND_RUN, $env:AGENT_LAND_TIMER }}"

    result = subprocess.run(["powershell" if os.name == "nt" else "pwsh", "-NoProfile", "-Command", command], capture_output=True, text=True)

    assert isolated_land_log.is_file(), result.stderr
    assert json.loads(isolated_land_log.read_bytes())["run_id"] != stale.name
    assert stale.is_file()
    assert result.stdout.splitlines() == [str(stale), "prior-timer"]


def test_bounded_land_ps1_keeps_the_live_runner_state(monkeypatch, isolated_land_log, landing_checkout):
    script = landing_checkout / "scripts/land.ps1"
    monkeypatch.setenv("LOADGATE", "off")
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)

    result = subject.land(landing_checkout, "origin/main", ["powershell" if os.name == "nt" else "pwsh", "-NoProfile", "-File", str(script)])

    assert result == 1
    (line,) = map(json.loads, isolated_land_log.read_bytes().splitlines())
    assert line["stage"] == "repository landing"


def test_bounded_land_ps1_logs_one_failure_without_psutil(monkeypatch, isolated_land_log, tmp_path, landing_checkout):
    script = landing_checkout / "scripts/land.ps1"
    (tmp_path / "psutil.py").write_text("raise ImportError('psutil is unavailable')", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("LOADGATE", "off")
    monkeypatch.setattr(subject, "preflight", lambda *args: 0)

    result = subject.land(landing_checkout, "origin/main", ["powershell" if os.name == "nt" else "pwsh", "-NoProfile", "-File", str(script)])

    rows = [json.loads(line) for line in isolated_land_log.read_bytes().splitlines()]
    assert result == 1
    assert len(rows) == 1, rows
    assert rows[0]["result"] == "failed" and rows[0]["stage"] == "preflight"
    assert (rows[0]["repo"], rows[0]["branch"]) == ("flowstate", "HEAD")
