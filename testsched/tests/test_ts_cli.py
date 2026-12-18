"""Tests for the ts.py CLI (SPEC 2, 13): every row of the client API table, and --dry-run on each.
Run: python -m pytest testsched/tests/test_ts_cli.py"""
import datetime
import json
import os
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import ts  # noqa: E402
from loadgate import state  # noqa: E402
from testsched import batch, cache, queue, runner  # noqa: E402

TODAY = datetime.date(2026, 10, 7)
CAP = {"cores": 14, "threads": 20, "ram_gb": 32.0, "commit_gb": 48.0,
       "gpu": {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0}}


class FakeReaders:
    """A machine with 30 GB free RAM and no other load."""

    def procs(self):
        return []

    def cpu_busy(self, window):
        return 0.0

    def memory(self):
        return {"ram_free_gb": 30.0, "commit_free_gb": 40.0}

    def gpu(self):
        return {"name": "x", "vram_gb": 8.0, "vram_used_gb": 0.0, "util": 0}

    def comfy(self):
        return False

    def sessions(self):
        return {}

    def sleep(self, s):
        time.sleep(s)


LG = {"readers": FakeReaders(), "cap": CAP, "today": TODAY}


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    for k in ("LOADGATE", "TESTSCHED", "TW_SLOTS"):
        monkeypatch.delenv(k, raising=False)
    return state.home()


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "repo"
    d.mkdir()
    (d / "test_a.py").write_text("def test_a():\n    assert 1 + 1 == 2\n")
    return d


@pytest.fixture
def land_calls(monkeypatch):
    """Replace batch.land with a recorder that reports one landed branch."""
    calls = []

    def fake(repo, branches, full=False, dry_run=False, yes=False, **kw):
        calls.append({"repo": str(repo), "branches": list(branches), "full": full, "dry_run": dry_run, "yes": yes})
        return {"landed": [{"branch": branches[0][0], "sha": "abc"}], "ejected": [], "requeue": [], "main": "m",
                "exit": 0}
    monkeypatch.setattr(batch, "land", fake)
    return calls


def cli(argv):
    return ts.main(argv, lg=LG)


# ---- --help lists every SPEC 13 row ----

def help_of(*cmd):
    done = subprocess.run([sys.executable, os.path.join(ROOT, "ts.py"), *cmd, "--help"], capture_output=True,
                          text=True)
    assert done.returncode == 0
    return done.stdout


def test_top_help_lists_every_command():
    out = help_of()
    assert all(name in out for name in ("run", "cache", "land", "batch-land", "queue", "coalesce", "build"))


@pytest.mark.parametrize("group,subs", [("cache", ("plan", "stats", "purge", "off", "on", "verify")),
                                        ("queue", ("enter", "exit")), ("coalesce", ("submit",)),
                                        ("build", ("get", "put", "ensure"))])
def test_group_help_lists_every_subcommand(group, subs):
    out = help_of(group)
    assert all(s in out for s in subs)


# ---- --dry-run on every subcommand: exit 0, one line per decision, nothing changed ----

DRY_CASES = [
    ["run", "--kind", "dev", "--repo", "{r}", "--files", "test_a.py"],
    ["cache", "plan", "--repo", "{r}", "--files", "test_a.py"],
    ["cache", "stats", "--repo", "{r}"],
    ["cache", "purge", "--repo", "{r}"],
    ["cache", "off"],
    ["cache", "on"],
    ["cache", "verify", "--repo", "{r}", "--sha", "S", "--results", "junit.xml"],
    ["land", "--repo", "{r}", "--branch", "b1", "--worktree", "{r}"],
    ["batch-land", "--repo", "{r}", "--branch", "b1:{r}"],
    ["queue", "enter", "--repo", "{r}", "--label", "L", "--pid", "1"],
    ["queue", "exit", "ticket-path"],
    ["coalesce", "submit", "--repo", "{r}", "--name", "postland", "--sha", "S", "--dry-run", "--", "echo", "hi"],
    ["build", "get", "--repo", "{r}"],
    ["build", "put", "--repo", "{r}"],
    ["build", "ensure", "--repo", "{r}"],
]


@pytest.mark.parametrize("template", DRY_CASES, ids=[" ".join(c[:2]) for c in DRY_CASES])
def test_every_subcommand_takes_dry_run_and_prints_a_line(template, repo, capsys, land_calls):
    argv = [a.replace("{r}", str(repo)) for a in template]
    if "--dry-run" not in argv:
        argv.append("--dry-run")
    code = cli(argv)
    assert (code, bool(capsys.readouterr().out.strip())) == (0, True)


