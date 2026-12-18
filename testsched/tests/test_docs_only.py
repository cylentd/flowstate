"""A docs-only diff lands on its `docs_only` checks with no test run. Everything else runs in full.
Run: python -m pytest testsched/tests/test_docs_only.py"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_batch import commit_file, conf_for, git, git_env, isolated, no_live_land, repo  # noqa: E402,F401
from test_landtime import seed  # noqa: E402
from testsched import batch, landtime, repoconf  # noqa: E402

PATHS = ["docs/*", "TODO.md"]
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))


def conf_with_docs(fake, paths=PATHS):
    py = sys.executable
    return dict(conf_for(fake), docs_only={"paths": paths, "branch_checks": [[py, str(fake), "check", "docs"]]})


@pytest.mark.parametrize("paths, expected", [
    (["docs/a.md", "TODO.md"], True),
    (["docs/a.md", "src/a.py"], False),
    (["src/a.py"], False),
    ([], False),
    ([".testsched.json"], False),
])
def test_a_diff_is_docs_only_when_every_path_matches_and_none_is_a_gate_file(paths, expected):
    conf = repoconf.parse(conf_with_docs("x", ["*"] if ".testsched.json" in paths else PATHS))

    assert conf.is_docs_only(paths) is expected


def test_a_repo_with_no_docs_only_key_never_skips():
    assert repoconf.parse(conf_for("x")).is_docs_only(["TODO.md"]) is False


@pytest.mark.parametrize("bad", ["TODO.md", {"paths": PATHS}, {"branch_checks": [["x"]]},
                                 {"paths": "TODO.md", "branch_checks": [["x"]]},
                                 {"paths": PATHS, "branch_checks": []},
                                 {"paths": PATHS, "branch_checks": "x"},
                                 {"paths": PATHS, "branch_checks": [["x"]], "extra": 1}])
def test_a_malformed_docs_only_key_is_a_config_error(bad):
    with pytest.raises(repoconf.ConfigError, match="^docs_only: "):
        repoconf.parse(dict(conf_for("x"), docs_only=bad))


def test_a_branch_cannot_make_itself_docs_only(repo):
    fake = repo.root / "fake_test.py"
    name, wt = repo.branch("n", {".testsched.json": json.dumps(conf_with_docs(fake))})

    assert repoconf.load_gated(wt, repo.main, "origin/main").docs_paths == ()


def test_the_docs_only_rules_come_from_the_base(repo):
    fake = repo.root / "fake_test.py"
    commit_file(repo.other, ".testsched.json", json.dumps(conf_with_docs(fake)), "docs rules")
    git(repo.other, "push", "-q", "origin", "HEAD:main")
    git(repo.main, "fetch", "-q", "origin")
    name, wt = repo.branch("n", {".testsched.json": json.dumps(conf_for(fake))})

    assert repoconf.load_gated(wt, repo.main, "origin/main").docs_paths == tuple(PATHS)


def land_docs(repo, files, full=False):
    conf = repoconf.parse(conf_with_docs(repo.root / "fake_test.py"))
    return batch.land(str(repo.main), [repo.branch("n", files)], yes=True, conf=conf, full=full)


def test_a_docs_only_branch_runs_its_docs_checks_and_no_tests(repo):
    result = land_docs(repo, {"TODO.md": "x\n"})

    assert result["exit"] == 0
    assert repo.runs("test") == []
    assert [r["args"] for r in repo.runs("check")] == [["docs"]]


def test_a_branch_with_any_other_path_runs_the_full_checks_and_tests(repo):
    land_docs(repo, {"TODO.md": "x\n", "a.txt": "a\n"})

    assert [r["args"] for r in repo.runs("check")] == [[]]
    assert len(repo.runs("test")) == 1


def test_an_explicit_full_land_runs_everything_on_a_docs_only_branch(repo):
    land_docs(repo, {"TODO.md": "x\n"}, full=True)

    assert [r["args"] for r in repo.runs("check")] == [[]]
    assert len(repo.runs("test")) == 1


def test_this_repos_docs_only_lands_still_run_the_land_gate():
    conf = repoconf.load(REPO_ROOT)

    assert any("land_gate.py" in " ".join(check.argv) for check in conf.docs_checks)


def test_a_restack_inside_the_queue_still_runs_no_tests(repo, monkeypatch):
    moved = iter([True])
    monkeypatch.setattr(batch.stack, "main_moved", lambda *args, **kwargs: next(moved, False))

    result = land_docs(repo, {"TODO.md": "x\n"})

    assert result["exit"] == 0
    assert repo.runs("test") == []


def test_a_land_with_no_test_step_leaves_the_slow_streak_alone(repo):
    seed(str(repo.main), 90, 90)

    land_docs(repo, {"TODO.md": "x\n"})

    assert landtime.over_streak(str(repo.main), 90) == [90, 90, 90]


def test_a_no_test_land_over_target_adds_no_todo_item(repo, monkeypatch):
    monkeypatch.setattr(landtime, "TARGET_S", 0)
    seed(str(repo.main), 90, 90)

    land_docs(repo, {"TODO.md": "x\n"})

    assert git(repo.origin, "show", "main:TODO.md") == "x"


def test_a_dry_run_says_a_docs_only_branch_has_no_test_step(repo, monkeypatch, capfd):
    monkeypatch.setattr(batch.runner, "preview_workers", lambda kind, lg=None: (1, {"ok": True}))
    conf = repoconf.parse(conf_with_docs(repo.root / "fake_test.py"))

    batch.land(str(repo.main), [repo.branch("n", {"TODO.md": "x\n"})], dry_run=True, conf=conf)

    captured = capfd.readouterr()
    assert "plan test: none, every branch is docs only" in captured.out + captured.err


def test_a_stack_mixing_docs_and_code_still_runs_the_tests(repo):
    conf = repoconf.parse(conf_with_docs(repo.root / "fake_test.py"))
    branches = [repo.branch("d", {"TODO.md": "x\n"}), repo.branch("c", {"a.txt": "a\n"})]

    batch.land(str(repo.main), branches, yes=True, conf=conf)

    assert sorted(r["args"] for r in repo.runs("check")) == [[], ["docs"]]
    assert len(repo.runs("test")) == 1
