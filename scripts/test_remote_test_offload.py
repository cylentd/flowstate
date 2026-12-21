"""Unit tests for opt-in Mac mini remote test offload."""
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

import remote_test_offload as subject

BASE_SHA = "1111111111111111111111111111111111111111"
HEAD_SHA = "2222222222222222222222222222222222222222"


def test_resolve_target_is_disabled_by_default(tmp_path):
    assert subject.resolve_target(None, {}, tmp_path / "missing.json") is None
    assert subject.resolve_target(None, {subject.TOGGLE_ENV: "off"}, tmp_path / "missing.json") is None


def test_resolve_target_reads_config_file_when_opted_in(tmp_path):
    cfg = tmp_path / "remote-tests.json"
    cfg.write_text(json.dumps({"host": "owner@mac-mini", "repo_dir": "~/src/flowstate", "python": "/opt/py"}), encoding="utf-8")
    target = subject.resolve_target("auto", {}, cfg)
    assert target == subject.RemoteTarget(host="owner@mac-mini", repo_dir="~/src/flowstate", python="/opt/py")


def test_resolve_target_prefers_explicit_flag_and_env_overrides(tmp_path):
    cfg = tmp_path / "remote-tests.json"
    cfg.write_text(json.dumps({"host": "from-file", "repo_dir": "~/old"}), encoding="utf-8")
    env = {subject.REPO_ENV: "/srv/flowstate", subject.PYTHON_ENV: "python3.13"}
    target = subject.resolve_target("mac-mini.local", env, cfg)
    assert (target.host, target.repo_dir, target.python) == ("mac-mini.local", "/srv/flowstate", "python3.13")


def test_resolve_target_accepts_host_directly_in_toggle_env(tmp_path):
    target = subject.resolve_target(None, {subject.TOGGLE_ENV: "mac-mini"}, tmp_path / "missing.json")
    assert target.host == "mac-mini"
    assert target.repo_dir == subject.DEFAULT_REPO_DIR


@pytest.mark.parametrize("bad_host", ["", "-oProxyCommand=evil", "host with space", "host;rm -rf /"])
def test_resolve_target_rejects_missing_or_unsafe_host(tmp_path, bad_host):
    with pytest.raises(ValueError):
        subject.resolve_target("auto", {subject.HOST_ENV: bad_host}, tmp_path / "missing.json")


def test_remote_script_verifies_head_and_runs_scoped_suites():
    target = subject.RemoteTarget(host="mac-mini", repo_dir="~/Projects\x2fflowstate", python="python3")
    script = subject.remote_script(target, BASE_SHA, HEAD_SHA, full=False)
    assert f"scripts/run_suites.py --base {BASE_SHA}" in script
    assert f"scripts/impact.py --base {BASE_SHA} --skips testsched" in script
    assert f'if [ "$actual" != {HEAD_SHA} ]' in script
    assert "trap cleanup EXIT" in script


def test_remote_script_refreshes_stale_base_and_verifies_fetch_head():
    target = subject.RemoteTarget(host="mac-mini", repo_dir="~/Projects\x2fflowstate", python="python3")
    script = subject.remote_script(target, BASE_SHA, HEAD_SHA, full=False)
    assert f'git -C "$repo" cat-file -e {BASE_SHA}^{{commit}} 2>/dev/null || git -C "$repo" fetch --quiet origin' in script
    assert 'git -C "$repo" fetch --quiet "$tmp/changes.bundle" HEAD' in script
    assert f'if [ "$fetched" != {HEAD_SHA} ]' in script


def test_remote_script_full_mode_runs_full_suites_without_impact_skip():
    target = subject.RemoteTarget(host="mac-mini")
    script = subject.remote_script(target, BASE_SHA, HEAD_SHA, full=True)
    assert "scripts/run_suites.py --full" in script
    assert "scripts/impact.py" not in script


def test_remote_script_rejects_non_sha_refs():
    target = subject.RemoteTarget(host="mac-mini")
    with pytest.raises(ValueError, match="commit SHA"):
        subject.remote_script(target, "origin/main; rm -rf /", HEAD_SHA)


def test_run_remote_suites_streams_bundle_over_ssh_and_returns_exit_code(tmp_path):
    calls = []
    def fake_runner(cmd, **kw):
        calls.append((cmd, kw))
        if cmd[:4] == ["git", "-C", str(tmp_path), "rev-parse"]:
            return SimpleNamespace(returncode=0, stdout=f"{HEAD_SHA}\n", stderr="")
        if cmd[0] == "git":
            Path(cmd[5]).write_bytes(b"BUNDLE-BYTES")
            return SimpleNamespace(returncode=0, stderr="")
        return SimpleNamespace(returncode=7)
    assert subject.run_remote_suites(tmp_path, subject.RemoteTarget(host="mac-mini"), BASE_SHA, HEAD_SHA, runner=fake_runner) == 7
    assert calls[1][0][:5] == ["git", "-C", str(tmp_path), "bundle", "create"] and calls[1][0][6:] == ["HEAD", f"^{BASE_SHA}"]
    assert calls[2][0][:6] == ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "mac-mini"] and calls[2][1]["input"] == b"BUNDLE-BYTES"


