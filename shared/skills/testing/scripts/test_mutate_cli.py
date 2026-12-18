"""Tests for mutate.py: counting, restoring, reports, exit codes, then real runs in throwaway repos."""
import hashlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCRIPT = os.path.join(HERE, "mutate.py")

import mutate  # noqa: E402

SRC = "def f(a):\n    if a < 5:\n        return 1\n    return 2\n"


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    """No file held, no lock owned and no conflict recorded by an earlier test."""
    monkeypatch.setattr(mutate, "_HELD", {})
    monkeypatch.setattr(mutate, "_WRITTEN", {}, raising=False)
    monkeypatch.setattr(mutate, "_CONFLICTS", [], raising=False)
    monkeypatch.setattr(mutate, "_LOCK", None, raising=False)


def valid(path):
    return True


def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def write(root, files):
    for rel, text in files.items():
        p = pathlib.Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


@pytest.fixture
def tree(tmp_path):
    """calc.py with CRLF line ends, and a test file that names it."""
    write(tmp_path, {"calc.py": SRC.replace("\n", "\r\n"), "tests/test_calc.py": "import calc\n"})
    return tmp_path


def killing(marker, root):
    """A runner that fails exactly when calc.py holds the marker text."""
    def run(files):
        return 1 if marker in (root / "calc.py").read_text(encoding="utf-8") else 0
    return run


def named_tests():
    return (["tests/test_calc.py"], False)


def mf(tree, run, lines=None, limit=30, **kw):
    return mutate.mutate_file("calc.py", tree, lines, limit, run=run, tests=kw.pop("tests", named_tests()),
                              valid=kw.pop("valid", valid), **kw)


# ---------------------------------------------------------------- counting and restoring


def test_a_killed_and_a_surviving_mutant_are_counted_and_the_file_is_restored(tree):
    before = sha(tree / "calc.py")
    r = mf(tree, killing("a <= 5", tree))
    assert (r["status"], r["killed"]) == ("ok", 1)
    assert r["mutants"] == len(r["survived"]) + 1
    assert {"line": 2, "op": "const", "old": "5", "new": "6"} in r["survived"]
    assert sha(tree / "calc.py") == before


def test_only_the_given_lines_are_mutated(tree):
    r = mf(tree, killing("never", tree), lines={3})
    assert {s["line"] for s in r["survived"]} == {3}


def test_the_named_tests_are_what_the_runner_is_given(tree):
    seen = []
    mf(tree, lambda files: seen.append(files) or 0, limit=2)
    assert seen and all(f == ["tests/test_calc.py"] for f in seen)


def test_the_whole_suite_fallback_runs_with_no_file_list(tree):
    seen = []
    r = mf(tree, lambda files: seen.append(files) or 0, tests=([], True), limit=2)
    assert seen and all(f == [] for f in seen) and r["tests"] == ["(whole suite)"]


def test_the_file_is_restored_when_the_runner_crashes_mid_run(tree):
    before, seen = sha(tree / "calc.py"), []

    def run(files):
        seen.append((tree / "calc.py").read_text(encoding="utf-8"))
        if len(seen) == 3:
            raise RuntimeError("boom")
        return 0
    with pytest.raises(RuntimeError):
        mf(tree, run)
    assert len(seen) == 3 and seen[1].replace("\r\n", "\n") != SRC
    assert sha(tree / "calc.py") == before and not mutate._HELD


def test_the_file_is_restored_on_an_interrupt(tree):
    before = sha(tree / "calc.py")

    def run(files):
        if sha(tree / "calc.py") != before:  # a mutant is in place
            raise KeyboardInterrupt
        return 0
    with pytest.raises(KeyboardInterrupt):
        mf(tree, run)
    assert sha(tree / "calc.py") == before and not mutate._HELD


