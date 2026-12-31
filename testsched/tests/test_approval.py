"""The approved-pair pin on `ts.py land` (SPEC 12, "Approved pair"): TESTSCHED_APPROVED_HEAD/BASE.
In-memory scenarios, then two against a scratch bare origin and the real git-land script."""
import json
import os
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import ts  # noqa: E402
from testsched import approval, batch, queue  # noqa: E402
from batch_fake import FakeRepo  # noqa: E402
from test_batch import Scratch, conf_for, git, git_env, isolated, no_live_land  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("no_live_land")
HEAD_VAR, BASE_VAR = "TESTSCHED_APPROVED_HEAD", "TESTSCHED_APPROVED_BASE"
SHA_A, SHA_B = "a" * 40, "b" * 40


class PinnedRepo(FakeRepo):
    """FakeRepo plus the commands of a verified `git land` and the cleanup after it."""

    def __init__(self, root, config):
        super().__init__(root, config)
        self.calls, self.land_exit, self.before_land = [], 0, None
        plain = self.history.command
        self.history.command = lambda wt, args: self.pinned_command(wt, args) or plain(wt, args)

    def pinned_command(self, worktree, args):
        self.calls.append(args)
        history = self.history
        match args:
            case ["land", "--checked-head", head, "--checked-base", base, "--verified-branch", _, "--require-update"]:
                return self.verified_land(worktree, head, base)
            case ["rev-list", "--parents", "-n", "1", sha]:
                return 0, f"{sha} {history.commits[sha].parent}"
        return self.cleanup_command(worktree, args)

    def cleanup_command(self, worktree, args):
        history = self.history
        match args:
            case ["worktree", "list", "--porcelain"]:
                return 0, f"worktree {self.main}\nbranch refs/heads/main"
            case ["rev-parse", "--verify", "--quiet", "refs/heads/main"]:
                return 0, history.refs["main"]
            case ["status", "--porcelain", "--untracked-files=normal"]:
                return 0, ""
            case ["merge", "--quiet", "--ff-only", "--no-overwrite-ignore", sha]:
                history.refs["main"] = sha
                return 0, ""
            case ["checkout", "--quiet", "--detach", sha]:
                history.heads[worktree] = sha
                return 0, ""
        return None

    def verified_land(self, worktree, head, base):
        if self.before_land:
            self.before_land()
        if self.land_exit:
            return self.land_exit, "refused"
        history = self.history
        if history.resolve(worktree, "HEAD") != head or history.remote != base:
            return 3, "moved"
        history.remote = history.refs["origin/main"] = head
        return 0, ""

    def pinned(self, files):
        branch = self.branch("b1", files)
        return branch, approval.Approved(self.history.refs["b1"], self.history.remote)

    def lands(self):
        return [call for call in self.calls if call[0] == "land"]


def test_land_logs_and_queue_state_stay_under_this_tests_folder(tmp_path):
    assert pathlib.Path(os.environ.get("AGENT_TIMELOG", "")).parent == tmp_path
    assert pathlib.Path(os.environ.get("LOADGATE_HOME", "")).parent == tmp_path


@pytest.fixture
def pin_repo(tmp_path):
    return PinnedRepo(tmp_path, json.dumps(conf_for(tmp_path / "fake_test.py")))


def assert_refused(repo, result):
    """Nothing landed, nothing requeued, and the approved commit is still the branch."""
    assert (result["landed"], result["requeue"], result["exit"]) == ([], [], 1)
    assert [e["branch"] for e in result["ejected"]] == ["b1"]
    assert not [c for c in repo.calls if c[0] in ("rebase", "commit", "reset")]


def test_pinned_land_pushes_the_approved_head_and_tidies(pin_repo):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    result = pin_repo.land([branch], yes=True, approved=pin)
    assert result["landed"] == [{"branch": "b1", "sha": pin.head}]
    assert pin_repo.history.remote == pin_repo.history.refs["main"] == pin.head
    assert "b1" not in pin_repo.history.refs
    assert len(pin_repo.runs()) == 1
    assert not [c for c in pin_repo.calls if c[0] == "rebase"]


