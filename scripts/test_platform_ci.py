import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

import platform_check
from platform_check import invoke, isolated_env
from platform_ci import evidence, smoke


def _load_workflow():
    path = Path(__file__).resolve().parents[1] / ".github/workflows/platform.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


HOSTED_IMAGES = ["ubuntu-latest", "windows-latest", "macos-latest"]


def test_no_trigger_github_blocks_on_a_public_repository_and_no_job_left_for_it():
    workflow = _load_workflow()
    assert set(workflow[True]) == {"pull_request", "schedule", "workflow_dispatch"}
    assert set(workflow["jobs"]) == {"pr", "platform"}


MATRIX_BY_EVENT = re.compile(
    r"\$\{\{\s*fromJSON\(\s*github\.event_name == 'workflow_dispatch'\s*&&\s*'([^']*)'\s*\|\|\s*'([^']*)'\s*\)\s*\}\}")


def _platform_legs(event):
    include = _load_workflow()["jobs"]["platform"]["strategy"]["matrix"]["include"]
    if isinstance(include, list):
        return include
    manual, other = MATRIX_BY_EVENT.fullmatch(include.strip()).groups()
    return json.loads(manual if event == "workflow_dispatch" else other)


@pytest.mark.parametrize("event,images", [("schedule", ["ubuntu-latest", "windows-latest"]),
                                          ("workflow_dispatch", HOSTED_IMAGES)])
def test_platform_legs_for_each_event_are_the_self_hosted_mac_and_these_hosted_images(event, images):
    assert _platform_legs(event) == [
        {"os": "macOS", "runner": ["self-hosted", "macOS"]},
        *({"os": image, "runner": image} for image in images),
    ]


def test_platform_job_runs_every_selected_leg_only_on_schedule_or_manual():
    platform = _load_workflow()["jobs"]["platform"]
    assert platform["runs-on"] == "${{ matrix.runner }}"
    assert platform["strategy"]["fail-fast"] is False
    assert list(platform["strategy"]["matrix"]) == ["include"]
    assert platform["if"] == "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'"


def test_a_merge_to_main_does_not_queue_platform_jobs_ahead_of_pr_checks():
    triggers = _load_workflow()[True]  # YAML 1.1 reads the bare key `on` as true.
    assert "push" not in triggers
    assert triggers["schedule"] == [{"cron": "0 10 * * *"}]


@pytest.mark.parametrize("launcher", ["bin/claude-conductor", "bin/claude-lead"])
def test_shell_launchers_are_executable_in_git(launcher):
    root = Path(__file__).resolve().parents[1]
    entry = subprocess.run(["git", "ls-files", "-s", launcher], cwd=root, capture_output=True, text=True, check=True)
    assert entry.stdout.startswith("100755 ")


def test_only_pr_checks_and_platform_legs_use_github_hosted_runners():
    jobs = _load_workflow()["jobs"]
    hosted = {name: job["runs-on"] for name, job in jobs.items() if "self-hosted" not in job["runs-on"]}
    assert hosted == {"pr": "ubuntu-latest", "platform": "${{ matrix.runner }}"}


@pytest.mark.parametrize("event,legs", [("schedule", 3), ("workflow_dispatch", 4)])
def test_each_platform_leg_uploads_a_distinctly_named_artifact(event, legs):
    platform = _load_workflow()["jobs"]["platform"]
    upload, = (s for s in platform["steps"] if s.get("uses", "").startswith("actions/upload-artifact@"))
    assert upload["with"]["name"] == "platform-${{ matrix.os }}"
    names = [leg["os"].lower() for leg in _platform_legs(event)]
    assert len(names) == len(set(names)) == legs


def test_the_platform_workflow_is_read_only_and_uses_no_secret():
    workflow = _load_workflow()
    assert workflow["permissions"] == {"contents": "read"}
    assert "permissions" not in workflow["jobs"]["platform"]
    assert "secrets." not in yaml.safe_dump(workflow)


