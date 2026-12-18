"""Tests for testsched.batch (SPEC 12, 15). Run: python -m pytest testsched/tests/test_batch.py
A killed lander, the dry run and the land path's config and workers are in test_batch_recovery.py.

Most scenarios use an in-memory repository and command runner. The remote hook rejection and killed
lander use a scratch bare origin, a main clone, real worktrees and the real git-land alias.
"""
import json
import os
import stat
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
PKG = HERE.parent
sys.path.insert(0, str(PKG))
from testsched import batch  # noqa: E402
from batch_fake import FakeRepo  # noqa: E402

GIT_LAND = PKG.parent / "scripts" / "git-land.sh"
TESTING_SCRIPTS = PKG.parent / "shared/skills/testing/scripts"

FAKE = r'''
import json, os, pathlib, subprocess, sys, time
ctrl = pathlib.Path(os.environ["FAKE_CTRL"])
cwd = pathlib.Path.cwd()
mode = sys.argv[1]

def log(**kw):
    # Branch checks run in parallel processes; on Windows two appends to one file can overwrite each other,
    # so take a lock file (exclusive create) around the write. While another process deletes the lock, Windows
    # answers the create with PermissionError (delete pending), not FileExistsError: both mean wait.
    lock = ctrl / "runs.lock"
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            time.sleep(0.01)
    try:
        with open(ctrl / "runs.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(kw) + "\n")
    finally:
        os.remove(lock)

def git(*args):
    subprocess.run(["git", *args], check=True, capture_output=True)

if mode in ("after", "check"):
    log(mode=mode, wt=cwd.name, args=sys.argv[2:])
    sys.exit(0)
ids = sys.argv[3:]
log(mode=mode, wt=cwd.name, base=sys.argv[2], ids=ids, serial=os.environ.get("TESTSCHED_SERIAL") == "1")
push = ctrl / "push_once"
if push.exists():
    other = push.read_text().strip()
    push.unlink()
    git("-C", other, "pull", "-q", "--ff-only")
    (pathlib.Path(other) / "moved.txt").write_text("main moved\n")
    git("-C", other, "add", "moved.txt")
    git("-C", other, "commit", "-q", "-m", "main moved")
    git("-C", other, "push", "-q", "origin", "HEAD:main")
hang = ctrl / "hang_once"
if hang.exists():
    hang.unlink()
    deadline = time.time() + 60
    while time.time() < deadline and not (ctrl / "release").exists():
        time.sleep(0.1)
    sys.exit(1)
failed = []
marker = cwd / "fail.marker"
if marker.exists():
    failed += marker.read_text().split()
flaky = cwd / "flaky.marker"
if flaky.exists():
    name = flaky.read_text().strip()
    seen = ctrl / ("seen_" + name)
    if not seen.exists():
        seen.write_text("1")
        failed.append(name)
if ids:
    failed = [i for i in failed if i in ids]
for i in failed:
    print(f"FAILED {i} - AssertionError: boom")
sys.exit(1 if failed else 0)
'''


def git(cwd, *args):
    out = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return out.stdout.strip()