def test_restore_all_puts_back_a_file_a_dead_run_left(tree):
    before = sha(tree / "calc.py")
    ctx = mutate.in_place(str(tree / "calc.py"), "garbage")
    ctx.__enter__()
    assert sha(tree / "calc.py") != before
    mutate.restore_all()
    assert sha(tree / "calc.py") == before and not mutate._HELD


def test_a_stale_pyc_is_removed_so_a_mutant_never_loads_the_last_ones_bytecode(tree):
    pyc = tree / "__pycache__" / "calc.cpython-313.pyc"
    pyc.parent.mkdir()
    pyc.write_bytes(b"x")
    with mutate.in_place(str(tree / "calc.py"), "x = 1\n"):
        assert not pyc.exists()


def test_a_mutant_that_does_not_parse_is_dropped_not_counted(tree):
    r = mf(tree, killing("never", tree), valid=lambda p: "a <= 5" not in pathlib.Path(p).read_text())
    assert r["invalid"] == 1 and r["mutants"] == len(r["survived"])


def test_a_checker_that_rejects_the_original_is_not_trusted(tree):
    r = mf(tree, killing("never", tree), valid=lambda p: False)
    assert r["invalid"] == 0 and r["mutants"] > 0


def test_a_failing_baseline_skips_the_file(tree):
    r = mf(tree, lambda files: 1)
    assert r["status"] == "baseline red" and r["mutants"] == 0


def test_a_file_no_test_covers_counts_every_mutant_as_survived(tree):
    calls = []
    r = mf(tree, lambda files: calls.append(files) or 0, tests=([], False))
    assert r["status"] == "untested" and r["killed"] == 0 and r["mutants"] == len(r["survived"]) > 0
    assert calls == []


def test_a_file_with_nothing_to_mutate_has_no_score(tree):
    (tree / "calc.py").write_text("# nothing\n", encoding="utf-8")
    r = mf(tree, lambda files: 0)
    assert r["status"] == "no mutants"
    assert mutate.summarize([r], 60)["score"] is None and mutate.summarize([r], 60)["pass"]


def test_a_nomutate_line_with_a_reason_is_never_mutated_and_a_bare_one_is_reported(tree):
    (tree / "calc.py").write_text("x = 1 + 2  # nomutate: same either way\ny = 3 - 1  # nomutate:\n",
                                  encoding="utf-8")
    r = mf(tree, lambda files: 0)
    assert {s["line"] for s in r["survived"]} == {2} and r["usage"] == [2]


def test_a_bare_pragma_outside_the_changed_lines_is_not_reported(tree):
    (tree / "calc.py").write_text("x = 1  # nomutate:\ny = 3 - 1\n", encoding="utf-8")
    assert mf(tree, lambda files: 0, lines={2})["usage"] == []


def test_no_mutant_starts_after_the_budget_and_the_file_is_restored(tree):
    before, ticks = sha(tree / "calc.py"), iter(range(100))
    r = mf(tree, killing("never", tree), deadline=3, clock=lambda: next(ticks))
    assert r["budget_hit"] is True and r["mutants"] == 3 and r["planned"] > 3
    assert sha(tree / "calc.py") == before and not mutate._HELD


def test_a_budget_already_spent_skips_the_file_but_counts_its_mutants(tree):
    r = mf(tree, lambda files: 0, deadline=0, clock=lambda: 1)
    assert (r["status"], r["mutants"], r["budget_hit"]) == ("budget", 0, True) and r["planned"] > 0


# ---------------------------------------------------------------- score and report


def report(**kw):
    base = {"path": "a.py", "status": "ok", "tests": [], "mutants": 0, "killed": 0, "survived": [], "invalid": 0,
            "planned": 0, "budget_hit": False, "usage": []}
    return {**base, **kw}


def test_score_is_killed_over_mutants():
    assert mutate.score(3, 4) == 75.0
    assert mutate.score(0, 0) is None
    s = mutate.summarize([report(killed=1, mutants=2), report(killed=2, mutants=2)], 60)
    assert (s["score"], s["pass"]) == (75.0, True)
    assert mutate.summarize([report(killed=1, mutants=4)], 60)["pass"] is False
    assert mutate.summarize([report(killed=3, mutants=5)], 60)["pass"] is True


