"""Tests for mutate_select.py: config, which files and lines, which tests, the test command."""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mutate_select as sel  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def write(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    """`base` holds app.py (4 lines) and a README; the branch `feature` is checked out."""
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "commit.gpgsign", "false")
    (tmp_path / "nohooks").mkdir()
    git(r, "config", "core.hooksPath", str(tmp_path / "nohooks"))
    write(r, {"app.py": "a = 1\nb = 2\nc = 3\nd = 4\n", "README.md": "hi\n"})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


def cfg_of(root, data=None):
    if data is not None:
        (root / ".testing.json").write_text(json.dumps(data), encoding="utf-8")
    return sel.read_config(str(root))


# ---------------------------------------------------------------- config


def test_defaults_when_there_is_no_config_file(tmp_path):
    m = cfg_of(tmp_path)["mutate"]
    assert (m["floor"], m["target"], m["timeout_s"], m["max_mutants"], m["budget_s"]) == (75, 90, 120, 30, 600)
    assert m["max_total"] == 60
    assert m["test_command"] == {"py": "python -m pytest -x -q -p no:randomly {tests}", "js": "node --test {tests}"}
    assert m["include"] is None and m["tests_for"] is None and m["select_command"] is None


def test_the_mutate_block_overrides_only_the_keys_it_gives(tmp_path):
    m = cfg_of(tmp_path, {"mutate": {"threshold": 80, "max_mutants": 5,
                                     "test_command": {"py": "python -m pytest -q {tests}"}}})["mutate"]
    assert (m["threshold"], m["max_mutants"], m["timeout_s"]) == (80, 5, 120)
    assert m["test_command"] == {"py": "python -m pytest -q {tests}", "js": "node --test {tests}"}


def test_the_default_python_command_runs_under_pytest_without_the_randomly_plugin(tmp_path):
    """`-p no:randomly` must be harmless when pytest-randomly is not installed (it is not on this machine)."""
    write(tmp_path, {"test_ok.py": "def test_ok():\n    assert 1 + 1 == 2\n"})
    run = sel.make_runner(cfg_of(tmp_path)["mutate"], "py", tmp_path)
    assert run(["test_ok.py"]) == 0


def test_the_source_tests_and_ignore_globs_still_come_from_the_shared_config(tmp_path):
    g = cfg_of(tmp_path, {"source": ["lib/**"], "mutate": {}})["globs"]
    assert g["source"] == ["lib/**"] and "**/tests/**" in g["tests"]


@pytest.mark.parametrize("block", [
    {"threshold": "high"}, {"include": "lib/**"}, {"test_command": ["pytest"]}, {"timeout_s": 0},
    {"max_mutants": -1}, {"tests_for": ["a"]}, "not an object", {"threshold": 101}, {"threshold": 100.5},
])
def test_a_malformed_mutate_block_is_a_usage_error(tmp_path, block):
    with pytest.raises(ValueError):
        cfg_of(tmp_path, {"mutate": block})


@pytest.mark.parametrize("value", [0, -1, 1.5, "60", True, None])
def test_max_total_must_be_a_positive_integer(tmp_path, value):
    with pytest.raises(ValueError, match="max_total"):
        cfg_of(tmp_path, {"mutate": {"max_total": value}})


def test_max_total_comes_from_the_config(tmp_path):
    assert cfg_of(tmp_path, {"mutate": {"max_total": 7}})["mutate"]["max_total"] == 7


# ---------------------------------------------------------------- the count-bounded sample


def pool(**sizes):
    return {rel: [{"line": i, "op": "const", "old": "1", "new": "2", "start": i, "end": i + 1} for i in range(n)]
            for rel, n in sizes.items()}


def count(chosen):
    return sum(len(v) for v in chosen.values())


def test_the_sample_never_exceeds_the_cap():
    assert count(sel.sample_total(pool(a=50, b=40, c=30), 60, "abc")) == 60
    assert count(sel.sample_total(pool(a=50, b=40, c=30), 7, "abc")) == 7


def test_everything_is_kept_when_the_pool_fits_under_the_cap():
    got = sel.sample_total(pool(a=5, b=3), 60, "abc")
    assert got == pool(a=5, b=3)


def test_every_file_with_mutants_gets_one_when_the_cap_allows():
    got = sel.sample_total(pool(big=500, small=2, mid=40), 3, "abc")
    assert {k: len(v) for k, v in got.items()} == {"big": 1, "small": 1, "mid": 1}


def test_a_big_file_cannot_starve_a_small_one():
    got = sel.sample_total(pool(big=500, small=10), 20, "abc")
    assert len(got["small"]) == 10 and len(got["big"]) == 10