@pytest.mark.parametrize("environ", [
    {HEAD_VAR: SHA_A}, {BASE_VAR: SHA_B}, {HEAD_VAR: "", BASE_VAR: SHA_B}, {HEAD_VAR: SHA_A, BASE_VAR: ""},
    {HEAD_VAR: SHA_A[:12], BASE_VAR: SHA_B}, {HEAD_VAR: SHA_A, BASE_VAR: "B" * 40},
    {HEAD_VAR: "HEAD", BASE_VAR: SHA_B}, {HEAD_VAR: SHA_A + "\n", BASE_VAR: SHA_B}])
def test_partial_or_malformed_pair_is_refused(environ):
    with pytest.raises(ValueError, match="TESTSCHED_APPROVED"):
        approval.from_env(environ)


@pytest.mark.parametrize("environ, expected", [
    ({}, None), ({HEAD_VAR: SHA_A, BASE_VAR: SHA_B}, approval.Approved(SHA_A, SHA_B))])
def test_pair_is_read_only_when_both_are_given(environ, expected):
    assert approval.from_env(environ) == expected


@pytest.fixture
def cli(monkeypatch, tmp_path):
    """`ts.py` with batch.land recorded: (argv) -> (exit, calls). Each call holds the pin and the child env."""
    calls = []

    def land(repo, branches, **kwargs):
        calls.append((kwargs.get("approved"), [k for k in os.environ if k.startswith("TESTSCHED_APPROVED")]))
        return {"exit": 0}

    monkeypatch.setattr(ts.batch, "land", land)
    monkeypatch.setattr(ts.batch, "LAND_TIMER", tmp_path / "absent")
    return lambda *argv: (ts.main(list(argv)), calls)


LAND = ("land", "--repo", "r", "--branch", "b1", "--worktree", "w", "--yes")


def test_cli_passes_the_pair_and_removes_it_from_the_environment(cli, monkeypatch):
    monkeypatch.setenv(HEAD_VAR, SHA_A)
    monkeypatch.setenv(BASE_VAR, SHA_B)
    assert cli(*LAND) == (0, [(approval.Approved(SHA_A, SHA_B), [])])


def test_cli_without_the_pair_lands_unpinned(cli):
    assert cli(*LAND) == (0, [(None, [])])


@pytest.mark.parametrize("argv, head", [
    (LAND, SHA_A[:7]), (("batch-land", "--repo", "r", "--branch", "b1:w"), SHA_A)])
def test_cli_refuses_before_any_effect(cli, monkeypatch, argv, head):
    monkeypatch.setenv(HEAD_VAR, head)
    monkeypatch.setenv(BASE_VAR, SHA_B)
    assert cli(*argv) == (2, [])


def test_the_install_probe_with_half_a_pair_exits_2_and_names_both(cli, monkeypatch, capsys):
    monkeypatch.setenv(HEAD_VAR, "x")
    assert cli(*LAND, "--dry-run") == (2, [])
    assert f"{HEAD_VAR} and {BASE_VAR}" in capsys.readouterr().err


@pytest.mark.parametrize("names, base", [(["b1", "b2"], "main"), (["b1"], "release"), (["main"], "main")])
def test_only_one_task_branch_on_main_can_be_pinned(pin_repo, names, base):
    with pytest.raises(ValueError, match="one task branch"):
        pin_repo.land([(n, str(pin_repo.main)) for n in names], base=base,
                      approved=approval.Approved(SHA_A, SHA_B))
    assert pin_repo.calls == []


@pytest.mark.parametrize("move", [
    lambda repo, wt: repo.commit_file(wt, "late.txt", "late\n", "late"),
    lambda repo, wt: repo.push_to_main("moved.txt", "moved\n"),
    lambda repo, wt: repo.history.checkout(pathlib.Path(wt), "main")], ids=["head", "base", "branch"])
