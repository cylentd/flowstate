"""Milestones: required lanes once, bounded mutation once, a marker only when all of it completed."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

import land_gate
import milestone
import mutate
import receipts

ONE_PASS = '<testsuite><testcase classname="t" name="a" time="0.1"/></testsuite>'
ONE_FAIL = '<testsuite><testcase classname="t" name="a"><failure message="AssertionError: no"/></testcase></testsuite>'
SUMMARY = {"killed": 9, "mutants": 10, "score": 90.0, "survived": 1, "sampled": 10, "generated": 40, "seed": "abc1234",
           "max_total": 60, "budget_hit": False, "planned": 10, "run": 10, "floor": 75,
           "files": [{"path": "a.py", "status": "ok", "survived": [{"line": 1, "op": "cmp", "old": "<", "new": "<="}]}]}
SCRIPTS = pathlib.Path(mutate.__file__).parent
HOLDS_A_MUTANT = """
sys.path.insert(0, {scripts!r})
import mutate, time
mutate.acquire({repo!r})
with mutate.in_place({target!r}, "MUTANT\\n"):
    time.sleep(60)
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("template")
    git(path, "init", "-q", "-b", "work")
    (path / "a.py").write_text("1\n", encoding="utf-8")
    (path / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "first")
    git(path, "tag", "start")
    return path


@pytest.fixture
def repo(template, tmp_path):
    return shutil.copytree(template, tmp_path / "repo")


def counter_script(repo, name, body):
    """A Python tool in repo's parent that counts its runs in `<name>-count`; returns (argv, count path)."""
    count = repo.parent / f"{repo.name}-{name}-count"
    tool = repo.parent / f"{repo.name}-{name}.py"
    tool.write_text(f"""import json, pathlib, sys
count = pathlib.Path(__file__).with_name({count.name!r})
count.write_text(str(int(count.read_text()) + 1) if count.exists() else "1")
{body}
""", encoding="utf-8")
    return [sys.executable, str(tool)], count


def lane(repo, xml=ONE_PASS, code=0):
    argv, count = counter_script(repo, "lane", f"pathlib.Path(sys.argv[1]).write_text({xml!r})\nraise SystemExit({code})")
    return {"argv": [*argv, "{junit}"]}, count


def mutation(repo, summary=None, code=0):
    body = f"print(json.dumps({summary or SUMMARY!r}))\nraise SystemExit({code})"
    return counter_script(repo, "mutate", body)


REUSE = {"tools": [[sys.executable, "--version"]], "deps": [[sys.executable, "--version"]]}


def configure(repo, lanes=None, mutate_argv=None, **block):
    lanes = lanes if lanes is not None else {"full": lane(repo)[0]}
    block = {"lanes": sorted(lanes), "reuse": REUSE, **block}
    if mutate_argv:
        block["mutate_argv"] = mutate_argv
    (repo / ".testing.json").write_text(json.dumps({"lanes": lanes, "milestone": block}), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "config")


def runs(count):
    path = pathlib.Path(count)
    return int(path.read_text()) if path.exists() else 0


def ok_setup(repo):
    argv, count = mutation(repo)
    configure(repo, mutate_argv=argv)
    return count


@pytest.fixture(scope="module")
def passed_milestone_template(template, tmp_path_factory):
    root = tmp_path_factory.mktemp("passed-milestone")
    repo = shutil.copytree(template, root / "repo")
    full, _ = lane(repo)
    mutate_argv, count = mutation(repo)
    # Both tools start in the repo. Sibling paths keep the copied tools and counters local to each case.
    full["argv"][1] = f"../{pathlib.Path(full['argv'][1]).name}"
    mutate_argv[1] = f"../{pathlib.Path(mutate_argv[1]).name}"
    configure(repo, lanes={"full": full}, mutate_argv=mutate_argv)
    milestone.run(repo, base="start")
    return repo, count


@pytest.fixture
def passed_milestone(passed_milestone_template, tmp_path):
    repo, count = passed_milestone_template
    shutil.copytree(repo.parent, tmp_path, dirs_exist_ok=True)
    return tmp_path / repo.name, tmp_path / count.name


def test_a_complete_milestone_records_a_marker(repo):
    ok_setup(repo)
    result = milestone.run(repo, base="start")
    assert result["status"] == "passed"
    assert milestone.latest(repo) == receipts.head(repo)


def test_first_milestone_needs_an_explicit_base(repo):
    ok_setup(repo)
    with pytest.raises(milestone.MilestoneError, match="first milestone needs --base"):
        milestone.run(repo)