def test_a_file_with_no_mutants_stays_empty_and_the_rest_share_the_cap():
    got = sel.sample_total(pool(a=0, b=30), 5, "abc")
    assert (len(got["a"]), len(got["b"])) == (0, 5)


def test_the_chosen_mutants_keep_their_line_order():
    got = sel.sample_total(pool(a=50), 10, "abc")["a"]
    assert [m["line"] for m in got] == sorted(m["line"] for m in got)


def test_the_same_seed_gives_the_same_sample_and_another_seed_another():
    a = sel.sample_total(pool(a=80, b=80), 20, "1234567")
    assert sel.sample_total(pool(a=80, b=80), 20, "1234567") == a
    assert sel.sample_total(pool(a=80, b=80), 20, "89abcde") != a


def test_with_more_files_than_the_cap_the_files_late_in_the_alphabet_still_get_picked():
    """A diff of 100 one-mutant files must not always score the first 60 by name: the rest would never be mutated."""
    many = pool(**{f"f{i:03d}": 1 for i in range(100)})
    picked = {rel for rel, muts in sel.sample_total(many, 60, "abc1234").items() if muts}
    assert len(picked) == 60
    assert picked != {f"f{i:03d}" for i in range(60)}


def test_a_file_s_picks_do_not_depend_on_which_other_files_changed_order_of_input():
    one = sel.sample_total({"a": pool(a=80)["a"], "b": pool(b=80)["b"]}, 20, "s")
    two = sel.sample_total({"b": pool(b=80)["b"], "a": pool(a=80)["a"]}, 20, "s")
    assert one == two


def test_a_threshold_of_exactly_100_is_allowed(tmp_path):
    assert cfg_of(tmp_path, {"mutate": {"threshold": 100}})["mutate"]["threshold"] == 100


def test_an_unknown_mutate_key_is_a_usage_error_that_names_it(tmp_path):
    with pytest.raises(ValueError, match="thresold"):  # a typo must not silently fall back to the default
        cfg_of(tmp_path, {"mutate": {"thresold": 90}})


def test_the_config_file_is_read_through_the_one_shared_read_json(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(sel.gate, "read_json", lambda root: seen.append(str(root)) or {"mutate": {"threshold": 7}})
    assert sel.read_config(str(tmp_path))["mutate"]["threshold"] == 7 and seen == [str(tmp_path)]


def test_read_json_gives_an_empty_object_for_no_file_and_raises_for_bad_json(tmp_path):
    assert sel.gate.read_json(str(tmp_path)) == {} and sel.gate.read_json(None) == {}
    (tmp_path / ".testing.json").write_text('{"tests": ["t/**"]}', encoding="utf-8")
    assert sel.gate.read_json(str(tmp_path)) == {"tests": ["t/**"]}
    (tmp_path / ".testing.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.testing\.json"):
        sel.gate.read_json(str(tmp_path))


def test_land_gate_loads_its_globs_through_read_json(tmp_path, monkeypatch):
    monkeypatch.setattr(sel.gate, "read_json", lambda root: {"source": ["lib/**"]})
    assert sel.gate.load_config(str(tmp_path))["source"] == ["lib/**"]


def test_invalid_json_is_a_usage_error(tmp_path):
    (tmp_path / ".testing.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(ValueError):
        sel.read_config(str(tmp_path))


# ---------------------------------------------------------------- eligibility


def test_source_files_in_a_supported_language_are_eligible(tmp_path):
    c = cfg_of(tmp_path)
    assert all(sel.eligible(p, c) for p in ("a.py", "pkg/b.js", "x/y.mjs", "z.ts"))
    assert not any(sel.eligible(p, c) for p in ("A.java", "run.sh", "README.md", "tests/test_a.py", "a.test.js",
                                                "dist/a.js", "static/a.min.js", "conftest.py"))


def test_include_globs_narrow_what_may_be_mutated(tmp_path):
    c = cfg_of(tmp_path, {"mutate": {"include": ["lib/**"]}})
    assert sel.eligible("lib/a.py", c) and not sel.eligible("other/a.py", c)
    assert not sel.eligible("lib/test_a.py", c)


def test_a_negated_include_glob_carves_files_out_of_what_may_be_mutated(tmp_path):
    c = cfg_of(tmp_path, {"mutate": {"include": ["lib/**", "!lib/gen/**"]}})
    assert sel.eligible("lib/a.py", c)
    assert not sel.eligible("lib/gen/a.py", c)


# ---------------------------------------------------------------- changed files and lines


def test_changed_lines_are_the_committed_and_the_uncommitted_ones(repo):
    write(repo, {"app.py": "a = 1\nb = 20\nc = 3\nd = 4\n"})
    git(repo, "commit", "-qam", "edit line 2")
    assert sel.changed_lines("base", "app.py", repo) == {2}
    write(repo, {"app.py": "a = 1\nb = 20\nc = 3\nd = 40\n"})
    assert sel.changed_lines("base", "app.py", repo) == {2, 4}


def test_a_pure_deletion_marks_no_line_changed(repo):
    write(repo, {"app.py": "a = 1\nb = 2\nc = 3\n"})
    assert sel.changed_lines("base", "app.py", repo) == set()


def test_an_untracked_file_has_every_line_changed(repo):
    write(repo, {"new.py": "x = 1\n"})
    assert sel.changed_lines("base", "new.py", repo) is None


def test_changed_files_keep_eligible_source_only_and_include_untracked(repo):
    write(repo, {"app.py": "a = 2\n", "README.md": "changed\n", "new.js": "z = 1;\n",
                 "tests/test_app.py": "def test_a():\n    assert 1\n", "notes.txt": "n\n"})
    c = cfg_of(repo)
    assert sel.changed_files("base", repo, c) == ["app.py", "new.js"]


def test_a_deleted_file_is_not_listed(repo):
    (repo / "app.py").unlink()
    assert sel.changed_files("base", repo, cfg_of(repo)) == []


def test_an_unknown_base_ref_raises_a_git_error(repo):
    with pytest.raises(sel.gate.GitError):
        sel.changed_files("nope/main", repo, cfg_of(repo))


# ---------------------------------------------------------------- which tests


def test_tests_naming_the_module_stem_are_selected(tmp_path):
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "tests/test_msrp.py": "from pkg import msrp\n",
                     "tests/test_other.py": "import other\n", "tests/test_js.js": "msrp\n"})
    assert sel.tests_for("pkg/msrp.py", tmp_path, cfg_of(tmp_path)) == (["tests/test_msrp.py"], False)


