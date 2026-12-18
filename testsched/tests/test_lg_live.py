"""Tests for loadgate's live readers (SPEC 4.1, 6 agent browsers). Run: python -m pytest testsched/tests/test_lg_live.py"""
import http.server
import json
import os
import sys
import threading

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from loadgate import live, state  # noqa: E402

GB = 1024 ** 3
AB_CHROME = r"~\.agent-browser\browsers\chrome-147.0.7727.56\chrome.exe"
AB_PROFILE = r"--user-data-dir=~\AppData\Local\Temp\agent-browser-chrome-06613cf6"
DAEMON = r"\\?\~\AppData\Roaming\npm\node_modules\agent-browser\bin\agent-browser-win32-x64.exe"


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    return state.home()


def row(pid, ppid, name, cmd="", rss_gb=0.0, private_gb=None, cpu_s=0.0):
    private_gb = rss_gb if private_gb is None else private_gb
    return {"pid": pid, "ppid": ppid, "name": name, "cmdline": cmd,
            "rss": int(rss_gb * GB), "private": int(private_gb * GB), "cpu_s": cpu_s}


# ---- process trees ----

def test_tree_use_sums_the_root_and_descendants_only():
    before = [row(10, 1, "python.exe", cpu_s=5.0), row(11, 10, "python.exe", cpu_s=1.0),
              row(12, 11, "node.exe", cpu_s=0.0), row(99, 1, "other.exe", cpu_s=0.0)]
    after = [row(10, 1, "python.exe", rss_gb=1.0, private_gb=1.5, cpu_s=6.0),
             row(11, 10, "python.exe", rss_gb=2.0, private_gb=2.5, cpu_s=3.0),
             row(12, 11, "node.exe", rss_gb=0.5, private_gb=0.5, cpu_s=0.5),
             row(99, 1, "other.exe", rss_gb=9.0, cpu_s=50.0)]
    use = live.tree_use(before, after, 10, window=1.0)
    assert use == {"pids": [10, 11, 12], "cores": pytest.approx(3.5), "rss_gb": pytest.approx(3.5),
                   "private_gb": pytest.approx(4.5)}


def test_tree_use_of_a_gone_root_is_zero():
    assert live.tree_use([], [row(5, 1, "x")], 42, window=1.0) == {"pids": [], "cores": 0.0, "rss_gb": 0.0,
                                                                   "private_gb": 0.0}


def test_tree_use_survives_a_parent_loop():
    after = [row(1, 2, "a", rss_gb=1.0), row(2, 1, "b", rss_gb=1.0)]
    assert live.tree_use(after, after, 1, window=1.0)["pids"] == [1, 2]


def test_process_table_reads_this_process():
    me = {r["pid"]: r for r in live.process_table()}[os.getpid()]
    assert me["rss"] > 0 and me["private"] > 0 and me["cpu_s"] > 0
    assert me["ppid"] == os.getppid()
    assert set(me) == {"pid", "ppid", "name", "cmdline", "rss", "private", "cpu_s"}


# ---- agent browsers ----

def browser_rows():
    return [
        row(39064, 85776, "agent-browser-win32-x64.exe", DAEMON, rss_gb=0.05),
        row(9980, 39064, "chrome.exe", f"{AB_CHROME} --remote-debugging-port=0", rss_gb=0.25),
        row(13364, 9980, "chrome.exe", f"{AB_CHROME} --type=renderer {AB_PROFILE}", rss_gb=0.5),
        row(22448, 9980, "chrome.exe", f"{AB_CHROME} --type=gpu-process {AB_PROFILE}", rss_gb=0.25),
        row(13292, 93992, "agent-browser-win32-x64.exe", DAEMON, rss_gb=0.05),
        row(77696, 13292, "chrome.exe", "chrome.exe --user-data-dir=~\\.tcg-watch\\chrome-profile",
            rss_gb=1.0),
        row(25264, 77696, "chrome.exe", "chrome.exe --type=renderer", rss_gb=1.0),
        # Owner's own Chrome: never an agent browser
        row(72488, 78556, "chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe --restart",
            rss_gb=3.0),
        row(21720, 72488, "chrome.exe", "chrome.exe --type=renderer", rss_gb=2.0),
    ]


