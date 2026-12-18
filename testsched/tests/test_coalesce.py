"""Tests for the one-at-a-time job (SPEC 8, 13): a live run holds it, the latest pending sha runs next.
Run: python -m pytest testsched/tests/test_coalesce.py"""
import json
import os
import subprocess
import sys

import psutil
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from loadgate import state  # noqa: E402
from testsched import coalesce  # noqa: E402


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    return state.home()


@pytest.fixture
def repo(tmp_path):
    git("init", "--bare", "-b", "main", str(tmp_path / "origin.git"), cwd=tmp_path)
    git("clone", str(tmp_path / "origin.git"), str(tmp_path / "clone"), cwd=tmp_path)
    return tmp_path / "clone"


@pytest.fixture
def job(repo, lg_home):
    """The job's state dir for ('postland')."""
    return lg_home / "tests" / "coalesce" / state.repo_id(repo) / "postland"


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---- pure decisions (moved from postland.py) ----

@pytest.mark.parametrize("running, alive, want", [
    (None, True, "run"),
    ({"pid": 1}, False, "run"),
    ({"pid": 1}, True, "pending"),
])
def test_decide(running, alive, want):
    assert coalesce.decide(running, lambda r: alive) == want


@pytest.mark.parametrize("pending, done, want", [
    (None, "a", None),
    ("a", "a", None),
    ("b", "a", "b"),
])
def test_next_sha(pending, done, want):
    assert coalesce.next_sha(pending, done) == want


# ---- submit ----

def test_first_submit_runs_and_records_this_process(repo, job):
    assert coalesce.submit(repo, "postland", "aaa") == "run"
    rec = read(job / "running.json")
    assert (rec["pid"], rec["sha"]) == (os.getpid(), "aaa")


