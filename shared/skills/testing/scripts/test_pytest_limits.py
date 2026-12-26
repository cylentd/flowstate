"""Tests for pytest_limits.py: per-layer time limits (report by default, enforced on repeated runs),
the per-suite wall-time budgets and the limits backlog.

Each test plants a repo in pytester's tmp dir, with a test that sleeps, and runs pytest with the
plugin. The tests here never sleep themselves; the planted ones do, with limits set far below
the sleep so scheduler noise cannot flip a verdict.
"""
import json
import os

import pytest

import pytest_limits

pytest_plugins = ["pytester"]

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = ["-p", "pytest_limits", "-p", "no:cacheprovider"]
ENFORCE = [*PLUGIN, "--limits-enforce"]

SLOW = """
import time

def test_slow():
    time.sleep(0.15)

def test_fast():
    pass
"""


@pytest.fixture(autouse=True)
def plugin_on_path(monkeypatch):
    """Workers started by xdist import the plugin from a fresh process."""
    monkeypatch.setenv("PYTHONPATH", SCRIPTS + os.pathsep + os.environ.get("PYTHONPATH", ""))


def plant(pytester, source=SLOW, limits=None, backlog=None, name="test_planted.py"):
    """Write one test file, an optional `.testing.json` limits block and an optional limits backlog."""
    pytester.makepyfile(**{name[:-3]: source})
    if limits is not None:
        (pytester.path / ".testing.json").write_text(json.dumps({"limits": limits}), encoding="utf-8")
    if backlog is not None:
        (pytester.path / ".testing-backlog.json").write_text(json.dumps({"limits": backlog}), encoding="utf-8")


def read_backlog(pytester):
    return json.loads((pytester.path / ".testing-backlog.json").read_text(encoding="utf-8"))


# --- report mode (the default): list, never fail -----------------------------------------------

def test_report_mode_lists_a_slow_test_with_layer_limit_and_measure_and_never_fails(pytester):
    plant(pytester, limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*PLUGIN)
    result.assert_outcomes(passed=2)
    assert result.ret == 0
    result.stdout.fnmatch_lines(["*test_planted.py::test_slow*unit*limit 20 ms*"])
    assert "test_fast" not in result.stdout.str()


def test_report_mode_counts_backlogged_tests_without_listing_them(pytester):
    plant(pytester, limits={"ms": {"unit": 20}}, backlog=["test_planted.py::test_slow"])
    result = pytester.runpytest(*PLUGIN)
    result.assert_outcomes(passed=2)
    assert result.ret == 0
    result.stdout.fnmatch_lines(["*1 backlogged*"])
    assert "test_planted.py::test_slow" not in result.stdout.str()


def test_a_backlog_entry_now_under_its_limit_draws_no_advice(pytester):
    plant(pytester, limits={"ms": {"unit": 20}}, backlog=["test_planted.py::test_fast"])
    result = pytester.runpytest(*PLUGIN)
    assert "backlog entries" not in result.stdout.str()
    assert "under their limit" not in result.stdout.str()
    assert "testing-backlog" not in result.stdout.str()


def plant_clean_repo(pytester):
    # Exercise a known under-limit report even if the scheduler preempts the empty test.
    pytester.makeconftest("""
        import pytest

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_logreport(report):
            if report.when == "call":
                report.duration = 0.010
    """)
    plant(pytester, source="def test_a():\n    pass\n", limits={"ms": {"unit": 20}})


def test_a_clean_repo_reports_nothing_over(pytester):
    plant_clean_repo(pytester)
    result = pytester.runpytest(*PLUGIN)
    result.assert_outcomes(passed=1)
    assert result.ret == 0
    assert "over their limit" not in result.stdout.str()


def test_no_limits_block_leaves_the_plugin_off(pytester):
    plant(pytester)
    (pytester.path / ".testing.json").write_text(json.dumps({"tests": ["tests/**"]}), encoding="utf-8")
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=2)
    assert "limits:" not in result.stdout.str()


def test_no_testing_json_leaves_the_plugin_off(pytester):
    plant(pytester)
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=2)


# --- enforce mode ------------------------------------------------------------------------------