def test_the_summary_and_the_report_say_how_many_mutants_ran():
    partial = report(mutants=2, killed=1, planned=10, budget_hit=True)
    whole = report(path="b.py", mutants=4, killed=4, planned=4)
    s = mutate.summarize([partial, whole], 60)
    assert (s["run"], s["planned"], s["score"]) == (6, 14, 83.3)
    assert "(budget hit: 6 of 14 mutants run)" in mutate.render(s)
    assert "budget hit" not in mutate.render(mutate.summarize([whole], 60))


def test_a_survivor_prints_as_path_line_op_old_to_new():
    r = report(path="pkg/m.py", mutants=1, survived=[{"line": 7, "op": "cmp", "old": "<", "new": "<="}])
    assert "pkg/m.py:7: CMP < -> <=" in mutate.render(mutate.summarize([r], 60)).splitlines()


def test_a_bare_pragma_prints_as_a_usage_finding():
    r = report(path="m.py", usage=[4])
    assert "m.py:4: NOMUTATE needs a reason after `nomutate:`; the line was mutated" in mutate.render(
        mutate.summarize([r], 60))


# ---------------------------------------------------------------- the CLI and its exit codes


def cli(tree, capsys, *args, kill=False, files=("calc.py",)):
    def run(_files):
        text = (tree / "calc.py").read_text(encoding="utf-8")
        return 1 if kill and text.replace("\r\n", "\n") != SRC else 0
    code = mutate.main(["--repo", str(tree), *(["--files", *files] if files else []), *args], run=run, valid=valid)
    return code, capsys.readouterr()


def test_below_the_threshold_warns_and_exits_zero_without_the_gate(tree, capsys):
    code, out = cli(tree, capsys)
    assert code == 0
    assert "WARNING: mutation score 0.0% is below the floor 75%" in out.err
    assert "overall: 0/" in out.out and "calc.py:2: CMP < -> <=" in out.out


def test_below_the_threshold_fails_with_the_gate(tree, capsys):
    code, out = cli(tree, capsys, "--gate")
    assert code == 1 and "WARNING" in out.err


def test_at_or_above_the_threshold_passes_the_gate(tree, capsys):
    code, out = cli(tree, capsys, "--gate", kill=True)
    assert code == 0 and "WARNING" not in out.err and "100.0%" in out.out


def test_the_threshold_flag_overrides_the_default(tree, capsys):
    assert cli(tree, capsys, "--gate", "--threshold", "0")[0] == 0
    assert cli(tree, capsys, "--gate", "--threshold", "100", kill=True)[0] == 0
    assert cli(tree, capsys, "--gate", "--threshold", "100")[0] == 1


def test_the_threshold_comes_from_the_config_file(tree, capsys):
    write(tree, {".testing.json": json.dumps({"mutate": {"threshold": 0}})})
    assert cli(tree, capsys, "--gate")[0] == 0
    write(tree, {".testing.json": json.dumps({"mutate": {"threshold": 100}})})
    assert cli(tree, capsys, "--gate")[0] == 1


def test_max_mutants_comes_from_the_config_and_the_flag_wins(tree, capsys):
    write(tree, {".testing.json": json.dumps({"mutate": {"max_mutants": 2}})})
    assert json.loads(cli(tree, capsys, "--json")[1].out)["mutants"] == 2
    assert json.loads(cli(tree, capsys, "--json", "--max-mutants", "3")[1].out)["mutants"] == 3


def test_json_output_is_one_parsable_document_and_warnings_go_to_stderr(tree, capsys):
    code, out = cli(tree, capsys, "--json", "--max-mutants", "3")
    doc = json.loads(out.out)
    assert doc["mutants"] == 3 and doc["files"][0]["path"] == "calc.py" and doc["pass"] is False
    assert "WARNING" in out.err