def commit_file(cwd, name, text, msg):
    (pathlib.Path(cwd) / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", msg)
    return git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def git_env(tmp_path, monkeypatch):
    cfg = tmp_path / "gitconfig"
    land = GIT_LAND.as_posix()
    cfg.write_text("[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n"
                   f"\thooksPath = {(tmp_path / 'nohooks').as_posix()}\n"
                   f"[alias]\n\tland = \"!bash '{land}'\"\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def no_live_land(monkeypatch):
    """A fake land must not reach the run of the real land that is running this suite."""
    monkeypatch.delenv("AGENT_LAND_RUN", raising=False)
    monkeypatch.delenv("AGENT_LAND_TIMER", raising=False)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch, git_env, no_live_land):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    monkeypatch.setenv("AGENT_TIMELOG", str(tmp_path / "timelog.jsonl"))
    ctrl = tmp_path / "ctrl"
    ctrl.mkdir()
    monkeypatch.setenv("FAKE_CTRL", str(ctrl))
    yield
    (ctrl / "release").write_text("1")


def conf_for(fake):
    py = sys.executable
    return {"test": [py, str(fake), "test", "{base}"], "test_full": [py, str(fake), "test", "{base}"],
            "branch_checks": [[py, str(fake), "check"]], "quiet": ["*.md", "tests/**"], "dirty_ok": [],
            "pre_build": None, "build": None, "after_land": [py, str(fake), "after", "{sha}"],
            "record": None, "env": [], "never_cache": [], "declared": {}}


class Scratch:
    """A bare origin, a clone of it at main, branch worktrees, and the fake test's control dir."""

    def __init__(self, root):
        self.root = root
        self.ctrl = root / "ctrl"
        self.origin = root / "origin.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.main = root / "main"
        git(root, "clone", "-q", str(self.origin), str(self.main))
        fake = root / "fake_test.py"
        fake.write_text(FAKE)
        commit_file(self.main, "base.txt", "base\n", "base")
        commit_file(self.main, "gen.txt", "generated v0\n", "generated file")
        commit_file(self.main, ".testsched.json", json.dumps(conf_for(fake)), "testsched config")
        git(self.main, "push", "-q", "origin", "HEAD:main")
        git(self.main, "fetch", "-q", "origin")
        self.other = root / "other"
        git(root, "clone", "-q", str(self.origin), str(self.other))

    def branch(self, name, files):
        wt = self.root / f"wt_{name}"
        git(self.main, "worktree", "add", "-q", "-b", name, str(wt), "origin/main")
        for fname, text in files.items():
            (wt / fname).write_text(text)
            git(wt, "add", fname)
        git(wt, "commit", "-q", "-m", f"{name}: {', '.join(files)}")
        return (name, str(wt))

    def push_to_main(self, name, text):
        git(self.other, "pull", "-q", "--ff-only")
        sha = commit_file(self.other, name, text, f"main: {name}")
        git(self.other, "push", "-q", "origin", "HEAD:main")
        return sha

    def runs(self, mode="test"):
        path = self.ctrl / "runs.jsonl"
        lines = path.read_text().splitlines() if path.exists() else []
        return [r for r in map(json.loads, lines) if r["mode"] == mode]

    def origin_log(self):
        """Subjects on origin/main, oldest first."""
        return git(self.origin, "log", "--reverse", "--format=%s", "main").splitlines()

    def files_in(self, sha):
        return git(self.origin, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).splitlines()


class FakeBuild:
    """Stands in for build.ensure: writes gen.txt from the worktree's tree, records each call."""

    def __init__(self):
        self.calls = []

    def __call__(self, worktree):
        self.calls.append(pathlib.Path(worktree).name)
        names = sorted(p.name for p in pathlib.Path(worktree).iterdir() if p.name.endswith(".txt")
                       and p.name != "gen.txt")
        (pathlib.Path(worktree) / "gen.txt").write_text("built from " + " ".join(names) + "\n")
        return "built"


@pytest.fixture
def repo(tmp_path):
    return Scratch(tmp_path)


@pytest.fixture
def fake_repo(tmp_path):
    return FakeRepo(tmp_path, json.dumps(conf_for(tmp_path / "fake_test.py")))


def three(repo, b2_files=None):
    return [repo.branch("b1", {"a.txt": "a\n"}),
            repo.branch("b2", b2_files or {"b.txt": "b\n"}),
            repo.branch("b3", {"c.txt": "c\n"})]


def landed_names(result):
    return [x["branch"] for x in result["landed"]]


# ---- (1) three passing branches ----

def test_three_passing_branches_land_as_three_ordered_commits(fake_repo):
    branches = three(fake_repo)

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild())

    assert result["exit"] == 0
    assert landed_names(result) == ["b1", "b2", "b3"]
    assert fake_repo.origin_log()[-3:] == ["b1: a.txt", "b2: b.txt", "b3: c.txt"]
    assert result["main"] == fake_repo.git(fake_repo.origin, "rev-parse", "main")
    assert [x["sha"] for x in result["landed"]] == fake_repo.git(
        fake_repo.origin, "rev-list", "--reverse", "main~3..main").splitlines()


