"""pytest plugin: per-test time limits by layer, enforced on repeated runs, and a shrink-only backlog.

The repo's test runner loads it with `-p pytest_limits` (this scripts dir on PYTHONPATH). Never load it
from a conftest: it would time mutation runs and every other run too. It is off unless the repo's
`.testing.json`, at pytest's rootdir, has a `limits` block:

    "limits": {
      "ms":      {"unit": 50, "component": 200, "integration": 1000, "e2e": 15000},
      "layers":  {"python": "unit", "browser": "e2e"},
      "suites":  {"fast": {"layers": ["unit", "integration"], "wall_s": 10}},
      "factor":  1.0
    }

Every key is optional; `ms` and `layers` show their defaults (testing skill rule 10), so `"limits": {}`
turns the defaults on. `ms` holds the four limit classes and may only name those four. `layers` maps the
repo's own layer names to a class. `suites` is empty by default: a suite names the limit classes it holds
and the wall-clock seconds those tests may take together (see Suites). `suite_s`, the old summed-call-time
budget, is gone and refused: it measured CPU contention across workers, not the time a developer waits.

A test's layer is, in order: the value of a `("layer", <name>)` entry in `item.user_properties` (read
when the report is made, so a fixture or conftest may set it any time before the test ends), else the
name of the first marker that is a key of `layers`, else "unit". The name maps through `layers`; a
name that is itself a class (`unit`...) maps to itself; any other name is "unit".

A single timing is noisy: under xdist on a busy machine a fast test can run 5x slow once. So a limit
never fails an ordinary or full run. It fails only where a test is run many times.

Default mode (report): the terminal summary lists every passed test over `ms[class] * factor` (its
layer, limit and measured call time) and counts the backlogged ones. Nothing fails.

`--limits-enforce` (for the repeat-new run: the branch's own new and changed tests, each run N times):
reports are grouped by plain nodeid and the MINIMUM call time of the copies is compared with the limit.
A test whose fastest copy is over `ms[class] * factor` and whose plain nodeid is not in the "limits"
backlog fails the session (exit code 1), one summary line per test. One copy under the limit passes it:
the test can be fast, so the slow copies were the machine.

The plain nodeid is the nodeid without two suffixes: the `@group` that xdist's loadgroup mode adds, and
the repeat id of a repeated run. The repeat id is the parametrize id `rep<N>` that worker-app's
run_tests.py gives each copy (`ids=["rep0", "rep1", ...]`): it is the whole id (`t.py::test_x[rep3]`
-> `t.py::test_x`) or one dash-separated part of it (`t.py::test_x[a-rep3]` -> `t.py::test_x[a]`).
Real params stay. Only passed tests are timed; a skipped or failed call says nothing about speed.

Suites: `--limits-suite NAME` deselects every test whose limit class is not one of the suite's `layers`,
then times the session from the end of collection to its finish (wall clock for running the tests;
interpreter start-up, xdist start-up and collection are left out) and prints `suite NAME: <wall> s, budget <wall_s> s`. `--limits-suite-json PATH` also writes
{"suite", "wall_s", "budget_s", "tests"} there. The plugin never fails a session on wall time, in either
mode: wall time on a shared machine swings with other sessions' load, so the caller decides, from the
fastest of several runs on a quiet machine (worker-app's weekly flake job). Run the suite with the
same xdist flags the repo uses for a normal run, or the number says nothing about it. A suite is chosen
at collection, so a test's layer must be known then: a conftest that appends the `layer` property in
pytest_collection_modifyitems, or a marker named in `layers`. A layer property set only in the test body
(at setup) still sets the per-test limit but cannot place the test in a suite.

Backlog: a plain nodeid in the `"limits"` list of `.testing-backlog.json` (backlog.py) is tolerated over
its limit. The backlog shrinks when a test is made faster on purpose; a timing that lands under the limit
once proves nothing, so the plugin never says to remove an entry. The land gate (not this plugin) fails
a backlog that grew.

Options:
    --limits-enforce       fail the session for a test whose fastest copy is over its limit (repeat runs)
    --limits-suite NAME    run only the suite's layers and print its wall time against its budget
    --limits-suite-json P  with --limits-suite: write the result as JSON to P
    --limits-write-backlog write every over-limit plain nodeid as the "limits" backlog, relative to
                           rootdir, keeping other keys; nothing fails in that run. Seed once, then only
                           shrink.

The per-test class and plain id are made in each worker; the grouping, the totals, the verdict and the
backlog write are made on the controller from the workers' reports, which carry `limits_class` and
`limits_id` user properties.
"""
import json
import os
import re
import time

import pytest

import backlog