def test_pr_job_keeps_the_check_name_branch_protection_requires():
    assert _load_workflow()["jobs"]["pr"]["name"] == "PR Scoped Checks (macOS)"


def test_pr_job_runs_once_on_a_github_hosted_linux_runner():
    pr_job = _load_workflow()["jobs"]["pr"]
    assert pr_job["runs-on"] == "ubuntu-latest"
    assert "strategy" not in pr_job
    assert pr_job["if"] == (
        "github.event_name == 'pull_request' && "
        "github.event.pull_request.head.repo.full_name == github.repository"
    )
    run_scripts = "\n".join(step.get("run", "") for step in pr_job["steps"])
    assert "platform_check.py" not in run_scripts
    assert 'python3 -m venv "$RUNNER_TEMP/pr-venv"' in run_scripts
    assert '"pr-venv" / "bin"' in run_scripts


def test_pr_job_runs_scoped_suites_land_gate_and_impacted_testsched():
    pr_job = _load_workflow()["jobs"]["pr"]
    step = next(s for s in pr_job["steps"] if "scripts/run_suites.py" in s.get("run", ""))
    script = step["run"]
    assert step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    assert "unset GIT_EDITOR" in script
    assert "land_gate.py --repo . --base" in script and "--skip verdict" in script
    assert "scripts/run_suites.py --base" in script
    assert "scripts/impact.py --base" in script and "--skips testsched" in script
    assert "pytest testsched/tests" in script


def test_pr_job_provisions_chromium_for_selected_browser_suites():
    pr_job = _load_workflow()["jobs"]["pr"]
    install = next(s for s in pr_job["steps"] if "pip install" in s.get("run", ""))
    run_step = next(s for s in pr_job["steps"] if "scripts/run_suites.py" in s.get("run", ""))
    assert "python -m playwright install chromium" in install["run"]
    assert install["run"].index("pip install") < install["run"].index("playwright install chromium")
    assert install["env"]["PLAYWRIGHT_BROWSERS_PATH"] == "${{ runner.temp }}/pr-chromium"
    assert run_step["env"]["PLAYWRIGHT_BROWSERS_PATH"] == install["env"]["PLAYWRIGHT_BROWSERS_PATH"]


@pytest.mark.parametrize("command", ['python "~/.claude/hooks/lead-core.py"',
                                      'python "{home}/.claude/hooks/missing.py"'])
def test_install_rejects_a_foreign_or_missing_hook(tmp_path, command):
    hooks = tmp_path / ".claude/hooks"
    hooks.mkdir(parents=True)
    (hooks / "lead-core.py").touch()
    with pytest.raises(ValueError, match="installed lead-core hook"):
        smoke.installed_hook(command.format(home=tmp_path.as_posix()), hooks)


def test_a_successful_exit_without_a_remote_update_is_a_failed_land():
    with pytest.raises(ValueError, match="remote main"):
        smoke.verify_land("expected", {"remote main": "old", "local main": "expected",
                                       "detached HEAD": "expected", "branch": ""})


def test_self_hosted_dependencies_use_a_job_virtual_environment():
    steps = _load_workflow()["jobs"]["platform"]["steps"]
    setups = [s for s in steps if "/setup-" in s.get("uses", "")]
    assert all(s.get("if") == "runner.environment == 'github-hosted'" for s in setups)
    job = yaml.safe_dump(steps, width=10_000)
    assert "-m venv" in job
    assert "--with-deps" not in job


def test_hosted_platform_legs_install_the_same_python_and_node_as_pr_checks():
    jobs = _load_workflow()["jobs"]
    def setups(job):
        return [(s["uses"], s["with"]) for s in jobs[job]["steps"] if "/setup-" in s.get("uses", "")]
    assert setups("platform") == setups("pr")
    steps = jobs["platform"]["steps"]
    last_setup = max(i for i, s in enumerate(steps) if "/setup-" in s.get("uses", ""))
    venv = next(i for i, s in enumerate(steps) if "-m venv" in s.get("run", ""))
    assert last_setup < venv


