"""Offline receipt checks through the scheduled PowerShell entry point."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JOB = Path("scripts/full-regression.ps1")
WRITER = Path("shared/scripts/full_suite_receipt.py")
SUITE_RUNNER = Path("scripts/run_suites.py")
SLOT_FILES = (Path("shared/skills/testing/scripts/land_slot.py"), Path("shared/skills/testing/scripts/constants_landing.py"))
PRIOR = b'{"completed_at":"2000-01-01T00:00:00Z","result":"pass","land_count":1}\n'
POWERSHELL = shutil.which("powershell") or "pwsh"
# Five sequential runs on a loaded Windows host reached Git p95 1.4 s and job p95 15.0 s.
GIT_TIMEOUT_S = 15
JOB_TIMEOUT_S = 75  # Measured job p95 plus the wrapper's 60 s cleanup budget.
FIRST_PARENT_COUNT = 2  # The synthetic merge and its first parent, excluding the side commit.
RUNNER = """\
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

# Stub admission and timing so the real runner uses only temporary data.
def release():
    if case == "cleanup_error":
        raise RuntimeError("worker cleanup failed")

sys.modules["testsched"] = SimpleNamespace(landtime=None, runner=SimpleNamespace(
    FULL_ENV="TESTSCHED_FULL", claim_workers=lambda *args, **kwargs: (SimpleNamespace(release=release), 1)))
sys.modules["land_run"] = SimpleNamespace(RUN_ENV="AGENT_LAND_RUN", TIMER_ENV="AGENT_LAND_TIMER",
                                          suite_run=lambda root: None,
                                          sweep_orphaned_suite_files=lambda: None)
sys.modules["impact"] = SimpleNamespace()
sys.modules["gate_log"] = SimpleNamespace(git_out=lambda *args: "HEAD", repo_name=lambda root: "jobs-test")
sys.modules["platform_ci"] = SimpleNamespace(evidence=SimpleNamespace(REPORT_DIR="AGENT_CI_REPORT_DIR"))
import suite_runner

def checkout(path, revision):
    subprocess.run(["git", "-C", path, "checkout", "--detach", revision], check=True, capture_output=True)

case = os.environ["FULL_REGRESSION_CASE"]
print("offline full runner", flush=True)
if case == "incomplete":
    raise RuntimeError("runner setup failed")
if case == "changed":
    checkout(".", "HEAD^")
if case == "leftover":
    Path("leftover.txt").write_text("left by a suite", encoding="utf-8")
if case == "lingering":  # a straggler child holds the checkout as its cwd for a few seconds
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"], cwd=".",
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if case in ("transient", "refresh"):
    moving = "." if case == "transient" else os.environ["FULL_REGRESSION_JOBS"]
    head = subprocess.check_output(["git", "-C", moving, "rev-parse", "HEAD"], text=True).strip()
    checkout(moving, "HEAD^")
    print("dataset:", Path("dataset.txt").read_text().strip(), flush=True)
    checkout(moving, head)

failing_child = "import sys; sys.stdout.write('1 suite(s) failed'); sys.exit(1)"
child = failing_child if case in ("fail", "lookalike") else "pass"
suite_runner.suites = lambda: [("synthetic Python suite", [sys.executable, "-c", child])]
suite_runner.testsched_suite = lambda workers: ("synthetic testsched suite", [sys.executable, "-c", "pass"])
run_all = suite_runner.run_all

def run_and_abort(commands, workers):
    run_all(commands, workers)
    os._exit(1)

if case == "lookalike":
    suite_runner.run_all = run_and_abort
status = suite_runner.main(sys.argv[1:])
if case == "locked" and __import__("os").name != "nt":  # no sharing lock here, so drop read permission
    __import__("os").chmod(sys.argv[sys.argv.index("--completion-file") + 1], 0)
