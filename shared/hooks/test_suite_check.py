"""Tests for suite_check: agents may not start a full test suite; only land.ps1 does."""
import base64
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from suite_check import check  # noqa: E402

def _encode(command: str) -> str:
    """PowerShell -EncodedCommand payload: base64 of the UTF-16LE command."""
    return base64.b64encode(command.encode("utf-16-le")).decode("ascii")


def _encode_odd(command: str) -> str:
    """Like _encode with one trailing byte, so a strict UTF-16 decode fails."""
    return base64.b64encode(command.encode("utf-16-le") + b"x").decode("ascii")


REFUSED = [
    # run_suites.py in every launcher
    "python scripts/run_suites.py",
    "python3 scripts/run_suites.py --fast",
    "py -3 .\\scripts\\run_suites.py",
    "python -u ~\\Github\\x\\scripts\\run_suites.py",
    "uv run python scripts/run_suites.py",
    "./scripts/run_suites.py",
    # npm
    "npm run check",
    "npm --prefix ~/Github/demo-app run check",
    "npm run-script check",
    "npm test",
    "npm run test",
    "npm --prefix ../demo-app test",
    "npm test -- --watch",
    "npm test -- tests/",
    # pytest with no target
    "pytest",
    "python -m pytest",
    "py -m pytest",
    "python -m pytest -q",
    "pytest -k foo",
    "pytest -m slow",
    "python -m pytest -k 'a or b' -m smoke -p no:cacheprovider",
    "pytest -k=foo",
    "uv run pytest",
    # pytest with a directory target
    "pytest .",
    "pytest tests/",
    "pytest tests",
    "pytest shared/hooks/",
    "python -m pytest scripts",
    "pytest a/test_x.py tests/",
    "pytest -q --maxfail=1 shared\\hooks",
    # wrappers
    'powershell -Command "python scripts/run_suites.py"',
    'powershell -NoProfile -Command "npm run check"',
    "pwsh -c 'pytest shared/hooks/'",
    "pwsh -Command npm run check",
    'cmd /c "npm test"',
    'cmd /C npm run check',
    "bash -c 'pytest'",
    'bash -lc "python -m pytest ."',
    'sh -c "bash -c \'npm run check\'"',
    'powershell -Command "cd x; npm test"',
    # compound shapes still reach the rule
    "cd repo; npm run check",
    "cd repo && pytest tests/",
    "echo hi | python scripts/run_suites.py",
    "& python scripts/run_suites.py",
    "FOO=1 pytest",
    "env FOO=1 pytest .",
    "echo $(npm run check)",
    # land.ps1 as a mere argument changes nothing
    "pytest tests land.ps1",
    "python scripts/run_suites.py land.ps1",
    "python -m pytest tests land.ps1 -q",
    # versioned python launchers
    "python3.12 -m pytest tests",
    "python3.12 -m pytest",
    "python3.11 scripts/run_suites.py",
    "py -3.12 -m pytest .",
    # uv run options that take a value
    "uv run --with x pytest",
    "uv run --with x --python 3.12 pytest tests/",
    "uv run --with=x pytest",
    # powershell encoded commands, short forms included
    f"powershell -EncodedCommand {_encode('pytest tests')}",
    f"powershell -enc {_encode('npm run check')}",
    f"pwsh -ec {_encode('python scripts/run_suites.py')}",
    f"pwsh -e {_encode('pytest')}",
    # an extra byte breaks a strict UTF-16 decode, but PowerShell still runs the command
    f"powershell -EncodedCommand {_encode_odd('pytest tests #')}",
    f"pwsh -ec {_encode_odd('npm run check')}",
    # an encoded command that is not base64 cannot be checked, so it fails closed
    "powershell -EncodedCommand not-base64!!",
    # land.ps1 after the command text is just an argument, whatever else is on the line
    'pwsh -Command "pytest tests #" -File land.ps1',
    'pwsh -File land.ps1 -Command "pytest tests"',
    # a git alias value that runs a shell command is checked like any other command
    "git -c alias.land='!pytest tests' land",
    "git -calias.x='!npm run check' x",
    "git -C C:/x -c alias.land=!pytest land",
    "git config alias.land '!pytest tests'",
    "git -C C:/x config alias.land '!pytest tests'",
    "git -c core.x=1 config --global alias.land '!pytest tests'",
    # a brace group runs its commands unchanged
    "{ pytest tests; }",
]

