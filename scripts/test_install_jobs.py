"""Install registers the scheduler jobs from jobs.ps1 instead of only listing them (#1511)."""

from pathlib import Path
from types import SimpleNamespace

import pytest

import install_jobs
from install_transaction import Plan

ROOT = Path(__file__).resolve().parents[1]


class Runner:
    def __init__(self, code=0):
        self.code, self.calls = code, []

    def __call__(self, command, **_):
        self.calls.append(command)
        return SimpleNamespace(returncode=self.code)


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(install_jobs.os, "name", "nt")


def test_registration_runs_the_register_script_with_the_default_jobs(windows):
    runner, plan = Runner(), Plan()
    assert install_jobs.sync_jobs(plan, ROOT, check=False, all_jobs=False, isolated=False, run=runner)
    command = runner.calls[0]
    assert command[command.index("-Only") + 1].split(",") == install_jobs.default_job_names(ROOT)
    assert str(ROOT / "scripts/register-jobs.ps1") in command
    assert "-Check" not in command


def test_check_mode_registers_nothing(windows):
    runner = Runner()
    install_jobs.sync_jobs(Plan(), ROOT, check=True, all_jobs=False, isolated=False, run=runner)
    assert "-Check" in runner.calls[0]


def test_all_jobs_flag_drops_the_name_filter(windows):
    runner = Runner()
    install_jobs.sync_jobs(Plan(), ROOT, check=False, all_jobs=True, isolated=False, run=runner)
    assert "-Only" not in runner.calls[0]


def test_a_failed_registration_counts_as_a_problem(windows):
    plan = Plan()
    ok = install_jobs.sync_jobs(plan, ROOT, check=False, all_jobs=False, isolated=False, run=Runner(code=1))
    assert (ok, plan.problems) == (False, 1)


def test_isolated_home_never_touches_task_scheduler(windows):
    runner = Runner()
    assert install_jobs.sync_jobs(Plan(), ROOT, check=False, all_jobs=False, isolated=True, run=runner)
    assert runner.calls == []


def test_no_task_scheduler_off_windows(monkeypatch):
    monkeypatch.setattr(install_jobs.os, "name", "posix")
    runner = Runner()
    assert install_jobs.sync_jobs(Plan(), ROOT, check=False, all_jobs=False, isolated=False, run=runner)
    assert runner.calls == []


@pytest.mark.parametrize("body, expected", [
    ('{"install": {"allJobs": true}}', True),
    ('{"install": {"allJobs": false}}', False),
    ('{"install": {"allJobs": "yes"}}', False),
    ('{"store": "x"}', False),
    ("[1]", False),
    ("{not json", False),
])
def test_user_config_can_turn_on_all_jobs(tmp_path, body, expected):
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate/config.json").write_text(body, encoding="utf-8")
    assert install_jobs.configured_all_jobs(tmp_path) is expected


def test_no_user_config_means_default_jobs_only(tmp_path):
    assert install_jobs.configured_all_jobs(tmp_path) is False


def test_docs_no_longer_claim_install_ps1_registers_jobs_unconditionally():
    text = (ROOT / "claude/docs/reference/scheduled-jobs.md").read_text(encoding="utf-8")
    assert "register-jobs.ps1" in text
