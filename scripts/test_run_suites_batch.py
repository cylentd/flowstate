"""Exercise batching at the process boundary with small, real pytest suites."""

import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import run_suites


@pytest.fixture
def launched(tmp_path, monkeypatch):
    monkeypatch.setattr(run_suites, "ROOT", tmp_path)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.delenv("PYTEST_PLUGINS", raising=False)
    monkeypatch.delenv(run_suites.evidence.REPORT_DIR, raising=False)
    child = Mock(wraps=subprocess.run)
    monkeypatch.setattr(run_suites, "subprocess", SimpleNamespace(
        run=child, DEVNULL=subprocess.DEVNULL, CompletedProcess=subprocess.CompletedProcess,
    ))
    return child


def pytest_suite(root, name, source):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return name, run_suites.python_argv(path)


def test_compatible_suites_share_a_launch_per_worker(tmp_path, launched, capsys):
    commands = [pytest_suite(tmp_path, f"test_{name}.py", "def test_pass(): pass\n")
                for name in ("first", "second", "third", "fourth")]

    assert run_suites.run_all(commands, workers=2) == []

    assert launched.call_count == 2
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("ok")] == [
        "ok   test_first.py", "ok   test_second.py", "ok   test_third.py", "ok   test_fourth.py",
    ]


def test_mixed_batch_reports_skip_and_failure_under_their_suite(tmp_path, launched, capsys):
    skipped = pytest_suite(tmp_path, "test_skip.py", "import pytest\ndef test_skip(): pytest.skip('fixture absent')\n")
    failed = pytest_suite(tmp_path, "test_fail.py", "def test_failure(): assert False, 'wrong total'\n")

    assert run_suites.run_all([skipped, failed]) == ["test_fail.py"]

    assert launched.call_count == 1
    output = capsys.readouterr().out
    assert output.index("ok   test_skip.py") < output.index("fixture absent") < output.index("FAIL test_fail.py")
    assert "wrong total" in output.split("FAIL test_fail.py")[1]


def test_failed_test_retains_its_captured_stderr_in_the_batch(tmp_path, launched, capsys):
    healthy = pytest_suite(tmp_path, "test_healthy.py", "def test_pass(): pass\n")
    failure = "import sys\ndef test_fail():\n    print('diagnostic ' + str(17), file=sys.stderr)\n    assert False\n"
    broken = pytest_suite(tmp_path, "test_broken.py", failure)

    assert run_suites.run_all([healthy, broken]) == ["test_broken.py"]

    assert launched.call_count == 1
    assert "diagnostic 17" in capsys.readouterr().out.split("FAIL test_broken.py")[1]


def test_every_failed_test_is_named_even_when_the_output_is_cut_to_its_tail(tmp_path, launched, capsys):
    long_reason = "def test_{}():\n    assert False, 'reason ' + 'x' * 3000\n"
    healthy = pytest_suite(tmp_path, "test_healthy.py", "def test_pass(): pass\n")
    broken = pytest_suite(tmp_path, "test_broken.py", long_reason.format("first") + long_reason.format("second"))

    assert run_suites.run_all([healthy, broken]) == ["test_broken.py"]

    printed = capsys.readouterr().out
    assert "FAILED test_first: AssertionError: reason xxx" in printed
    assert "FAILED test_second: AssertionError: reason xxx" in printed


def test_distinct_directories_and_non_pytest_get_separate_processes(tmp_path, launched):
    first = pytest_suite(tmp_path, "a/test_shared.py", "def test_pass(): pass\n")
    second = pytest_suite(tmp_path, "b/test_shared.py", "def test_pass(): pass\n")
    script = "script", [sys.executable, "-c", "print('standalone')"]

    assert run_suites.run_all([first, second, script]) == []

    assert launched.call_count == 3


def test_standalone_suite_does_not_split_safe_peers_or_reorder_reports(tmp_path, launched, capsys):
    first = pytest_suite(tmp_path, "test_first.py", "def test_pass(): pass\n")
    middle = "script", [sys.executable, "-c", "print('standalone')"]
    last = pytest_suite(tmp_path, "test_last.py", "def test_pass(): pass\n")

    assert run_suites.run_all([first, middle, last]) == []

    assert launched.call_count == 2
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("ok")] == [
        "ok   test_first.py", "ok   script", "ok   test_last.py",
    ]