def test_browsers_are_grouped_by_session_from_the_pid_files():
    groups = live.group_browsers(browser_rows(), {39064: "gg", 13292: "tcg"})
    assert groups == [
        {"session": "gg", "pids": [9980, 13364, 22448], "ram_gb": pytest.approx(1.0)},
        {"session": "tcg", "pids": [25264, 77696], "ram_gb": pytest.approx(2.0)},
    ]


def test_a_daemon_with_no_pid_file_is_named_by_its_pid():
    groups = live.group_browsers(browser_rows(), {39064: "gg"})
    assert [g["session"] for g in groups] == ["agent-browser:13292", "gg"]


def test_an_orphan_renderer_is_grouped_by_its_agent_browser_profile_dir():
    rows = [row(500, 4, "chrome.exe", f"{AB_CHROME} --type=renderer {AB_PROFILE}", rss_gb=0.75),
            row(501, 4, "chrome.exe", f"{AB_CHROME} --type=gpu-process {AB_PROFILE}", rss_gb=0.25)]
    assert live.group_browsers(rows, {}) == [
        {"session": "agent-browser-chrome-06613cf6", "pids": [500, 501], "ram_gb": pytest.approx(1.0)}]


def test_no_agent_browser_means_no_groups():
    rows = [r for r in browser_rows() if r["pid"] in (72488, 21720)]
    assert live.group_browsers(rows, {}) == []


def test_read_sessions_maps_daemon_pids_to_session_names(tmp_path):
    (tmp_path / "gg.pid").write_text("39064", encoding="utf-8")
    (tmp_path / "tcg.pid").write_text("13292\n", encoding="utf-8")
    (tmp_path / "bad.pid").write_text("nope", encoding="utf-8")
    (tmp_path / "gg.port").write_text("5555", encoding="utf-8")
    assert live.read_sessions(tmp_path) == {39064: "gg", 13292: "tcg"}


def test_read_sessions_of_a_missing_dir_is_empty(tmp_path):
    assert live.read_sessions(tmp_path / "missing") == {}


# ---- ComfyUI queue ----

class _Queue(http.server.BaseHTTPRequestHandler):
    body = b"{}"

    def do_GET(self):    # noqa: N802 (http.server API)
        if self.path != "/queue":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_comfy():
    servers = []

    def start(payload):
        handler = type("Q", (_Queue,), {"body": json.dumps(payload).encode("utf-8")})
        srv = http.server.HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}/queue"

    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def test_comfy_is_busy_while_its_queue_is_running(fake_comfy):
    url = fake_comfy({"queue_running": [[0, "prompt-id", {}]], "queue_pending": []})
    assert live.comfy_busy(url=url) is True


def test_comfy_is_idle_with_an_empty_queue(fake_comfy):
    url = fake_comfy({"queue_running": [], "queue_pending": []})
    assert live.comfy_busy(url=url) is False


def test_comfy_unreachable_is_unknown():
    def refuse(_url, timeout):
        raise OSError("connection refused")
    assert live.comfy_busy(fetch=refuse) is None


def test_comfy_reads_the_local_queue_url_by_default():
    seen = []
    live.comfy_busy(fetch=lambda url, timeout: seen.append(url) or b'{"queue_running": []}')
    assert seen == ["http://127.0.0.1:8188/queue"]


# ---- GPU utilisation ----

def test_three_busy_samples_one_second_apart_mean_busy():
    utils, slept = iter([80, 95]), []
    assert live.gpu_busy(70, lambda: next(utils), slept.append) is True
    assert slept == [1.0, 1.0]