def test_a_move_before_the_land_runs_no_test(pin_repo, move):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    move(pin_repo, branch[1])
    assert_refused(pin_repo, pin_repo.land([branch], yes=True, approved=pin))
    assert pin_repo.runs() == [] and pin_repo.lands() == []


def test_a_head_with_two_commits_over_base_is_refused(pin_repo):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    pin_repo.commit_file(branch[1], "b.txt", "b\n", "second")
    moved = approval.Approved(pin_repo.history.refs["b1"], pin.base)
    assert_refused(pin_repo, pin_repo.land([branch], yes=True, approved=moved))


@pytest.fixture
def move_during(pin_repo, monkeypatch):
    """(stage, move) -> run `move` once, when `stage` is reached. Returns the `ensure` hook for the build stage."""
    def arm(stage, move):
        once, plain_run, plain_enter = iter([True]), pin_repo.run_process, queue.enter
        hit = lambda *_: next(once, False) and move()

        def run_process(argv, **kwargs):
            return (plain_run(argv, **kwargs), stage in argv[2:3] and hit())[0]

        pin_repo.run_process = run_process
        if stage == "queue":
            monkeypatch.setattr(batch.queue, "enter", lambda *a, **k: (hit(), plain_enter(*a, **k))[1])
        return hit if stage == "build" else None
    return arm


@pytest.mark.parametrize("move", [
    lambda repo, wt: repo.push_to_main("moved.txt", "moved\n"),
    lambda repo, wt: repo.commit_file(wt, "late.txt", "late\n", "late")], ids=["base", "head"])
@pytest.mark.parametrize("stage", ["check", "test", "queue", "build"])
def test_a_move_during_the_land_publishes_nothing(pin_repo, move_during, stage, move):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    ensure = move_during(stage, lambda: move(pin_repo, branch[1]))
    assert_refused(pin_repo, pin_repo.land([branch], yes=True, approved=pin, ensure=ensure))
    assert pin_repo.lands() == []


@pytest.mark.parametrize("code", [2, 3, 4])
def test_a_refused_push_is_not_retried(pin_repo, code):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    pin_repo.land_exit = code
    result = pin_repo.land([branch], yes=True, approved=pin)
    assert_refused(pin_repo, result)
    assert len(pin_repo.lands()) == 1


@pytest.mark.parametrize("files, reason", [
    ({"a.txt": "a\n", "fail.marker": "t::x"}, "tests"), ({"a.txt": "a\n"}, "branch check")])
def test_required_failures_still_stop_a_pinned_land(pin_repo, files, reason):
    branch, pin = pin_repo.pinned(files)
    plain = pin_repo.run_process

    def run_process(argv, **kwargs):
        done = plain(argv, **kwargs)
        done.returncode = 1 if reason == "branch check" and argv[2:3] == ["check"] else done.returncode
        return done

    pin_repo.run_process = run_process
    result = pin_repo.land([branch], yes=True, approved=pin)
    assert_refused(pin_repo, result)
    assert [e["reason"] for e in result["ejected"]] == [reason]


def test_build_output_is_left_in_the_worktree_not_folded(pin_repo):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    built = pathlib.Path(branch[1]) / "gen.txt"
    result = pin_repo.land([branch], yes=True, approved=pin, ensure=lambda wt: built.write_text("built\n"))
    assert_refused(pin_repo, result)
    assert "gen.txt" in result["ejected"][0]["reason"]
    assert built.read_text() == "built\n" and pin_repo.history.refs["b1"] == pin.head


def test_a_queue_timeout_does_not_requeue_a_pinned_branch(pin_repo, monkeypatch):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})

    def busy(*args, **kwargs):
        raise TimeoutError("busy")

    monkeypatch.setattr(batch.queue, "enter", busy)
    result = pin_repo.land([branch], yes=True, approved=pin)
    assert (result["landed"], result["requeue"], result["exit"]) == ([], [], batch.EXIT_QUEUE)


@pytest.mark.parametrize("move, code, verdict", [
    (None, 0, "plan approved pair: match"),
    (lambda repo, wt: repo.push_to_main("moved.txt", "moved\n"), 1, "plan approved pair: would refuse")],
    ids=["match", "base-moved"])
