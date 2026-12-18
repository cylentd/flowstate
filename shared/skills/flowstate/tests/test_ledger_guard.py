"""Exercise the autouse fixture with a disposable HOME and ledger."""
from shutil import copyfile

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

SANDBOXED_WRITE = """\
from contextlib import suppress
from pathlib import Path
import sys

with suppress(OSError):
    Path(sys.argv[1]).write_bytes(b"sandboxed")
"""

CASE = """\
import os
import subprocess
import sys
from pathlib import Path

def test_attempt():
    ledger = Path({ledger!r})
    {body}
"""


@pytest.fixture
def guarded_pytest(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    for name in ("conftest.py", "_fresh_helpers.py", "_ledger_write_guard.py", "sitecustomize.py"):
        copyfile(FLOWSTATE / "tests" / name, tests / name)
    ledger = tmp_path / ".agent-conductor" / "ledger.json"
    ledger.parent.mkdir()
    case = tests / "test_attempt.py"

    def run_case(body):
        case.write_text(CASE.format(ledger=str(ledger), body=body), encoding="utf-8")
        args = ["-m", "pytest", "-q", "--basetemp", tmp_path / "pytest-tmp", case]
        return run(args, sandbox_env(tmp_path, guard_child=False), tmp_path)

    return run_case, ledger


def test_external_ledger_write_does_not_fail_the_guard(guarded_pytest):
    run_case, ledger = guarded_pytest
    done = run_case(
        'from _fresh_helpers import sandbox_env\n'
        '    subprocess.run([sys.executable, "-c", '
        '"from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b\'external\')", '
        'str(ledger)], env=sandbox_env(Path.home(), guard_child=False), check=True)'
    )

    assert done.returncode == pytest.ExitCode.OK, done.stdout + done.stderr
    assert ledger.read_bytes() == b"external"


@pytest.mark.parametrize("body", [
    pytest.param('ledger.write_bytes(b"in process")', id="direct"),
    pytest.param(
        'staging = ledger.with_suffix(".tmp")\n'
        '    staging.write_bytes(b"in process")\n'
        '    os.replace(staging, ledger)',
        id="atomic-replace",
    ),
])
def test_in_process_ledger_write_fails_the_guard(guarded_pytest, body):
    run_case, ledger = guarded_pytest
    done = run_case(body)

    assert done.returncode == pytest.ExitCode.TESTS_FAILED, done.stdout + done.stderr
    assert "a test wrote the real" in done.stdout
    assert not ledger.exists()


def test_sandboxed_child_ledger_write_fails_the_guard(guarded_pytest):
    run_case, ledger = guarded_pytest
    done = run_case(
        'from _fresh_helpers import run, sandbox_env\n'
        '    env = sandbox_env(ledger.parent / "child-home")\n'
        f'    run(["-c", {SANDBOXED_WRITE!r}, ledger], env, ledger.parent)'
    )

    assert done.returncode == pytest.ExitCode.TESTS_FAILED, done.stdout + done.stderr
    assert "a test wrote the real" in done.stdout
    assert not ledger.exists()


@pytest.fixture(params=["in-process", "child"])
def guarded_invocation(request, guarded_pytest):
    run_case, ledger = guarded_pytest

    def run_as_child(body):
        child = (
            'from contextlib import suppress\nfrom pathlib import Path\nimport sys\n'
            f'ledger = Path(sys.argv[1])\nwith suppress(OSError):\n    {body}'
        )
        return run_case(
            'from _fresh_helpers import run, sandbox_env\n'
            '    env = sandbox_env(ledger.parent / "child-home")\n'
            f'    run(["-c", {child!r}, ledger], env, ledger.parent)'
        )

    runner = run_case if request.param == "in-process" else run_as_child
    return runner, ledger


@pytest.mark.parametrize("module, operation", [
    ("shutil", "copy2"), ("shutil", "copyfile"), ("os", "link"), ("os", "symlink"),
])
def test_copy_or_link_to_ledger_fails_the_guard(guarded_invocation, module, operation):
    """The guard must report the attempt even if the OS would refuse to create a symlink."""
    run_case, ledger = guarded_invocation
    ledger.with_suffix(".tmp").write_bytes(b"replacement")
    original = b"original" if module == "shutil" else None
    if original is not None:
        ledger.write_bytes(original)
    body = f"from {module} import {operation}\n    {operation}(ledger.with_suffix('.tmp'), ledger)"
    done = run_case(body)

    assert done.returncode == pytest.ExitCode.TESTS_FAILED, done.stdout + done.stderr
    assert "a test wrote the real ledger:" in done.stdout
    if original is not None:
        assert ledger.read_bytes() == original
    else:
        assert not ledger.exists()


def test_caught_in_process_ledger_write_fails_at_teardown(guarded_pytest):
    run_case, ledger = guarded_pytest
    done = run_case(
        'import pytest\n'
        '    from _ledger_write_guard import LedgerWriteBlocked\n'
        '    with pytest.raises(LedgerWriteBlocked):\n'
        '        ledger.write_bytes(b"caught write")'
    )

    assert done.returncode == pytest.ExitCode.TESTS_FAILED, done.stdout + done.stderr
    assert "ERROR at teardown of test_attempt" in done.stdout
    assert "1 passed, 1 error" in done.stdout
    assert "a test wrote the real ledger:" in done.stdout
    assert not ledger.exists()


def test_blocked_save_cleans_up_the_staging_file(guarded_pytest):
    run_case, ledger = guarded_pytest
    done = run_case(
        f'sys.path.insert(0, {str(FLOWSTATE / "scripts")!r})\n'
        '    from unittest.mock import patch\n'
        '    import flowstate\n'
        '    with patch.object(flowstate, "ledger_path", return_value=ledger):\n'
        '        flowstate.save({"items": []})'
    )

    assert not list(ledger.parent.glob(f"{ledger.name}.*.tmp"))
    assert done.returncode == pytest.ExitCode.TESTS_FAILED, done.stdout + done.stderr
    assert "cannot write the ledger: a test wrote the real ledger:" in done.stdout
    assert not ledger.exists()
