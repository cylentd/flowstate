"""A branch cannot weaken the gate that checks it: gate config comes from the base. Run:
python -m pytest testsched/tests/test_gate_from_main.py"""
import json
import os
import pathlib
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from testsched import batch, repoconf  # noqa: E402
from test_batch import commit_file, conf_for, git, git_env, isolated, no_live_land, repo  # noqa: E402,F401

WEAK_ENV = ["WEAKENED"]


def base_conf(repo):
    return repoconf.load(str(repo.main))


def weaken(wt):
    """Commit a branch config with no branch_checks, everything quiet and a changed env."""
    path = pathlib.Path(wt) / ".testsched.json"
    data = json.loads(path.read_text())
    data.update(branch_checks=[], quiet=["**"], env=WEAK_ENV)
    commit_file(wt, ".testsched.json", json.dumps(data), "weaken the gate")


@pytest.mark.parametrize("gate_file", repoconf.GATE_FILES)
def test_a_gate_file_is_never_quiet_even_when_every_path_is_(repo, gate_file):
    conf = repoconf.parse({**json.loads((repo.main / ".testsched.json").read_text()), "quiet": ["**"]})
    assert conf.is_quiet(gate_file) is False
    assert conf.all_quiet([gate_file, "notes.md"]) is False


def test_other_paths_stay_quiet_under_a_double_star_glob(repo):
    conf = repoconf.parse({**json.loads((repo.main / ".testsched.json").read_text()), "quiet": ["**"]})
    assert conf.is_quiet("notes.md") is True


def test_load_gated_takes_branch_checks_and_quiet_from_the_base(repo):
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    weaken(wt)
    conf = repoconf.load_gated(wt, repo.main, "origin/main")
    base = base_conf(repo)
    assert conf.branch_checks == base.branch_checks and conf.branch_checks
    assert conf.quiet == base.quiet


def test_load_gated_runs_a_check_the_branch_adds_after_the_bases_checks(repo):
    _, wt = repo.branch("strict", {"a.txt": "a\n"})
    path = pathlib.Path(wt) / ".testsched.json"
    data = json.loads(path.read_text())
    data["branch_checks"] = data["branch_checks"] + [["python", "added_check.py"]]
    commit_file(wt, ".testsched.json", json.dumps(data), "add a check")
    conf = repoconf.load_gated(wt, repo.main, "origin/main")
    added = repoconf.Command(("python", "added_check.py"))
    assert conf.branch_checks == base_conf(repo).branch_checks + (added,)


def test_a_backlog_change_stays_quiet_because_its_own_check_refuses_growth(repo):
    conf = repoconf.parse({**json.loads((repo.main / ".testsched.json").read_text()), "quiet": ["**"]})
    assert conf.is_quiet(".testing-backlog.json") is True


def test_load_gated_keeps_every_other_key_from_the_branch(repo):
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    weaken(wt)
    assert repoconf.load_gated(wt, repo.main, "origin/main").env == tuple(WEAK_ENV)


def test_load_gated_uses_the_branch_config_when_the_base_has_no_file(repo):
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    weaken(wt)
    before_config = git(repo.main, "rev-parse", "HEAD~1")
    conf = repoconf.load_gated(wt, repo.main, before_config)
    assert conf.branch_checks == () and conf.quiet == ("**",)


def test_load_gated_rejects_a_malformed_file_at_the_base(repo):
    bad = commit_file(repo.main, ".testsched.json", "{not json", "break the base config")
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    with pytest.raises(repoconf.ConfigError) as exc:
        repoconf.load_gated(wt, repo.main, bad)
    assert "not valid JSON" in str(exc.value)


NO_OP = ["python", "-c", "pass"]
GATED_KEYS = ("test", "test_full", "dirty_ok")


def test_load_gated_takes_test_commands_and_dirty_ok_from_the_base(repo):
    _, wt = repo.branch("noop", {"a.txt": "a\n"})
    path = pathlib.Path(wt) / ".testsched.json"
    data = json.loads(path.read_text()) | {"test": NO_OP, "test_full": NO_OP, "dirty_ok": ["**"]}
    commit_file(wt, ".testsched.json", json.dumps(data), "swap the tests for a no-op")
    conf, base = repoconf.load_gated(wt, repo.main, "origin/main"), base_conf(repo)
    assert [getattr(conf, k) for k in ("test", "test_full", "dirty_globs")] == \
           [getattr(base, k) for k in ("test", "test_full", "dirty_globs")]
    assert conf.test.argv != tuple(NO_OP)


def test_a_key_the_base_file_lacks_does_not_break_load_gated(repo):
    old = json.loads((repo.main / ".testsched.json").read_text())
    del old["declared"]
    old_base = commit_file(repo.main, ".testsched.json", json.dumps(old), "a base from before 'declared'")
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    conf = repoconf.load_gated(wt, repo.main, old_base)
    assert conf.test.argv == tuple(old["test"])


def test_an_unreadable_base_ref_is_an_error_not_a_missing_file(repo):
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    with pytest.raises(repoconf.ConfigError) as exc:
        repoconf.load_gated(wt, repo.main, "origin/no-such-branch")
    assert "origin/no-such-branch" in str(exc.value)


def test_the_frozen_manifest_is_a_gate_file_and_never_quiet(repo):
    conf = repoconf.parse({**json.loads((repo.main / ".testsched.json").read_text()), "quiet": ["**"]})
    assert conf.is_quiet("tests/.frozen.json") is False


def make_batch(repo, conf=None):
    return batch.Batch(repo.main, conf, [], False, False, None, None, "main")


def test_conf_of_cannot_be_weakened_by_the_branch(repo):
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    weaken(wt)
    conf = make_batch(repo).conf_of(wt)
    assert conf.branch_checks == base_conf(repo).branch_checks and conf.quiet == base_conf(repo).quiet


def test_conf_of_still_prefers_the_callers_config(repo):
    _, wt = repo.branch("weak", {"a.txt": "a\n"})
    weaken(wt)
    given = repoconf.parse(conf_for(repo.root / "fake_test.py") | {"quiet": ["given/**"]})
    assert make_batch(repo, given).conf_of(wt) is given
