"""Tests for loadgate's core: state, procs, capacity. Run: python -m pytest testsched/tests/test_lg_core.py"""
import json
import os
import subprocess
import sys
import time

import psutil
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from loadgate import capacity, procs, state  # noqa: E402

GPU_LINE = "NVIDIA GeForce RTX 3060 Ti, 8192, 1351, 7"


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    return state.home()


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True)


# ---- state: home, enabled ----

def test_home_is_the_env_dir_and_is_created(lg_home):
    lg_home.rmdir()
    assert state.home() == lg_home
    assert lg_home.is_dir()


@pytest.mark.parametrize("name", ["LOADGATE", "TESTSCHED", "TW_SLOTS"])
@pytest.mark.parametrize("value", ["off", "OFF", "0", "false", "no"])
def test_every_alias_turns_loadgate_off(name, value):
    assert state.enabled({name: value}) is False


def test_loadgate_is_on_by_default_and_for_other_values():
    assert state.enabled({}) is True
    assert state.enabled({"LOADGATE": "on", "TW_SLOTS": "1"}) is True


@pytest.mark.parametrize("name", ["claim", "run", "status", "fits", "enabled", "Claim"])
def test_the_package_exports_the_spec_5_api(name):
    import loadgate
    assert callable(getattr(loadgate, name))


def test_the_package_report_has_table_and_the_off_switch_is_the_state_one():
    import loadgate
    assert callable(loadgate.report.table)
    assert loadgate.enabled({"TW_SLOTS": "no"}) is False and loadgate.enabled is state.enabled


# ---- state: lock ----

def test_a_fresh_lock_times_out(tmp_path):
    (tmp_path / ".lock").write_text("")
    with pytest.raises(TimeoutError):
        with state.lock(tmp_path, wait=0, sleep=lambda s: None):
            pass


def test_a_15_second_old_lock_is_taken_over(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("")
    old = time.time() - 15
    os.utime(lock, (old, old))
    with state.lock(tmp_path, wait=1):
        assert lock.exists()
    assert not lock.exists()


def test_lock_is_released_when_the_block_raises(tmp_path):
    with pytest.raises(ValueError):
        with state.lock(tmp_path):
            raise ValueError("boom")
    assert not (tmp_path / ".lock").exists()


# ---- state: files ----

def test_atomic_write_then_read_json_round_trips(tmp_path):
    p = tmp_path / "sub" / "x.json"
    state.atomic_write(p, {"a": 1})
    assert state.read_json(p) == {"a": 1}
    assert [f.name for f in p.parent.iterdir()] == ["x.json"]    # no temp file left


@pytest.mark.parametrize("content", [None, "", "{not json", "\x00\x01"])
def test_read_json_is_none_when_unreadable(tmp_path, content):
    p = tmp_path / "x.json"
    if content is not None:
        p.write_text(content, encoding="utf-8")
    assert state.read_json(p) is None


# ---- state: repo_id ----

def make_origin_and_clones(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], check=True, capture_output=True)
    main = tmp_path / "main"
    subprocess.run(["git", "clone", str(origin), str(main)], check=True, capture_output=True)
    (main / "f.txt").write_text("x")
    git("add", "f.txt", cwd=main)
    git("commit", "--no-verify", "-m", "init", cwd=main)    # scratch repo: the global no-commit-on-main hook is moot
    wt = tmp_path / "wt"
    git("worktree", "add", "-b", "feat", str(wt), cwd=main)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(origin), str(other)], check=True, capture_output=True)
    return main, wt, other


def test_repo_id_matches_for_main_worktree_and_clone(tmp_path):
    main, wt, other = make_origin_and_clones(tmp_path)
    assert state.repo_id(main) == state.repo_id(wt) == state.repo_id(other)