def test_module_level_plugin_isolated_from_neighboring_suite(tmp_path, launched):
    plugin = pytest_suite(tmp_path, "test_plugin.py", "pytest_plugins = ['pytester']\ndef test_pass(): pass\n")
    plain = pytest_suite(tmp_path, "test_plain.py", "def test_pass(): pass\n")

    assert run_suites.run_all([plugin, plain]) == []

    assert launched.call_count == 2


def test_broken_collection_cannot_keep_a_healthy_neighbor_from_running(tmp_path, launched, capsys):
    broken = pytest_suite(tmp_path, "test_broken.py", "def test_broken(:\n")
    healthy = pytest_suite(tmp_path, "test_healthy.py", "def test_pass(): pass\n")

    assert run_suites.run_all([broken, healthy]) == ["test_broken.py"]

    assert launched.call_count == 3
    output = capsys.readouterr().out
    assert output.index("FAIL test_broken.py") < output.index("SyntaxError") < output.index("ok   test_healthy.py")


def test_timed_batch_keeps_durations_attributed_to_each_suite(tmp_path, launched, monkeypatch):
    first = pytest_suite(tmp_path, "test_first.py", "def test_apple(): pass\n")
    second = pytest_suite(tmp_path, "test_second.py", "def test_pear(): pass\n")
    record = Mock()
    monkeypatch.setattr(run_suites.land_run, "suite_run", lambda _: "timing state")
    monkeypatch.setattr(run_suites.land_run, "record_suite", record)

    assert run_suites.run_all([first, second]) == []

    assert launched.call_count == 1
    assert {name: {node.split()[-1] for _, node in slowest}
            for _, name, _, slowest in (call.args for call in record.call_args_list)} == {
                "test_first.py": {"test_first.py::test_apple"},
                "test_second.py": {"test_second.py::test_pear"},
            }


def test_ci_keeps_individual_suite_evidence(tmp_path, launched, monkeypatch):
    first = pytest_suite(tmp_path, "test_first.py", "def test_apple(): pass\n")
    second = pytest_suite(tmp_path, "test_second.py", "def test_pear(): pass\n")
    reports = tmp_path / "evidence"
    monkeypatch.setenv(run_suites.evidence.REPORT_DIR, str(reports))

    assert run_suites.run_all([first, second]) == []

    read = run_suites.evidence.read_suite
    assert [(row["suite"], row["name"], row["outcome"]) for name in ("test_first.py", "test_second.py")
            for row in read(reports, name, True)] == [
                ("test_first.py", "test_apple", "passed"), ("test_second.py", "test_pear", "passed"),
            ]


@pytest.mark.parametrize("conftest_rel", ["pkg/conftest.py", "conftest.py"], ids=["same-dir", "ancestor"])
def test_shared_session_fixture_cannot_turn_standalone_failure_into_batched_pass(tmp_path, launched, conftest_rel):
    conftest = tmp_path / conftest_rel
    conftest.parent.mkdir(parents=True, exist_ok=True)
    conftest.write_text("import pytest\n@pytest.fixture(scope='session')\ndef shared():\n    return []\n",
                        encoding="utf-8")
    populates = pytest_suite(tmp_path, "pkg/test_populates.py", "def test_populate(shared):\n    shared.append(1)\n")
    requires = pytest_suite(tmp_path, "pkg/test_requires.py", "def test_require(shared):\n    assert shared == [1]\n")

    assert [run_suites.run_one(suite)[1].returncode for suite in (populates, requires)] == [0, 1]
    launched.reset_mock()

    assert run_suites.run_all([populates, requires]) == ["pkg/test_requires.py"]
    assert launched.call_count == 2