elif case == "locked":  # a child holds the marker with no sharing, so the wrapper's read throws
    lock = (
        "import ctypes, sys, time\\n"
        "h = ctypes.windll.kernel32.CreateFileW(sys.argv[1], 0x80000000, 0, None, 3, 0, None)\\n"
        "print('locked' if h not in (0, -1, 0xFFFFFFFF, 2**64 - 1) else 'failed', flush=True)\\n"
        "time.sleep(8)\\n")
    holder = subprocess.Popen([sys.executable, "-c", lock, sys.argv[sys.argv.index("--completion-file") + 1]],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    assert holder.stdout.readline().strip() == "locked"
sys.exit(1 - status if case == "mismatch" else status)
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True,
                          timeout=GIT_TIMEOUT_S).stdout.strip()


@pytest.fixture(scope="module")
def job_seed(job_files):
    repo = job_files
    git(repo, "init", "--quiet", "--template=", "-b", "jobs-test")
    git(repo, "config", "user.name", "Offline job test")
    git(repo, "config", "user.email", "job@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "add", ".")
    git(repo, "commit", "--quiet", "-m", "jobs fixtures")
    side = git(repo, "commit-tree", "HEAD^{tree}", "-m", "side history")
    (repo / "dataset.txt").write_text("pinned", encoding="utf-8")
    git(repo, "add", "dataset.txt")
    tree = git(repo, "write-tree")
    merge = git(repo, "commit-tree", tree, "-p", "HEAD", "-p", side, "-m", "merge")
    git(repo, "reset", "--soft", merge)
    return repo


@pytest.fixture(scope="module")
def job_files(tmp_path_factory):
    repo = tmp_path_factory.mktemp("regression_job")
    for path in (JOB, WRITER, *SLOT_FILES):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, repo / path)
    shutil.copyfile(ROOT / SUITE_RUNNER, repo / "scripts/suite_runner.py")
    (repo / SUITE_RUNNER).write_text(RUNNER, encoding="utf-8")
    (repo / "dataset.txt").write_text("older", encoding="utf-8")
    return repo


@pytest.fixture
def job_checkout(tmp_path, job_seed):
    return shutil.copytree(job_seed, tmp_path / "jobs copy")


@pytest.fixture
def job_paths(tmp_path):
    home = tmp_path / "isolated home"
    logs = home / ".agent-jobs"
    logs.mkdir(parents=True)
    receipt = home / ".flowstate/regression/agent-config.json"
    receipt.parent.mkdir(parents=True)
    return home, logs, receipt


@pytest.fixture
def run_job(tmp_path, job_checkout, job_paths):
    home, logs, receipt = job_paths

    def run(case, *, prior=PRIOR, entry=JOB):
        receipt.write_bytes(prior)
        env = dict(os.environ, USERPROFILE=str(home), HOME=str(home), TEMP=str(tmp_path), TMP=str(tmp_path),
                   TMPDIR=str(tmp_path), FULL_REGRESSION_CASE=case, FULL_REGRESSION_JOBS=str(job_checkout),
                   LAND_SLOTS_HOME=str(tmp_path / "land slots"), PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", entry],
                              cwd=job_checkout, env=env, capture_output=True, text=True, timeout=JOB_TIMEOUT_S)
        log, = logs.glob("full-regression-*.txt")
        data = log.read_bytes()
        encoding = "utf-16" if data.startswith(b"\xff\xfe") else "utf-8-sig"
        return done.returncode, data.decode(encoding), receipt.read_bytes()

    return run


@pytest.mark.parametrize(("result", "exit_code"), [("pass", 0), ("fail", 1)])
def test_completed_full_run_records_first_parent_count(run_job, result, exit_code):
    status, log, contents = run_job(result)
    receipt = json.loads(contents)

    assert status == exit_code
    assert "offline full runner" in log
    assert receipt["result"] == result
    assert receipt["land_count"] == FIRST_PARENT_COUNT
    assert receipt["completed_at"].endswith("Z")