def test_pr_job_installs_the_python_and_node_its_version_check_accepts():
    steps = _load_workflow()["jobs"]["pr"]["steps"]
    versions = {step["uses"].split("@")[0]: step["with"] for step in steps if "/setup-" in step.get("uses", "")}
    assert versions == {"actions/setup-python": {"python-version": "3.13"}, "actions/setup-node": {"node-version": 24}}


def test_platform_job_clears_reports_left_by_a_cancelled_run_before_checking():
    steps = _load_workflow()["jobs"]["platform"]["steps"]
    script = next(s["run"] for s in steps if "scripts/platform_check.py" in s.get("run", ""))
    assert 'rm -rf "$REPORT_DIR"' in script
    assert script.index('rm -rf "$REPORT_DIR"') < script.index("scripts/platform_check.py")


@pytest.mark.parametrize("job_name", ["pr", "platform"])
def test_runner_bootstraps_shell_and_checks_toolchain_before_installing_packages(job_name):
    steps = _load_workflow()["jobs"][job_name]["steps"]
    job = "\n".join(f"shell: {s.get('shell', '')}\n{s.get('run', '')}" for s in steps)
    if job_name == "platform":
        assert job.index("bin/bash.exe") < job.index("shell: bash")
    else:
        assert "bin/bash.exe" not in job
    assert job.index("sys.version_info") < job.index("-m venv")
    assert job.index("process.versions.node") < job.index("-m venv")
    assert job.index("-m venv") < job.index('>> "$GITHUB_PATH"') < job.index("pip install")
    assert job.index("sys.prefix != sys.base_prefix") < job.index("pip install")


def test_the_full_lane_has_time_to_finish_inside_its_job():
    # A 20 minute cap cut off hosted Windows and macOS runs with suites still unreported.
    assert platform_check.FULL_TIMEOUT >= 40 * 60
    job_seconds = _load_workflow()["jobs"]["platform"]["timeout-minutes"] * 60
    assert job_seconds >= platform_check.FULL_TIMEOUT + 10 * 60


def test_required_suite_must_have_a_report(tmp_path):
    with pytest.raises(ValueError, match="missing.*test_git_land.sh"):
        evidence.read_suite(tmp_path, "scripts/test_git_land.sh", pytest_suite=False)


def test_empty_pytest_report_is_an_error(tmp_path):
    suite = "scripts/test_sample.py"
    evidence.log_path(tmp_path, suite).parent.mkdir()
    evidence.log_path(tmp_path, suite).write_text("passed\n", encoding="utf-8")
    evidence.xml_path(tmp_path, suite).write_text("<testsuite/>", encoding="utf-8")
    with pytest.raises(ValueError, match="no test cases"):
        evidence.read_suite(tmp_path, suite, pytest_suite=True)


def test_a_skip_from_another_test_cannot_borrow_a_native_reason():
    report = [{"suite": "scripts/test_guard_status.py", "name": "test_portable_parser",
               "outcome": "skipped", "reason": "Windows NetSecurity firewall query"}]
    with pytest.raises(ValueError, match="unexpected skip.*test_portable_parser"):
        evidence.verify_skips(report, platform="linux")


@pytest.mark.parametrize("platform,expected", [("linux", True), ("win32", False)])
def test_native_skip_is_verified_against_suite_test_reason_and_platform(platform, expected):
    row = {"suite": "scripts/test_guard_status.py", "outcome": "skipped",
           "name": "test_the_real_rule_check_is_what_runs_when_nothing_replaces_it",
           "reason": "Windows NetSecurity firewall query"}
    assert evidence.expected_skip(row, platform) is expected


@pytest.mark.parametrize("output", [b"fixture output", "fixture output"])
def test_timeouts_keep_the_original_error_and_partial_output(tmp_path, monkeypatch, output):
    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired("fixture", 1, output=output)

    monkeypatch.setattr(subprocess, "run", timed_out)
    log = tmp_path / "timeout.log"
    with pytest.raises(subprocess.TimeoutExpired, match="fixture.*timed out"):
        invoke({}, log, "fixture")
    assert "fixture output" in log.read_text(encoding="utf-8")