def test_the_build_folds_into_the_top_commit_only(fake_repo):
    branches = three(fake_repo)
    build = FakeBuild()

    result = fake_repo.land(branches, yes=True, ensure=build)

    shas = [x["sha"] for x in result["landed"]]
    assert build.calls == ["wt_b3"]
    assert [fake_repo.files_in(s) for s in shas] == [["a.txt"], ["b.txt"], ["c.txt", "gen.txt"]]
    assert fake_repo.git(fake_repo.origin, "show", "main:gen.txt") == "built from a.txt b.txt base.txt c.txt"


def test_landed_branch_refs_are_deleted_and_worktrees_kept(fake_repo):
    branches = three(fake_repo)

    fake_repo.land(branches, yes=True, ensure=FakeBuild())

    assert fake_repo.git(fake_repo.main, "branch", "--list", "b1", "b2", "b3") == ""
    assert [os.path.isdir(wt) for _, wt in branches] == [True, True, True]


def test_after_land_runs_once_with_the_landed_sha(fake_repo):
    branches = three(fake_repo)

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild())

    assert [r["args"] for r in fake_repo.runs("after")] == [[result["main"]]]


def test_branch_checks_run_once_per_branch_and_the_top_is_tested_once_against_origin_main(fake_repo):
    branches = three(fake_repo)

    fake_repo.land(branches, yes=True)

    assert sorted(r["wt"] for r in fake_repo.runs("check")) == ["wt_b1", "wt_b2", "wt_b3"]
    assert [(r["wt"], r["base"]) for r in fake_repo.runs("test")] == [("wt_b3", "origin/main")]


# ---- (2) a failing middle branch ----

def test_a_failing_middle_branch_lands_the_first_ejects_it_with_ids_and_requeues_the_third(fake_repo):
    branches = three(fake_repo, {"b.txt": "b\n", "fail.marker": "t_b2_one t_b2_two\n"})

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild())

    assert result["exit"] == 10
    assert landed_names(result) == ["b1"]
    assert [(e["branch"], e["reason"], e["failing"]) for e in result["ejected"]] == [
        ("b2", "tests", ["t_b2_one", "t_b2_two"])]
    assert "FAILED t_b2_one" in pathlib.Path(result["ejected"][0]["log"]).read_text()
    assert result["requeue"] == ["b3"]
    assert fake_repo.origin_log()[-1] == "b1: a.txt"


def test_a_requeued_branch_is_left_one_commit_over_the_new_main(fake_repo):
    branches = three(fake_repo, {"b.txt": "b\n", "fail.marker": "t_b2\n"})

    fake_repo.land(branches, yes=True, ensure=FakeBuild())

    fake_repo.git(fake_repo.main, "fetch", "-q", "origin")
    assert fake_repo.git(fake_repo.main, "rev-list", "origin/main..b3").splitlines() == [fake_repo.git(fake_repo.main, "rev-parse", "b3")]


# ---- (3) a failure that passes on a serial rerun ----

def test_a_failure_that_passes_on_a_serial_rerun_lands_all_and_counts_flaky(fake_repo):
    branches = three(fake_repo, {"b.txt": "b\n", "flaky.marker": "t_wobbly\n"})

    result = fake_repo.land(branches, yes=True)

    assert result["exit"] == 0
    assert landed_names(result) == ["b1", "b2", "b3"]
    assert result["flaky"] == ["t_wobbly"]
    assert [(r["wt"], r["ids"], r["serial"]) for r in fake_repo.runs("test")] == [
        ("wt_b3", [], False), ("wt_b3", ["t_wobbly"], True)]


# ---- (4) a non-quiet branch without --yes ----

