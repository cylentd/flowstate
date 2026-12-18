"""`test_skip` asks a repo's own command whether a land has a test step. Only exit 0 skips it.
Run: python -m pytest testsched/tests/test_test_skip.py"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_batch import FakeBuild, commit_file, conf_for, git, git_env, isolated, no_live_land, repo  # noqa: E402,F401
from testsched import batch, repoconf  # noqa: E402

PY = sys.executable


def exits(code):
    return [PY, "-c", f"import sys; print('asked'); sys.exit({code})"]


def land(repo, skip, full=False):
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), test_skip=skip))
    return batch.land(str(repo.main), [repo.branch("n", {"a.txt": "a\n"})], yes=True, conf=conf, full=full)


def test_exit_0_lands_with_no_test_step_and_says_why(repo, capfd):
    result = land(repo, exits(0))

    assert result["exit"] == 0
    assert repo.runs("test") == []
    assert "batch: asked" in capfd.readouterr().out


def test_the_branch_checks_still_run_on_a_skip(repo):
    land(repo, exits(0))

    assert len(repo.runs("check")) == 1


@pytest.mark.parametrize("code", [1, 2], ids=["needed", "crashed"])
def test_any_other_exit_runs_the_tests(repo, code):
    land(repo, exits(code))

    assert len(repo.runs("test")) == 1


def test_a_stack_is_asked_once_about_every_branchs_diff(repo, capfd):
    show = [PY, "-c", "import subprocess; print(subprocess.run(['git', 'diff', '--name-only', 'origin/main...HEAD'],"
                      " capture_output=True, text=True).stdout)"]
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), test_skip=show))
    branches = [repo.branch("one", {"a.txt": "a\n"}), repo.branch("two", {"b.txt": "b\n"})]

    batch.land(str(repo.main), branches, yes=True, conf=conf)

    assert "batch: a.txt\nb.txt" in capfd.readouterr().out
    assert repo.runs("test") == []


def test_a_branch_that_changes_the_skip_command_is_never_asked(repo, capfd):
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), test_skip=[PY, "skip.py"]))
    branch = repo.branch("n", {"skip.py": "print('skipped by the branch')\n"})

    batch.land(str(repo.main), [branch], yes=True, conf=conf)

    assert len(repo.runs("test")) == 1
    out = capfd.readouterr().out
    assert "batch: test_skip not asked: this diff changes skip.py" in out
    assert "skipped by the branch" not in out


def test_a_dry_run_of_a_stack_does_not_ask_about_one_branch_alone(repo, monkeypatch, capfd):
    monkeypatch.setattr(batch.runner, "preview_workers", lambda kind, lg=None: (1, {"ok": True}))
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), test_skip=exits(0)))
    branches = [repo.branch("one", {"a.txt": "a\n"}), repo.branch("two", {"b.txt": "b\n"})]

    batch.land(str(repo.main), branches, dry_run=True, yes=True, conf=conf)

    assert "plan test: none" not in capfd.readouterr().out


def test_a_dry_run_defers_the_selector_without_executing_it(repo, monkeypatch, capfd):
    monkeypatch.setattr(batch.runner, "preview_workers", lambda kind, lg=None: (1, {"ok": True}))
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), test_skip=exits(0)))

    batch.land(str(repo.main), [repo.branch("n", {"a.txt": "a\n"})], dry_run=True, yes=True, conf=conf)

    out = capfd.readouterr().out
    assert "test_skip evaluated during land" in out
    assert "batch: asked" not in out


def test_a_full_land_never_asks(repo):
    land(repo, exits(0), full=True)

    assert len(repo.runs("test")) == 1


def test_no_key_runs_the_tests(repo):
    land(repo, None)

    assert len(repo.runs("test")) == 1


@pytest.mark.parametrize("full, expected", [(True, "1"), (False, "")], ids=["full", "normal"])
def test_only_a_full_land_tells_the_branch_checks(repo, tmp_path, monkeypatch, full, expected):
    monkeypatch.delenv(batch.runner.FULL_ENV, raising=False)
    seen = tmp_path / "seen.txt"
    check = [PY, "-c", f"import os, pathlib; pathlib.Path({str(seen)!r}).write_text("
                       f"os.environ.get({batch.runner.FULL_ENV!r}, ''))"]
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), branch_checks=[check]))

    batch.land(str(repo.main), [repo.branch("n", {"a.txt": "a\n"})], yes=True, conf=conf, ensure=FakeBuild(), full=full)

    assert seen.read_text() == expected


@pytest.mark.parametrize("bad", ["python x.py", [], {"args": ["x"]}], ids=["string", "empty", "no-argv"])
def test_a_malformed_key_is_a_config_error(bad):
    with pytest.raises(repoconf.ConfigError, match="^test_skip: "):
        repoconf.parse(dict(conf_for("x"), test_skip=bad))


def test_a_branch_cannot_add_its_own_skip(repo):
    fake = repo.root / "fake_test.py"
    name, wt = repo.branch("n", {".testsched.json": json.dumps(dict(conf_for(fake), test_skip=exits(0)))})

    assert repoconf.load_gated(wt, repo.main, "origin/main").test_skip is None


def test_the_skip_comes_from_the_base(repo):
    fake = repo.root / "fake_test.py"
    commit_file(repo.other, ".testsched.json", json.dumps(dict(conf_for(fake), test_skip=exits(0))), "skip")
    git(repo.other, "push", "-q", "origin", "HEAD:main")
    git(repo.main, "fetch", "-q", "origin")
    name, wt = repo.branch("n", {".testsched.json": json.dumps(conf_for(fake))})

    assert repoconf.load_gated(wt, repo.main, "origin/main").test_skip.argv == tuple(exits(0))


def test_test_skip_self_change_emits_fallback_warning_and_records_metric(repo, capfd):
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), test_skip=[PY, "skip.py"]))
    branch = repo.branch("n", {"skip.py": "print('skipped by the branch')\n"})

    result = batch.land(str(repo.main), [branch], yes=True, conf=conf)
    out = capfd.readouterr().out

    assert result["exit"] == 0
    assert len(repo.runs("test")) == 1
    assert "batch: WARNING: full-suite fallback (test_skip_self_change): paths=[skip.py]" in out
    assert result["fallbacks"] == [{
        "source": "test_skip",
        "reason": "test_skip_self_change",
        "paths": ["skip.py"],
        "detail": "diff changes test_skip command: skip.py",
    }]


def test_test_skip_fallback_warning_is_recorded_without_skipping_tests(repo, capfd):
    line = "WARNING: full-suite fallback (unmapped_path): paths=[brand-new/x.py] | no area owns brand-new/x.py"
    cmd = [PY, "-c", f"import sys; print('testsched runs'); print({line!r}, file=sys.stderr); sys.exit(1)"]
    result = land(repo, cmd)
    out = capfd.readouterr().out

    assert (result["exit"], len(repo.runs("test"))) == (0, 1)
    assert out.count("WARNING: full-suite fallback (unmapped_path): paths=[brand-new/x.py]") == 1
    assert result["fallbacks"] == [{"source": "test_skip", "reason": "unmapped_path",
                                    "paths": ["brand-new/x.py"], "detail": "no area owns brand-new/x.py"}]


def test_test_skip_crash_emits_fallback_warning_and_records_metric(repo, capfd):
    result = land(repo, exits(2))
    out = capfd.readouterr().out

    assert result["exit"] == 0
    assert len(repo.runs("test")) == 1
    assert "batch: WARNING: full-suite fallback (test_skip_error): paths=[<none>] | test_skip exited 2" in out
    assert result["fallbacks"] == [{
        "source": "test_skip",
        "reason": "test_skip_error",
        "paths": [],
        "detail": "test_skip exited 2",
    }]


@pytest.mark.parametrize("code, full", [(0, False), (1, False), (0, True)],
                         ids=["narrow-skip", "narrow-hit", "intentional-full"])
def test_narrow_selection_and_intentional_full_emit_no_fallback_warning(repo, capfd, code, full):
    result = land(repo, exits(code), full=full)
    out = capfd.readouterr().out

    assert result["exit"] == 0
    assert "WARNING: full-suite fallback" not in out
    assert result["fallbacks"] == []


def test_branch_check_fallback_warning_surfaces_and_records_only_when_not_full(repo, tmp_path, capfd):
    script = tmp_path / "check_warn.py"
    line = "WARNING: full-suite fallback (unresolved_helper): paths=[scripts/a.py] | no area owns scripts/a.py"
    script.write_text(f"import os, sys\nif not os.environ.get('TESTSCHED_FULL'):\n    print({line!r}, file=sys.stderr)\n",
                      encoding="utf-8")
    conf = repoconf.parse(dict(conf_for(repo.root / "fake_test.py"), branch_checks=[[PY, str(script)]]))
    normal = batch.land(str(repo.main), [repo.branch("n1", {"a.txt": "a\n"})], yes=True, conf=conf, ensure=FakeBuild())
    normal_out = capfd.readouterr().out
    full = batch.land(str(repo.main), [repo.branch("n2", {"b.txt": "b\n"})],
                      yes=True, conf=conf, ensure=FakeBuild(), full=True)
    full_out = capfd.readouterr().out

    assert f"batch: {line}" in normal_out
    assert normal["fallbacks"] == [{"source": "branch_check:check_warn.py", "reason": "unresolved_helper",
                                    "paths": ["scripts/a.py"], "detail": "no area owns scripts/a.py"}]
    assert ("WARNING: full-suite fallback" not in full_out, full["fallbacks"]) == (True, [])