def test_running_record_carries_the_create_time_so_pid_reuse_is_caught(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    assert abs(read(job / "running.json")["started"] - psutil.Process().create_time()) < 1


def test_submit_while_a_live_run_holds_it_is_pending(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    assert coalesce.submit(repo, "postland", "bbb") == "pending"
    assert read(job / "pending.json") == {"sha": "bbb"}
    assert read(job / "running.json")["sha"] == "aaa"


def test_a_later_pending_sha_replaces_the_earlier(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    coalesce.submit(repo, "postland", "bbb")
    coalesce.submit(repo, "postland", "ccc")
    assert read(job / "pending.json") == {"sha": "ccc"}


def test_advance_runs_only_the_latest_pending_sha(repo, job):
    for sha in ("aaa", "bbb", "ccc"):
        coalesce.submit(repo, "postland", sha)
    assert coalesce.advance(repo, "postland", "aaa") == "ccc"
    assert read(job / "running.json")["sha"] == "ccc"
    assert not (job / "pending.json").exists()


def test_advance_with_nothing_pending_frees_the_job(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    assert coalesce.advance(repo, "postland", "aaa") is None
    assert not (job / "running.json").exists()
    assert coalesce.submit(repo, "postland", "bbb") == "run"


def test_advance_skips_a_pending_sha_that_is_the_one_just_run(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    coalesce.submit(repo, "postland", "aaa")
    assert coalesce.advance(repo, "postland", "aaa") is None
    assert not (job / "running.json").exists() and not (job / "pending.json").exists()


# ---- a dead runner ----

def test_a_dead_runner_is_cleared_and_the_new_sha_runs(repo, job):
    job.mkdir(parents=True)
    (job / "running.json").write_text(json.dumps({"pid": dead_pid(), "sha": "old", "started": None}))
    assert coalesce.submit(repo, "postland", "new") == "run"
    assert read(job / "running.json")["sha"] == "new"


def test_a_dead_runners_pending_sha_does_not_outlive_it(repo, job):
    job.mkdir(parents=True)
    (job / "running.json").write_text(json.dumps({"pid": dead_pid(), "sha": "old", "started": None}))
    (job / "pending.json").write_text(json.dumps({"sha": "stale"}))
    coalesce.submit(repo, "postland", "new")
    assert not (job / "pending.json").exists()


def test_a_reused_pid_with_a_different_create_time_is_a_dead_runner(repo, job):
    job.mkdir(parents=True)
    other_life = psutil.Process().create_time() - 3600
    (job / "running.json").write_text(json.dumps({"pid": os.getpid(), "sha": "old", "started": other_life}))
    assert coalesce.submit(repo, "postland", "new") == "run"


def test_an_unreadable_running_record_counts_as_absent(repo, job):
    job.mkdir(parents=True)
    (job / "running.json").write_text("{torn")
    assert coalesce.submit(repo, "postland", "aaa") == "run"


# ---- clear ----

def test_clear_drops_running_and_pending(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    coalesce.submit(repo, "postland", "bbb")
    coalesce.clear(repo, "postland")
    assert not (job / "running.json").exists() and not (job / "pending.json").exists()


def test_clear_on_an_idle_job_is_quiet(repo):
    assert coalesce.clear(repo, "postland") is None
    assert coalesce.submit(repo, "postland", "aaa") == "run"


def test_clear_still_works_when_the_lock_stays_busy(repo, job):
    coalesce.submit(repo, "postland", "aaa")
    (job / ".lock").write_text("")    # a fresh lock held by someone alive
    coalesce.clear(repo, "postland", lock_wait=0.1)
    assert not (job / "running.json").exists()


# ---- the busy lock ----

def test_submit_raises_when_the_lock_stays_busy(repo, job):
    job.mkdir(parents=True)
    (job / ".lock").write_text("")
    with pytest.raises(TimeoutError):
        coalesce.submit(repo, "postland", "aaa", lock_wait=0.1)
    assert not (job / "running.json").exists()


# ---- isolation ----

def test_jobs_by_name_do_not_block_each_other(repo):
    assert coalesce.submit(repo, "postland", "aaa") == "run"
    assert coalesce.submit(repo, "other", "aaa") == "run"


def test_a_name_with_path_characters_stays_inside_the_repo_dir(repo, lg_home):
    coalesce.submit(repo, "../escape", "aaa")
    assert not (lg_home / "tests" / "escape").exists()
    assert list((lg_home / "tests" / "coalesce" / state.repo_id(repo)).iterdir())


def test_repos_with_different_origins_do_not_share_a_job(repo, tmp_path):
    git("init", "--bare", "-b", "main", str(tmp_path / "o2.git"), cwd=tmp_path)
    git("clone", str(tmp_path / "o2.git"), str(tmp_path / "c2"), cwd=tmp_path)
    assert coalesce.submit(repo, "postland", "aaa") == "run"
    assert coalesce.submit(tmp_path / "c2", "postland", "aaa") == "run"


# ---- the loop a client runs ----

def test_run_loop_runs_each_sha_the_work_leaves_pending_then_frees_the_job(repo, job):
    seen, arrivals = [], {"aaa": ["bbb", "ccc"]}    # two more lands arrive while aaa runs
    answers = []

    def work(sha):
        seen.append(sha)
        answers.extend(coalesce.submit(repo, "postland", s) for s in arrivals.get(sha, []))
    assert coalesce.submit(repo, "postland", "aaa", work=work) == "run"
    assert answers == ["pending", "pending"]
    assert seen == ["aaa", "ccc"]
    assert not (job / "running.json").exists()


def test_run_loop_returns_pending_without_working_when_a_run_lives(repo):
    coalesce.submit(repo, "postland", "aaa")
    called = []
    assert coalesce.submit(repo, "postland", "bbb", work=called.append) == "pending"
    assert called == []


def test_run_loop_clears_state_when_the_work_raises(repo, job):
    def work(sha):
        coalesce.submit(repo, "postland", "later")    # pending when the crash comes
        raise RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        coalesce.submit(repo, "postland", "aaa", work=work)
    assert not (job / "running.json").exists() and not (job / "pending.json").exists()