def test_dry_run_cache_off_leaves_the_cache_on():
    cli(["cache", "off", "--dry-run"])
    assert cache.off_reason() is None


def test_dry_run_coalesce_runs_nothing(repo, tmp_path):
    marker = tmp_path / "ran.txt"
    cli(["coalesce", "submit", "--repo", str(repo), "--name", "p", "--sha", "S", "--dry-run", "--", sys.executable,
         "-c", f"open({str(marker)!r}, 'w').close()"])
    assert not marker.exists()


def test_dry_run_land_passes_dry_run_to_batch(repo, land_calls):
    cli(["land", "--repo", str(repo), "--branch", "b1", "--worktree", str(repo), "--dry-run"])
    assert land_calls[0]["dry_run"] is True


def test_ac1_direct_batch_land_gives_its_checks_a_run_to_record_timings(monkeypatch, tmp_path):
    checkout = os.path.dirname(ROOT)
    log = tmp_path / "lands.jsonl"
    monkeypatch.delenv("AGENT_LAND_RUN", raising=False)
    monkeypatch.setenv("AGENT_TIMELOG", str(log))
    seen = []
    monkeypatch.setattr(batch, "land", lambda *a, **kw: seen.append(os.environ.get("AGENT_LAND_RUN"))
                        or {"landed": [], "exit": 1})

    assert cli(["batch-land", "--repo", checkout, "--branch", f"b1:{checkout}"]) == 1

    assert seen[0] is not None
    assert json.loads(log.read_bytes())["result"] == "failed"
    assert not os.path.exists(seen[0])


def test_direct_batch_land_records_interrupt_as_killed(monkeypatch, tmp_path):
    checkout = os.path.dirname(ROOT)
    log = tmp_path / "lands.jsonl"
    monkeypatch.delenv("AGENT_LAND_RUN", raising=False)
    monkeypatch.setenv("AGENT_TIMELOG", str(log))

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt("batch interrupted")

    monkeypatch.setattr(batch, "land", interrupt)
    with pytest.raises(KeyboardInterrupt, match="batch interrupted"):
        cli(["batch-land", "--repo", checkout, "--branch", f"b1:{checkout}"])

    assert json.loads(log.read_bytes())["result"] == "killed"


# ---- run / cache plan ----

def test_run_dry_run_prints_one_miss_line_per_unit(repo, capsys):
    cli(["run", "--kind", "dev", "--repo", str(repo), "--files", "test_a.py", "--dry-run"])
    assert capsys.readouterr().out.strip() == "testsched dev test_a.py: miss"


def _planned(repo, capsys):
    cli(["run", "--kind", "dev", "--repo", str(repo), "--dry-run"])
    return [line.split(" ")[2].rstrip(":") for line in capsys.readouterr().out.splitlines()]


def _script_beside_tests(repo):
    """A tests/ dir with one test, and a test_*.py script outside it that pytest's testpaths leaves out."""
    (repo / "tests").mkdir()
    (repo / "tests" / "test_c.py").write_text("def test_c():\n    pass\n")
    (repo / "tools").mkdir()
    (repo / "tools" / "test_parse.py").write_text("print('PASS')\n")


