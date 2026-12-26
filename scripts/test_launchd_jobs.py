"""macOS: jobs.ps1 entries marked Mac become launchd agents that run the origin/main copy."""
from pathlib import Path
import plistlib
import subprocess
from types import SimpleNamespace

import pytest

import install_jobs
import launchd_jobs
import run_job
from install_transaction import Plan

ROOT = Path(__file__).resolve().parents[1]
LABEL = "flowstate.worktree-sweep"


class Launchctl:
    """launchctl with one user domain: which labels are loaded, and every change asked for."""
    def __init__(self, loaded=(), fail=()):
        self.loaded, self.fail, self.changes = set(loaded), fail, []

    def __call__(self, command, **_):
        assert command[0] == "launchctl"
        verb = command[1]
        if verb != "print":
            self.changes.append(verb)
        if verb in self.fail:
            return SimpleNamespace(returncode=5, stderr="refused")
        if verb == "bootstrap":
            self.loaded.add(plistlib.loads(Path(command[3]).read_bytes())["Label"])
        label = command[2].rsplit("/", 1)[-1]
        found = verb == "bootstrap" or label in self.loaded
        if verb == "bootout":
            self.loaded.discard(label)
        return SimpleNamespace(returncode=0 if found else 113, stderr="")


class Mac:
    """An account whose home is a temp folder, and whose origin/main copy holds the wrapper."""
    def __init__(self, home):
        self.home, self.refreshed = home, 0
        self.plist = home / "Library/LaunchAgents" / f"{LABEL}.plist"

    def refresh(self, home):
        self.refreshed += 1
        wrapper = home / run_job.CODE / "scripts/run_job.py"
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        wrapper.touch()

    def sync(self, launchctl, check=False, preserve=()):
        plan = Plan()
        ok = launchd_jobs.sync(plan, ROOT, self.home, check=check, preserve=preserve, run=launchctl)
        assert ok is (plan.problems == 0)
        return ok


@pytest.fixture
def mac(monkeypatch, tmp_path):
    machine = Mac(tmp_path)
    monkeypatch.setattr(launchd_jobs, "account", lambda: (501, tmp_path))
    monkeypatch.setattr(launchd_jobs.time, "sleep", lambda _: None)
    monkeypatch.setattr(run_job, "refresh", machine.refresh)
    return machine


def test_the_sweep_and_the_devserver_are_marked_for_macos():
    jobs = launchd_jobs.mac_jobs((ROOT / "scripts/jobs.ps1").read_text(encoding="utf-8-sig"))
    assert jobs == [launchd_jobs.Job("devserver", "scripts/devserver_keeper.py", 5),
                    launchd_jobs.Job("worktree-sweep", "scripts/worktree_sweep.py", 60)]


@pytest.mark.parametrize("body", [
    'Name = "x"; Mac = $true; EveryMinutes = 5; Script = "$JobsRepo\\scripts\\x.ps1"',
    'Name = "x"; Mac = $true; Arguments = "`"$JobsRepo\\scripts\\x.py`""; At = "9:30AM"',
], ids=["powershell-script", "no-interval"])
def test_a_marked_job_launchd_cannot_run_is_an_error(body):
    with pytest.raises(ValueError, match="x"):
        launchd_jobs.mac_jobs(f"$Jobs = @(\n    @{{\n        {body}\n    }}\n)\n")


def test_registration_loads_an_hourly_agent_that_runs_the_refreshed_copy(mac):
    launchctl = Launchctl()
    assert mac.sync(launchctl)
    agent = plistlib.loads(mac.plist.read_bytes())
    assert agent["Label"] == LABEL and agent["StartInterval"] == 3600
    assert agent["ProgramArguments"][1:] == [
        str(mac.home / run_job.CODE / "scripts/run_job.py"), "scripts/worktree_sweep.py"]
    assert LABEL in launchctl.loaded


def test_registration_loads_the_devserver_keeper_every_five_minutes(mac):
    launchctl = Launchctl()
    assert mac.sync(launchctl)
    agent = plistlib.loads(mac.plist.with_name("flowstate.devserver.plist").read_bytes())
    assert agent["Label"] == "flowstate.devserver" and agent["StartInterval"] == 300
    assert agent["ProgramArguments"][1:] == [
        str(mac.home / run_job.CODE / "scripts/run_job.py"), "scripts/devserver_keeper.py"]
    assert "flowstate.devserver" in launchctl.loaded