def test_a_non_quiet_branch_without_yes_is_ejected_and_the_rest_land(fake_repo):
    branches = three(fake_repo)

    result = fake_repo.land(branches, yes={"b1", "b3"}, ensure=FakeBuild())

    assert result["exit"] == 10
    assert landed_names(result) == ["b1", "b3"]
    assert [(e["branch"], e["reason"]) for e in result["ejected"]] == [("b2", "needs --yes")]
    assert fake_repo.origin_log()[-2:] == ["b1: a.txt", "b3: c.txt"]


@pytest.mark.parametrize("path", ["notes.md", "more notes.md"])
def test_a_quiet_branch_lands_without_yes_and_without_a_build(fake_repo, path):
    branches = [fake_repo.branch("d1", {path: "n\n"})]
    build = FakeBuild()

    result = fake_repo.land(branches, ensure=build)

    assert result["exit"] == 0
    assert build.calls == []
    assert fake_repo.files_in(result["main"]) == [path]


@pytest.mark.parametrize("spoil,reason", [("second_commit", "not one commit"),
                                          ("uncommitted_edit", "uncommitted changes")])
def test_guards_eject_a_branch_that_is_not_one_clean_commit(fake_repo, spoil, reason):
    name, wt = fake_repo.branch("bad", {"a.txt": "a\n"})
    if spoil == "second_commit":
        fake_repo.commit_file(wt, "a2.txt", "a2\n", "second commit")
    else:
        pathlib.Path(wt, "a.txt").write_text("edited\n")
    good = fake_repo.branch("ok", {"c.txt": "c\n"})

    result = fake_repo.land([(name, wt), good], yes=True, ensure=FakeBuild())

    assert [(e["branch"], e["reason"]) for e in result["ejected"]] == [(name, reason)]
    assert landed_names(result) == ["ok"]


def test_more_than_four_branches_is_refused(fake_repo):
    branches = [(f"b{i}", str(fake_repo.root / f"wt_b{i}")) for i in range(5)]

    with pytest.raises(ValueError, match="at most 4 branches"):
        fake_repo.land(branches, yes=True, ensure=FakeBuild())


# ---- (5) main moves ----

def test_main_moving_mid_test_restacks_inside_the_queue_and_tests_again(fake_repo):
    branches = three(fake_repo)
    (fake_repo.ctrl / "push_once").write_text("1")

    result = fake_repo.land(branches, yes=True)

    assert result["exit"] == 0
    assert fake_repo.origin_log()[-4:] == ["main moved", "b1: a.txt", "b2: b.txt", "b3: c.txt"]
    assert [r["wt"] for r in fake_repo.runs("test")] == ["wt_b3", "wt_b3"]
    assert sorted(r["wt"] for r in fake_repo.runs("check")) == ["wt_b1", "wt_b1", "wt_b2", "wt_b2", "wt_b3", "wt_b3"]


@pytest.mark.parametrize("race_exit", [2, 3])
def test_git_land_retries_once_and_lands_after_a_race(fake_repo, race_exit):
    branches = three(fake_repo)
    calls = []

    def land_racing(worktree):
        calls.append(pathlib.Path(worktree).name)
        if len(calls) == 1:
            fake_repo.push_to_main("race.txt", "race\n")
            return race_exit
        return batch.git_land(worktree)

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild(), git_land=land_racing)

    assert result["exit"] == 0
    assert calls == ["wt_b3", "wt_b3"]
    assert fake_repo.origin_log()[-4:] == ["main: race.txt", "b1: a.txt", "b2: b.txt", "b3: c.txt"]


def test_git_land_exit_2_twice_lands_nothing(fake_repo):
    branches = three(fake_repo)
    before = fake_repo.git(fake_repo.origin, "rev-parse", "main")

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild(), git_land=lambda wt: 2)

    assert result["exit"] == 1
    assert result["landed"] == []
    assert result["requeue"] == ["b1", "b2", "b3"]
    assert fake_repo.git(fake_repo.origin, "rev-parse", "main") == before