@pytest.mark.parametrize("job_name", ["pr", "platform"])
def test_checkout_does_not_persist_credentials_and_fetches_history(job_name):
    steps = _load_workflow()["jobs"][job_name]["steps"]
    checkout, = (step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] is False
    assert checkout["with"]["fetch-depth"] == 0


def test_a_bare_python_in_the_isolated_lane_is_the_job_interpreter(tmp_path, monkeypatch):
    """git's directory holds a system python without the test packages; it must not come first."""
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path / "windows"))
    suffix = ".exe" if os.name == "nt" else ""
    system, venv = tmp_path / "system", tmp_path / "venv"
    for path in (system / f"git{suffix}", system / f"python{suffix}", venv / f"python{suffix}"):
        path.parent.mkdir(exist_ok=True)
        path.write_text("", encoding="utf-8")
        path.chmod(0o755)
    paths = {"git": str(system / f"git{suffix}"), "bash": str(system / f"git{suffix}"),
             "python": str(venv / f"python{suffix}")}

    _, env = isolated_env(tmp_path / "lane", paths, tmp_path / "browsers")

    assert Path(shutil.which("python", path=env["PATH"])).parent == venv


@pytest.mark.parametrize("name", ["test_a_server_that_dies_after_the_first_answer_is_not_trusted",
                                  "test_stopping_a_group_the_os_refuses_to_signal_does_not_raise"])
@pytest.mark.parametrize("platform,expected", [("win32", True), ("linux", False), ("darwin", False)])
def test_a_posix_process_group_skip_is_native_only_on_windows(name, platform, expected):
    row = {"suite": "shared/skills/bug-bounty/scripts/test_history_server.py", "name": name,
           "outcome": "skipped", "reason": "needs POSIX process groups"}
    assert evidence.expected_skip(row, platform) is expected
    assert evidence.expected_skip({**row, "name": "test_another"}, platform) is False
    assert evidence.expected_skip({**row, "reason": "fixture absent"}, platform) is False


@pytest.fixture
def lane_leaving_a_held_file(tmp_path, monkeypatch):
    """Stubbed lanes each leave a file that cannot be removed, as a Windows straggler does."""
    unlink = os.unlink

    def held(path, *args, **kwargs):
        if os.path.basename(path) == "held-by-a-straggler":
            raise PermissionError(32, "used by another process", str(path))
        unlink(path, *args, **kwargs)

    stubs = {"tools": dict, "browser_cache": lambda: tmp_path / "browsers",
             "run_lane": lambda root, *_: (root.mkdir(), (root / "held-by-a-straggler").touch())}
    for name, stub in stubs.items():
        monkeypatch.setattr(platform_check, name, stub)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setattr(os, "unlink", held)


def test_a_scratch_file_still_held_at_exit_does_not_fail_the_lanes(tmp_path, lane_leaving_a_held_file):
    """Removing the scratch tree must not replace the lane results."""
    assert platform_check.main([str(tmp_path / "reports")]) == 0


def test_windows_platform_uses_short_job_scratch_on_checkout_volume():
    steps = _load_workflow()["jobs"]["platform"]["steps"]
    step = next(s for s in steps if "scripts/platform_check.py" in s.get("run", ""))
    assert step["env"]["TMPDIR"] == "${{ runner.temp }}"


def test_isolated_git_can_stage_a_nested_installer_worktree_path(tmp_path):
    paths = {"git": shutil.which("git"), "bash": platform_check.run_suites.git_bash()}
    _, env = isolated_env(tmp_path / "lane", paths, tmp_path / "browsers")
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    nested = repo.joinpath(*(["portable home"] * 20), "schema.xsd")
    nested.parent.mkdir(parents=True)
    nested.touch()
    subprocess.run(["git", "add", "."], cwd=repo, env=env, check=True)
    staged = subprocess.check_output(["git", "ls-files"], cwd=repo, env=env, text=True)
    assert staged.strip() == nested.relative_to(repo).as_posix()