def test_a_bare_pragma_is_a_finding_that_the_gate_turns_into_exit_one(tree, capsys):
    write(tree, {"calc.py": "x = 1  # nomutate:\n"})
    code, out = cli(tree, capsys, "--threshold", "0")
    assert code == 0 and "calc.py:1: NOMUTATE" in out.out
    assert cli(tree, capsys, "--threshold", "0", "--gate")[0] == 1


def test_a_budget_of_nothing_stops_the_run_and_reports_the_partial_score(tree, capsys):
    code, out = cli(tree, capsys, "--budget", "-1")
    assert code == 0 and "(budget hit: 0 of " in out.out


def test_a_file_in_an_unsupported_language_is_refused(tree, capsys):
    write(tree, {"A.java": "class A {}\n"})
    assert cli(tree, capsys, files=("A.java",))[0] == 2


def test_a_missing_file_is_refused(tree, capsys):
    assert cli(tree, capsys, files=("nope.py",))[0] == 2


def test_a_malformed_config_is_a_usage_error(tree, capsys):
    write(tree, {".testing.json": "{nope"})
    code, out = cli(tree, capsys)
    assert code == 2 and ".testing.json" in out.err


def test_an_absolute_path_inside_the_repo_is_accepted(tree, capsys):
    code, out = cli(tree, capsys, files=(str(tree / "calc.py"),))
    assert code == 0 and "calc.py:2:" in out.out


def test_handlers_for_sigint_and_sigterm_are_installed_during_a_run_and_removed_after(tree):
    before = signal.getsignal(signal.SIGTERM)
    seen = []
    mutate.main(["--repo", str(tree), "--files", "calc.py", "--max-mutants", "1"],
                run=lambda f: seen.append(signal.getsignal(signal.SIGTERM)) or 0, valid=valid)
    assert seen and seen[0] is mutate._die and signal.getsignal(signal.SIGTERM) == before