def test_a_stem_match_is_a_whole_word(tmp_path):
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "tests/test_a.py": "import msrp_extra\n",
                     "tests/test_b.py": "import msrp\n"})
    assert sel.tests_for("pkg/msrp.py", tmp_path, cfg_of(tmp_path))[0] == ["tests/test_b.py"]


def test_with_no_test_naming_the_stem_the_whole_language_suite_runs(tmp_path):
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "tests/test_other.py": "import other\n"})
    assert sel.tests_for("pkg/msrp.py", tmp_path, cfg_of(tmp_path)) == ([], True)


def test_a_js_module_is_covered_by_js_tests_only(tmp_path):
    write(tmp_path, {"src/calc.js": "x = 1;\n", "test/calc.test.js": "import './calc.js'\n",
                     "tests/test_calc.py": "# calc\n"})
    assert sel.tests_for("src/calc.js", tmp_path, cfg_of(tmp_path)) == (["test/calc.test.js"], False)


def test_no_test_file_of_the_language_means_untested(tmp_path):
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "test/a.test.js": "other\n"})
    assert sel.tests_for("pkg/msrp.py", tmp_path, cfg_of(tmp_path)) == ([], False)


def test_a_js_source_named_only_by_a_python_test_is_covered_by_that_test(tmp_path):
    write(tmp_path, {"src/shapes.js": "x = 1;\n", "tests/test_shapes.py": "# runs shapes.js through node\n",
                     "tests/test_other.py": "import other\n"})
    assert sel.tests_for("src/shapes.js", tmp_path, cfg_of(tmp_path)) == (["tests/test_shapes.py"], False)


def test_a_helper_that_is_not_named_like_a_test_is_never_selected(tmp_path):
    write(tmp_path, {"src/shapes.js": "x = 1;\n", "tests/shapes_harness.js": "require('../src/shapes')\n",
                     "tests/helpers.py": "# shapes\n", "tests/shapes.spec.js": "shapes\n"})
    assert sel.tests_for("src/shapes.js", tmp_path, cfg_of(tmp_path)) == (["tests/shapes.spec.js"], False)


def test_a_source_that_no_test_names_runs_its_languages_whole_suite(tmp_path):
    write(tmp_path, {"src/shapes.js": "x = 1;\n", "tests/other.spec.js": "other\n"})
    assert sel.tests_for("src/shapes.js", tmp_path, cfg_of(tmp_path)) == ([], True)


