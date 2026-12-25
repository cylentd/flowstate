"""Tests for multi-system worker fleet configuration, health filtering, and host selection."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from _fresh_helpers import FLOWSTATE, sandbox_env

SCRIPT = FLOWSTATE / "scripts" / "flowstate.py"
SCHEMA = FLOWSTATE / "config.schema.json"


def run_cli(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=sandbox_env(home),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def write_config(home: Path, payload: dict) -> None:
    cfg = home / ".flowstate" / "config.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def multi_fleet_home(tmp_path: Path) -> Path:
    write_config(tmp_path, {
        "worker_environments": [
            {"id": "env-mac-a", "label": "mac-mini", "os": "darwin", "arch": "arm64", "cap": 8,
             "roles": ["implementation", "review", "test", "design"], "tags": ["posix", "ios-sim"]},
            {"id": "env-linux-b", "label": "linux-box", "os": "linux", "arch": "x64", "cap": 12,
             "roles": ["implementation", "review", "test"], "tags": ["posix", "docker"]},
        ],
    })
    return tmp_path


def test_legacy_single_worker_environment_normalizes_into_fleet(tmp_path: Path):
    write_config(tmp_path, {"worker_environment_id": "env-mac-legacy", "worker_environment_cap": 6})
    res = run_cli(tmp_path, "worker-hosts", "--json")
    assert res.returncode == 0, res.stderr
    hosts = json.loads(res.stdout)
    assert len(hosts) == 1
    assert (hosts[0]["id"], hosts[0]["cap"], hosts[0]["eligible"]) == ("env-mac-legacy", 6, True)


def host_states(home: Path, *args: str) -> dict[str, str]:
    """The last word of each `worker-hosts` text line, by machine ID."""
    res = run_cli(home, "worker-hosts", *args)
    assert res.returncode == 0, res.stderr
    return {line.split()[0]: line.split()[-1] for line in res.stdout.splitlines()}


def test_worker_hosts_without_reads_json_says_no_reading_not_ready(multi_fleet_home: Path):
    assert host_states(multi_fleet_home) == {"env-mac-a": "no-reading", "env-linux-b": "no-reading"}


def test_worker_hosts_says_ready_only_for_a_machine_with_a_cpu_reading(multi_fleet_home: Path, tmp_path: Path):
    reads = tmp_path / "reads.json"
    reads.write_text(json.dumps([
        {"environmentId": "env-mac-a", "machine": {"cpuUsedPercent": 0}},
        {"environmentId": "env-linux-b", "machine": {"pressure": "none"}},
    ]), encoding="utf-8")
    assert host_states(multi_fleet_home, "--reads-json", str(reads)) == {
        "env-mac-a": "ready", "env-linux-b": "no-reading"}


def test_select_worker_host_picks_least_loaded_healthy_system(multi_fleet_home: Path, tmp_path: Path):
    reads = tmp_path / "reads.json"
    active = tmp_path / "active.json"
    reads.write_text(json.dumps([
        {"environmentId": "env-mac-a", "machine": {"pressure": {"memory": "none", "cpu": "none"}, "cpuUsedPercent": 45}},
        {"environmentId": "env-linux-b", "machine": {"pressure": {"memory": "none", "cpu": "none"}, "cpuUsedPercent": 12}},
    ]), encoding="utf-8")
    active.write_text(json.dumps({"env-mac-a": 4, "env-linux-b": 2}), encoding="utf-8")
    res = run_cli(multi_fleet_home, "select-worker-host", "--reads-json", str(reads), "--active-json", str(active), "--json")
    assert res.returncode == 0, res.stderr
    picked = json.loads(res.stdout)
    assert (picked["target"], picked["selected"], picked["label"]) == ("remote", "env-linux-b", "linux-box")


def test_select_worker_host_skips_pressured_offline_or_capped_hosts(multi_fleet_home: Path, tmp_path: Path):
    links = tmp_path / "links.json"
    reads = tmp_path / "reads.json"
    links.write_text(json.dumps({"links": [
        {"environmentId": "env-mac-a", "status": "reachable"},
        {"environmentId": "env-linux-b", "status": "offline"},
    ]}), encoding="utf-8")
    reads.write_text(json.dumps([
        {"environmentId": "env-mac-a", "machine": {"pressure": {"memory": "high", "cpu": "none"}}},
    ]), encoding="utf-8")
    res = run_cli(multi_fleet_home, "select-worker-host", "--links-json", str(links), "--reads-json", str(reads), "--json")
    assert res.returncode == 0, res.stderr
    picked = json.loads(res.stdout)
    assert (picked["target"], picked["selected"]) == ("local", None)


def test_empty_links_json_marks_configured_remote_hosts_unreachable(multi_fleet_home: Path, tmp_path: Path):
    empty_links = tmp_path / "empty-links.json"
    empty_links.write_text(json.dumps({"links": []}), encoding="utf-8")
    hosts_res = run_cli(multi_fleet_home, "worker-hosts", "--links-json", str(empty_links), "--json")
    assert hosts_res.returncode == 0, hosts_res.stderr
    hosts = json.loads(hosts_res.stdout)
    assert all(not h["reachable"] and not h["eligible"] and "unreachable" in h["reasons"] for h in hosts)
    pick_res = run_cli(multi_fleet_home, "select-worker-host", "--links-json", str(empty_links), "--json")
    assert pick_res.returncode == 0, pick_res.stderr
    assert json.loads(pick_res.stdout)["target"] == "local"


def test_select_worker_host_filters_by_os_role_and_tag(multi_fleet_home: Path):
    ios = run_cli(multi_fleet_home, "select-worker-host", "--os", "darwin", "--tag", "ios-sim", "--json")
    assert ios.returncode == 0, ios.stderr
    assert json.loads(ios.stdout)["selected"] == "env-mac-a"
    win = run_cli(multi_fleet_home, "select-worker-host", "--os", "windows", "--json")
    assert win.returncode == 0, win.stderr
    assert json.loads(win.stdout)["target"] == "local"


def test_select_worker_host_counts_running_threads_from_t3_thread_list(multi_fleet_home: Path, tmp_path: Path):
    threads = tmp_path / "threads.json"
    rows = [{"environmentId": "env-mac-a", "status": "running"} for _ in range(8)]
    rows.append({"environmentId": "env-linux-b", "status": "completed"})
    threads.write_text(json.dumps({"threads": rows}), encoding="utf-8")
    res = run_cli(multi_fleet_home, "select-worker-host", "--active-json", str(threads), "--json")
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout)["selected"] == "env-linux-b"


def test_config_schema_declares_multi_host_worker_environments():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    user_props = schema["$defs"]["user"]["properties"]
    assert "worker_environments" in user_props
    assert "worker_environment_id" in user_props
    assert "projects" in user_props
    env_props = schema["$defs"]["worker_environment"]["properties"]
    assert {"id", "label", "os", "arch", "cap", "roles", "tags"} <= set(env_props)
