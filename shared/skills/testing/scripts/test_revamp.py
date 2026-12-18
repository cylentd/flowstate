"""The revamp window: a dated, named exception to freeze and diff-assertions, never a silent one."""
import datetime
import subprocess

import pytest

import diff_assertions
import freeze
import revamp

CHECKS = [(revamp.freeze_check, freeze), (revamp.assertions_check, diff_assertions)]
REASON = "S3 covers this at the unit level"
FINDING = "tests/test_a.py::test_x changed"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(revamp, "UNTIL", datetime.date.today() + datetime.timedelta(days=1))
    git(tmp_path, "init", "-q", "-b", "base")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "x")
    git(tmp_path, "checkout", "-qb", "work")
    return tmp_path


def on_branch(repo, message):
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def result(check, module, repo, monkeypatch, code=1):
    monkeypatch.setattr(module, "gate_check", lambda root, base, config: (code, [FINDING]))
    return check(str(repo), "base", {})


def test_reason_uses_explicit_date(repo, monkeypatch):
    monkeypatch.setattr(revamp, "UNTIL", datetime.date(2026, 11, 30))
    on_branch(repo, f"x\n\nTest-Revamp: {REASON}")
    assert revamp.reason(str(repo), "base", today=datetime.date(2026, 11, 29)) == REASON
    assert revamp.reason(str(repo), "base", today=datetime.date(2026, 12, 1)) is None


def test_revamp_deadline_is_november_30_2026():
    assert revamp.UNTIL == datetime.date(2026, 11, 30)


@pytest.mark.parametrize("check,module", CHECKS)
def test_a_named_revamp_passes_and_still_shows_the_finding(repo, monkeypatch, check, module):
    on_branch(repo, f"x\n\nTest-Revamp: {REASON}")
    code, lines = result(check, module, repo, monkeypatch)
    assert code == 0
    assert lines == [f"revamp until {revamp.UNTIL}: {REASON}", FINDING]


@pytest.mark.parametrize("check,module", CHECKS)
def test_a_branch_with_no_trailer_stays_protected(repo, monkeypatch, check, module):
    on_branch(repo, "x")
    assert result(check, module, repo, monkeypatch) == (1, [FINDING])


@pytest.mark.parametrize("check,module", CHECKS)
def test_the_window_closes_by_itself(repo, monkeypatch, check, module):
    on_branch(repo, f"x\n\nTest-Revamp: {REASON}")
    monkeypatch.setattr(revamp, "UNTIL", datetime.date.today() - datetime.timedelta(days=1))
    assert result(check, module, repo, monkeypatch) == (1, [FINDING])


def test_a_blank_reason_does_not_count(repo, monkeypatch):
    on_branch(repo, "x\n\nTest-Revamp:   ")
    assert result(revamp.freeze_check, freeze, repo, monkeypatch)[0] == 1


def test_a_check_error_still_stops_the_land(repo, monkeypatch):
    on_branch(repo, f"x\n\nTest-Revamp: {REASON}")
    assert result(revamp.freeze_check, freeze, repo, monkeypatch, code=2) == (2, [FINDING])


def test_a_pass_gets_no_revamp_note(repo, monkeypatch):
    on_branch(repo, f"x\n\nTest-Revamp: {REASON}")
    assert result(revamp.freeze_check, freeze, repo, monkeypatch, code=0) == (0, [FINDING])