@pytest.mark.parametrize("test_file", ["tests/test_shapes.py", "tests/shapes_test.py", "tests/shapes.test.mjs",
                                       "tests/shapes.spec.js"])
def test_a_test_named_after_the_module_is_selected_even_when_its_text_never_says_the_stem(tmp_path, test_file):
    # demo-site's test_shapes.py drives shapes.js only through "shapes_harness.js", which the
    # whole-word search does not match; its file name is the convention that says what it tests.
    write(tmp_path, {"src/shapes.js": "x = 1;\n", test_file: "run('shapes_harness.js')\n",
                     "tests/test_other.py": "import other\n"})
    assert sel.tests_for("src/shapes.js", tmp_path, cfg_of(tmp_path)) == ([test_file], False)


@pytest.mark.parametrize("name", ["test_a.py", "a_test.py", "a.test.js", "a.spec.ts", "a.test.mjs"])
def test_names_that_are_test_files(name, tmp_path):
    write(tmp_path, {"m.py": "x = 1\n", "tests/" + name: "m\n"})
    assert sel.tests_for("m.py", tmp_path, cfg_of(tmp_path))[0] == ["tests/" + name]


def test_when_both_languages_name_the_stem_the_sources_own_language_wins(tmp_path):
    write(tmp_path, {"src/shapes.js": "x = 1;\n", "tests/test_shapes.py": "shapes\n", "tests/shapes.test.js": "shapes\n"})
    assert sel.tests_for("src/shapes.js", tmp_path, cfg_of(tmp_path)) == (["tests/shapes.test.js"], False)


def test_the_runner_language_is_the_selected_tests_language_else_the_sources():
    assert sel.runner_lang("src/shapes.js", ["tests/test_shapes.py"]) == "py"
    assert sel.runner_lang("pkg/m.py", ["tests/m.test.js"]) == "js"
    assert sel.runner_lang("pkg/m.py", []) == "py"
    assert sel.runner_lang("src/a.js", ["tests/notes.txt"]) == "js"


def test_the_tests_for_key_names_the_tests_per_source_glob(tmp_path):
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "tests/test_msrp.py": "import msrp\n",
                     "tests/test_slow.py": "x\n"})
    c = cfg_of(tmp_path, {"mutate": {"tests_for": {"pkg/**": ["tests/test_slow.py"]}}})
    assert sel.tests_for("pkg/msrp.py", tmp_path, c) == (["tests/test_slow.py"], False)


def test_a_select_command_picks_the_tests_one_file_per_line(tmp_path):
    # blank lines are skipped and a Windows path comes back with forward slashes
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "tests/test_msrp.py": "import msrp\n",
                     "pick.py": "import sys\nprint('tests/test_' + sys.argv[1].split('/')[-1])\nprint()\n"
                                "print('tests' + chr(92) + 'b.py  ')\n"})
    c = cfg_of(tmp_path, {"mutate": {"select_command": "python pick.py {path}"}})
    assert sel.tests_for("pkg/msrp.py", tmp_path, c) == (["tests/test_msrp.py", "tests/b.py"], False)


def test_a_select_command_that_prints_nothing_leaves_the_file_untested(tmp_path):
    write(tmp_path, {"pkg/msrp.py": "x = 1\n", "tests/test_msrp.py": "import msrp\n"})
    c = cfg_of(tmp_path, {"mutate": {"select_command": "python -c \"pass\" {path}"}})
    assert sel.tests_for("pkg/msrp.py", tmp_path, c) == ([], False)


def test_a_select_command_runs_in_the_repo_root(tmp_path):
    write(tmp_path, {"tools/pick.py": "import os\nprint(os.path.basename(os.getcwd()))\n"})
    c = cfg_of(tmp_path, {"mutate": {"select_command": "python tools/pick.py {path}"}})
    assert sel.tests_for("a.py", tmp_path, c) == ([tmp_path.name], False)


def test_a_failing_select_command_is_an_error_naming_the_file_and_its_output(tmp_path):
    cmd = "python -c \"import sys; print('no map', file=sys.stderr); sys.exit(4)\" {path}"
    c = cfg_of(tmp_path, {"mutate": {"select_command": cmd}})
    with pytest.raises(sel.SelectError, match=r"pkg/msrp\.py.*exit 4.*no map"):
        sel.tests_for("pkg/msrp.py", tmp_path, c)


def test_a_missing_select_tool_is_an_error(tmp_path):
    c = cfg_of(tmp_path, {"mutate": {"select_command": "no-such-tool-xyz {path}"}})
    with pytest.raises(sel.SelectError, match="no-such-tool-xyz"):
        sel.tests_for("a.py", tmp_path, c)