@pytest.mark.parametrize(("result", "exit_code"), [("pass", 0), ("fail", 1)])
def test_nested_job_preserves_runner_exit_and_publishes_receipt(run_job, tmp_path, result, exit_code):
    parent = tmp_path / "parent.ps1"
    parent.write_text(f"& './{JOB.as_posix()}' @args\nexit $LASTEXITCODE\n", encoding="utf-8")

    status, log, contents = run_job(result, entry=parent)

    assert f"full-regression: runner exit {exit_code}, marker '{exit_code}'" in log.splitlines()
    assert status == exit_code
    assert "receipt not published" not in log
    assert json.loads(contents)["result"] == result
    assert json.loads(contents)["land_count"] == FIRST_PARENT_COUNT


def test_job_logs_runner_exit_and_marker_before_comparing_them(run_job):
    status, log, contents = run_job("mismatch")

    assert status == 1
    assert "full-regression: runner exit 1, marker '0'" in log.splitlines()
    assert contents == PRIOR


def test_unreadable_marker_is_logged_and_still_fails_validation(run_job):
    status, log, contents = run_job("locked")

    assert status == 0
    assert "full-regression: runner exit 0, marker unreadable" in log.splitlines()
    assert "runner did not complete (exit 0, marker unreadable)" in log
    assert contents == PRIOR


@pytest.mark.parametrize(("case", "exit_code", "reason"), [
    ("incomplete", 1, "runner did not complete"),
    ("changed", 0, "checkout changed"),
])
def test_unverified_full_run_keeps_prior_receipt(run_job, case, exit_code, reason):
    status, log, contents = run_job(case)

    assert status == exit_code
    assert contents == PRIOR
    assert reason in log


@pytest.mark.parametrize(("case", "evidence"), [
    ("leftover", "?? leftover.txt"),
    ("transient", "checkout: moving from"),
])
def test_changed_checkout_log_names_what_changed(run_job, case, evidence):
    log = run_job(case)[1]

    assert evidence in log


def test_child_summary_lookalike_cannot_publish_after_runner_aborts(run_job):
    status, log, contents = run_job("lookalike")

    assert status == 1
    assert "FAIL synthetic Python suite" in log
    assert "1 suite(s) failed" in log
    assert "synthetic testsched suite" not in log
    assert contents == PRIOR


def test_private_checkout_move_and_return_keeps_prior_receipt(run_job, job_checkout):
    git(job_checkout, "config", "core.logAllRefUpdates", "false")
    status, log, contents = run_job("transient")

    assert status == 0
    assert "dataset: older" in log
    assert contents == PRIOR
    assert "checkout changed" in log


def test_jobs_refresh_cannot_change_the_tested_revision(run_job, job_checkout, tmp_path):
    status, log, contents = run_job("refresh")

    assert status == 0
    assert "dataset: pinned" in log
    assert json.loads(contents)["land_count"] == FIRST_PARENT_COUNT
    assert json.loads(contents)["result"] == "pass"
    assert git(job_checkout, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert list(tmp_path.glob("full-regression-*")) == []


def test_checkout_held_briefly_by_a_straggler_is_still_removed(run_job, job_checkout, tmp_path):
    status, log, contents = run_job("lingering")

    assert status == 0
    assert json.loads(contents)["result"] == "pass"
    assert "cleanup failed" not in log
    assert list(tmp_path.glob("full-regression-*")) == []
    assert git(job_checkout, "worktree", "list", "--porcelain").count("worktree ") == 1


@pytest.mark.parametrize("case", ["cleanup_error", "mismatch"])
def test_unverified_completion_keeps_prior_receipt_and_native_failure(run_job, case):
    status, log, contents = run_job(case)

    assert status == 1
    assert contents == PRIOR
    assert "runner did not complete" in log


def test_receipt_writer_error_is_logged_with_the_runner_status_preserved(run_job):
    unreadable = b"{}"
    status, log, contents = run_job("pass", prior=unreadable)

    assert status == 0
    assert contents == unreadable
    assert "invalid full-suite receipt" in log
    assert "receipt writer exited 2" in log
