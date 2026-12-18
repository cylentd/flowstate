"""Land time: every land reports its check and test time, warns over the target, and a run of slow lands
leaves one TODO item. It never blocks a land.
Run: python -m pytest testsched/tests/test_landtime.py"""
import itertools
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_batch import FakeBuild, conf_for, git, git_env, isolated, no_live_land, repo  # noqa: E402,F401
from test_batch_recovery import FakeGrant  # noqa: E402
from testsched import batch, landtime, repoconf, runner  # noqa: E402


def timing(checks_s, tests_s, steps=None, slowest=()):
    t = landtime.Timing()
    t.checks_s, t.tests_s, t.steps, t.slowest = checks_s, tests_s, steps or {}, list(slowest)
    return t


def seed(repo_path, *totals):
    for total in totals:
        landtime.record(repo_path, ["old"], timing(total, 0))


def logged():
    return [json.loads(ln) for ln in landtime.log_path().read_text(encoding="utf-8").splitlines()]


def test_a_land_under_target_reports_one_line_with_its_split():
    lines = timing(30, 11).lines()

    assert lines == ["land time: 41 s (checks 30 s, tests 11 s), target 60 s"]


def test_a_land_exactly_on_target_is_not_over():
    assert timing(60, 0).lines() == ["land time: 60 s (checks 60 s, tests 0 s), target 60 s"]


def test_a_land_over_target_says_refactor_and_names_where_the_time_went():
    t = timing(50, 20, {"land_gate.py": 12, "run_suites.py": 48}, [(8.25, "setup a.py::t"), (1.5, "call b.py::t")])

    assert t.lines() == [
        "land time: 70 s (checks 50 s, tests 20 s), target 60 s",
        "land time: over target, the tests probably need refactoring",
        "  checks: run_suites.py 48 s, land_gate.py 12 s",
        "  slowest tests: 8.2 s setup a.py::t, 1.5 s call b.py::t",
    ]


def test_slowest_tests_reads_pytest_durations_slowest_first_and_caps_the_list():
    output = """..
== slowest 6 durations ==
1.00s call     t.py::one
6.00s setup    t.py::six
3.00s call     t.py::three
2.00s teardown t.py::two
5.00s call     t.py::five[a b]
4.00s call     t.py::four
1 passed in 3.00s
"""
    assert landtime.slowest_tests(output) == [(6.0, "setup t.py::six"), (5.0, "call t.py::five[a b]"),
                                              (4.0, "call t.py::four"), (3.0, "call t.py::three"),
                                              (2.0, "teardown t.py::two")]


@pytest.mark.parametrize("argv, name", [
    (["python", "C:/skills/testing/scripts/land_gate.py", "--base", "origin/main"], "land_gate.py"),
    (["python", "-m", "pytest", "tests"], "pytest"),
    (["powershell", "-File", "scripts/check.ps1"], "check.ps1"),
    (["npm", "run", "test:e2e"], "test:e2e"),
    (["make"], "make"),
])
def test_a_check_is_named_by_what_it_runs(argv, name):
    assert landtime.label(argv) == name


@pytest.mark.parametrize("earlier, total, streak", [
    ((61, 62), 63, [61, 62, 63]),      # three over in a row
    ((61,), 63, []),                   # only two lands so far
    ((10, 61, 62), 63, [61, 62, 63]),  # only the last three count
    ((61, 10), 63, []),                # one fast land breaks the run
    ((61, 62), 60, []),                # exactly on target is not over
])
def test_a_streak_is_the_target_breached_three_lands_in_a_row(earlier, total, streak):
    seed("C:/repo", *earlier)

    assert landtime.over_streak("C:/repo", total) == streak


def test_another_repos_lands_do_not_count_toward_a_streak():
    seed("C:/other", 90, 90)

    assert landtime.over_streak("C:/repo", 90) == []


def test_the_todo_item_is_added_under_its_own_heading(tmp_path):
    (tmp_path / "TODO.md").write_text("# TODO\n\n## Other\n\n- thing\n", encoding="utf-8")

    assert landtime.add_todo(tmp_path, [61, 62, 63], "2026-10-31") is True

    assert (tmp_path / "TODO.md").read_text(encoding="utf-8") == (
        "# TODO\n\n## Other\n\n- thing\n\n## Land time\n\n"
        "- Refactor slow tests: the last 3 lands took 61, 62, 63 s against the 60 s target (2026-10-31).\n")


def test_an_open_todo_item_is_not_added_twice(tmp_path):
    landtime.add_todo(tmp_path, [61, 62, 63], "2026-10-31")
    first = (tmp_path / "TODO.md").read_bytes()

    assert landtime.add_todo(tmp_path, [70, 71, 72], "2026-11-01") is False

    assert (tmp_path / "TODO.md").read_bytes() == first