@pytest.mark.parametrize("conftest_source", [
    "import pytest\n@pytest.fixture(scope='package')\ndef shared():\n    return []\n",
    "import pytest\nSTATE = []\n@pytest.fixture\ndef shared():\n    return STATE\n",
    "import os, pytest\n@pytest.fixture\ndef env():\n    return os.environ\n",
    "from os import environ\nimport pytest\n@pytest.fixture\ndef env():\n    return environ\n",
    "import pytest\n@pytest.fixture\ndef shared_dir(tmp_path_factory):\n    return tmp_path_factory.mktemp('shared', numbered=False)\n",
    "import pytest\n@pytest.fixture\ndef shared_dir(tmp_path_factory):\n    return tmp_path_factory.mktemp('shared', False)\n",
    "def pytest_collection_modifyitems(items):\n    items.reverse()\n",
    "def pytest_runtest_setup(item):\n    pass\n",
], ids=[
    "package-scope", "module-state", "os-environ-leak", "from-os-environ",
    "unnumbered-mktemp-kwarg", "unnumbered-mktemp-pos", "stateful-modifyitems", "runtest-hook",
])
def test_stateful_conftest_variants_are_not_batched(tmp_path, launched, conftest_source):
    (tmp_path / "conftest.py").write_text(conftest_source, encoding="utf-8")
    first = pytest_suite(tmp_path, "test_first.py", "def test_one(): pass\n")
    second = pytest_suite(tmp_path, "test_second.py", "def test_two(): pass\n")

    assert run_suites.run_all([first, second]) == []

    assert launched.call_count == 2


@pytest.mark.parametrize(("init_source", "helper_source"), [
    ("STATE = []\n", "def helper(name):\n    return name\n"),
    ("", "from os import environ\ndef helper():\n    return environ\n"),
], ids=["unsafe-package-init", "unsafe-helper-from-import"])
def test_dotted_helper_with_unsafe_package_init_or_import_is_not_batched(tmp_path, launched,
                                                                         init_source, helper_source):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(init_source, encoding="utf-8")
    (pkg / "mod.py").write_text(helper_source, encoding="utf-8")
    (tmp_path / "conftest.py").write_text(
        "import pytest\nfrom pkg.mod import helper\n@pytest.fixture\ndef val():\n    return helper('x')\n",
        encoding="utf-8",
    )
    first = pytest_suite(tmp_path, "test_first.py", "def test_one(): pass\n")
    second = pytest_suite(tmp_path, "test_second.py", "def test_two(): pass\n")

    assert run_suites.run_all([first, second]) == []

    assert launched.call_count == 2


ISOLATED_CONFTEST = (
    "import pytest\nVARS = ('ALPHA', 'BETA')\n"
    "@pytest.fixture(autouse=True)\ndef isolated_env(monkeypatch, tmp_path_factory):\n"
    "    home = str(tmp_path_factory.mktemp('home'))\n"
    "    for name in VARS:\n        monkeypatch.setenv(name, home)\n"
)


def one_time_exit_suite(root, exit_call):
    marker = root / "once.flag"
    source = (
        "import os, pathlib, pytest\ndef test_once():\n"
        f"    marker = pathlib.Path({str(marker)!r})\n"
        f"    if not marker.exists():\n        marker.write_text('1', encoding='utf-8')\n        {exit_call}\n"
    )
    return pytest_suite(root, "test_interrupted.py", source)


def test_isolated_function_scoped_conftest_still_batches(tmp_path, launched):
    (tmp_path / "conftest.py").write_text(ISOLATED_CONFTEST, encoding="utf-8")
    first = pytest_suite(tmp_path, "test_first.py", "def test_one(): pass\n")
    second = pytest_suite(tmp_path, "test_second.py", "def test_two(): pass\n")

    assert run_suites.run_all([first, second]) == []

    assert launched.call_count == 1


@pytest.mark.parametrize(("exit_call", "expected_text"), [
    ("pytest.exit('transient batch interrupt', returncode=2)", "transient batch interrupt"),
    ("pytest.exit(returncode=2)", "_pytest.outcomes.Exit"),
    ("os._exit(2)", "pytest batch exited with code 2"),
], ids=["message", "bare-code-2", "silent-os-exit"])
def test_one_time_batch_interrupt_fails_run_all_and_retains_diagnostic(tmp_path, launched, capsys,
                                                                       exit_call, expected_text):
    interrupted = one_time_exit_suite(tmp_path, exit_call)
    healthy = pytest_suite(tmp_path, "test_healthy.py", "def test_pass(): pass\n")

    failed = run_suites.run_all([interrupted, healthy])

    assert failed
    assert launched.call_count == 3
    output = capsys.readouterr().out
    assert "FAIL " in output and expected_text in output