ALLOWED = [
    "pytest shared/hooks/test_suite_check.py",
    "pytest shared/hooks/test_suite_check.py::test_x",
    "python -m pytest a/test_a.py b/test_b.py -q",
    "py -m pytest scripts\\test_x.py::TestA::test_b -k foo",
    "pytest -k foo shared/hooks/test_x.py",
    "pytest -p no:cacheprovider test_x.py",
    "pytest --version",
    "uv run pytest tests/test_x.py",
    "npm test -- tests/foo.test.js",
    "npm --prefix ../demo-app test -- src/game.test.ts",
    "npm run test -- a.spec.js",
    "npm run build",
    "npm run lint",
    "npm install",
    "powershell -File ~/Github\x2fagent-config/scripts/land.ps1 -Yes",
    '& "<FLOWSTATE_HOME>\\scripts\\land.ps1" -Yes',
    "git land",
    "git -C ~/Github\x2fagent-config land",
    'powershell -Command "& .\\scripts\\land.ps1 -Yes"',
    "git status",
    "git add scripts/run_suites.py",
    "grep -n pytest README.md",
    "cat scripts/run_suites.py",
    "ls",
    "",
    'git commit -m "npm run check; pytest ."',
    'echo "pytest ."',
    "python script.py",
    "python scripts/other.py",
    "node tests/foo.js",
    'powershell -Command "Get-ChildItem"',
    "bash -c 'ls -la'",
    # pytest value options that take a separate argument
    "pytest --cov-report term file.py",
    "pytest -r A file.py",
    "pytest --junit-xml out.xml file.py",
    "pytest --junitxml out.xml file.py",
    # versioned python launchers with a targeted run
    "python3.12 -m pytest tests/test_x.py",
    "uv run --with x pytest tests/test_x.py",
    # real land commands hold no suite text, so the normal rules allow them (no land exemption)
    "land.ps1 -Yes",
    "pwsh -File scripts/land.ps1 -Yes",
    "powershell -NoProfile -File scripts/land.ps1 -Yes",
    "git -C C:/x -c core.pager=cat land",
    # encoded commands that are fine, or do not decode
    f"powershell -EncodedCommand {_encode('Get-ChildItem')}",
    # git aliases that are not shell commands
    "git -c alias.st=status st",
    "git config alias.co checkout",
    # -e after -File belongs to the script, not to PowerShell
    "powershell -File x.ps1 -e not-base64!!",
    "pwsh -NoProfile -File scripts/x.ps1 -ec abc",
    # a bare !value that is not `git config` is an ordinary argument, not an alias
    "git commit -m '!pytest tests'",
    "git log --grep '!npm run check'",
    # `config` as an argument value is not the subcommand
    'git commit -m config -m "!pytest"',
    "git log --grep config --grep '!pytest'",
    "git -C C:/x commit -m config -m '!pytest tests'",
]


CONFIG_VALUE_NOT_ALIAS = [
    'git config user.name "!pytest"',
    "git -C C:/x config user.name '!pytest tests'",
    "git config --global core.editor '!npm run check'",
]
CONFIG_ALIAS_STILL_REFUSED = [
    "git config --add alias.x '!pytest tests'",
    "git -C C:/x config --global alias.x '!npm run check'",
    "git -c core.x=1 config ALIAS.x '!pytest tests'",
]


@pytest.mark.parametrize("command", CONFIG_VALUE_NOT_ALIAS)
def test_git_config_bang_value_outside_an_alias_key_is_allowed(command):
    assert check(command) is None


@pytest.mark.parametrize("command", CONFIG_ALIAS_STILL_REFUSED)
def test_git_config_bang_value_under_an_alias_key_is_refused(command):
    assert check(command)


@pytest.mark.parametrize("command", REFUSED)
def test_full_suite_commands_are_refused_with_a_one_line_reason(command):
    reason = check(command)

    assert reason, f"expected refusal: {command}"
    assert "\n" not in reason
    assert "land.ps1" in reason
    assert "test files" in reason


@pytest.mark.parametrize("command", ALLOWED)
def test_targeted_and_unrelated_commands_are_allowed(command):
    assert check(command) is None, f"expected allow: {command}"


def test_there_is_no_inline_bypass():
    assert check("SUITE_GUARD=off pytest") is not None
    assert check("env ALLOW_FULL_SUITE=1 npm run check") is not None