@pytest.fixture
def two_slow_lands(repo, monkeypatch):
    """The next land is the third over target. The batch's config."""
    monkeypatch.setattr(landtime, "TARGET_S", 0)
    seed(str(repo.main), 90, 90)
    return repoconf.parse(conf_for(repo.root / "fake_test.py"))


def test_a_third_slow_land_lands_the_todo_item_inside_its_own_commit(repo, two_slow_lands, monkeypatch):
    monkeypatch.setattr(landtime, "TARGET_S", 3.5)      # checks take 3, tests 1: only their sum is over
    monkeypatch.setattr(batch, "clock", itertools.count().__next__)
    branch = repo.branch("n", {"a.md": "a\n"})

    result = batch.land(str(repo.main), [branch], conf=two_slow_lands, ensure=FakeBuild())

    assert result["exit"] == 0
    assert "TODO.md" in repo.files_in("main")
    assert result["landed"][0]["sha"] == git(repo.origin, "rev-parse", "main")


def test_a_land_that_lands_nothing_is_not_logged(repo):
    conf = repoconf.parse(conf_for(repo.root / "fake_test.py"))
    branch = repo.branch("n", {"a.md": "a\n", "fail.marker": "t.py::boom\n"})

    result = batch.land(str(repo.main), [branch], conf=conf, ensure=FakeBuild())

    assert result["landed"] == []
    assert not landtime.log_path().exists()


def test_a_land_logs_the_slowest_pytest_tests_from_the_real_run(repo, monkeypatch):
    monkeypatch.setattr(runner, "claim_workers", FakeGrant(2), raising=False)
    conf = repoconf.parse(dict(conf_for("x"), test=[sys.executable, "-m", "pytest", "-q"],
                               branch_checks=[], after_land=None))
    slow = "import time\n\ndef test_w():\n    time.sleep(0.05)\n"

    batch.land(str(repo.main), [repo.branch("n", {"test_w.py": slow})], yes=True, ensure=FakeBuild(), conf=conf)

    assert "call test_w.py::test_w" in [name for _, name in logged()[-1]["slowest"]]


class Ticks:
    """A clock the stubs below move by hand."""

    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now


class ScriptedRunner:
    """Each claim takes 100 s and each run 7 s, returning the next of `runs` [(code, output)]."""

    def __init__(self, ticks, runs):
        self.ticks, self.outcomes = ticks, iter(runs)

    def claim(self, *args, **kwargs):
        self.ticks.now += 100
        return None, 1

    def run(self, argv, cwd, env=None):
        self.ticks.now += 7
        return next(self.outcomes)


def scripted_batch(monkeypatch, runs):
    """A batch whose test command is pytest, on a ScriptedRunner and a hand-moved clock."""
    ticks = Ticks()
    scripted = ScriptedRunner(ticks, runs)
    monkeypatch.setattr(batch, "clock", ticks)
    monkeypatch.setattr(batch, "run", scripted.run)
    monkeypatch.setattr(runner, "claim_workers", scripted.claim)
    conf = repoconf.parse(dict(conf_for("x"), test=[sys.executable, "-m", "pytest"]))
    return batch.Batch("r", conf, [("b", "wt")], False, True, None, None, "main")


def test_waiting_for_workers_is_not_test_time(monkeypatch, tmp_path):
    bt = scripted_batch(monkeypatch, [(0, "")])

    batch.test_tree(bt, tmp_path)

    assert bt.timing.tests_s == 7


def test_a_serial_rerun_counts_as_test_time(monkeypatch, tmp_path):
    bt = scripted_batch(monkeypatch, [(1, "FAILED t.py::a - x"), (0, "")])

    batch.test_tree(bt, tmp_path)

    assert bt.timing.tests_s == 14
    assert bt.flaky == ["t.py::a"]


def test_repeat_test_runs_add_up_and_keep_each_tests_slowest_time():
    t = landtime.Timing()

    t.tested(10, "3.00s call     t.py::a\n1.00s call     t.py::b\n")
    t.tested(5, "2.00s call     t.py::a\n4.00s call     t.py::c\n")

    assert t.tests_s == 15
    assert t.slowest == [(4.0, "call t.py::c"), (3.0, "call t.py::a"), (1.0, "call t.py::b")]


def test_a_push_race_lands_the_todo_item_once(repo, two_slow_lands):
    results = iter([2, None])

    def racing(worktree):
        code = next(results)
        return batch.git_land(worktree) if code is None else code

    branch = repo.branch("n", {"a.md": "a\n"})

    result = batch.land(str(repo.main), [branch], conf=two_slow_lands, ensure=FakeBuild(), git_land=racing)

    assert result["exit"] == 0
    assert git(repo.origin, "show", "main:TODO.md").count(landtime.TODO_ITEM) == 1


@pytest.mark.parametrize("files", [{"a.md": "a\n"}, {"a.md": "a\n", "TODO.md": "# TODO\n"}],
                         ids=["no_todo_file", "tracked_todo_file"])