def test_enforce_fails_the_session_for_a_slow_test_and_names_it_with_the_numbers(pytester):
    plant(pytester, limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=2)               # the test body passed; the session is what fails
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*test_planted.py::test_slow*unit*limit 20 ms*"])


def test_enforce_passes_a_clean_repo(pytester):
    plant_clean_repo(pytester)
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=1)
    assert result.ret == 0


def test_enforce_tolerates_a_backlogged_test(pytester):
    plant(pytester, limits={"ms": {"unit": 20}}, backlog=["test_planted.py::test_slow"])
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=2)
    assert result.ret == 0


def test_the_limits_backlog_is_the_only_key_read(pytester):
    plant(pytester, limits={"ms": {"unit": 20}})
    (pytester.path / ".testing-backlog.json").write_text(
        json.dumps({"lint": ["test_planted.py::test_slow"]}), encoding="utf-8")
    result = pytester.runpytest(*ENFORCE)
    assert result.ret != 0


def test_a_failing_test_keeps_its_own_failure_and_is_not_blamed_for_time(pytester):
    plant(pytester, source="def test_bad():\n    assert 1 == 2\n", limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(failed=1)
    assert "over their limit" not in result.stdout.str()


COPIES = """
import time
import pytest

@pytest.mark.parametrize("n", range(3), ids=["rep0", "rep1", "rep2"])
def test_copy(n):
    if n != SKIP:
        time.sleep(0.15)
"""


def test_enforce_passes_when_one_copy_is_under_the_limit(pytester):
    plant(pytester, source=COPIES.replace("SKIP", "1"), limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=3)
    assert result.ret == 0


def test_enforce_fails_when_every_copy_is_over_and_names_the_plain_id_once(pytester):
    plant(pytester, source=COPIES.replace("SKIP", "99"), limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*ENFORCE)
    result.assert_outcomes(passed=3)
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*test_planted.py::test_copy *unit*limit 20 ms*"])
    assert result.stdout.str().count("test_planted.py::test_copy ") == 1
    assert "[rep" not in result.stdout.str().split("limits:", 1)[1]


def test_report_mode_lists_a_slow_copy_group_and_never_fails(pytester):
    plant(pytester, source=COPIES.replace("SKIP", "99"), limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*PLUGIN)
    result.assert_outcomes(passed=3)
    assert result.ret == 0
    result.stdout.fnmatch_lines(["*test_planted.py::test_copy *unit*limit 20 ms*"])


def test_a_backlogged_plain_id_covers_every_copy(pytester):
    plant(pytester, source=COPIES.replace("SKIP", "99"), limits={"ms": {"unit": 20}},
          backlog=["test_planted.py::test_copy"])
    result = pytester.runpytest(*ENFORCE)
    assert result.ret == 0


PARAMS_AND_COPIES = """
import time
import pytest

@pytest.mark.parametrize("n", range(2), ids=["rep0", "rep1"])
@pytest.mark.parametrize("v", ["a"])
def test_pc(v, n):
    time.sleep(0.15)
"""


def test_the_repeat_id_goes_but_real_params_stay_in_the_backlog_seed(pytester):
    plant(pytester, source=PARAMS_AND_COPIES, limits={"ms": {"unit": 20}})
    result = pytester.runpytest(*PLUGIN, "--limits-write-backlog")
    assert result.ret == 0
    assert read_backlog(pytester)["limits"] == ["test_planted.py::test_pc[a]"]


@pytest.mark.parametrize("nodeid, plain", [
    ("t.py::test_x[rep3]", "t.py::test_x"),
    ("t.py::test_x[rep12]", "t.py::test_x"),
    ("t.py::test_x[a-rep3]", "t.py::test_x[a]"),
    ("t.py::test_x[rep3-a]", "t.py::test_x[a]"),
    ("t.py::test_x[a-b-rep0]", "t.py::test_x[a-b]"),
    ("t.py::test_x[a]", "t.py::test_x[a]"),
    ("t.py::test_x", "t.py::test_x"),
    ("t.py::test_x[repeat]", "t.py::test_x[repeat]"),
    ("t.py::test_x[prep3]", "t.py::test_x[prep3]"),
])
def test_strip_repeat_removes_only_the_repeat_id(nodeid, plain):
    assert pytest_limits.strip_repeat(nodeid) == plain


# --- layers, defaults, factor ------------------------------------------------------------------

COMPONENT = """
import time

def test_component(request):
    request.node.user_properties.append(("layer", "component"))
    time.sleep(0.15)
"""


def test_a_layer_property_picks_the_component_limit(pytester):
    limits = {"ms": {"unit": 20, "component": 2000}, "layers": {"component": "component"}}
    plant(pytester, source=COMPONENT, limits=limits)
    result = pytester.runpytest(*ENFORCE)
    assert result.ret == 0


def test_a_component_test_over_the_component_limit_is_enforced(pytester):
    limits = {"ms": {"unit": 5000, "component": 20}}
    plant(pytester, source=COMPONENT, limits=limits)
    result = pytester.runpytest(*ENFORCE)
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*component*limit 20 ms*"])


def test_a_repo_layer_name_maps_to_a_limit_class(pytester):
    source = COMPONENT.replace('"component")', '"browser")')
    limits = {"ms": {"unit": 20, "e2e": 2000}, "layers": {"browser": "e2e"}}
    plant(pytester, source=source, limits=limits)
    result = pytester.runpytest(*ENFORCE)
    assert result.ret == 0


MARKED = """
import time
import pytest

@pytest.mark.slowish
def test_marked():
    time.sleep(0.15)
"""


def test_a_marker_named_in_layers_picks_the_class(pytester):
    limits = {"ms": {"unit": 20, "integration": 2000}, "layers": {"slowish": "integration"}}
    plant(pytester, source=MARKED, limits=limits)
    result = pytester.runpytest(*ENFORCE)
    assert result.ret == 0


def test_the_defaults_fill_a_limits_block_with_no_ms(pytester):
    plant(pytester, limits={})
    result = pytester.runpytest(*ENFORCE)
    assert result.ret != 0                          # 150 ms is over the default unit limit of 50


def test_factor_scales_every_limit(pytester):
    plant(pytester, limits={"ms": {"unit": 20}, "factor": 50})
    result = pytester.runpytest(*ENFORCE)
    assert result.ret == 0


def test_a_layer_mapped_to_an_unknown_class_is_a_usage_error(pytester):
    plant(pytester, limits={"layers": {"browser": "slowest"}})
    result = pytester.runpytest(*PLUGIN)
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*slowest*"])


def test_the_old_config_path_option_is_gone(pytester):
    plant(pytester, limits={})
    result = pytester.runpytest(*PLUGIN, "--limits-" + "config=x.json")
    assert result.ret != 0


# --- suites: a wall-time budget per set of layers ----------------------------------------------

TWO_LAYERS = """
import time
import pytest

def test_unit_one():
    time.sleep(0.05)

@pytest.mark.component
def test_component_one():
    time.sleep(0.05)

@pytest.mark.e2e
def test_e2e_one():
    pass
"""
SUITES = {"ms": {"unit": 5000, "component": 5000, "e2e": 5000},
          "layers": {"component": "component", "e2e": "e2e"},
          "suites": {"fast": {"layers": ["unit", "integration"], "wall_s": 30},
                     "component": {"layers": ["component"], "wall_s": 30}}}


def suite_json(pytester, name="suite.json"):
    return json.loads((pytester.path / name).read_text(encoding="utf-8"))


def test_a_suite_runs_only_its_layers_and_deselects_the_rest(pytester):
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    result = pytester.runpytest(*PLUGIN, "--limits-suite", "fast", "-v")
    result.assert_outcomes(passed=1, deselected=2)
    result.stdout.fnmatch_lines(["*test_unit_one PASSED*"])


def test_a_suite_with_several_layers_keeps_all_of_them(pytester):
    limits = {**SUITES, "suites": {"both": {"layers": ["unit", "component"], "wall_s": 30}}}
    plant(pytester, source=TWO_LAYERS, limits=limits)
    result = pytester.runpytest(*PLUGIN, "--limits-suite", "both")
    result.assert_outcomes(passed=2, deselected=1)


def test_a_marker_in_layers_decides_the_suite_too(pytester):
    limits = {**SUITES, "layers": {"slowish": "component"}}
    plant(pytester, source=MARKED, limits=limits)
    assert pytester.runpytest(*PLUGIN, "--limits-suite", "component").ret == 0
    result = pytester.runpytest(*PLUGIN, "--limits-suite", "fast")
    assert result.ret == pytest.ExitCode.NO_TESTS_COLLECTED


def test_a_layer_property_set_by_a_conftest_at_collection_decides_the_suite(pytester):
    pytester.makeconftest(
        "def pytest_collection_modifyitems(items):\n"
        "    for item in items:\n"
        "        item.user_properties.append(('layer', 'component' if 'component' in item.name else 'unit'))\n")
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    result = pytester.runpytest(*PLUGIN, "--limits-suite", "component", "-v")
    result.assert_outcomes(passed=1, deselected=2)
    result.stdout.fnmatch_lines(["*test_component_one PASSED*"])


def test_the_suite_line_names_the_suite_its_wall_time_and_its_budget(pytester):
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    result = pytester.runpytest(*PLUGIN, "--limits-suite", "fast")
    result.stdout.fnmatch_lines(["*suite fast: * s, budget 30 s*"])


def test_wall_time_is_measured_from_the_end_of_collection_not_summed_call_time(pytester):
    source = "import time\n" + "".join(f"\ndef test_s{i}():\n    time.sleep(0.2)\n" for i in range(3))
    plant(pytester, source=source, limits=SUITES)
    pytester.runpytest(*PLUGIN, "--limits-suite", "fast", "--limits-suite-json", "suite.json")
    wall = suite_json(pytester)["wall_s"]
    assert 0.6 <= wall < 2.5


def test_the_suite_json_holds_name_wall_budget_and_test_count(pytester):
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    pytester.runpytest(*PLUGIN, "--limits-suite", "component", "--limits-suite-json", "suite.json")
    data = suite_json(pytester)
    assert (data["suite"], data["budget_s"], data["tests"]) == ("component", 30, 1)
    assert isinstance(data["wall_s"], float)


def test_a_suite_over_its_budget_never_fails_the_session_in_either_mode(pytester):
    limits = {**SUITES, "suites": {"fast": {"layers": ["unit"], "wall_s": 0.01}}}
    plant(pytester, source=TWO_LAYERS, limits=limits)
    for flags in (PLUGIN, ENFORCE):
        result = pytester.runpytest(*flags, "--limits-suite", "fast")
        assert result.ret == 0
        result.stdout.fnmatch_lines(["*suite fast: * s, budget 0.01 s*"])


def test_no_suite_option_prints_no_suite_line_and_runs_every_layer(pytester):
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    result = pytester.runpytest(*PLUGIN)
    result.assert_outcomes(passed=3)
    assert "suite " not in result.stdout.str()


def test_an_unknown_suite_name_is_a_usage_error_naming_the_known_ones(pytester):
    plant(pytester, limits=SUITES)
    result = pytester.runpytest(*PLUGIN, "--limits-suite", "nope")
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*nope*fast*"])


@pytest.mark.parametrize("suites", [
    {"fast": {"layers": ["slowest"], "wall_s": 10}},
    {"fast": {"layers": [], "wall_s": 10}},
    {"fast": {"layers": ["unit"], "wall_s": 0}},
    {"fast": {"layers": ["unit"]}},
    {"fast": ["unit"]},
])
def test_a_malformed_suite_is_a_usage_error(pytester, suites):
    plant(pytester, limits={"suites": suites})
    result = pytester.runpytest(*PLUGIN)
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*limits.suites*"])


def test_the_old_suite_s_key_is_refused_and_points_at_suites(pytester):
    plant(pytester, limits={"suite_s": 10})
    result = pytester.runpytest(*PLUGIN)
    assert result.ret != 0
    result.stderr.fnmatch_lines(["*suite_s*suites*"])


def test_the_retired_no_suite_flag_is_a_usage_error(pytester):
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    result = pytester.runpytest(*PLUGIN, "--limits-no-suite")
    assert result.ret == pytest.ExitCode.USAGE_ERROR


# --- the backlog seed --------------------------------------------------------------------------

def test_write_backlog_seeds_every_over_limit_test_and_does_not_fail(pytester):
    plant(pytester, limits={"ms": {"unit": 20}}, backlog=["other.py::test_gone"])
    result = pytester.runpytest(*PLUGIN, "--limits-write-backlog")
    assert result.ret == 0
    assert read_backlog(pytester)["limits"] == ["test_planted.py::test_slow"]
    again = pytester.runpytest(*ENFORCE)
    assert again.ret == 0


def test_write_backlog_keeps_other_checks_keys(pytester):
    plant(pytester, limits={"ms": {"unit": 20}})
    (pytester.path / ".testing-backlog.json").write_text(json.dumps({"lint": ["a::b"]}), encoding="utf-8")
    pytester.runpytest(*PLUGIN, "--limits-write-backlog")
    data = read_backlog(pytester)
    assert data["lint"] == ["a::b"]
    assert data["limits"] == ["test_planted.py::test_slow"]


# --- xdist -------------------------------------------------------------------------------------

def test_under_xdist_enforce_fails_slow_tests(pytester):
    pytest.importorskip("xdist")
    source = "import time\n" + "".join(f"\ndef test_s{i}():\n    time.sleep(0.06)\n" for i in range(4))
    plant(pytester, source=source, limits={"ms": {"unit": 30}})
    result = pytester.runpytest_subprocess(*ENFORCE, "-n", "2")
    result.assert_outcomes(passed=4)
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*test_planted.py::test_s0*unit*limit 30 ms*"])


def test_under_xdist_a_backlogged_test_passes_in_enforce(pytester):
    pytest.importorskip("xdist")
    source = "import time\n" + "".join(f"\ndef test_s{i}():\n    time.sleep(0.06)\n" for i in range(4))
    backlog = [f"test_planted.py::test_s{i}" for i in range(4)]
    plant(pytester, source=source, limits={"ms": {"unit": 30}}, backlog=backlog)
    result = pytester.runpytest_subprocess(*ENFORCE, "-n", "2")
    result.assert_outcomes(passed=4)
    assert result.ret == 0


def test_under_xdist_the_minimum_is_taken_across_workers(pytester):
    pytest.importorskip("xdist")
    plant(pytester, source=COPIES.replace("SKIP", "1"), limits={"ms": {"unit": 20}})
    result = pytester.runpytest_subprocess(*ENFORCE, "-n", "2")
    result.assert_outcomes(passed=3)
    assert result.ret == 0


def test_a_loadgroup_suffix_is_not_part_of_the_backlog_nodeid(pytester):
    pytest.importorskip("xdist")
    source = "import time\nimport pytest\n\n@pytest.mark.xdist_group('g')\ndef test_slow():\n    time.sleep(0.15)\n"
    plant(pytester, source=source, limits={"ms": {"unit": 20}}, backlog=["test_planted.py::test_slow"])
    result = pytester.runpytest_subprocess(*ENFORCE, "-n", "2", "--dist", "loadgroup")
    result.assert_outcomes(passed=1)
    assert result.ret == 0
    seed = pytester.runpytest_subprocess(*PLUGIN, "-n", "2", "--dist", "loadgroup", "--limits-write-backlog")
    assert seed.ret == 0
    assert read_backlog(pytester)["limits"] == ["test_planted.py::test_slow"]


def test_under_xdist_a_suite_deselects_by_layer_and_measures_wall_time(pytester):
    pytest.importorskip("xdist")
    plant(pytester, source=TWO_LAYERS, limits=SUITES)
    result = pytester.runpytest_subprocess(*PLUGIN, "-n", "2", "--limits-suite", "fast",
                                           "--limits-suite-json", "suite.json")
    result.assert_outcomes(passed=1)               # xdist's controller never counts the workers' deselects
    result.stdout.fnmatch_lines(["*2 workers [[]1 item]*", "*suite fast: * s, budget 30 s*"])
    data = suite_json(pytester)
    assert data["tests"] == 1 and 0 < data["wall_s"] < 30


def test_under_xdist_wall_time_is_the_wait_not_the_sum_of_worker_time(pytester):
    pytest.importorskip("xdist")
    source = "import time\n" + "".join(f"\ndef test_s{i}():\n    time.sleep(0.4)\n" for i in range(4))
    plant(pytester, source=source, limits=SUITES)
    pytester.runpytest_subprocess(*PLUGIN, "-n", "4", "--limits-suite", "fast", "--limits-suite-json", "suite.json")
    assert suite_json(pytester)["wall_s"] < 1.5      # the sum of the four sleeps is 1.6 s