def test_a_registered_agent_is_left_alone(mac):
    launchctl = Launchctl()
    mac.sync(launchctl)
    launchctl.changes.clear()
    assert mac.sync(launchctl) and mac.sync(launchctl, check=True)
    assert launchctl.changes == []


def test_a_changed_agent_is_reloaded(mac):
    launchctl = Launchctl()
    mac.sync(launchctl)
    mac.plist.write_bytes(plistlib.dumps({"Label": LABEL, "StartInterval": 5}))
    assert not mac.sync(launchctl, check=True)
    launchctl.changes.clear()
    assert mac.sync(launchctl)
    assert launchctl.changes == ["bootout", "bootstrap"]


def test_check_reports_a_missing_agent_and_changes_nothing(mac):
    launchctl = Launchctl()
    assert not mac.sync(launchctl, check=True)
    assert launchctl.changes == [] and not mac.plist.exists() and mac.refreshed == 0


def test_a_refused_registration_is_a_problem(mac):
    assert not mac.sync(Launchctl(fail=("bootstrap",)))


def test_a_job_kept_disabled_must_not_be_loaded(mac):
    launchctl = Launchctl()
    assert mac.sync(launchctl, preserve=("devserver", "worktree-sweep"))
    assert launchctl.changes == [] and not mac.plist.exists()
    assert not mac.sync(Launchctl(loaded=[LABEL]), preserve=("devserver", "worktree-sweep"))


def test_a_home_that_is_not_the_accounts_is_never_registered(mac, monkeypatch):
    # launchd is per account: a test run with HOME redirected must not replace the real agent.
    monkeypatch.setattr(launchd_jobs, "account", lambda: (501, mac.home / "someone"))
    launchctl = Launchctl()
    assert mac.sync(launchctl)
    assert launchctl.changes == [] and not mac.plist.exists()


def test_install_uses_launchd_on_macos(monkeypatch, tmp_path):
    seen = []
    # Only install_jobs sees posix: a global os.name would make Path.home() unusable on Windows.
    monkeypatch.setattr(install_jobs, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(install_jobs.sys, "platform", "darwin")
    monkeypatch.setattr(launchd_jobs, "sync", lambda *a, **kw: seen.append(kw["check"]) or True)
    assert install_jobs.sync_jobs(Plan(), ROOT, check=True, all_jobs=False, isolated=False)
    assert install_jobs.sync_jobs(Plan(), ROOT, check=True, all_jobs=False, isolated=True)
    assert seen == [True]


# ---------- the wrapper ----------

def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.email=t@example.com", "-c", "user.name=t",
                           "-c", "core.hooksPath=", *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A checkout on some session's branch, whose origin/main holds the job."""
    origin, repo = tmp_path / "origin.git", tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
    subprocess.run(["git", "clone", str(origin), str(repo)], check=True, capture_output=True)
    git(repo, "checkout", "-b", "work")
    monkeypatch.setenv("FLOWSTATE_HOME", str(repo))

    def land(code):
        (repo / "job.py").write_text(f"import sys; sys.exit({code} + len(sys.argv) - 1)", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "job")
        git(repo, "push", "origin", "HEAD:main")
    return SimpleNamespace(repo=repo, land=land, home=tmp_path / "home", origin=origin)


def test_each_run_uses_the_job_on_origin_main_and_returns_its_exit_code(checkout):
    checkout.land(3)
    assert run_job.run(checkout.home, ["job.py"]) == 3
    checkout.land(5)
    (checkout.repo / "job.py").write_text("raise SystemExit(9)", encoding="utf-8")
    assert run_job.run(checkout.home, ["job.py", "extra"]) == 6


def test_a_failed_fetch_runs_the_copy_already_there(checkout):
    checkout.land(3)
    run_job.run(checkout.home, ["job.py"])
    checkout.origin.rename(checkout.origin.with_name("away"))
    assert run_job.run(checkout.home, ["job.py"]) == 3


def test_no_copy_at_all_is_a_failure(checkout):
    assert run_job.run(checkout.home, ["job.py"]) != 0