def test_git_land_exit_4_lands_nothing_and_requeues_all(repo):
    branches = three(repo)
    hook = repo.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'remote says no' >&2\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    git(repo.origin, "config", "core.hooksPath", "hooks")
    before = git(repo.origin, "rev-parse", "main")

    result = batch.land(str(repo.main), branches, yes=True, ensure=FakeBuild())

    assert result["exit"] == 1
    assert result["landed"] == []
    assert result["requeue"] == ["b1", "b2", "b3"]
    assert git(repo.origin, "rev-parse", "main") == before


@pytest.fixture
def reviewed_stack(repo, monkeypatch):  # shape: allow seed the policy and freeze manifest in a real scratch repository
    monkeypatch.setenv("TESTING_SKILL", str(TESTING_SCRIPTS))
    monkeypatch.setenv("AGENT_LAND_HOME", str(repo.root / "reviews"))
    config = conf_for(repo.root / "fake_test.py")
    config["branch_checks"] = [["python", "{testing_scripts}/land_gate.py", "--only", "verdict", "--base", "{base}"],
                               ["python", "check_final.py"]]
    config["test"] = ["python", "test_final.py"]
    policy = {"verdict": {"required": True, "bind_base": True}}
    commit_file(repo.main, ".testing.json", json.dumps(policy), "bind verdicts")
    commit_file(repo.main, ".testsched.json", json.dumps(config), "require a final-head check")
    commit_file(repo.main, "test_final.py",
                "from pathlib import Path\nassert Path('lower.py').is_file()\n", "require tests on the stack")
    commit_file(repo.main, "check_final.py",
                "from pathlib import Path\n"
                "assert not (Path('lower.py').is_file() and Path('reject.marker').is_file())\n",
                "check the combined checkout")
    subprocess.run([sys.executable, str(TESTING_SCRIPTS / "freeze.py"), "--update"],
                   cwd=repo.main, check=True, timeout=30)
    git(repo.main, "add", "tests/.frozen.json")
    git(repo.main, "commit", "-qm", "seed the freeze manifest")
    git(repo.main, "push", "-q", "origin", "HEAD:main")
    return repo


def record_branch_reviews(branches):
    for _, worktree in branches:
        subprocess.run([sys.executable, str(TESTING_SCRIPTS / "verdict.py"), "record", "--verdict", "pass",
                        "--by", "reviewer", "--note", "independent review"], cwd=worktree, check=True, timeout=30)


@pytest.mark.parametrize(("reject", "advance", "expected"), [
    (False, False, ["lower", "upper"]), (False, True, ["lower", "upper"]), (True, False, ["lower"])])
def test_reviewed_batch_checks_each_published_head(reviewed_stack, reject, advance, expected):
    repo = reviewed_stack
    upper = {"upper.py": "upper = True\n", **({"reject.marker": "reject\n"} if reject else {})}
    branches = [repo.branch("lower", {"lower.py": "lower = True\n"}), repo.branch("upper", upper)]
    record_branch_reviews(branches)
    if advance:
        repo.push_to_main("advance.txt", "upstream moved\n")

    result = batch.land(str(repo.main), branches, yes=True)

    assert landed_names(result) == expected
    assert [(entry["branch"], entry["reason"]) for entry in result["ejected"]] == (
        [("upper", "branch check")] if reject else [])
    receipts = (repo.root / "reviews" / "reviews.jsonl").read_text(encoding="utf-8").splitlines()
    heads = {entry["branch"]: entry["head"] for entry in map(json.loads, receipts)}
    assert heads[expected[-1]] == git(repo.origin, "rev-parse", "main")


def test_folded_head_requires_a_verdict_before_push(reviewed_stack):
    repo = reviewed_stack
    branch = repo.branch("lower", {"lower.py": "lower = True\n"})
    record_branch_reviews([branch])
    before = git(repo.origin, "rev-parse", "main")

    result = batch.land(str(repo.main), [branch], yes=True, ensure=FakeBuild())

    assert result["landed"] == []
    assert [(entry["branch"], entry["reason"]) for entry in result["ejected"]] == [("lower", "review carry")]
    assert git(repo.origin, "rev-parse", "main") == before
    assert git(branch[1], "show", "HEAD:gen.txt") == "built from base.txt"