def _git_run(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _make_bundle_repos(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    _git_run(src, "init", "-q", "-b", "trunk")
    (src / "a.txt").write_text("base\n", encoding="utf-8")
    _git_run(src, "add", "a.txt")
    _git_run(src, "commit", "-qm", "base")
    base = _git_run(src, "rev-parse", "HEAD")
    _git_run(tmp_path, "clone", "-q", str(src), str(dst))
    (src / "a.txt").write_text("head\n", encoding="utf-8")
    _git_run(src, "commit", "-qam", "head")
    return src, dst, base, _git_run(src, "rev-parse", "HEAD")


def test_create_bundle_and_fetch_round_trip_in_real_git_repo(tmp_path):
    src, dst, base, head = _make_bundle_repos(tmp_path)
    bundle = subject.create_bundle(src, base, head, tmp_path / "changes.bundle")
    _git_run(dst, "fetch", "--quiet", str(bundle), "HEAD")
    fetched = _git_run(dst, "rev-parse", "FETCH_HEAD")
    assert fetched == head
    wt = tmp_path / "wt"
    _git_run(dst, "worktree", "add", "--detach", "--quiet", str(wt), fetched)
    assert _git_run(wt, "rev-parse", "HEAD") == head
    assert (wt / "a.txt").read_text(encoding="utf-8") == "head\n"


def test_create_bundle_rejects_head_mismatch(tmp_path):
    src, _, base, _ = _make_bundle_repos(tmp_path)
    with pytest.raises(RuntimeError, match="HEAD mismatch"):
        subject.create_bundle(src, base, HEAD_SHA, tmp_path / "changes.bundle")


def test_land_remote_checks_runs_local_gate_before_offload(monkeypatch):
    import land
    stages, offloaded = [], []
    monkeypatch.setattr(land.subprocess, "run", lambda cmd, **kw: SimpleNamespace(returncode=0))
    monkeypatch.setattr(land.land_worktree, "git", lambda repo, *args: BASE_SHA if "origin" in args[-1] else HEAD_SHA)
    monkeypatch.setattr(subject, "run_remote_suites", lambda repo, target, base, head, **kw: offloaded.append((target.host, base, head, kw["full"])) or 0)
    target = subject.RemoteTarget(host="mac-mini")
    assert land._run_remote_checks({}, stages.append, target, full=False) == 0
    assert stages == ["gate", "remote-tests"]
    assert offloaded == [("mac-mini", BASE_SHA, HEAD_SHA, False)]


def test_land_remote_checks_stops_when_local_gate_fails(monkeypatch):
    import land
    monkeypatch.setattr(land.subprocess, "run", lambda cmd, **kw: SimpleNamespace(returncode=1))
    monkeypatch.setattr(subject, "run_remote_suites", lambda *a, **kw: pytest.fail("should not offload"))
    assert land._run_remote_checks({}, lambda s: None, subject.RemoteTarget(host="mac-mini"), full=False) == 1


def test_resolve_targets_reads_multi_host_pool_from_config(tmp_path):
    cfg = tmp_path / "remote-tests.json"
    cfg.write_text(json.dumps({"hosts": [
        {"host": "worker-a", "repo_dir": "~/src/flowstate", "python": "python3.12"},
        "worker-b",
    ]}), encoding="utf-8")
    targets = subject.resolve_targets("auto", {}, cfg)
    assert [t.host for t in targets] == ["worker-a", "worker-b"]
    primary = subject.resolve_target("auto", {}, cfg)
    assert (primary.host, [f.host for f in primary.fallbacks]) == ("worker-a", ["worker-b"])


def test_resolve_targets_accepts_comma_separated_hosts(tmp_path):
    targets = subject.resolve_targets("worker-a, worker-b", {}, tmp_path / "missing.json")
    assert [t.host for t in targets] == ["worker-a", "worker-b"]


def test_run_remote_suites_fails_over_on_ssh_transport_error(tmp_path):
    tried = []
    def fake_runner(cmd, **kw):
        if cmd[0] == "git" and "rev-parse" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{HEAD_SHA}\n", stderr="")
        if cmd[0] == "git":
            Path(cmd[5]).write_bytes(b"BUNDLE")
            return SimpleNamespace(returncode=0, stderr="")
        tried.append(cmd[5])
        return SimpleNamespace(returncode=255 if cmd[5] == "worker-a" else 0)
    target = subject.RemoteTarget(host="worker-a", fallbacks=(subject.RemoteTarget(host="worker-b"),))
    assert subject.run_remote_suites(tmp_path, target, BASE_SHA, HEAD_SHA, runner=fake_runner) == 0
    assert tried == ["worker-a", "worker-b"]


def test_run_remote_suites_does_not_fail_over_on_suite_failure(tmp_path):
    tried = []
    def fake_runner(cmd, **kw):
        if cmd[0] == "git" and "rev-parse" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{HEAD_SHA}\n", stderr="")
        if cmd[0] == "git":
            Path(cmd[5]).write_bytes(b"BUNDLE")
            return SimpleNamespace(returncode=0, stderr="")
        tried.append(cmd[5])
        return SimpleNamespace(returncode=1)
    target = subject.RemoteTarget(host="worker-a", fallbacks=(subject.RemoteTarget(host="worker-b"),))
    assert subject.run_remote_suites(tmp_path, target, BASE_SHA, HEAD_SHA, runner=fake_runner) == 1
    assert tried == ["worker-a"]
