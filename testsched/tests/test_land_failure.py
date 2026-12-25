"""Exercise testsched's terminal decisions against an isolated on-disk land journal."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import ts
from testsched import batch, repoconf, stack

TIMER = Path(__file__).resolve().parents[2] / "shared/skills/testing/scripts/land_run.py"
SHELL = ("npm", "run", "check:land")
PYTEST = ("python", "-m", "pytest")
LOG_SECRET = "synthetic-credential-value"
TEST_ID = "test_checkout.py::test_cart"
PYTEST_FAILURE = f"FAILED {TEST_ID}[{LOG_SECRET}] - AssertionError: {LOG_SECRET}"


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    repo = tmp_path / "shell-project"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for key in ("AGENT_LAND_RUN", "AGENT_LAND_TIMER", "AGENT_BOUNDED_LAND_RUN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AGENT_TIMELOG", str(tmp_path / "lands.jsonl"))
    return repo


def timer(repo, *args, **options):
    return subprocess.run([sys.executable, str(TIMER), *args], cwd=repo, check=True,
                          capture_output=True, text=True, **options)


@pytest.fixture
def run_suite(monkeypatch, checkout):  # shape: allow keep both synthetic process and stack adapters in the fixture
    """Run the real test/retry/ejection logic with a synthetic suite and proposed stack."""
    def setup(argv, *attempts):
        results = iter(attempts)
        conf = SimpleNamespace(test=repoconf.Command(argv), test_skip=None)
        top = stack.Stacked("task", checkout, "head")
        monkeypatch.setattr(stack, "stack", lambda *a, **kw: stack.Result([top], [], "base"))
        monkeypatch.setattr(batch.runner, "claim_workers", lambda *a, **kw: (None, 0))

        def process(command, **options):
            if tuple(command[:len(argv)]) in (argv, (sys.executable, *argv[1:])):
                code, output = next(results)
                return subprocess.CompletedProcess(command, code, output, "")
            return subprocess.run(command, **options)

        def land(repo, branches, **kwargs):
            bt = batch.Batch(repo, conf, branches, False, True, None, None, "main")
            with batch.using_process_runner(process):
                keep, _ = batch.stack_and_test(bt, bt.branches, "base")
            return {"landed": [{"branch": "task", "sha": "head"}] if keep else [], "exit": 0 if keep else 1}

        monkeypatch.setattr(batch, "land", land)
        return lambda: ts.main(["land", "--repo", str(checkout), "--worktree", str(checkout), "--branch", "task"])

    return setup


def test_direct_shell_failure_records_configured_suite_without_a_project_timer(checkout, run_suite):
    output = (f"TOKEN={LOG_SECRET}\nError: {LOG_SECRET * 256}\n  {LOG_SECRET}\nerror: {LOG_SECRET}\n"
              f"TypeError: {LOG_SECRET}\nValueError: {LOG_SECRET}\nRuntimeError: {LOG_SECRET}")
    cli = run_suite(SHELL, (7, output))

    assert cli() == 1
    log = checkout.parent / "lands.jsonl"
    assert log.exists(), "a generic project still needs a testsched land run record"
    assert json.loads(log.read_bytes())["failure"] == {
        "suite": "check:land", "lines": ["Error", "TypeError", "ValueError"],
    }
    assert LOG_SECRET.encode() not in log.read_bytes()


@pytest.mark.parametrize("outcome", ["failed", "killed"])
def test_terminal_failure_survives_fresh_process_finalization(checkout, run_suite, monkeypatch, outcome):
    state = Path(timer(checkout, "start", str(checkout)).stdout.strip())
    monkeypatch.setenv("AGENT_LAND_RUN", str(state))
    cli = run_suite(PYTEST, (1, PYTEST_FAILURE), (1, PYTEST_FAILURE))

    assert cli() == 1
    receipt = json.loads(state.read_bytes()).get("failure")
    assert receipt == {"suite": "pytest", "lines": ["AssertionError"]}
    monkeypatch.delenv("AGENT_LAND_RUN")
    timer(checkout, "finish", outcome, env=dict(os.environ, AGENT_LAND_RUN=str(state)))
    log = checkout.parent / "lands.jsonl"
    assert json.loads(log.read_bytes())["failure"] == receipt
    assert LOG_SECRET.encode() not in log.read_bytes()
    assert not state.exists()


@pytest.mark.parametrize("attempts", [[(0, "")], [(1, PYTEST_FAILURE), (0, "")]], ids=["pass", "retry-pass"])
def test_pass_leaves_no_failure_in_the_active_journal(checkout, run_suite, monkeypatch, attempts):
    state = Path(timer(checkout, "start", str(checkout)).stdout.strip())
    monkeypatch.setenv("AGENT_LAND_RUN", str(state))

    assert run_suite(PYTEST, *attempts)() == 0
    assert "failure" not in json.loads(state.read_bytes())


def test_pytest_failure_receipt_does_not_depend_on_xdist(checkout, run_suite, monkeypatch):
    monkeypatch.setattr(batch.runner, "runs_pytest", lambda argv: False)
    report = f"FAILED test_checkout.py::test_{'a' * 256} - AssertionError: {LOG_SECRET}"
    cli = run_suite(PYTEST, (1, report), (1, report))

    assert cli() == 1
    log = checkout.parent / "lands.jsonl"
    assert json.loads(log.read_bytes())["failure"] == {"suite": "pytest", "lines": ["AssertionError"]}


@pytest.mark.parametrize(("argv", "suite", "report", "lines"), [
    (SHELL, "check:land", f"ERROR {LOG_SECRET}.py", ["Error"]),
    (("tool", "-m", "pytest"), "test", f"ERROR {LOG_SECRET}.py", ["Error"]),
    (PYTEST, "pytest", f"ERROR {LOG_SECRET}.py could not be opened", ["Error"]),
    (PYTEST, "pytest", f"{PYTEST_FAILURE}\nFAILED test_other.py::test_x - AssertionError", ["AssertionError"]),
], ids=["shell", "non-python-module", "pytest-diagnostic", "multiple-pytest-failures"])
def test_failure_keeps_only_suite_and_diagnostic_labels(checkout, run_suite, monkeypatch, argv, suite, report, lines):
    state = Path(timer(checkout, "start", str(checkout)).stdout.strip())
    monkeypatch.setenv("AGENT_LAND_RUN", str(state))
    expected = {"suite": suite, "lines": lines}

    assert run_suite(argv, (1, report), (1, report))() == 1
    assert json.loads(state.read_bytes())["failure"] == expected
    timer(checkout, "finish", "failed")
    log = checkout.parent / "lands.jsonl"
    assert json.loads(log.read_bytes())["failure"] == expected
    assert LOG_SECRET.encode() not in log.read_bytes()


def test_failure_receipt_omits_leading_hyphen_test_id(checkout, run_suite):
    node = "-cases/test_a.py::test_x"
    report = f"FAILED {node} - AssertionError: {LOG_SECRET}"

    assert run_suite(PYTEST, (1, report), (1, report))() == 1
    log = checkout.parent / "lands.jsonl"
    assert json.loads(log.read_bytes()).get("failure") == {"suite": "pytest", "lines": ["AssertionError"]}