def test_restack_ejects_a_branch_when_a_second_review_carry_is_needed(reviewed_stack, advance_during_build):
    repo = reviewed_stack
    branches = [repo.branch("lower", {"lower.py": "lower = True\n"}),
                repo.branch("upper", {"upper.py": "upper = True\n"})]
    record_branch_reviews(branches)
    result = batch.land(str(repo.main), branches, yes=True, ensure=advance_during_build)

    assert landed_names(result) == ["lower"]
    failure, = result["ejected"]
    assert (failure["branch"], failure["reason"]) == ("upper", "review carry")
    assert "cannot chain carries" in pathlib.Path(failure["log"]).read_text(encoding="utf-8")


@pytest.fixture
def advance_during_build(reviewed_stack):
    def advance(worktree):
        if not (pathlib.Path(worktree) / "advance.txt").exists():
            reviewed_stack.push_to_main("advance.txt", "main moved during build\n")
        return "build output unchanged"
    return advance


def test_folded_head_runs_the_required_tests(fake_repo):
    branch = fake_repo.branch("feature", {"feature.py": "feature = True\n"})

    def build(worktree):
        (pathlib.Path(worktree) / "fail.marker").write_text("t_generated\n")
        return "built"

    result = fake_repo.land([branch], yes=True, ensure=build)

    assert result["landed"] == []
    failure, = result["ejected"]
    assert (failure["reason"], failure["failing"]) == ("tests", ["t_generated"])


def test_reviewed_branch_with_new_test_lands_after_freeze_update(reviewed_stack):
    repo = reviewed_stack
    commit_file(repo.main, ".gitattributes", "tests/.frozen.json -diff\n", "mark frozen manifest binary")
    git(repo.main, "push", "-q", "origin", "HEAD:main")
    branch = repo.branch("feat", {"lower.py": "lower = True\n", "feat.py": "feat = 1\n",
                                  "tests/test_feat.py": "def test_feat():\n    assert True\n"})
    record_branch_reviews([branch])

    result = batch.land(str(repo.main), [branch], yes=True)

    assert (result["exit"], landed_names(result), result["ejected"]) == (0, ["feat"], [])
    assert result["landed"][0]["sha"] == git(repo.origin, "rev-parse", "main")
    frozen = json.loads(git(repo.origin, "show", "main:tests/.frozen.json"))
    assert "tests/test_feat.py::test_feat" in frozen["entries"]


@pytest.fixture
def slow_reviewed_stack(reviewed_stack, monkeypatch):
    runs = reviewed_stack.root / "test_runs.log"
    commit_file(reviewed_stack.main, "test_final.py",
                f"from pathlib import Path\nassert Path('lower.py').is_file()\n"
                f"with open({str(runs)!r}, 'a', encoding='utf-8') as f: f.write('run\\n')\n",
                "count test runs")
    git(reviewed_stack.main, "push", "-q", "origin", "HEAD:main")
    monkeypatch.setattr(batch.landtime, "TARGET_S", 0)
    slow = batch.landtime.Timing()
    slow.tests_s = 90
    for _ in range(2):
        batch.landtime.record(str(reviewed_stack.main), ["old"], slow)
    return reviewed_stack, runs


def test_third_slow_land_on_reviewed_branch_lands_without_rerun_or_ejection(slow_reviewed_stack):
    repo, runs = slow_reviewed_stack
    branch = repo.branch("feat", {"lower.py": "lower = True\n", "feat.py": "feat = 1\n"})
    record_branch_reviews([branch])

    result = batch.land(str(repo.main), [branch], yes=True)

    assert (result["exit"], landed_names(result), result["ejected"]) == (0, ["feat"], [])
    assert result["landed"][0]["sha"] == git(repo.origin, "rev-parse", "main")
    assert batch.landtime.TODO_ITEM in git(repo.origin, "show", "main:TODO.md")
    assert runs.read_text(encoding="utf-8").splitlines() == ["run"]
