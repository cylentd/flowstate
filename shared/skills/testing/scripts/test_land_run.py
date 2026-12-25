"""A land run takes marks from its own repository only, and says why it cannot verify an owner."""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import psutil
import pytest

import land_run as subject

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[3]
TIMER = SCRIPTS / "land_run.py"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def commit(cwd, message):
    git(cwd, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def log(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = t\n\temail = t@t\n[init]\n\tdefaultBranch = main\n"
                      f"[core]\n\thooksPath = {(tmp_path / 'nohooks').as_posix()}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("AGENT_TIMELOG", str(tmp_path / "lands.jsonl"))
    return tmp_path / "lands.jsonl"


@pytest.fixture
def repo_a(tmp_path, log):
    git(tmp_path, "init", "-q", "a")
    commit(tmp_path / "a", "base")
    return tmp_path / "a"


@pytest.fixture
def repo_b(tmp_path, log):
    """A second repository with an origin and a branch ready to land."""
    git(tmp_path, "init", "-q", "--bare", "origin.git")
    git(tmp_path, "clone", "-q", "origin.git", "b")
    commit(tmp_path / "b", "base")
    git(tmp_path / "b", "push", "-q", "origin", "HEAD:main")
    git(tmp_path / "b", "switch", "-q", "-c", "feature")
    commit(tmp_path / "b", "work")
    return tmp_path / "b"


@pytest.fixture
def run_a(repo_a, monkeypatch):
    """A live run for repository A, inherited by every child through the environment."""
    state = subject.begin(repo_a, owner=os.getpid())
    monkeypatch.setenv("AGENT_LAND_RUN", state.as_posix())
    monkeypatch.setenv("AGENT_LAND_TIMER", TIMER.as_posix())
    return state


def timer(cwd, *args, **options):
    return subprocess.run([sys.executable, str(TIMER), *args], cwd=cwd, capture_output=True, text=True, **options)


@pytest.mark.parametrize("action", [
    ("stage", "push"), ("end",), ("finish", "failed"), ("inherited",),
    ("test-failure", "pytest", "AssertionError"),
])
def test_mark_from_another_repository_leaves_the_run_untouched(action, run_a, repo_b, log):
    before = run_a.read_bytes()

    result = timer(repo_b, *action)

    assert (result.returncode, result.stdout) == (0, "")
    assert "another repository" in result.stderr
    assert run_a.read_bytes() == before
    assert not log.exists()


def test_landed_mark_from_another_repository_is_refused(run_a, repo_b, log):
    before = run_a.read_bytes()

    result = timer(repo_b, "landed", "100", input='{"repo": "b"}')

    assert result.returncode == 1 and "another repository" in result.stderr
    assert run_a.read_bytes() == before
    assert not log.exists()


@pytest.mark.parametrize(("row_repo_id", "expected"), [
    ("other/a/.git", False), ("owner/a/.git", True), (None, False),
])
def test_child_terminal_row_matches_repository_identity(tmp_path, log, row_repo_id, expected):
    run = tmp_path / "owner.run"
    run.write_text(json.dumps({"repo": "a", "repo_id": "owner/a/.git", "branch": "main"}))
    row = {"run_id": "child.run", "repo": "a", "branch": "main", "result": "failed"}
    if row_repo_id is not None:
        row["repo_id"] = row_repo_id
    log.write_text(json.dumps(row) + "\n")

    assert subject.has_row(run, since=0) is expected


def test_fake_git_land_in_another_repository_logs_its_own_plain_row(run_a, repo_b, log):
    exec_path = Path(git(repo_b, "--exec-path").stdout.strip())
    bash = str(exec_path.parents[2] / "bin/bash.exe") if os.name == "nt" else "bash"
    before = run_a.read_bytes()

    subprocess.run([bash, str(ROOT / "scripts/git-land.sh")], cwd=repo_b, capture_output=True, check=True)

    row = json.loads(log.read_bytes())
    assert (row["repo"], row["result"]) == ("b", "landed")
    assert row["repo_id"] == os.path.normcase(str((repo_b / ".git").resolve()))
    assert "run_id" not in row and "stages" not in row
    assert run_a.read_bytes() == before


def test_mark_from_a_linked_worktree_of_the_run_repository_is_recorded(run_a, repo_a, tmp_path):
    git(repo_a, "worktree", "add", "-q", "-b", "task", str(tmp_path / "wt"))

    timer(tmp_path / "wt", "stage", "suites", check=True)

    assert json.loads(run_a.read_bytes())["stage"] == "suites"


def test_caller_option_names_the_repository_when_run_from_elsewhere(run_a, repo_a, tmp_path):
    timer(tmp_path, "--caller", str(repo_a), "stage", "suites", check=True)

    assert json.loads(run_a.read_bytes())["stage"] == "suites"


def test_finish_removes_suite_receipts(run_a):
    subject.record_suite(run_a, "first", 1.25, None)
    subject.record_suite(run_a, "second", 2.5, None)
    receipts = list(run_a.parent.glob(f"{run_a.name}.suite-*"))
    assert len(receipts) == 2

    subject.finish(run_a, subject.OK)

    assert not any(receipt.exists() for receipt in receipts)


@pytest.mark.parametrize("outcome", [subject.FAILED, subject.KILLED])
def test_finish_records_completed_suites_on_terminal_rows(run_a, log, outcome):
    ids = ["call test_example.py::test_example[synthetic-value]", "setup test_example.py::test_other"]
    subject.record_suite(run_a, "test_example.py", 1.25, [(0.5, ids[0]), (0.25, ids[1])])
    state = subject.read_state(run_a)

    subject.finish(run_a, outcome, now=state["started"] + 2)

    assert json.loads(log.read_bytes()) == {
        "repo": "a", "branch": "main", "stage": "preflight",
        "finished": datetime.fromtimestamp(state["started"] + 2, timezone.utc).isoformat(), "run_s": 2,
        "run_id": run_a.name, "repo_id": state["repo_id"], "result": outcome, "stages": {"preflight": 2},
        "suites": {"test_example.py": {"wall_s": 1.25, "slowest": [[0.5], [0.25]]}},
    }


def test_landed_row_keeps_test_ids(run_a, log):
    test_id = "call test_example.py::test_example[synthetic-value]"
    subject.record_suite(run_a, "test_example.py", 1.25, [(0.5, test_id)])
    state = subject.read_state(run_a)

    subject.append(run_a, {"repo": "a"}, subject.LANDED, state["started"] + 2)

    assert json.loads(log.read_bytes()) == {
        "repo": "a", "run_s": 2, "run_id": run_a.name, "repo_id": state["repo_id"], "result": "landed",
        "stages": {"preflight": 2},
        "suites": {"test_example.py": {"wall_s": 1.25, "slowest": [[0.5, test_id]]}},
    }


def test_finish_accepts_a_journal_written_before_failure_receipts(run_a, log):
    historical = {"repo": "a", "repo_id": "a/.git", "branch": "main", "started": 100,
                  "stage": "testsched", "stage_started": 101, "stages": {"preflight": 1}}
    run_a.write_text(json.dumps(historical), encoding="utf-8")

    subject.finish(run_a, subject.FAILED, now=102)

    row = json.loads(log.read_bytes())
    assert (row["result"], row["run_s"], row["stages"]) == ("failed", 2, {"preflight": 1, "testsched": 1})
    assert "failure" not in row


@pytest.mark.parametrize("invalid", [
    ("pytest", "test_a.py::test_x[synthetic-value]", "AssertionError"),
    ("pytest", "test_a.py::test_x", "AssertionError"),
    ("pytest command", "AssertionError"),
    ("a" * 65, "AssertionError"),
    ("pytest", "AssertionError: synthetic-value"),
    ("pytest", "AssertionError", "AssertionError"),
    ("pytest", "AssertionError", "TypeError", "ValueError", "RuntimeError"),
], ids=["parameterized-id", "plain-id", "suite-shape", "suite-bound", "raw-line", "duplicate", "line-bound"])
def test_invalid_failure_cannot_claim_first_receipt(repo_a, run_a, invalid):
    before = run_a.read_bytes()
    rejected = timer(repo_a, "test-failure", *invalid)
    after = run_a.read_bytes()
    timer(repo_a, "test-failure", "pytest", "AssertionError", check=True)

    assert after == before
    assert rejected.stderr.strip() == "land timing: invalid test failure receipt"
    assert json.loads(run_a.read_bytes())["failure"] == {"suite": "pytest", "lines": ["AssertionError"]}


def test_later_failure_keeps_first_receipt(repo_a, run_a):
    timer(repo_a, "test-failure", "pytest", "AssertionError", check=True)
    first = run_a.read_bytes()

    timer(repo_a, "test-failure", "check", "Command failed", check=True)

    assert json.loads(first)["failure"] == {"suite": "pytest", "lines": ["AssertionError"]}
    assert run_a.read_bytes() == first


def test_record_suite_caps_long_test_ids_in_the_land_row(run_a, log):
    prefix = "call test_example.py::test_example["
    subject.record_suite(run_a, "test_example.py", 1.25, [(0.5, prefix + "a" * 2048 + "]")])

    subject.append(run_a, {"repo": "a"}, subject.LANDED)

    [[seconds, test_id]] = json.loads(log.read_bytes())["suites"]["test_example.py"]["slowest"]
    assert (seconds, test_id) == (0.5, prefix + "a" * (96 - len(prefix) - len("...")) + "...")


def test_direct_land_ps1_logs_its_failure_when_started_outside_the_repository(tmp_path, log, monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")
    monkeypatch.delenv("AGENT_LAND_RUN", raising=False)
    command = ["powershell" if os.name == "nt" else "pwsh", "-NoProfile", "-File", str(ROOT / "scripts/land.ps1")]

    subprocess.run(command, cwd=tmp_path, capture_output=True)

    assert json.loads(log.read_bytes())["result"] == "failed"


@pytest.mark.parametrize(("target", "name", "value", "cause"), [
    (sys.modules, "psutil", None, "ModuleNotFoundError"),
    (psutil, "Process", Mock(side_effect=psutil.AccessDenied(pid=1)), "AccessDenied"),
])
def test_unverifiable_owner_warns_once_and_starts_fresh(target, name, value, cause, tmp_path, monkeypatch, capsys):
    state = tmp_path / "live.run"
    state.write_text(json.dumps({"owner": {"pid": os.getpid(), "recorded_at": 0}}))
    (monkeypatch.setitem if target is sys.modules else monkeypatch.setattr)(target, name, value)

    assert subject.inherited(state) is False
    (warning,) = capsys.readouterr().err.splitlines()
    assert cause in warning and "fresh run" in warning


def test_finish_cleans_up_own_receipts_and_sweeps_stale_orphans(run_a):
    import time

    subject.record_suite(run_a, "first", 1.0, None)
    own_receipts = list(run_a.parent.glob(f"{run_a.name}.suite-*"))
    stale, recent, keep = (run_a.parent / n for n in ("land-crashed.run.suite-old", "land-other.run.suite-new", "notes.txt"))
    for path in (stale, recent, keep):
        path.write_text("x", encoding="utf-8")
    old_ts = time.time() - 7200
    os.utime(stale, (old_ts, old_ts))
    os.utime(keep, (old_ts, old_ts))
    subject.finish(run_a, subject.FAILED)
    assert len(own_receipts) == 1 and not any(r.exists() for r in own_receipts)
    assert not stale.exists() and recent.exists() and keep.exists()