def test_the_tests_for_map_wins_over_the_select_command(tmp_path):
    c = cfg_of(tmp_path, {"mutate": {"select_command": "no-such-tool-xyz {path}",
                                     "tests_for": {"pkg/**": ["tests/test_slow.py"]}}})
    assert sel.tests_for("pkg/msrp.py", tmp_path, c) == (["tests/test_slow.py"], False)


@pytest.mark.parametrize("cmd", ["", ["python", "pick.py"], "python pick.py"])
def test_a_select_command_must_be_a_string_naming_the_path(tmp_path, cmd):
    with pytest.raises(ValueError, match="select_command"):
        cfg_of(tmp_path, {"mutate": {"select_command": cmd}})


def test_untracked_test_files_and_ignored_dirs(repo):
    write(repo, {"tests/test_app.py": "import app\n", "node_modules/x/app.test.js": "app\n", ".gitignore": "node_modules/\n"})
    assert sel.tests_for("app.py", repo, cfg_of(repo)) == (["tests/test_app.py"], False)


# ---------------------------------------------------------------- the test command


def test_the_command_replaces_python_with_this_interpreter_and_expands_tests():
    cmd = sel.build_command("python -m pytest -x -q {tests}", ["a.py", "b.py"])
    assert cmd == [sys.executable, "-m", "pytest", "-x", "-q", "a.py", "b.py"]
    assert sel.build_command("node --test {tests}", []) == ["node", "--test"]


def test_the_runner_returns_the_exit_code_of_the_command(tmp_path):
    ok = sel.make_runner({"test_command": {"py": 'python -c "import sys; sys.exit(0)" {tests}'}, "timeout_s": 30},
                         "py", tmp_path)
    bad = sel.make_runner({"test_command": {"py": 'python -c "import sys; sys.exit(3)" {tests}'}, "timeout_s": 30},
                          "py", tmp_path)
    assert (ok([]), bad([])) == (0, 3)


def test_a_hung_command_counts_as_a_killed_mutant(tmp_path):
    run = sel.make_runner({"test_command": {"py": 'python -c "while True: pass"'}, "timeout_s": 0.5}, "py", tmp_path)
    assert run([]) == sel.TIMEOUT_CODE


def test_a_missing_command_exits_127(tmp_path):
    run = sel.make_runner({"test_command": {"py": "no-such-tool-xyz {tests}"}, "timeout_s": 5}, "py", tmp_path)
    assert run([]) == 127


def test_a_mutant_run_captures_nothing(tmp_path, monkeypatch):
    seen = []
    real = subprocess.run
    monkeypatch.setattr(sel.subprocess, "run", lambda *a, **kw: seen.append(kw) or real(*a, **kw))
    run = sel.make_runner({"test_command": {"py": 'python -c "print(1)" {tests}'}, "timeout_s": 30}, "py", tmp_path)
    assert run([]) == 0
    assert seen[0]["stdout"] == subprocess.DEVNULL and seen[0]["stderr"] == subprocess.DEVNULL
    assert not seen[0].get("capture_output")


def test_the_baseline_run_keeps_the_output_so_a_red_one_can_say_why(tmp_path):
    cmd = 'python -c "import sys; print(\'one\'); print(\'boom\', file=sys.stderr); sys.exit(1)" {tests}'
    run = sel.make_runner({"test_command": {"py": cmd}, "timeout_s": 30}, "py", tmp_path)
    code, out = run.baseline([])
    assert code == 1 and "one" in out and "boom" in out


def test_the_baseline_output_is_cut_to_its_last_20_lines(tmp_path):
    cmd = 'python -c "print(chr(10).join(str(n) for n in range(100)))" {tests}'
    run = sel.make_runner({"test_command": {"py": cmd}, "timeout_s": 30}, "py", tmp_path)
    out = run.baseline([])[1].splitlines()
    assert out[0] == "80" and out[-1] == "99" and len(out) == 20


# ---------------------------------------------------------------- validity


def test_python_validity_is_a_compile_check(tmp_path):
    write(tmp_path, {"ok.py": "x = 1\n", "bad.py": "x = = 1\n"})
    assert sel.parses(str(tmp_path / "ok.py")) and not sel.parses(str(tmp_path / "bad.py"))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_js_validity_is_node_check(tmp_path):
    write(tmp_path, {"ok.js": "const x = 1;\n", "bad.js": "const x = = 1;\n"})
    assert sel.parses(str(tmp_path / "ok.js")) and not sel.parses(str(tmp_path / "bad.js"))