CLASSES = ("unit", "component", "integration", "e2e")
DEFAULT_MS = {"unit": 50, "component": 200, "integration": 1000, "e2e": 15000}
BACKLOG_KEY = "limits"
REPEAT = re.compile(r"^rep\d+$")


def strip_repeat(nodeid):
    """`nodeid` without a repeat-run id (`rep<N>`), whole or as one dash-separated part of the params."""
    if not nodeid.endswith("]") or "[" not in nodeid:
        return nodeid
    head, _, params = nodeid.partition("[")
    kept = [part for part in params[:-1].split("-") if not REPEAT.match(part)]
    return f"{head}[{'-'.join(kept)}]" if kept else head


def pytest_addoption(parser):
    group = parser.getgroup("limits", "time limits by layer")
    group.addoption("--limits-enforce", action="store_true", default=False,
                    help="fail the session when a test's fastest repeated copy is over its limit")
    group.addoption("--limits-suite", default=None, metavar="NAME",
                    help="run only the layers of limits.suites.NAME and print its wall time against its budget")
    group.addoption("--limits-suite-json", default=None, metavar="PATH",
                    help="with --limits-suite: write the suite's wall time and budget as JSON to PATH")
    group.addoption("--limits-write-backlog", action="store_true", default=False,
                    help="write every over-limit test as the 'limits' backlog; nothing fails in that run")


