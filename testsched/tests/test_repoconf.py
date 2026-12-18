"""Tests for testsched's repo contract (SPEC 11). Run: python -m pytest testsched/tests/test_repoconf.py"""
import copy
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from testsched import repoconf  # noqa: E402

EXAMPLES = os.path.join(ROOT, "examples")
TW = os.path.join(EXAMPLES, "worker-app.testsched.json")
FFJ = os.path.join(EXAMPLES, "sample-api.testsched.json")

KEYS = ["test", "test_full", "branch_checks", "quiet", "dirty_ok", "pre_build", "build",
        "after_land", "record", "env", "never_cache", "declared"]

# Paths named by the done-condition.
GAME = "games/2026_02_LV_LAC.json"


def minimal():
    return {"test": ["python", "-m", "pytest"], "test_full": ["python", "-m", "pytest"],
            "branch_checks": [], "quiet": ["*.md"], "dirty_ok": [], "pre_build": None,
            "build": None, "after_land": None, "record": None, "env": [],
            "never_cache": [], "declared": {}}


def write(tmp_path, data):
    p = tmp_path / ".testsched.json"
    p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return str(p)


def conf_error(tmp_path, data):
    with pytest.raises(repoconf.ConfigError) as exc:
        repoconf.load(write(tmp_path, data))
    return exc.value


# ---- both examples load ----

@pytest.mark.parametrize("path", [TW, FFJ], ids=["worker-app", "sample-api"])
def test_example_loads_with_every_key(path):
    conf = repoconf.load(path)
    assert conf.test.argv and conf.test_full.argv


def test_load_takes_a_repo_dir_and_reads_its_dotfile(tmp_path):
    write(tmp_path, minimal())
    assert repoconf.load(str(tmp_path)).test.argv == ("python", "-m", "pytest")


def test_worker_app_commands_match_spec_11():
    conf = repoconf.load(TW)
    assert conf.test.render(base="origin/main") == [
        "python", "scripts/run_tests.py", "--base", "origin/main", "--committed"]
    assert conf.test_full.render(base="origin/main")[-1] == "--full"
    assert conf.after_land.render(sha="abc1234")[-2:] == ["--sha", "abc1234"]
    assert conf.after_land.detached is True
    assert conf.build.argv == ("python", "design/build.py")


def test_sample_api_runs_plain_pytest_and_syncs_after_land():
    conf = repoconf.load(FFJ)
    assert conf.test.argv == ("python", "-m", "pytest")
    assert conf.after_land.argv[-1] == "scripts/sync-main.py"
    assert conf.after_land.detached is False
    assert conf.build is None and conf.pre_build is None and conf.record is None


def test_sample_api_runs_the_land_gate_as_its_one_branch_check():
    (check,) = repoconf.load(FFJ).branch_checks
    assert check.argv[1] == "{testing_scripts}/land_gate.py"


def test_a_branch_check_cannot_be_conditional(tmp_path):
    data = minimal()
    data["branch_checks"] = [{"argv": ["python", "x.py"], "if_exists": ".testing.json"}]
    err = conf_error(tmp_path, data)
    assert err.key == "branch_checks"
    assert "unknown ['if_exists']" in str(err)


# ---- the file is shape-checked: each failure names its key ----

@pytest.mark.parametrize("key", KEYS)
def test_a_missing_key_fails_naming_it(tmp_path, key):
    data = minimal()
    del data[key]
    err = conf_error(tmp_path, data)
    assert err.key == key
    assert str(err).startswith(f"{key}:")


def test_a_misspelt_key_fails_naming_it(tmp_path):
    data = minimal()
    data["quite"] = data.pop("quiet")
    err = conf_error(tmp_path, data)
    assert err.key == "quite"
    assert "unknown key" in str(err)


@pytest.mark.parametrize("key", ["test", "test_full", "pre_build", "build", "record"])
def test_a_shell_string_command_fails_naming_the_key(tmp_path, key):
    data = minimal()
    data[key] = "python -m pytest"
    err = conf_error(tmp_path, data)
    assert err.key == key
    assert "argv list" in str(err)


def test_a_shell_string_inside_branch_checks_fails_naming_the_key(tmp_path):
    data = minimal()
    data["branch_checks"] = [["python", "a.py"], "land_gate.py --base {base}"]
    err = conf_error(tmp_path, data)
    assert err.key == "branch_checks"


def test_a_shell_string_as_after_land_argv_fails(tmp_path):
    data = minimal()
    data["after_land"] = {"argv": "python postland.py", "detached": True}
    assert conf_error(tmp_path, data).key == "after_land"


@pytest.mark.parametrize("key", ["test", "build", "record", "after_land"])
def test_an_unknown_placeholder_fails_naming_the_key_and_placeholder(tmp_path, key):
    data = minimal()
    data[key] = ["python", "x.py", "{branch}"]
    err = conf_error(tmp_path, data)
    assert err.key == key
    assert "{branch}" in str(err)


def test_an_unknown_placeholder_in_branch_checks_fails(tmp_path):
    data = minimal()
    data["branch_checks"] = [["python", "{nope}"]]
    assert conf_error(tmp_path, data).key == "branch_checks"


def test_known_placeholders_pass_and_render(tmp_path):
    data = minimal()
    data["test"] = ["run", "--base", "{base}", "--sha", "{sha}", "{testing_scripts}/x.py"]
    conf = repoconf.load(write(tmp_path, data))
    out = conf.test.render(base="origin/main", sha="abc", testing_scripts="/s")
    assert out == ["run", "--base", "origin/main", "--sha", "abc", "/s/x.py"]


