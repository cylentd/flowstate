"""Tests for live_checkout_sync.py. Run: python -m pytest scripts/test_live_checkout_sync.py -q

Real git in tmp_path: a bare origin and a clone on main, no network.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import live_checkout_sync as sync  # noqa: E402

LOUD = "LIVE CHECKOUT BEHIND:"


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # Use the same system line-ending policy as the sync process after a fixture pull.
    if "GIT_CONFIG_NOSYSTEM" in os.environ:
        env["GIT_CONFIG_NOSYSTEM"] = os.environ["GIT_CONFIG_NOSYSTEM"]
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(repo, name):
    (repo / name).write_text(name, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "-c", "user.name=T", "-c", "user.email=t@example.test", "commit", "-q", "--no-verify", "-m", name)


@pytest.fixture
def pair(tmp_path):
    origin, live, other = (tmp_path / name for name in ("origin.git", "live", "other"))
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(live))
    commit(live, "base")
    git(live, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", str(origin), str(other))
    return origin, live, other


def advance_origin(other):
    commit(other, "remote")
    git(other, "push", "-q", "origin", "HEAD:main")


def run_sync(live, capsys):
    code = sync.main(["--repo", str(live)])
    return code, capsys.readouterr().out


def test_behind_clean_main_is_fast_forwarded(pair, capsys):
    _, live, other = pair
    advance_origin(other)
    code, out = run_sync(live, capsys)
    assert code == 0 and "fast-forwarded" in out and LOUD not in out
    assert git(live, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")


def test_tracked_change_is_skipped_with_the_loud_line(pair, capsys):
    _, live, other = pair
    advance_origin(other)
    (live / "base").write_text("edited", encoding="utf-8")
    head = git(live, "rev-parse", "HEAD")
    code, out = run_sync(live, capsys)
    assert code == 0 and LOUD in out and "tracked changes" in out and "skipped: tracked changes" in out
    assert git(live, "rev-parse", "HEAD") == head


def test_not_on_main_is_skipped(pair, capsys):
    _, live, other = pair
    advance_origin(other)
    git(live, "checkout", "-q", "-b", "side")
    code, out = run_sync(live, capsys)
    assert code == 0 and LOUD in out and "skipped: not on main" in out


def test_diverged_main_is_skipped(pair, capsys):
    _, live, other = pair
    advance_origin(other)
    commit(live, "local")
    head = git(live, "rev-parse", "HEAD")
    code, out = run_sync(live, capsys)
    assert code == 0 and LOUD in out and "skipped: diverged" in out
    assert git(live, "rev-parse", "HEAD") == head


def test_level_repo_reports_already_level_and_changes_nothing(pair, capsys):
    _, live, _ = pair
    head = git(live, "rev-parse", "HEAD")
    code, out = run_sync(live, capsys)
    assert code == 0 and "already level" in out and LOUD not in out
    assert git(live, "rev-parse", "HEAD") == head


def test_log_option_appends_the_status_line(pair, tmp_path, capsys):
    _, live, _ = pair
    log = tmp_path / "jobs" / "live-checkout-sync.log"
    sync.main(["--repo", str(live), "--log", str(log)])
    sync.main(["--repo", str(live), "--log", str(log)])
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and all("live-checkout-sync:" in line and "already level" in line for line in lines)


def test_log_option_records_a_fetch_failure(pair, tmp_path, capsys):
    origin, live, _ = pair
    git(live, "remote", "set-url", "origin", str(origin) + "-gone")
    log = tmp_path / "live-checkout-sync.log"
    sync.main(["--repo", str(live), "--log", str(log)])
    assert f"{LOUD} {live} cannot fetch origin: " in log.read_text(encoding="utf-8")


def test_jobs_ps1_passes_the_log_path_to_the_script():
    text = (Path(HERE) / "jobs.ps1").read_text(encoding="utf-8")
    assert '--log `"$JobsHome\\.agent-jobs\\live-checkout-sync.log`"' in text


def test_fetch_failure_exits_one_with_the_loud_line(pair, capsys):
    origin, live, _ = pair  # origin path removed: repoint at a missing path (git objects are read-only on Windows)
    git(live, "remote", "set-url", "origin", str(origin) + "-gone")
    code, out = run_sync(live, capsys)
    assert code == 1 and f"{LOUD} {live} cannot fetch origin: " in out
    assert Path(live).is_dir()