def read_block(config):
    """The `limits` block of rootdir/.testing.json, None when the file or the block is absent."""
    path = os.path.join(str(config.rootpath), ".testing.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise pytest.UsageError(f"{path}: {exc}") from exc
    block = data.get("limits") if isinstance(data, dict) else None
    if block is None:
        return None
    if not isinstance(block, dict):
        raise pytest.UsageError(f"{path}: 'limits' must be an object")
    return block


def settings(block):
    """(ms, layers, suite_s, factor) with the defaults filled in; UsageError on a bad value."""
    ms = dict(DEFAULT_MS)
    for cls, value in (block.get("ms") or {}).items():
        if cls not in CLASSES:
            raise pytest.UsageError(f"limits.ms: '{cls}' is not one of {', '.join(CLASSES)}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise pytest.UsageError(f"limits.ms.{cls} must be a number of milliseconds")
        ms[cls] = value
    layers = dict(block.get("layers") or {})
    for name, cls in layers.items():
        if cls not in CLASSES:
            raise pytest.UsageError(f"limits.layers: '{name}' maps to '{cls}', not one of {', '.join(CLASSES)}")
    if "suite_s" in block:
        raise pytest.UsageError("limits.suite_s is gone (it summed worker time, which measures load): "
                                "state a wall-time budget in limits.suites instead")
    factor = block.get("factor", 1.0)
    if isinstance(factor, bool) or not isinstance(factor, (int, float)) or factor <= 0:
        raise pytest.UsageError("limits.factor must be a positive number")
    return ms, layers, suites_of(block), factor


def suites_of(block):
    """{name: (layers, wall_s)} from `limits.suites`; UsageError on a malformed suite."""
    suites = {}
    raw = block.get("suites") or {}
    if not isinstance(raw, dict):
        raise pytest.UsageError("limits.suites must be an object of suites")
    for name, suite in raw.items():
        where = f"limits.suites.{name}"
        if not isinstance(suite, dict):
            raise pytest.UsageError(f"{where} must be an object with layers and wall_s")
        layers = suite.get("layers")
        if not isinstance(layers, list) or not layers or any(cls not in CLASSES for cls in layers):
            raise pytest.UsageError(f"{where}.layers must be a non-empty list of {', '.join(CLASSES)}")
        wall = suite.get("wall_s")
        if isinstance(wall, bool) or not isinstance(wall, (int, float)) or wall <= 0:
            raise pytest.UsageError(f"{where}.wall_s must be a positive number of seconds")
        suites[name] = (tuple(layers), wall)
    return suites


def pytest_configure(config):
    block = read_block(config)
    wanted = config.getoption("limits_suite")
    if block is None:
        if wanted:
            raise pytest.UsageError("--limits-suite needs a limits block in .testing.json")
        return
    ms, layers, suites, factor = settings(block)
    if wanted and wanted not in suites:
        raise pytest.UsageError(f"--limits-suite {wanted}: not in limits.suites (known: {', '.join(suites) or 'none'})")
    write = config.getoption("limits_write_backlog")
    known = set() if write else backlog.entries(config.rootpath, BACKLOG_KEY)
    config.pluginmanager.register(Limits(config, ms, layers, suites, factor, known, write), "limits-active")


class Limits:
    def __init__(self, config, ms, layers, suites, factor, known, write):
        self.config, self.ms, self.layers = config, ms, layers
        self.factor, self.known, self.write = factor, known, write
        self.controller = not hasattr(config, "workerinput")    # an xdist worker has workerinput
        self.enforce = config.getoption("limits_enforce") and not write
        self.suite = config.getoption("limits_suite")
        self.suite_layers, self.budget_s = suites[self.suite] if self.suite else ((), None)
        self.started = None     # perf_counter at the end of collection
        self.wall_s = None
        self.tests = 0          # tests that ran in the suite (controller)
        self.fastest = {}       # plain nodeid -> (class, shortest call seconds among passed copies)
        self.failing = []       # (plain nodeid, class, limit ms, measured ms): over and not backlogged
        self.backlogged = []    # plain nodeids over their limit that the backlog tolerates

    def limit_class(self, item):
        """The limit class of `item`, from its layer property, then a `layers` marker, else unit."""
        name = None
        for key, value in item.user_properties:
            if key == "layer":
                name = value
        if name is None:
            name = next((m.name for m in item.iter_markers() if m.name in self.layers), None)
        if name in self.layers:
            return self.layers[name]
        return name if name in CLASSES else "unit"

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        """Keep only the suite's layers. Last, so a conftest has set the layer property first."""
        if not self.suite:
            return
        dropped = [i for i in items if self.limit_class(i) not in self.suite_layers]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
            items[:] = [i for i in items if i not in dropped]

    def pytest_collection_finish(self, session):
        self.started = time.perf_counter()

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        """The controller never collects; the last worker to finish collecting starts the clock."""
        self.started = time.perf_counter()

    @staticmethod
    def plain_id(item):
        """The nodeid without xdist's `@group` suffix and without a repeat id, so one test is one id however it ran."""
        mark = item.get_closest_marker("xdist_group")
        group = mark and (mark.args[0] if mark.args else mark.kwargs.get("name"))
        suffix = f"@{group}"
        nodeid = item.nodeid[:-len(suffix)] if group and item.nodeid.endswith(suffix) else item.nodeid
        return strip_repeat(nodeid)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if call.when != "call" or report.outcome == "skipped":
            return
        report.user_properties = list(report.user_properties) + [("limits_class", self.limit_class(item)),
                                                                   ("limits_id", self.plain_id(item))]

    def pytest_runtest_logreport(self, report):
        if not self.controller or report.when != "call" or report.outcome == "skipped":
            return
        props = dict(report.user_properties)
        cls = props.get("limits_class")
        if cls is None:
            return
        self.tests += 1
        if report.outcome != "passed":
            return
        nodeid = props["limits_id"]
        best = self.fastest.get(nodeid)
        if best is None or report.duration < best[1]:
            self.fastest[nodeid] = (cls, report.duration)

    def judge(self):
        """Split the fastest timings into failing and backlogged over-limit tests."""
        for nodeid, (cls, seconds) in sorted(self.fastest.items()):
            limit, measured = self.ms[cls] * self.factor, seconds * 1000
            if measured <= limit:
                continue
            if nodeid in self.known:
                self.backlogged.append(nodeid)
            else:
                self.failing.append((nodeid, cls, limit, measured))

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session):
        if not self.controller:
            return
        if self.suite and self.started is not None:
            self.wall_s = time.perf_counter() - self.started
            path = self.config.getoption("limits_suite_json")
            if path:
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"suite": self.suite, "wall_s": self.wall_s, "budget_s": self.budget_s,
                               "tests": self.tests}, fh)
        self.judge()
        if self.write:
            backlog.write(self.config.rootpath, BACKLOG_KEY, [nodeid for nodeid, *_ in self.failing])
        elif self.enforce and self.failing and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter):
        if not self.controller:
            return
        write = terminalreporter.write_line
        if self.write:
            write(f"limits: wrote {len(self.failing)} over-limit tests to the backlog")
        elif self.failing:
            verdict = "FAILED, fastest copy over its limit" if self.enforce else "over their limit, not failing"
            write(f"limits: {len(self.failing)} tests {verdict}:", red=self.enforce, bold=self.enforce)
            for nodeid, cls, limit, measured in self.failing:
                write(f"limits:   {nodeid} {cls} layer, limit {limit:g} ms, measured {measured:.0f} ms "
                      f"(limits.ms.{cls} x factor {self.factor:g}); make it faster or lower its layer",
                      red=self.enforce)
        if self.backlogged and not self.write:
            write(f"limits: {len(self.backlogged)} backlogged tests over their limit (tolerated)")
        if self.wall_s is not None and not self.write:
            write(f"limits: suite {self.suite}: {self.wall_s:.1f} s, budget {self.budget_s:g} s "
                  f"({self.tests} tests, wall time, never fails the session)")
