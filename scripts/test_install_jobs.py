"""Install registers the scheduler jobs from jobs.ps1 instead of only listing them (#1511)."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

import install_jobs
from install_transaction import Plan
from powershell_fixture import POWERSHELL

ROOT = Path(__file__).resolve().parents[1]
PROCESS_TIMEOUT_SECONDS = 15


def test_install_schema_accepts_a_list_of_disabled_task_names():
    path = ROOT / "shared/skills/flowstate/config.schema.json"
    user = json.loads(path.read_text(encoding="utf-8"))["$defs"]["user"]
    options = user["properties"]["install"]["properties"]
    assert "preserveDisabledJobs" in options
    assert options["preserveDisabledJobs"]["type"] == "array"
    assert options["preserveDisabledJobs"]["items"]["type"] == "string"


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


@pytest.mark.parametrize("all_jobs, selection_filter", [(False, True), (True, False)])
def test_preservation_is_forwarded_independently_of_selection(windows, all_jobs, selection_filter):
    runner = Runner()
    install_jobs.sync_jobs(Plan(), ROOT, check=True, all_jobs=all_jobs, isolated=False, run=runner,
                           preserve_disabled_jobs=("paused job", "paused personal"))
    command = runner.calls[0]
    assert command[command.index("-PreserveDisabledJobs") + 1] == "paused job,paused personal"
    assert ("-Only" in command) is selection_filter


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
    monkeypatch.setattr(install_jobs.sys, "platform", "linux")
    runner = Runner()
    assert install_jobs.sync_jobs(Plan(), ROOT, check=False, all_jobs=False, isolated=False, run=runner)
    assert runner.calls == []


@pytest.mark.parametrize("body, expected", [
    ('{"install": {"allJobs": true}}', True),
    ('{"install": {"allJobs": false}}', False),
    ('{"store": "x"}', False),
])
def test_user_config_can_turn_on_all_jobs(tmp_path, body, expected):
    write_job_config(tmp_path, body)
    assert install_jobs.configured_jobs(tmp_path) == (expected, ())


def write_job_config(home, body):
    (home / ".flowstate").mkdir()
    (home / ".flowstate/config.json").write_text(body, encoding="utf-8")


@pytest.mark.parametrize("all_jobs", [False, True])
def test_user_config_keeps_preservation_with_either_selection(tmp_path, all_jobs):
    write_job_config(tmp_path, json.dumps({"install": {
        "allJobs": all_jobs, "preserveDisabledJobs": ["paused job", "paused personal"],
    }}))
    assert install_jobs.configured_jobs(tmp_path) == (all_jobs, ("paused job", "paused personal"))


@pytest.mark.parametrize("body, error", [
    ('{"install": {"allJobs": "yes"}}', "install.allJobs"),
    ("[1]", "config.json must contain an object"),
    ("{not json", "invalid JSON"),
    ('{"install": null}', "install must be an object"),
    ('{"install": {"preserveDisableJobs": ["paused job"]}}', "unknown install option"),
    ('{"install": {"preserveDisabledJobs": ["paused job", 1]}}', "install.preserveDisabledJobs"),
    ('{"install": {"preserveDisabledJobs": ["paused,job"]}}', "install.preserveDisabledJobs"),
    ('{"install": {"preserveDisabledJobs": "paused job"}}', "install.preserveDisabledJobs"),
    ('{"install": {"preserveDisabledJobs": [" "]}}', "install.preserveDisabledJobs"),
    ('{"install": {"preserveDisabledJobs": ["paused job"]}, "install": {}}', "duplicate JSON key"),
])
def test_malformed_job_config_is_rejected(tmp_path, body, error):
    write_job_config(tmp_path, body)
    with pytest.raises(ValueError, match=error):
        install_jobs.configured_jobs(tmp_path)


@pytest.mark.parametrize("check", [(), ("--check",)])
def test_explicit_all_jobs_cannot_bypass_malformed_config(tmp_path, check):
    write_job_config(tmp_path, '{"install": {"preserveDisabledJobs": null}}')
    result = subprocess.run([sys.executable, "-B", str(ROOT / "install.py"), "--user-home", str(tmp_path),
                             "--all-jobs", *check], capture_output=True, text=True, timeout=PROCESS_TIMEOUT_SECONDS)
    assert result.returncode == 1
    assert "install.preserveDisabledJobs" in result.stderr


def test_no_user_config_means_default_jobs_only(tmp_path):
    assert install_jobs.configured_jobs(tmp_path) == (False, ())


def test_docs_no_longer_claim_install_ps1_registers_jobs_unconditionally():
    text = (ROOT / "claude/docs/reference/scheduled-jobs.md").read_text(encoding="utf-8")
    assert "register-jobs.ps1" in text


@pytest.fixture
def scheduler_script(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(ROOT / install_jobs.SCRIPT, scripts / "register-jobs.ps1")
    (scripts / "run-job.ps1").touch()
    (scripts / "jobs.ps1").write_text(MOCK_JOBS, encoding="utf-8")
    (scripts / "job-log.ps1").touch()
    return scripts / "register-jobs.ps1"


MOCK_JOBS = """
$JobsRepo = Split-Path $PSScriptRoot -Parent
$Jobs = @(
    @{ Name = "paused job"; Owner = "flowstate"; Script = "first.ps1" }
    @{ Name = "ordinary job"; Owner = "flowstate"; Script = "ordinary.ps1" }
)
function Get-ScheduledTask($TaskName) {
    if ($TaskName -eq "ordinary job") {
        return @{ State = "Ready"; Actions = @{ Arguments = "run-job.ps1 ordinary.ps1" } }
    }
    if ($env:FLOWSTATE_TEST_TASK_STATE -ne "Missing") {
        return @{ TaskName = $TaskName; State = $env:FLOWSTATE_TEST_TASK_STATE }
    }
}
function Get-JobTriggerDrift($job, $task) {
    if ($job.Name -ne "ordinary job") { throw "unexpected drift check for $($job.Name)" }
}
function git { throw "unexpected Git call" }
function New-ScheduledTaskAction { throw "unexpected scheduler mutation" }
function Register-ScheduledTask { throw "unexpected scheduler mutation" }
function Disable-ScheduledTask { throw "unexpected scheduler mutation" }
function Enable-ScheduledTask { throw "unexpected scheduler mutation" }
"""


def run_scheduler(script, monkeypatch, state, *flags):
    monkeypatch.setenv("FLOWSTATE_TEST_TASK_STATE", state)
    return subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                           *flags], capture_output=True, text=True, timeout=PROCESS_TIMEOUT_SECONDS)


@pytest.mark.parametrize("flags", [(), ("-Check", "-Only", "paused job,ordinary job")])
def test_preserved_tasks_are_verified_with_or_without_default_filter(scheduler_script, monkeypatch, flags):
    result = run_scheduler(scheduler_script, monkeypatch, "Disabled",
                           *flags, "-PreserveDisabledJobs", "Paused Job,paused personal")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Paused Job  DISABLED (preserved)" in result.stdout
    assert "paused personal  DISABLED (preserved)" in result.stdout
    assert "OK  job      ordinary job" in result.stdout


@pytest.mark.parametrize("check", [(), ("-Check",)])
@pytest.mark.parametrize("state, detail", [("Ready", "EXPECTED DISABLED"), ("Missing", "NOT REGISTERED")])
def test_preserved_task_reports_wrong_state_without_mutating(scheduler_script, monkeypatch, check, state, detail):
    result = run_scheduler(scheduler_script, monkeypatch, state, *check, "-PreserveDisabledJobs", "paused job",
                           "-Only", "paused job")
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"FIX job      paused job  {detail}" in result.stdout


FLAGGED_JOB = """
$JobsRepo = Split-Path $PSScriptRoot -Parent
$Jobs = @(@{ Name = "flagged job"; Owner = "flowstate"; Script = "python"; Arguments = "wake.py --detect-only" })
function Get-ScheduledTask($TaskName) {
    $actions = $env:FLOWSTATE_TEST_TASK_ARGS -split ";" |
        ForEach-Object { @{ Arguments = "run-job.ps1 python $_" } }
    return @{ State = "Ready"; Actions = @($actions) }
}
function Get-JobTriggerDrift($job, $task) { }
"""


@pytest.mark.parametrize("arguments, code, line", [
    ("wake.py", 1, "FIX job      flagged job"),
    ("wake.py --detect-only", 0, "OK  job      flagged job"),
    ("wake.py --detect-only;wake.py", 1, "FIX job      flagged job"),
])
def test_task_missing_a_declared_argument_is_reported(scheduler_script, monkeypatch, arguments, code, line):
    scheduler_script.with_name("jobs.ps1").write_text(FLAGGED_JOB, encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_TEST_TASK_ARGS", arguments)
    result = run_scheduler(scheduler_script, monkeypatch, "Ready", "-Check")
    assert result.returncode == code, result.stdout + result.stderr
    assert line in result.stdout


def test_missing_preserved_task_stops_repair_of_other_jobs(scheduler_script, monkeypatch):
    result = run_scheduler(scheduler_script, monkeypatch, "Missing", "-PreserveDisabledJobs", "unknown job")
    assert result.returncode == 1
    assert "FIX job      unknown job  NOT REGISTERED" in result.stdout
    assert "ordinary job" not in result.stdout
