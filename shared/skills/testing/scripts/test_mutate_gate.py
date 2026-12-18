"""Tests for the mutation gate: mutate.gate_check, which land_gate.py runs, and the floor/target config."""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import land_gate  # noqa: E402
import mutate  # noqa: E402
import mutate_select as sel  # noqa: E402

BASE_SRC = "a = 1\nb = 2\nc = 3\n"
NEW_SRC = "a = 1\nb = 20 + 1\nc = 3\n"


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    """No file held, no lock owned and no conflict recorded by an earlier test."""
    monkeypatch.setattr(mutate, "_HELD", {})
    monkeypatch.setattr(mutate, "_WRITTEN", {}, raising=False)
    monkeypatch.setattr(mutate, "_CONFLICTS", [], raising=False)
    monkeypatch.setattr(mutate, "_LOCK", None, raising=False)


def valid(path):
    return True


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def write(root, files):
    for rel, text in files.items():
        p = pathlib.Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


@pytest.fixture
def repo(tmp_path):
    """A feature branch off `base` that changed line 2 of calc.py."""
    r = tmp_path / "repo"
    nohooks = tmp_path / "nohooks"
    nohooks.mkdir()
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    for k, v in (("user.email", "t@example.com"), ("user.name", "t"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", str(nohooks))):
        git(r, "config", k, v)
    write(r, {"calc.py": BASE_SRC, "tests/test_calc.py": "import calc\n"})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    write(r, {"calc.py": NEW_SRC})
    git(r, "commit", "-qam", "edit line 2")
    return r


def survives_all(files):
    return 0


def kills_all(root):
    def run(files):
        return 1 if (root / "calc.py").read_text(encoding="utf-8") != NEW_SRC else 0
    return run


def gate(repo, config=None, run=survives_all):
    return mutate.gate_check(str(repo), "base", config or {}, run=run, valid=valid)


def test_changed_test_expands_only_its_mapped_source(repo):
    write(repo, {"calc.py": BASE_SRC, "other.py": BASE_SRC})
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "reset source and add unrelated source")
    git(repo, "branch", "test-base", "HEAD")
    write(repo, {"tests/test_calc.py": "import calc\n\ndef test_calc():\n    assert calc.a == 1\n"})
    config = {"mutate": {"c6": True, "tests_for": {"calc.py": ["tests/test_calc.py"], "other.py": []}}}
    _, lines = mutate.gate_check(str(repo), "test-base", config, run=survives_all, valid=valid)
    assert any(line.startswith("calc.py:1: CONST") for line in lines)
    assert not any(line.startswith("other.py") for line in lines)


@pytest.mark.parametrize("after_retry, killed", [(0, 0), (1, 1), (sel.TIMEOUT_CODE, 1)])
@pytest.mark.parametrize("selection", [
    ["tests/test_calc.py::test_calc"], ["tests/test_calc.py", "tests/test_other.py"], [],
])
def test_timeout_uses_the_isolated_retry_result(repo, selection, after_retry, killed):
    if not selection:
        git(repo, "mv", "tests/test_calc.py", "tests/test_other.py")
        write(repo, {"tests/test_other.py": "def test_other():\n    assert True\n"})
    results = iter([0, sel.TIMEOUT_CODE, after_retry])
    config = {"mutate": {"max_total": 1, "c6": True}}
    if selection:
        config["mutate"]["tests_for"] = {"calc.py": selection}

    def run(files):
        assert files == selection
        return next(results)

    _, lines = gate(repo, config, run=run)
    assert any(line.startswith(f"overall: {killed}/1 killed") for line in lines)
    assert list(results) == []


def test_legacy_timeout_counts_as_a_kill_without_a_retry(repo):
    results = iter([0, sel.TIMEOUT_CODE])
    _, lines = gate(repo, {"mutate": {"max_total": 1}}, run=lambda files: next(results))
    assert any(line.startswith("overall: 1/1 killed") for line in lines)
    assert list(results) == []


@pytest.mark.parametrize("c6, notice", [(False, []), (True, ["  per-test effectiveness unmeasured"])])
def test_whole_file_report_only_notes_unmeasured_tests_in_c6(repo, c6, notice):
    config = {"mutate": {"c6": True}} if c6 else {}
    seed = git(repo, "rev-parse", "--short=7", "HEAD").stdout.strip()
    assert gate(repo, config, run=kills_all(repo)) == (0, [
        "calc.py  [ok]  tests: tests/test_calc.py",
        "  mutants 3  killed 3  survived 0  score 100.0%",
        *notice,
        "overall: 3/3 killed = 100.0% (floor 75%, target 90%)",
        f"sample: 3 of 3 mutants, seed {seed}",
    ])


def test_explicit_test_scores_do_not_credit_the_other_test_with_a_kill(repo):
    killer = "tests/test_calc.py::test_kills"
    survivor = "tests/test_calc.py::test_survives"
    config = {"mutate": {"c6": True, "max_total": 1, "tests_for": {"calc.py": [killer, survivor]}}}

    def run(files):
        changed = (repo / "calc.py").read_text(encoding="utf-8") != NEW_SRC
        return int(changed and files == [killer])

    _, lines = gate(repo, config, run=run)
    assert any(f"{killer}: 1/1 killed" in line for line in lines)
    assert any(f"{survivor}: 0/1 killed" in line for line in lines)
    assert any(f"SURVIVES-MUTATION {survivor}" in line for line in lines)


# ---------------------------------------------------------------- gate_check


def test_a_zero_percent_score_fails_the_gate_and_names_the_floor_and_the_survivors(repo):
    code, lines = gate(repo)
    text = "\n".join(lines)
    assert code == 1
    assert "0.0%" in text and "floor 75%" in text and "target 90%" in text
    assert "calc.py:2: CONST 20 -> 21" in text


def test_a_fully_killed_run_passes_and_prints_the_target(repo):
    code, lines = gate(repo, run=kills_all(repo))
    text = "\n".join(lines)
    assert code == 0 and "100.0%" in text and "target 90%" in text
    assert "below target" not in text


def test_a_score_between_the_floor_and_the_target_passes_and_says_how_far_it_is_from_the_target(repo):
    def run(files):  # kills the arithmetic mutant only, so 1 of 3 live: a partial score
        return 1 if "b = 20 - 1" in (repo / "calc.py").read_text(encoding="utf-8") else 0
    code, lines = gate(repo, {"mutate": {"floor": 0}}, run=run)
    text = "\n".join(lines)
    assert code == 0 and "below target 90%" in text


def test_the_floor_in_the_config_is_what_the_gate_fails_on(repo):
    assert gate(repo, {"mutate": {"floor": 0}})[0] == 0
    code, lines = gate(repo, {"mutate": {"floor": 100}}, run=kills_all(repo))
    assert code == 0
    assert gate(repo, {"mutate": {"floor": 100}})[0] == 1


def test_a_branch_with_no_changed_source_lines_passes(repo):
    git(repo, "checkout", "-q", "base")
    git(repo, "checkout", "-q", "-b", "idle")
    code, lines = gate(repo)
    assert code == 0 and any("no changed source lines" in line for line in lines)


def test_a_red_baseline_is_an_error_not_a_pass(repo):
    code, lines = gate(repo, run=lambda files: 1)
    assert code == 2 and any("baseline red" in line for line in lines)


def test_a_budget_that_ran_out_fails_the_gate_even_with_a_floor_of_zero(repo):
    def slow(files):  # the baseline alone outlasts the 1 ms budget, so no mutant starts
        time.sleep(0.05)
        return 0
    code, lines = gate(repo, {"mutate": {"floor": 0, "budget_s": 0.001}}, run=slow)
    assert code == 1 and any("budget hit" in line for line in lines)
    assert gate(repo, {"mutate": {"floor": 0}})[0] == 0


def test_an_unknown_base_is_an_error(repo):
    code, lines = mutate.gate_check(str(repo), "nope/main", {}, run=survives_all, valid=valid)
    assert code == 2 and any("git" in line for line in lines)


def test_a_malformed_mutate_block_is_an_error_that_names_the_key(repo):
    code, lines = gate(repo, {"mutate": {"flor": 80}})
    assert code == 2 and any("flor" in line for line in lines)


def test_gate_check_prints_nothing_itself_and_leaves_no_lock_or_edit(repo, capsys):
    gate(repo)
    out = capsys.readouterr().out
    assert out == ""
    assert not (repo / ".git" / "mutate.lock").exists()
    assert (repo / "calc.py").read_text(encoding="utf-8") == NEW_SRC


def test_land_gate_resolves_the_mutate_check_to_gate_check():
    assert land_gate.resolve("mutate", "gate_check") is mutate.gate_check


def test_the_gate_runs_the_same_as_the_cli_with_gate(repo, capsys):
    code = mutate.main(["--repo", str(repo), "--base", "base", "--gate"], run=survives_all, valid=valid)
    assert code == gate(repo)[0] == 1


# ---------------------------------------------------------------- the count-bounded sample


def lines_of(n, first):
    return "".join(f"v{i} = {i + first} + {i + first + 1}\n" for i in range(n))


@pytest.fixture
def wide(tmp_path):
    """A branch that adds big.py (40 lines, ~120 mutants), mid.py (10 lines) and small.py (1 line)."""
    r = tmp_path / "wide"
    nohooks = tmp_path / "nohooks"
    nohooks.mkdir()
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    for k, v in (("user.email", "t@example.com"), ("user.name", "t"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", str(nohooks))):
        git(r, "config", k, v)
    write(r, {"README.md": "x\n", **{f"tests/test_{n}.py": f"import {n}\n" for n in ("big", "mid", "small")}})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    write(r, {"big.py": lines_of(40, 10), "mid.py": lines_of(10, 100), "small.py": lines_of(1, 500)})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "add")
    return r


def run_json(repo, *args, config=None):
    if config is not None:
        write(repo, {".testing.json": json.dumps({"mutate": config})})
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        mutate.main(["--repo", str(repo), "--base", "base", "--json", *args], run=survives_all, valid=valid)
    return json.loads(out.getvalue())


def tried(summary):
    return {r["path"]: sorted((s["line"], s["op"], s["new"]) for s in r["survived"]) for r in summary["files"]}


def test_the_default_run_samples_at_most_sixty_mutants(wide):
    s = run_json(wide, config={"max_mutants": 1000})
    assert s["mutants"] == 60 and s["generated"] > 60 and s["max_total"] == 60


def test_the_cap_is_max_total_from_the_config_and_the_flag_wins(wide):
    assert run_json(wide, config={"max_mutants": 1000, "max_total": 9})["mutants"] == 9
    assert run_json(wide, "--max-total", "4")["mutants"] == 4


def test_every_changed_file_gets_a_mutant_when_the_cap_allows(wide):
    s = run_json(wide, "--max-total", "3", config={"max_mutants": 1000})
    assert [r["mutants"] for r in s["files"]] == [1, 1, 1]


def test_a_small_file_is_not_starved_by_a_big_one(wide):
    s = run_json(wide, "--max-total", "20", config={"max_mutants": 1000})
    by = {r["path"]: r["mutants"] for r in s["files"]}
    small = run_json(wide, "--files", "small.py")["mutants"]
    assert by["small.py"] == small and by["mid.py"] >= 8 and by["big.py"] >= 8


def test_files_mode_uses_the_same_cap(wide):
    s = run_json(wide, "--files", "big.py", "mid.py", "--max-total", "5", config={"max_mutants": 1000})
    assert s["mutants"] == 5


def test_the_same_head_scores_the_same_mutants_and_another_head_other_ones(wide):
    a = run_json(wide, "--max-total", "20", config={"max_mutants": 1000})
    assert tried(run_json(wide, "--max-total", "20")) == tried(a)
    git(wide, "commit", "-q", "--allow-empty", "-m", "another head")
    assert tried(run_json(wide, "--max-total", "20")) != tried(a)


def test_the_seed_is_the_first_seven_characters_of_the_head_sha(wide):
    head = git(wide, "rev-parse", "HEAD").stdout.strip()
    assert run_json(wide)["seed"] == head[:7]


def test_the_report_says_how_many_were_sampled_of_how_many_were_generated(wide, capsys):
    mutate.main(["--repo", str(wide), "--base", "base", "--max-total", "6"], run=survives_all, valid=valid)
    out = capsys.readouterr().out
    head = git(wide, "rev-parse", "HEAD").stdout.strip()[:7]
    generated = run_json(wide)["generated"]
    assert f"6 of {generated} mutants, seed {head}" in out


def test_a_bad_max_total_flag_is_a_usage_error(wide, capsys):
    assert mutate.main(["--repo", str(wide), "--base", "base", "--max-total", "0"], run=survives_all,
                       valid=valid) == 2
    assert "max_total" in capsys.readouterr().err


def test_the_gate_check_applies_the_cap_too(wide):
    calls = []

    def run(files):
        calls.append(1)
        return 0
    code, lines = mutate.gate_check(str(wide), "base", {"mutate": {"max_total": 5, "floor": 0}}, run=run, valid=valid)
    assert len(calls) <= 5 + 3  # the mutants, plus one baseline run per file
    assert any("5 of " in line and "mutants, seed " in line for line in lines)


def test_a_mutate_block_with_a_bad_max_total_is_a_gate_error(wide):
    code, lines = gate(wide, {"mutate": {"max_total": 0}})
    assert code == 2 and any("max_total" in line for line in lines)


def test_the_budget_is_a_hang_guard_of_ten_minutes_by_default(tmp_path):
    assert sel.read_config(str(tmp_path))["mutate"]["budget_s"] == 600


# ---------------------------------------------------------------- floor, target and the threshold alias


def cfg_of(tmp_path, block):
    write(tmp_path, {".testing.json": json.dumps({"mutate": block})})
    return sel.read_config(str(tmp_path))["mutate"]


def test_the_defaults_are_floor_75_and_target_90(tmp_path):
    m = sel.read_config(str(tmp_path))["mutate"]
    assert (m["floor"], m["target"]) == (75, 90)


def test_floor_and_target_come_from_the_config(tmp_path):
    m = cfg_of(tmp_path, {"floor": 50, "target": 80})
    assert (m["floor"], m["target"]) == (50, 80)


def test_a_floor_above_the_default_target_lifts_the_target_with_it(tmp_path):
    m = cfg_of(tmp_path, {"floor": 95})
    assert (m["floor"], m["target"]) == (95, 95)


@pytest.mark.parametrize("block", [
    {"floor": 91, "target": 90}, {"floor": -1}, {"target": 101}, {"floor": 101}, {"target": -5},
    {"floor": "high"}, {"target": True}, {"floor": 100.5},
])
def test_a_bad_floor_or_target_is_a_config_error(tmp_path, block):
    with pytest.raises(ValueError, match="floor|target"):
        cfg_of(tmp_path, block)


def test_a_floor_equal_to_the_target_is_allowed(tmp_path):
    m = cfg_of(tmp_path, {"floor": 80, "target": 80})
    assert (m["floor"], m["target"]) == (80, 80)


def test_the_old_threshold_still_works_as_the_floor(tmp_path):
    m = cfg_of(tmp_path, {"threshold": 60})
    assert m["floor"] == 60


def test_the_floor_wins_when_the_threshold_is_also_set(tmp_path):
    m = cfg_of(tmp_path, {"threshold": 60, "floor": 80})
    assert m["floor"] == 80


def test_the_threshold_alone_drives_the_gate(repo):
    assert gate(repo, {"mutate": {"threshold": 0}})[0] == 0
    assert gate(repo, {"mutate": {"threshold": 100}})[0] == 1


def test_the_floor_flag_and_the_threshold_flag_override_the_config(repo, capsys):
    def go(*args):
        return mutate.main(["--repo", str(repo), "--base", "base", "--gate", *args], run=survives_all, valid=valid)
    assert go("--floor", "0") == 0
    assert go("--threshold", "0") == 0
    assert go("--floor", "100", "--threshold", "0") == 1  # --floor wins
    assert go() == 1


def test_the_target_flag_changes_the_target_line(repo, capsys):
    mutate.main(["--repo", str(repo), "--base", "base", "--target", "99"], run=survives_all, valid=valid)
    assert "target 99%" in capsys.readouterr().out