def test_a_failed_todo_fold_drops_the_item_and_still_lands(repo, two_slow_lands, monkeypatch, files):
    def staged_then_failed(bt, top, before):
        git(top, "add", "TODO.md")
        bt.error = "commit refused"
        return False

    monkeypatch.setattr(batch, "fold", staged_then_failed)
    name, wt = repo.branch("n", files)

    result = batch.land(str(repo.main), [(name, wt)], conf=two_slow_lands, ensure=FakeBuild())

    assert (result["exit"], "error" in result) == (0, False)
    assert landtime.TODO_ITEM not in git(repo.origin, "show", "main")
    assert git(wt, "status", "--porcelain") == ""


def test_a_land_prints_and_logs_where_its_time_went(repo, monkeypatch, capsys):
    monkeypatch.setattr(landtime, "TARGET_S", 2)
    monkeypatch.setattr(batch, "clock", itertools.count().__next__)
    conf = repoconf.parse(conf_for(repo.root / "fake_test.py"))

    batch.land(str(repo.main), [repo.branch("n", {"a.md": "a\n"})], conf=conf, ensure=FakeBuild())

    out = capsys.readouterr().out.splitlines()
    assert [ln for ln in out if "land time" in ln or "checks:" in ln] == [
        "batch: land time: 4 s (checks 3 s, tests 1 s), target 2 s",
        "batch: land time: over target, the tests probably need refactoring",
        "batch:   checks: fake_test.py 1 s"]
    line = logged()[-1]
    assert (line["branches"], line["checks_s"], line["steps"], line["tests_s"]) == (["n"], 3, {"fake_test.py": 1}, 1)


@pytest.mark.parametrize("junk", [b"\xff\xfe\n", b"5\n", b'{"repo": 1}\n', b"not json\n"])
def test_a_damaged_log_line_is_skipped(junk):
    seed("C:/repo", 90, 90)
    with open(landtime.log_path(), "ab") as f:
        f.write(junk)

    assert landtime.over_streak("C:/repo", 90) == [90, 90, 90]


def test_a_non_numeric_total_is_skipped():
    seed("C:/repo", 90, 90)
    bad = json.dumps({"repo": landtime._key("C:/repo"), "total_s": "slow"})
    with open(landtime.log_path(), "a", encoding="utf-8") as f:
        f.write(bad + "\n")

    assert landtime.over_streak("C:/repo", 90) == [90, 90, 90]


def test_a_dry_run_logs_nothing(repo, monkeypatch):
    monkeypatch.setattr(runner, "preview_workers", lambda kind, lg=None: (1, {"ok": True, "waiting_on": []}))
    conf = repoconf.parse(conf_for(repo.root / "fake_test.py"))

    batch.land(str(repo.main), [repo.branch("n", {"a.md": "a\n"})], dry_run=True, conf=conf, ensure=FakeBuild())

    assert not landtime.log_path().exists()


def test_an_empty_land_time_section_is_reused(tmp_path):
    (tmp_path / "TODO.md").write_text("# TODO\n\n## Land time\n\n## Next\n", encoding="utf-8")

    landtime.add_todo(tmp_path, [61, 62, 63], "2026-10-31")

    assert (tmp_path / "TODO.md").read_text(encoding="utf-8") == (
        "# TODO\n\n## Land time\n\n"
        "- Refactor slow tests: the last 3 lands took 61, 62, 63 s against the 60 s target (2026-10-31).\n\n"
        "## Next\n")


def test_a_crlf_todo_keeps_its_line_endings(tmp_path):
    (tmp_path / "TODO.md").write_bytes(b"# TODO\r\n\r\n- thing\r\n")

    landtime.add_todo(tmp_path, [61, 62, 63], "2026-10-31")

    assert (tmp_path / "TODO.md").read_bytes().count(b"\n") == (tmp_path / "TODO.md").read_bytes().count(b"\r\n")


def test_parse_fallbacks_extracts_reason_paths_and_detail():
    line = landtime.format_fallback("unmapped_path", ["a/b.py", "c/d.py"], "no area owns a/b.py")
    parsed = landtime.parse_fallbacks(f"other line\n{line}\n", "test_skip")

    assert parsed == [{
        "source": "test_skip",
        "reason": "unmapped_path",
        "paths": ["a/b.py", "c/d.py"],
        "detail": "no area owns a/b.py",
    }]


def test_land_record_logs_fallbacks_and_omits_key_when_empty():
    clean = timing(5, 5)
    landtime.record("C:/repo", ["narrow"], clean)

    fallback = timing(10, 20)
    entry = {"source": "test_skip", "reason": "unmapped_path", "paths": ["new/x.py"]}
    assert fallback.record_fallback(entry) is True
    assert fallback.record_fallback(entry) is False
    landtime.record("C:/repo", ["wide"], fallback)

    rows = logged()
    assert "fallbacks" not in rows[0]
    assert rows[1]["fallbacks"] == [entry]