def test_dry_run_reports_the_pair_and_writes_nothing(pin_repo, capsys, move, code, verdict):
    branch, pin = pin_repo.pinned({"a.txt": "a\n"})
    if move:
        move(pin_repo, branch[1])
        pin_repo.history.refs["origin/main"] = pin_repo.history.remote
    result = pin_repo.land([branch], yes=True, dry_run=True, approved=pin)
    assert result["exit"] == code and verdict in capsys.readouterr().out
    assert pin_repo.lands() == [] and pin_repo.runs() == []


@pytest.fixture
def scratch(tmp_path, git_env, monkeypatch):    # noqa: F811
    repo = Scratch(tmp_path)
    monkeypatch.setenv("FAKE_CTRL", str(repo.ctrl))
    repo.ctrl.mkdir(exist_ok=True)
    branch = repo.branch("b1", {"a.txt": "a\n"})
    pin = approval.Approved(git(branch[1], "rev-parse", "HEAD"), git(repo.main, "rev-parse", "origin/main"))
    return repo, branch, pin


def test_real_git_land_publishes_the_pinned_head(scratch):
    repo, branch, pin = scratch
    result = batch.land(str(repo.main), [branch], yes=True, approved=pin)
    assert result["landed"] == [{"branch": "b1", "sha": pin.head}]
    assert git(repo.origin, "rev-parse", "main") == git(repo.main, "rev-parse", "main") == pin.head
    assert git(repo.main, "branch", "--list", "b1") == ""


def test_real_git_land_leaves_a_moved_remote_alone(scratch):
    repo, branch, pin = scratch
    (repo.ctrl / "push_once").write_text(str(repo.other))
    result = batch.land(str(repo.main), [branch], yes=True, approved=pin)
    assert (result["landed"], result["requeue"], result["exit"]) == ([], [], 1)
    assert repo.origin_log()[-1] == "main moved"
    assert git(branch[1], "rev-parse", "HEAD") == pin.head


def test_real_merge_commit_is_not_the_approved_single_commit(scratch):
    repo, branch, pin = scratch
    old = git(repo.main, "rev-parse", f"{pin.base}~1")
    tree = git(branch[1], "rev-parse", "HEAD^{tree}")
    merge = git(branch[1], "commit-tree", tree, "-p", pin.base, "-p", old, "-m", "merge")
    git(branch[1], "reset", "-q", "--hard", merge)
    result = batch.land(str(repo.main), [branch], yes=True, approved=approval.Approved(merge, pin.base))
    assert result["landed"] == [] and "one commit" in result["ejected"][0]["reason"]
    assert repo.runs() == [] and git(repo.origin, "rev-parse", "main") == pin.base


FREEZE = "import pathlib, sys\nroot = pathlib.Path(sys.argv[sys.argv.index('--repo') + 1])\n" \
    "(root / 'tests').mkdir(exist_ok=True)\n(root / 'tests/.frozen.json').write_text('{}')\n"


def test_real_freeze_update_is_refused_rather_than_folded(scratch, tmp_path, monkeypatch):
    repo, branch, pin = scratch
    (tmp_path / "skill").mkdir()
    (tmp_path / "skill/freeze.py").write_text(FREEZE)
    monkeypatch.setenv("TESTING_SKILL", str(tmp_path / "skill"))
    pathlib.Path(branch[1], ".testing.json").write_text("{}")
    git(branch[1], "add", ".testing.json")
    git(branch[1], "commit", "-q", "--amend", "--no-edit")
    head = git(branch[1], "rev-parse", "HEAD")
    result = batch.land(str(repo.main), [branch], yes=True, approved=approval.Approved(head, pin.base))
    assert result["landed"] == [] and "tests/.frozen.json" in result["ejected"][0]["reason"]
    assert git(branch[1], "rev-parse", "HEAD") == head
    assert git(repo.origin, "rev-parse", "main") == pin.base