# ---------------------------------------------------------------- base mode: the branch's changed lines


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    git_dir = tmp_path / "nohooks"
    git_dir.mkdir()
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    for k, v in (("user.email", "t@example.com"), ("user.name", "t"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", str(git_dir))):
        git(r, "config", k, v)
    write(r, {"calc.py": "a = 1\nb = 2\nc = 3\n", "tests/test_calc.py": "import calc\n"})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


def test_base_mode_mutates_only_what_the_branch_changed(repo, capsys):
    write(repo, {"calc.py": "a = 1\nb = 20\nc = 3\n"})
    git(repo, "commit", "-qam", "edit line 2")
    code = mutate.main(["--repo", str(repo), "--base", "base", "--json"], run=lambda f: 0, valid=valid)
    doc = json.loads(capsys.readouterr().out)
    assert code == 0 and [f["path"] for f in doc["files"]] == ["calc.py"]
    assert {s["line"] for s in doc["files"][0]["survived"]} == {2}


def test_base_mode_reads_the_repo_root_from_a_subdirectory(repo, capsys):
    write(repo, {"calc.py": "a = 1\nb = 20\nc = 3\n"})
    code = mutate.main(["--repo", str(repo / "tests"), "--base", "base", "--json"], run=lambda f: 0, valid=valid)
    assert code == 0 and json.loads(capsys.readouterr().out)["files"][0]["path"] == "calc.py"


def test_an_unknown_base_is_exit_two(repo, capsys):
    code = mutate.main(["--repo", str(repo), "--base", "nope/main"], run=lambda f: 0, valid=valid)
    assert code == 2 and "git" in capsys.readouterr().err


def test_a_branch_with_no_source_changes_has_no_score_and_passes_the_gate(repo, capsys):
    code = mutate.main(["--repo", str(repo), "--base", "base", "--gate"], run=lambda f: 0, valid=valid)
    assert code == 0 and "no changed source lines" in capsys.readouterr().out


def test_the_lock_of_a_git_repo_lives_in_its_git_dir_and_is_gone_after_the_run(repo, capsys):
    write(repo, {"calc.py": "a = 1\nb = 20\nc = 3\n"})
    git_dir = pathlib.Path(repo, git(repo, "rev-parse", "--git-dir").stdout.strip())
    seen = []
    mutate.main(["--repo", str(repo), "--base", "base", "--max-mutants", "1"],
                run=lambda f: seen.append((git_dir / "mutate.lock").exists()) or 0, valid=valid)
    assert seen and all(seen) and not (git_dir / "mutate.lock").exists()
    assert git(repo, "status", "--porcelain").stdout.strip() == "M calc.py"  # the lock is not in the work tree


# ---------------------------------------------------------------- real runs: the actual test commands


PY_FILES = {
    "shapes.py": "def area(w, h):\n    return w * h\n\n\ndef is_big(n):\n    return n > 10\n",
    "tests/test_shapes.py": ("from shapes import area, is_big\n\n\ndef test_area():\n    assert area(3, 4) == 12\n\n\n"
                             "def test_big():\n    assert is_big(20)\n    assert not is_big(1)\n"),
}


def run_cli(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding="utf-8")


def test_a_python_module_is_mutated_with_pytest_and_survivors_are_named(tmp_path):
    write(tmp_path, PY_FILES)
    before = sha(tmp_path / "shapes.py")
    r = run_cli("--repo", str(tmp_path), "--files", "shapes.py", "--json")
    doc = json.loads(r.stdout)
    survivors = sorted((s["line"], s["op"], s["old"], s["new"]) for s in doc["files"][0]["survived"])
    assert r.returncode == 0
    assert survivors == [(6, "cmp", ">", ">="), (6, "const", "10", "11")]
    assert (doc["killed"], doc["mutants"], doc["score"]) == (3, 5, 60.0)
    assert doc["files"][0]["tests"] == ["tests/test_shapes.py"] and sha(tmp_path / "shapes.py") == before


def test_a_python_baseline_that_fails_is_reported_not_scored(tmp_path):
    write(tmp_path, {**PY_FILES, "tests/test_shapes.py": "from shapes import area\n\n\ndef test_a():\n    assert area(1, 1) == 2\n"})
    r = run_cli("--repo", str(tmp_path), "--files", "shapes.py")
    assert r.returncode == 0 and "[baseline red]" in r.stdout
    assert "assert area(1, 1) == 2" in r.stdout and "baseline red" in r.stderr  # why it was red, and a warning


def test_a_python_baseline_that_fails_fails_the_gate_with_exit_two(tmp_path):
    write(tmp_path, {**PY_FILES, "tests/test_shapes.py": "from shapes import area\n\n\ndef test_a():\n    assert area(1, 1) == 2\n"})
    r = run_cli("--repo", str(tmp_path), "--files", "shapes.py", "--gate")
    assert r.returncode == 2 and "baseline red" in r.stderr


def test_the_select_commands_tests_are_the_ones_run_against_each_mutant(tmp_path):
    # the search would pick tests/test_shapes.py; the command picks a test that never names the module
    write(tmp_path, {**PY_FILES, "tests/test_geometry.py": PY_FILES["tests/test_shapes.py"],
                     "tests/test_shapes.py": "def test_nothing():\n    assert 1 + 1 == 2\n",
                     "pick.py": "print('tests/test_geometry.py')\n",
                     ".testing.json": json.dumps({"mutate": {"select_command": "python pick.py {path}"}})})
    doc = json.loads(run_cli("--repo", str(tmp_path), "--files", "shapes.py", "--json").stdout)
    assert doc["files"][0]["tests"] == ["tests/test_geometry.py"]
    assert (doc["killed"], doc["mutants"]) == (3, 5)


def test_a_select_command_that_fails_is_exit_two_and_says_why(tmp_path):
    write(tmp_path, {**PY_FILES, ".testing.json": json.dumps({"mutate": {"select_command": "no-such-tool-xyz {path}"}})})
    before = sha(tmp_path / "shapes.py")
    r = run_cli("--repo", str(tmp_path), "--files", "shapes.py")
    assert r.returncode == 2 and "select_command" in r.stderr and "shapes.py" in r.stderr
    assert sha(tmp_path / "shapes.py") == before


def test_a_js_source_named_only_by_a_python_test_is_mutated_with_pytest_on_that_test(tmp_path):
    write(tmp_path, {"src/calc.js": "function add(a, b) { return a + b; }\n",
                     "tests/test_calc.py": ("def test_calc_source():\n    text = open('src/calc.js').read()\n"
                                            "    assert 'return a + b;' in text\n"),
                     "tests/calc_harness.js": "require('../src/calc.js')\n"})
    doc = json.loads(run_cli("--repo", str(tmp_path), "--files", "src/calc.js", "--json").stdout)
    assert doc["files"][0]["tests"] == ["tests/test_calc.py"]
    assert doc["mutants"] > 0 and doc["killed"] == doc["mutants"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_js_module_is_mutated_with_node_test(tmp_path):
    write(tmp_path, {
        "calc.js": "const LIMIT = 10;\nfunction add(a, b) { return a + b; }\nmodule.exports = { add, LIMIT };\n",
        "calc.test.js": ("const test = require('node:test');\nconst assert = require('node:assert');\n"
                         "const { add } = require('./calc');\ntest('add', () => { assert.strictEqual(add(2, 3), 5); });\n"),
    })
    before = sha(tmp_path / "calc.js")
    r = run_cli("--repo", str(tmp_path), "--files", "calc.js", "--json")
    doc = json.loads(r.stdout)
    assert [(s["line"], s["op"]) for s in doc["files"][0]["survived"]] == [(1, "const")]
    assert (doc["killed"], doc["mutants"]) == (2, 3) and sha(tmp_path / "calc.js") == before


def test_a_test_command_that_hangs_past_timeout_s_is_a_red_baseline_and_the_file_is_untouched(tmp_path):
    write(tmp_path, {"m.py": "x = 1 + 2\n", "tests/test_m.py": "import m\n",
                     ".testing.json": json.dumps({"mutate": {
                         "timeout_s": 1, "test_command": {"py": 'python -c "while True: pass"'}}})})
    r = run_cli("--repo", str(tmp_path), "--files", "m.py")
    assert "[baseline red]" in r.stdout  # the baseline hangs too: nothing is scored on a red baseline
    assert (tmp_path / "m.py").read_text(encoding="utf-8") == "x = 1 + 2\n"


# ---------------------------------------------------------------- the gate does not pass vacuously


def start(tree, run, *args):
    return mutate.main(["--repo", str(tree), "--files", "calc.py", *args], run=run, valid=valid)


def red(files):
    return 1


red.baseline = lambda files: (1, "FAILED tests/test_calc.py::test_x\nE   assert 1 == 2")


def test_a_red_baseline_is_printed_and_fails_the_gate_with_exit_two(tree, capsys):
    assert start(tree, red, "--gate") == 2
    out = capsys.readouterr()
    assert "calc.py  [baseline red]" in out.out and "E   assert 1 == 2" in out.out
    assert "baseline red" in out.err


def test_a_red_baseline_only_warns_without_the_gate(tree, capsys):
    assert start(tree, red) == 0 and "baseline red" in capsys.readouterr().err


def test_a_budget_that_ran_out_before_every_file_was_tried_fails_the_gate(tree, capsys):
    assert start(tree, lambda f: 0, "--gate", "--budget", "-1", "--threshold", "0") == 1
    assert start(tree, lambda f: 0, "--budget", "-1", "--threshold", "0") == 0