def test_later_milestone_uses_the_latest_marker_as_base(passed_milestone):
    repo, _ = passed_milestone
    first = receipts.head(repo)
    (repo / "a.py").write_text("2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "next")
    result = milestone.run(repo)
    assert result["base"] == first


def test_a_marker_that_is_no_ancestor_is_not_a_base(repo):
    ok_setup(repo)
    git(repo, "checkout", "-qb", "side")
    (repo / "a.py").write_text("3\n", encoding="utf-8")
    git(repo, "commit", "-qam", "side")
    milestone.run(repo, base="start")
    git(repo, "checkout", "-q", "work")
    with pytest.raises(milestone.MilestoneError):
        milestone.run(repo)


def test_a_red_lane_records_no_marker_and_starts_no_mutation(repo):
    red, _ = lane(repo, ONE_FAIL, code=1)
    argv, count = mutation(repo)
    configure(repo, lanes={"full": red}, mutate_argv=argv)
    result = milestone.run(repo, base="start")
    assert result["status"] == "failed"
    assert milestone.latest(repo) is None
    assert runs(count) == 0
    assert result["mutation"]["reason"] == "not run: baseline lanes are not green"


def test_a_missing_required_lane_is_incomplete_with_no_marker(repo):
    argv, _ = mutation(repo)
    configure(repo, mutate_argv=argv)
    block = json.loads((repo / ".testing.json").read_text(encoding="utf-8"))
    block["milestone"]["lanes"].append("real-data")
    (repo / ".testing.json").write_text(json.dumps(block), encoding="utf-8")
    result = milestone.run(repo, base="start")
    assert result["status"] == "incomplete"
    assert milestone.latest(repo) is None


def test_no_declared_lanes_is_incomplete(repo):
    argv, _ = mutation(repo)
    configure(repo, lanes={}, mutate_argv=argv)
    assert milestone.run(repo, base="start")["status"] == "incomplete"


def test_mutation_below_the_floor_fails_with_no_marker(repo):
    argv, _ = mutation(repo, code=1)
    configure(repo, mutate_argv=argv)
    assert milestone.run(repo, base="start")["status"] == "failed"
    assert milestone.latest(repo) is None


def test_exhausted_mutation_budget_is_incomplete_never_a_pass(repo):
    argv, _ = mutation(repo, {**SUMMARY, "budget_hit": True}, code=1)
    configure(repo, mutate_argv=argv)
    result = milestone.run(repo, base="start")
    assert result["status"] == "incomplete"
    assert milestone.latest(repo) is None


def test_a_red_mutation_baseline_is_incomplete(repo):
    argv, _ = mutation(repo, code=2)
    configure(repo, mutate_argv=argv)
    assert milestone.run(repo, base="start")["status"] == "incomplete"


def test_a_missing_mutation_tool_is_incomplete(repo):
    configure(repo, mutate_argv=["no-such-mutator-xyz"])
    assert milestone.run(repo, base="start")["status"] == "incomplete"


def test_mutation_output_that_is_not_a_report_is_incomplete(repo):
    argv, _ = counter_script(repo, "mutate", "print('hello')")
    configure(repo, mutate_argv=argv)
    assert milestone.run(repo, base="start")["status"] == "incomplete"


def test_stated_mutation_skip_is_recorded_as_a_gap(repo):
    configure(repo, mutate_skip="no mutable language here")
    result = milestone.run(repo, base="start")
    assert result["status"] == "passed"
    assert result["mutation"]["status"] == "skipped"
    assert result["mutation"]["reason"] == "no mutable language here"


def test_mutation_receipt_names_scope_seed_and_survivors(passed_milestone):
    repo, _ = passed_milestone
    record = next(r for r in receipts.read_all(repo)[0] if r["kind"] == "mutation")
    assert (record["sampled"], record["eligible"], record["seed"], record["killed"]) == (10, 40, "abc1234", 9)
    assert record["survivors"] == [{"path": "a.py", "line": 1, "op": "cmp"}]
    assert record["base"] == git(repo, "rev-parse", "start").strip()
    assert record["head"] == receipts.head(repo)


def test_hard_cap_ends_mutation_and_restores_the_mutated_file(repo):
    """The mutator holds a mutated file when the deadline kills it; the file comes back from its lock."""
    target = repo / "a.py"
    argv, _ = counter_script(repo, "mutate", HOLDS_A_MUTANT.format(scripts=str(SCRIPTS), repo=str(repo), target=str(target)))
    configure(repo, mutate_argv=argv, mutate_hard_s=3, mutate_grace_s=0)
    result = milestone.run(repo, base="start")
    assert result["status"] == "incomplete"
    assert result["mutation"]["reason"].startswith("hard cap")
    assert target.read_text(encoding="utf-8") == "1\n"
    assert not pathlib.Path(mutate.lock_path(str(repo))).exists()


def test_rerun_on_identical_inputs_runs_nothing_expensive_twice(repo):
    plain, lane_count = lane(repo)
    argv, count = mutation(repo)
    configure(repo, lanes={"full": {**plain, "reuse": REUSE}}, mutate_argv=argv)
    milestone.run(repo, base="start")
    git(repo, "update-ref", "-d", milestone.ref_for(repo))
    milestone.run(repo, base="start")
    assert (runs(lane_count), runs(count)) == (1, 1)


def test_changed_input_invalidates_mutation_reuse(passed_milestone):
    repo, count = passed_milestone
    (repo / "a.py").write_text("2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "next")
    milestone.run(repo, base="start")
    assert runs(count) == 2


def test_no_reuse_block_means_mutation_runs_again(repo):
    argv, count = mutation(repo)
    configure(repo, mutate_argv=argv, reuse=None)
    milestone.run(repo, base="start")
    milestone.run(repo, base="start")
    assert runs(count) == 2


def land_mutate(repo, base="start"):
    return land_gate.main(["--repo", str(repo), "--base", base, "--only", "mutate"])


def test_unchanged_land_reuses_the_milestone_mutation(passed_milestone):
    repo, count = passed_milestone
    assert land_mutate(repo) == 0
    assert runs(count) == 1


def test_land_on_changed_inputs_does_not_reuse(passed_milestone):
    repo, count = passed_milestone
    (repo / "a.py").write_text("2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "next")
    assert land_mutate(repo) == 0
    assert runs(count) == 2


def test_land_scope_wider_than_the_milestone_does_not_reuse(repo):
    """A land base older than the milestone's base covers lines the milestone never sampled."""
    count = ok_setup(repo)
    git(repo, "tag", "later")
    (repo / "a.py").write_text("2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "next")
    milestone.run(repo, base="later")
    assert land_mutate(repo, base="start") == 0
    assert runs(count) == 2


def test_cli_exit_codes(repo):
    ok_setup(repo)
    assert milestone.main(["--repo", str(repo), "run"]) == milestone.EXIT_ERROR
    assert milestone.main(["--repo", str(repo), "run", "--base", "start"]) == 0