def test_repo_id_differs_between_origins(tmp_path):
    main, _, _ = make_origin_and_clones(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    git("init", cwd=elsewhere)
    git("remote", "add", "origin", "https://example.com/a/b.git", cwd=elsewhere)
    assert state.repo_id(elsewhere) != state.repo_id(main)


@pytest.mark.parametrize("url", ["https://GitHub.com/Me/Repo.git", "https://github.com/me/repo/",
                                 "git@github.com:me/repo.git", "https://tok@github.com/me/repo"])
def test_repo_id_normalises_equivalent_urls(tmp_path, url):
    a = tmp_path / "a"
    a.mkdir()
    git("init", cwd=a)
    git("remote", "add", "origin", url, cwd=a)
    b = tmp_path / "b"
    b.mkdir()
    git("init", cwd=b)
    git("remote", "add", "origin", "https://github.com/me/repo", cwd=b)
    assert state.repo_id(a) == state.repo_id(b)


def test_repo_id_is_safe_as_a_folder_name(tmp_path):
    main, _, _ = make_origin_and_clones(tmp_path)
    assert all(c.isalnum() or c in "-_." for c in state.repo_id(main))


# ---- state: event ----

def test_event_appends_one_json_line(lg_home):
    state.event("claim", cls="dev", cpu=2)
    state.event("refuse", cls="study")
    lines = (lg_home / "events.jsonl").read_text(encoding="utf-8").splitlines()
    first, second = json.loads(lines[0]), json.loads(lines[1])
    assert (first["kind"], first["cls"], first["cpu"]) == ("claim", "dev", 2)
    assert second["kind"] == "refuse"
    assert isinstance(first["ts"], float)


def test_event_rotates_past_the_size_cap(lg_home):
    log = lg_home / "events.jsonl"
    log.write_text("x" * 100, encoding="utf-8")
    state.event("claim", max_bytes=50)
    assert (lg_home / "events.jsonl.1").read_text(encoding="utf-8") == "x" * 100
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


# ---- procs ----

def test_alive_true_for_this_process_and_false_for_a_dead_pid():
    me = os.getpid()
    assert procs.alive(me) is True
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert procs.alive(child.pid) is False


def test_alive_false_when_create_time_differs_pid_reuse():
    me = os.getpid()
    assert procs.alive(me, created=procs.created(me)) is True
    assert procs.alive(me, created=procs.created(me) - 3600) is False


def test_created_is_none_for_a_dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert procs.created(child.pid) is None


def test_tree_lists_the_root_and_its_descendants():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert set(procs.tree(os.getpid())) >= {os.getpid(), child.pid}
    finally:
        child.kill()
        child.wait()


def test_tree_of_a_dead_pid_is_empty():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert procs.tree(child.pid) == []


def test_set_priority_lowers_a_child_and_reports_success():
    # Wait for interpreter startup before changing the running child's priority.
    code = "import time; print('ready', flush=True); time.sleep(30)"
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    try:
        assert child.stdout.readline().strip() == b"ready"
        assert procs.set_priority(child.pid, "idle") is True
        want = psutil.IDLE_PRIORITY_CLASS if os.name == "nt" else 19
        assert psutil.Process(child.pid).nice() == want
    finally:
        child.stdout.close()
        child.kill()
        child.wait()


def test_set_priority_is_false_for_a_dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert procs.set_priority(child.pid, "below_normal") is False


# ---- capacity ----

def test_parse_gpu_reads_the_recorded_nvidia_smi_line():
    assert capacity.parse_gpu(GPU_LINE) == {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0,
                                           "vram_used_gb": 1351 / 1024, "util": 7}


@pytest.mark.parametrize("text", ["", "garbage", "name, N/A, N/A, N/A"])
def test_parse_gpu_is_none_for_unusable_output(text):
    assert capacity.parse_gpu(text) is None


def smi_ok(_argv):
    return GPU_LINE + "\n"


def smi_missing(_argv):
    raise FileNotFoundError("nvidia-smi")


def test_read_reports_cpu_ram_and_the_gpu():
    c = capacity.read(force=True, smi=smi_ok)
    assert c["threads"] == psutil.cpu_count()
    assert c["cores"] == (psutil.cpu_count(logical=False) or psutil.cpu_count())
    assert c["ram_gb"] > 0 and c["ram_free_gb"] > 0
    assert c["commit_gb"] >= c["ram_gb"] and c["commit_free_gb"] >= 0
    assert c["gpu"]["name"] == "NVIDIA GeForce RTX 3060 Ti" and c["gpu"]["vram_gb"] == 8.0


def test_read_reports_no_gpu_when_nvidia_smi_is_missing():
    assert capacity.read(force=True, smi=smi_missing)["gpu"] is None


def test_read_serves_the_cache_for_ten_minutes_then_rereads(lg_home):
    calls = []

    def smi(argv):
        calls.append(argv)
        return GPU_LINE

    t0 = 1_000_000.0
    boot = t0 - 10_000
    capacity.read(force=True, smi=smi, now=lambda: t0, boot=lambda: boot)
    assert (lg_home / "capacity.json").is_file()
    capacity.read(smi=smi, now=lambda: t0 + 599, boot=lambda: boot)
    assert len(calls) == 1
    capacity.read(smi=smi, now=lambda: t0 + 601, boot=lambda: boot)
    assert len(calls) == 2


def test_read_rereads_when_the_machine_rebooted_since_the_cache():
    calls = []

    def smi(argv):
        calls.append(argv)
        return GPU_LINE

    t0 = 1_000_000.0
    capacity.read(force=True, smi=smi, now=lambda: t0, boot=lambda: t0 - 5000)
    capacity.read(smi=smi, now=lambda: t0 + 60, boot=lambda: t0 + 30)    # booted after the cache was written
    assert len(calls) == 2


def test_read_rereads_when_the_cache_is_unreadable(lg_home):
    (lg_home / "capacity.json").write_text("{broken", encoding="utf-8")
    assert capacity.read(smi=smi_ok)["gpu"]["vram_gb"] == 8.0


def test_the_nvidia_smi_query_is_the_specified_one():
    seen = []
    capacity.read(force=True, smi=lambda argv: seen.append(argv) or GPU_LINE)
    assert seen[0] == ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu",
                       "--format=csv,noheader,nounits"]
