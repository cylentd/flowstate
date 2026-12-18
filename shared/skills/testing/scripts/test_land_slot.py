"""A per-repo land slot: overlapping suites in one repo wait without blocking other repos."""
import json

import pytest

import land_slot as subject

ALIVE = {"pid": 100, "started": 5.0}
DEAD = {"pid": 200, "started": 6.0}


MAX_POLLS = 50


def claim(tmp_path, owner, **options):
    polls = []

    def bounded_sleep(_):  # fails the test rather than spinning forever on a slot that never frees
        polls.append(1)
        assert len(polls) < MAX_POLLS, "claim never got a slot"

    return subject.acquire(tmp_path, 1, owner, sleep=options.pop("sleep", bounded_sleep),
                           alive=options.pop("alive", lambda who: who == ALIVE), **options)


def test_slot_count_defaults_to_one_and_reads_the_env():
    assert subject.slot_count({}) == 1
    assert subject.slot_count({subject.SLOTS_ENV: "3"}) == 3


@pytest.mark.parametrize("bad", ["0", "-2", "many", ""])
def test_slot_count_falls_back_to_default_on_a_bad_value(bad):
    assert subject.slot_count({subject.SLOTS_ENV: bad}) == 1


def test_acquire_takes_a_free_slot_and_records_its_owner(tmp_path):
    slot = claim(tmp_path, ALIVE)
    assert json.loads(slot.read_text()) == ALIVE


def test_second_claim_waits_until_the_first_releases(tmp_path):
    first = claim(tmp_path, ALIVE)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        subject.release(first)

    second = claim(tmp_path, DEAD, alive=lambda who: who == ALIVE or who == DEAD, sleep=sleep)
    assert len(waits) == 1
    assert json.loads(second.read_text()) == DEAD


def test_two_slots_admit_two_holders(tmp_path):
    options = {"sleep": lambda _: None, "alive": lambda who: True}
    one = subject.acquire(tmp_path, 2, ALIVE, **options)
    two = subject.acquire(tmp_path, 2, DEAD, **options)
    assert one != two


def test_a_dead_owner_slot_is_taken_over(tmp_path):
    claim(tmp_path, DEAD, alive=lambda who: True)
    taken = claim(tmp_path, ALIVE)
    assert json.loads(taken.read_text()) == ALIVE


def test_waiting_is_announced_once_with_the_holder(tmp_path):
    first = claim(tmp_path, ALIVE)
    said = []
    ticks = []

    def sleep(seconds):
        ticks.append(seconds)
        if len(ticks) == 3:
            subject.release(first)

    claim(tmp_path, DEAD, alive=lambda who: True, sleep=sleep, say=said.append)
    assert len(ticks) == 3
    assert len(said) == 1
    assert "100" in said[0]


def test_release_removes_the_slot_and_ignores_a_missing_one(tmp_path):
    slot = claim(tmp_path, ALIVE)
    subject.release(slot)
    subject.release(slot)
    assert not slot.exists()


def test_run_command_holds_the_slot_while_it_runs_and_frees_it_after(tmp_path):
    seen = []

    def runner(command):
        seen.append(sorted(p.name for p in tmp_path.iterdir()))
        return 7

    code = subject.run_in_slot(["echo"], tmp_path, 1, runner=runner, alive=lambda who: True,
                               sleep=lambda _: None)
    assert code == 7
    assert seen == [["slot-0.json"]]
    assert list(tmp_path.iterdir()) == []


def test_run_command_frees_the_slot_when_the_command_raises(tmp_path):
    def runner(command):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        subject.run_in_slot(["echo"], tmp_path, 1, runner=runner, alive=lambda who: True,
                            sleep=lambda _: None)
    assert list(tmp_path.iterdir()) == []


def test_different_repos_acquire_slots_independently(tmp_path):
    flowstate = subject.slot_root(tmp_path, tmp_path / "flowstate")
    demo_app = subject.slot_root(tmp_path, tmp_path / "demo-app")
    assert flowstate != demo_app
    first = claim(flowstate, ALIVE)
    second = claim(demo_app, DEAD, alive=lambda who: True)
    assert first.parent != second.parent


def test_worktrees_of_same_repo_share_one_slot_root(tmp_path):
    import subprocess
    main = tmp_path / "flowstate"
    worktree = tmp_path / "flowstate-wt"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
           "-c", f"core.hooksPath={tmp_path / 'no-hooks'}"]
    subprocess.run([*git, "init", "-q", "-b", "trunk", str(main)], check=True)
    subprocess.run([*git, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run([*git, "-C", str(main), "worktree", "add", "-qb", "task", str(worktree)], check=True)
    assert subject.slot_root(tmp_path / "slots", main) == subject.slot_root(tmp_path / "slots", worktree)


def test_cli_accepts_repo_flag_and_scopes_slot_root(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setenv("LAND_SLOTS_HOME", str(tmp_path / "slots"))
    monkeypatch.setattr(subject, "run_in_slot", lambda cmd, root, count: seen.append((cmd, root, count)) or 0)
    repo = tmp_path / "demo-app"
    assert subject.main(["run", "--repo", str(repo), "--", "echo", "hi"]) == 0
    assert seen == [(["echo", "hi"], subject.slot_root(tmp_path / "slots", repo), 1)]