def test_one_time_batch_interrupt_alongside_ordinary_failure_retains_both(tmp_path, launched, capsys):
    interrupted = one_time_exit_suite(tmp_path, "pytest.exit('vanished interrupt reason', returncode=2)")
    broken = pytest_suite(tmp_path, "test_broken.py", "def test_fail(): assert False, 'ordinary assertion'\n")

    failed = run_suites.run_all([interrupted, broken])

    assert "test_broken.py" in failed and len(failed) == 2
    output = capsys.readouterr().out
    assert "vanished interrupt reason" in output and "ordinary assertion" in output


SHADOW_SUITES = [
    (
        "import pathlib, sys, types\n"
        "def test_shadow():\n"
        "    mod = types.ModuleType('pkg')\n"
        "    mod.__file__ = str(pathlib.Path(__file__).resolve().parents[1] / 'foreign' / 'pkg.py')\n"
        "    sys.modules['pkg'] = mod\n"
        "    assert sys.modules['pkg'] is mod\n"
    ),
    (
        "import pathlib, sys\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'foreign'))\n"
        "import pkg\n"
        "def test_shadow():\n"
        "    assert pkg.SHADOW is True\n"
    ),
]


@pytest.mark.parametrize("shadower_source", SHADOW_SUITES, ids=["sys-modules", "foreign-sys-path"])
def test_cross_file_sys_modules_shadowing_preserves_standalone_pass_parity(tmp_path, launched, shadower_source):
    for rel, body in (("pkg/__init__.py", ""), ("pkg/sub.py", "VALUE = 42\n"), ("foreign/pkg.py", "SHADOW = True\n")):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    shadower = pytest_suite(tmp_path, "suite/test_a_shadow.py", shadower_source)
    consumer = pytest_suite(tmp_path, "suite/test_b_consumer.py", "import pkg.sub\ndef test_sub(): assert pkg.sub.VALUE == 42\n")

    assert [run_suites.run_one(suite)[1].returncode for suite in (shadower, consumer)] == [0, 0]
    launched.reset_mock()

    assert run_suites.run_all([shadower, consumer]) == []
    assert launched.call_count == 2


def test_own_directory_sys_path_insert_still_batches(tmp_path, launched):
    first = pytest_suite(
        tmp_path, "suite/test_first.py",
        "import os, sys\nHERE = os.path.dirname(os.path.abspath(__file__))\nsys.path.insert(0, HERE)\ndef test_one(): pass\n",
    )
    second = pytest_suite(
        tmp_path, "suite/test_second.py",
        "from pathlib import Path\nimport sys\nsys.path.insert(0, str(Path(__file__).resolve().parent))\ndef test_two(): pass\n",
    )

    assert run_suites.run_all([first, second]) == []

    assert launched.call_count == 1


def test_repo_inventory_isolates_session_conftest_while_batching_safe_suites(monkeypatch):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.delenv("PYTEST_PLUGINS", raising=False)
    monkeypatch.delenv(run_suites.evidence.REPORT_DIR, raising=False)
    commands = run_suites.suites()

    batches = list(run_suites.command_batches(commands, workers=run_suites.MAX_WORKERS))

    session_batches = [batch for batch in batches if any("shared/skills/flowstate/tests/" in n for n, _ in batch)]
    assert session_batches
    assert all(len(batch) == 1 for batch in session_batches)
    # Session-isolated suites launch one each by design, so they stay out of the bound on the safe ones.
    safe_batches = len(batches) - len(session_batches)
    safe_suites = len(commands) - sum(map(len, session_batches))
    assert safe_batches <= safe_suites * 2 // 5


def test_queue_environment_isolation_leaves_neighbouring_suites_batchable():
    commands = dict(run_suites.suites())
    directory = "shared/skills/testing/scripts/"
    queue = directory + "test_land_queue_store.py"
    neighbour = directory + "test_land_queue_core.py"

    assert run_suites.batch_directory((queue, commands[queue])) is None
    assert run_suites.batch_directory((neighbour, commands[neighbour])) == run_suites.ROOT / directory


def test_bug_bounty_shared_fixtures_leave_its_suites_batchable():
    commands = dict(run_suites.suites())
    directory = "shared/skills/bug-bounty/scripts/"

    for name in (directory + "test_bounty_board.py", directory + "test_bounty_cli.py"):
        assert run_suites.batch_directory((name, commands[name])) == run_suites.ROOT / directory