@pytest.mark.parametrize("first,rest,want_sleeps", [(50, [], 0), (12, [], 0), (90, [40], 1), (90, [90, 30], 2)])
def test_any_sample_at_or_under_50_percent_means_not_busy(first, rest, want_sleeps):
    utils, slept = iter(rest), []
    assert live.gpu_busy(first, lambda: next(utils), slept.append) is False
    assert len(slept) == want_sleeps


# ---- memory, snapshot ----

def test_memory_reads_ram_and_commit_headroom():
    m = live.memory()
    assert set(m) == {"ram_free_gb", "commit_free_gb"}
    assert m["ram_free_gb"] > 0 and m["commit_free_gb"] > 0


class Fake:
    """Readers with fixed answers."""

    def __init__(self, before=(), after=None, busy=2.0, ram_free=20.0, commit_free=30.0, gpu=None, utils=(),
                 comfy=False, sessions=None):
        self.tables = [list(before), list(before if after is None else after)]
        self.busy, self.ram_free, self.commit_free = busy, ram_free, commit_free
        self.gpu_reading, self.utils, self.comfy_state = gpu, list(utils), comfy
        self.session_map, self.slept = sessions or {}, []

    def procs(self):
        return self.tables.pop(0) if len(self.tables) > 1 else self.tables[0]

    def cpu_busy(self, window):
        return self.busy

    def memory(self):
        return {"ram_free_gb": self.ram_free, "commit_free_gb": self.commit_free}

    def gpu(self):
        if self.utils and self.gpu_reading:
            return {**self.gpu_reading, "util": self.utils.pop(0)}
        return self.gpu_reading

    def comfy(self):
        return self.comfy_state

    def sessions(self):
        return self.session_map

    def sleep(self, s):
        self.slept.append(s)


def gpu_reading(util, used=1.0):
    return {"name": "RTX", "vram_gb": 8.0, "vram_used_gb": used, "util": util}


def test_snapshot_measures_each_claims_tree_and_reads_live_load():
    before = [row(10, 1, "python.exe", cpu_s=1.0)]
    after = [row(10, 1, "python.exe", rss_gb=3.0, private_gb=4.0, cpu_s=3.0)]
    snap = live.snapshot([{"id": "c1", "pid": 10, "gpu": 0}], Fake(before, after, busy=5.0,
                                                                  gpu=gpu_reading(20, used=2.0)))
    assert snap["cpu_busy"] == 5.0 and snap["ram_free_gb"] == 20.0 and snap["commit_free_gb"] == 30.0
    assert snap["vram_free_gb"] == 6.0 and snap["gpu_util"] == 20 and snap["gpu_busy"] is False
    assert snap["comfy_busy"] is False
    assert snap["use"]["c1"]["cores"] == pytest.approx(2.0) and snap["use"]["c1"]["rss_gb"] == pytest.approx(3.0)


def test_snapshot_samples_gpu_utilisation_three_times_with_no_claim():
    fake = Fake(gpu=gpu_reading(90), utils=[90, 88])
    snap = live.snapshot([], fake)
    assert snap["gpu_busy"] is True and fake.slept == [1.0, 1.0]


def test_snapshot_does_not_sample_the_gpu_while_a_claim_holds_it():
    fake = Fake(gpu=gpu_reading(90), utils=[90, 88])
    snap = live.snapshot([{"id": "r", "pid": 1, "gpu": 1}], fake)
    assert snap["gpu_busy"] is False and fake.slept == []


def test_snapshot_with_no_gpu_leaves_vram_unknown():
    snap = live.snapshot([], Fake(gpu=None))
    assert snap["vram_free_gb"] is None and snap["gpu_util"] is None and snap["gpu_busy"] is False


def test_snapshot_groups_agent_browsers():
    snap = live.snapshot([], Fake(browser_rows(), sessions={39064: "gg", 13292: "tcg"}))
    assert [b["session"] for b in snap["browsers"]] == ["gg", "tcg"]