def test_rendering_a_placeholder_with_no_value_raises(tmp_path):
    conf = repoconf.load(write(tmp_path, dict(minimal(), test=["run", "{base}"])))
    with pytest.raises(repoconf.ConfigError, match="base"):
        conf.test.render()


@pytest.mark.parametrize("key,bad", [
    ("test", []), ("test", ["python", 3]), ("quiet", "*.md"), ("quiet", [1]),
    ("env", "PATH"), ("never_cache", [None]), ("declared", ["a"]),
    ("declared", {"tests/x*": "data"}), ("branch_checks", "a.py"), ("dirty_ok", {"a": 1}),
    ("after_land", {"argv": ["a"], "detached": "yes"}),
])
def test_wrong_shapes_fail_naming_the_key(tmp_path, key, bad):
    data = minimal()
    data[key] = bad
    assert conf_error(tmp_path, data).key == key


def test_bad_json_fails_with_the_file_named(tmp_path):
    err = conf_error(tmp_path, "{not json")
    assert ".testsched.json" in str(err)


def test_digest_changes_with_the_file(tmp_path):
    a = repoconf.load(write(tmp_path, minimal())).digest
    data = copy.deepcopy(minimal())
    data["env"] = ["TZ"]
    b = repoconf.load(write(tmp_path, data)).digest
    assert a != b and len(a) == 64


# ---- quiet and dirty_ok reproduce both land.ps1 rules ----

@pytest.mark.parametrize("path,quiet", [
    (GAME, False), ("tests/x.py", True), ("README.md", True),
    ("design/src/js/a.js", False), ("data/x.json", False),
    ("docs/deep/notes.md", True), (".testing-backlog.json", True),
])
@pytest.mark.parametrize("example", [TW, FFJ], ids=["worker-app", "sample-api"])
def test_quiet_matches_land_ps1(example, path, quiet):
    expected = quiet and not (example == FFJ and path == ".testing-backlog.json")
    assert repoconf.load(example).is_quiet(path) is expected


def test_all_quiet_needs_every_path_quiet():
    conf = repoconf.load(TW)
    assert conf.all_quiet(["README.md", "tests/x.py"]) is True
    assert conf.all_quiet(["README.md", "design/src/js/a.js"]) is False


def test_a_diff_with_no_paths_is_not_all_quiet():
    assert repoconf.load(TW).all_quiet([]) is False


def test_python_lander_requires_consent_even_under_permissive_globs():
    docs = {"paths": ["*"], "branch_checks": [["check"]]}
    conf = repoconf.parse(dict(minimal(), quiet=["*"], docs_only=docs))

    assert (conf.is_quiet("scripts/land.py"), conf.is_docs_only(["scripts/land.py"])) == (False, False)


@pytest.mark.parametrize("line", [
    f" M {GAME}", f"?? {GAME}", "?? games/2026_03_X_Y.json", " M index.html",
    " M design/index.html", " M build.json", " M tests/.frozen.json", "?? heads/lg/x.webp",
    " M avatars/a.png", " M trade_offers.json", " M preview_archive.json",
])
def test_worker_app_ignores_build_output_in_any_state(line):
    assert repoconf.load(TW).dirty_ok(line) is True


@pytest.mark.parametrize("line", [
    " M design/src/js/a.js", "?? data/x.json", " M tests/x.py", "?? README.md",
    " M games.py", " M gamesx/a.json", " M index.html.bak",
])
def test_worker_app_blocks_everything_else(line):
    assert repoconf.load(TW).dirty_ok(line) is False


def test_sample_api_ignores_untracked_data_only():
    conf = repoconf.load(FFJ)
    assert conf.dirty_ok("?? data/x.json") is True
    assert conf.dirty_ok("?? data/sub/y.json") is True


@pytest.mark.parametrize("line", [
    " M data/x.json", "M  data/x.json", "?? tests/x.py", "?? README.md",
    f"?? {GAME}", " M design/src/js/a.js",
])
def test_sample_api_blocks_tracked_data_and_everything_else(line):
    assert repoconf.load(FFJ).dirty_ok(line) is False


def test_unfinished_lists_only_the_lines_that_block():
    lines = [f" M {GAME}", " M tests/x.py", "?? design/src/js/a.js", "", " M index.html"]
    assert repoconf.load(TW).unfinished(lines) == [" M tests/x.py", "?? design/src/js/a.js"]


# ---- a branch tests with its own tree's config ----

def two_trees(tmp_path):
    main, wt = tmp_path / "main", tmp_path / "wt"
    main.mkdir()
    wt.mkdir()
    write(main, minimal())
    return str(main), str(wt)


def test_load_tree_prefers_the_branch_worktrees_own_config_over_the_main_checkout(tmp_path):
    main, wt = two_trees(tmp_path)
    write(tmp_path / "wt", dict(minimal(), test=["python", "branch_only.py"]))

    assert repoconf.load_tree(wt, main).test.argv == ("python", "branch_only.py")


def test_load_tree_falls_back_to_the_main_checkout_when_the_branch_has_no_config(tmp_path):
    main, wt = two_trees(tmp_path)

    assert repoconf.load_tree(wt, main).test.argv == ("python", "-m", "pytest")