@pytest.mark.parametrize("name, text", [
    ("pytest.ini", "[pytest]\ntestpaths = tests\n"),
    ("tox.ini", "[pytest]\ntestpaths = tests\n"),
    ("setup.cfg", "[tool:pytest]\ntestpaths = tests\n"),
    ("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'),
])
def test_run_with_no_files_takes_only_the_repos_pytest_testpaths(repo, capsys, name, text):
    _script_beside_tests(repo)
    (repo / name).write_text(text)
    assert _planned(repo, capsys) == ["tests/test_c.py"]


def test_run_with_no_testpaths_takes_every_test_file(repo, capsys):
    _script_beside_tests(repo)
    assert _planned(repo, capsys) == ["test_a.py", "tests/test_c.py", "tools/test_parse.py"]


def test_run_executes_a_passing_unit_and_exits_0_then_hits_the_cache(repo, capsys):
    first = cli(["run", "--kind", "dev", "--repo", str(repo), "--files", "test_a.py"])
    capsys.readouterr()
    second = cli(["cache", "plan", "--repo", str(repo), "--files", "test_a.py"])
    assert (first, second, json.loads(capsys.readouterr().out)["hits"]) == (0, 0, ["test_a.py"])


def test_run_exits_1_when_a_unit_fails(repo):
    (repo / "test_b.py").write_text("def test_b():\n    assert 1 == 2\n")
    assert cli(["run", "--kind", "dev", "--repo", str(repo), "--files", "test_b.py"]) == 1


def test_run_with_an_unknown_kind_exits_2(repo):
    with pytest.raises(SystemExit) as e:
        cli(["run", "--kind", "bogus", "--repo", str(repo), "--files", "test_a.py"])
    assert e.value.code == 2


# ---- cache admin ----

def test_cache_off_then_on_toggles_the_switch():
    cli(["cache", "off"])
    was = cache.off_reason()
    cli(["cache", "on"])
    assert (was is not None, cache.off_reason()) == (True, None)


def test_cache_stats_prints_json_with_the_counters(repo, capsys):
    cli(["cache", "stats", "--repo", str(repo)])
    assert {"hits", "misses", "lies", "off"} <= set(json.loads(capsys.readouterr().out))


def test_cache_verify_reads_the_junit_file(repo, tmp_path, capsys):
    junit = tmp_path / "j.xml"
    junit.write_text('<testsuite><testcase classname="test_a" name="test_a" file="test_a.py"/></testsuite>')
    code = cli(["cache", "verify", "--repo", str(repo), "--sha", "S", "--results", str(junit)])
    assert (code, json.loads(capsys.readouterr().out)) == (0, {"lies": [], "verified": []})


# ---- land / batch-land ----

def test_batch_land_passes_branches_and_yes_in_order(repo, land_calls):
    cli(["batch-land", "--repo", str(repo), "--branch", "b1:/w1", "--branch", "b2:/w2", "--yes", "b2"])
    assert (land_calls[0]["branches"], land_calls[0]["yes"]) == ([("b1", "/w1"), ("b2", "/w2")], {"b2"})


def test_batch_land_json_prints_the_result_and_returns_its_exit(repo, land_calls, capsys):
    code = cli(["batch-land", "--repo", str(repo), "--branch", "b1:/w1", "--json"])
    assert (code, json.loads(capsys.readouterr().out)["landed"]) == (0, [{"branch": "b1", "sha": "abc"}])


def test_batch_land_returns_the_batch_exit_code(repo, monkeypatch):
    monkeypatch.setattr(batch, "land", lambda *a, **k: {"landed": [], "ejected": [], "requeue": [], "exit": 10})
    assert cli(["batch-land", "--repo", str(repo), "--branch", "b1:/w1"]) == 10


def test_batch_land_rejects_a_branch_without_a_worktree(repo, land_calls):
    with pytest.raises(SystemExit) as e:
        cli(["batch-land", "--repo", str(repo), "--branch", "b1"])
    assert e.value.code == 2


def test_land_yes_bare_means_every_branch_and_full_is_passed(repo, land_calls):
    cli(["land", "--repo", str(repo), "--branch", "b1", "--worktree", "/w1", "--yes", "--full"])
    assert (land_calls[0]["yes"], land_calls[0]["full"], land_calls[0]["branches"]) == (True, True, [("b1", "/w1")])


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_land_defaults_to_the_current_branch_and_worktree(tmp_path, monkeypatch, land_calls):
    main = tmp_path / "main"
    main.mkdir()
    git("init", "-q", "-b", "base", cwd=main)       # not main: the global pre-commit hook refuses commits there
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x", cwd=main)
    wt = tmp_path / "wt"
    git("worktree", "add", "-q", "-b", "feat", str(wt), cwd=main)
    monkeypatch.chdir(wt)
    cli(["land"])
    c = land_calls[0]
    assert (os.path.samefile(c["repo"], main), c["branches"][0][0], os.path.samefile(c["branches"][0][1], wt)) == (
        True, "feat", True)


# ---- queue ----

def test_queue_enter_prints_the_ticket_and_exit_removes_it(repo, capsys):
    git("init", "-q", cwd=repo)
    cli(["queue", "enter", "--repo", str(repo), "--label", "L", "--pid", str(os.getpid())])
    ticket = capsys.readouterr().out.strip().splitlines()[-1]
    held = [t["label"] for t in queue.live(str(repo))]
    code = cli(["queue", "exit", ticket])
    assert (held, code, queue.live(str(repo))) == (["L"], 0, [])


# ---- coalesce ----

def test_coalesce_submit_runs_the_argv_and_prints_run(repo, tmp_path, capsys):
    marker = tmp_path / "ran.txt"
    code = cli(["coalesce", "submit", "--repo", str(repo), "--name", "p", "--sha", "S", "--", sys.executable, "-c",
                f"open({str(marker)!r}, 'w').close()"])
    assert (code, capsys.readouterr().out.strip().splitlines()[-1], marker.exists()) == (0, "run", True)


def test_coalesce_submit_prints_pending_when_a_live_run_holds_the_job(repo, capsys):
    from testsched import coalesce
    coalesce.submit(str(repo), "p", "S1")      # no work: this process now holds the job
    code = cli(["coalesce", "submit", "--repo", str(repo), "--name", "p", "--sha", "S2", "--", "echo", "x"])
    assert (code, capsys.readouterr().out.strip()) == (0, "pending")


def test_coalesce_submit_without_a_command_exits_2(repo):
    with pytest.raises(SystemExit) as e:
        cli(["coalesce", "submit", "--repo", str(repo), "--name", "p", "--sha", "S"])
    assert e.value.code == 2


# ---- build ----

def test_build_without_a_config_build_command_exits_2(repo, capsys):
    conf = {k: None for k in ("build", "pre_build", "after_land", "record")}
    conf.update(test=["x"], test_full=["x"], branch_checks=[], quiet=[], dirty_ok=[], env=[], never_cache=[],
                declared={})
    (repo / ".testsched.json").write_text(json.dumps(conf))
    code = cli(["build", "ensure", "--repo", str(repo), "--output", "out.txt"])
    assert code == 2 and "build" in capsys.readouterr().err


# ---- land --dry-run prints the plan, one line per step ----

PYTEST_CONF = {"test": ["python", "-m", "pytest", "-q"], "test_full": ["python", "-m", "pytest"],
               "branch_checks": [], "quiet": ["*.md"], "dirty_ok": [], "pre_build": None, "build": None,
               "after_land": ["python", "post.py", "{sha}"], "record": None, "env": [], "never_cache": [],
               "declared": {}}
STEPS = ["guard b1", "live gate", "test", "git land", "after_land"]


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A bare origin, its main clone holding PYTEST_CONF, and branch b1 (one commit) in its own worktree."""
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n"
                   f"[core]\n\tautocrlf = false\n\thooksPath = {(tmp_path / 'nohooks').as_posix()}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    origin, main, wt = tmp_path / "origin.git", tmp_path / "main", tmp_path / "wt"
    git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    git("clone", "-q", str(origin), str(main), cwd=tmp_path)
    (main / ".testsched.json").write_text(json.dumps(PYTEST_CONF))
    git("add", ".testsched.json", cwd=main)
    git("commit", "-q", "-m", "conf", cwd=main)
    git("push", "-q", "origin", "HEAD:main", cwd=main)
    git("worktree", "add", "-q", "-b", "b1", str(wt), "origin/main", cwd=main)
    (wt / "a.txt").write_text("a\n")
    git("add", "a.txt", cwd=wt)
    git("commit", "-q", "-m", "b1", cwd=wt)
    return main, wt


@pytest.fixture
def preview(monkeypatch):
    """A fake loadgate preview: 3 workers granted, the land class fits. Records what it was asked."""
    seen = []

    def fake(kind, browser=False, lg=None):
        seen.append((kind, lg))
        return 3, {"ok": True, "waiting_on": []}
    monkeypatch.setattr(runner, "preview_workers", fake, raising=False)
    return seen


def plan_of(out):
    """The dry run's plan lines, without their `batch: plan ` prefix."""
    return [ln[len("batch: plan "):] for ln in out.splitlines() if ln.startswith("batch: plan ")]


def test_land_dry_run_prints_guard_gate_test_argv_git_land_and_after_land_in_order(scratch, preview, capsys):
    main, wt = scratch

    code = cli(["land", "--repo", str(main), "--branch", "b1", "--worktree", str(wt), "--yes", "--dry-run"])

    assert (code, plan_of(capsys.readouterr().out), preview) == (0, [
        "guard b1: pass (not quiet, --yes given; nothing uncommitted)",
        "live gate: land fits, 3 workers",
        "test: python -m pytest -q -n 3",
        f"git land: from {wt}",
        "after_land: python post.py <sha>"], [("land", LG)])


def test_land_dry_run_says_why_it_would_eject_and_still_prints_the_plan(scratch, preview, capsys):
    main, wt = scratch
    (wt / "a.txt").write_text("edited\n")

    cli(["land", "--repo", str(main), "--branch", "b1", "--worktree", str(wt), "--yes", "--dry-run"])

    lines = plan_of(capsys.readouterr().out)
    assert ([ln.split(":")[0] for ln in lines], lines[0]) == (STEPS, "guard b1: would eject (uncommitted changes)")
