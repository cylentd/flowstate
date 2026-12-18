"""Tests for memory_watchdog.py. Run: python -m pytest scripts/test_memory_watchdog.py -q

The watchdog warns at 85% commit and stops ComfyUI and agent-browser Chrome at 90% (the PC hit its
commit limit on 2026-11-26). `decide` and `matching_pids` are pure; `run` takes fakes for every effect,
so no test kills a process or posts to Discord.
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import memory_watchdog as mw  # noqa: E402

MIN = 60
NOW = 1_000_000.0
GB = 1024 ** 3


@pytest.mark.parametrize("pct,last,want", [
    (84.9, None, "ok"),
    (85.0, None, "warn"),
    (89.9, None, "warn"),
    (85.0, NOW - 59 * MIN, "quiet"),
    (85.0, NOW - 60 * MIN, "warn"),
    (90.0, None, "act"),
    (97.0, NOW - 1 * MIN, "act"),
])
def test_decide_thresholds_and_cooldown(pct, last, want):
    assert mw.decide(pct, NOW, last) == want


def P(pid, name, cmd="", path=""):
    return {"pid": pid, "name": name, "cmd": cmd, "path": path}


def test_matching_pids_picks_only_comfyui_and_agent_browser_chrome():
    procs = [
        P(1, "python.exe", r"python C:\ComfyUI\main.py --port 8188"),
        P(2, "python.exe", r"python C:\tools\other.py"),
        P(3, "chrome-headless-shell.exe", ""),
        P(4, "chrome.exe", "", r"C:\Users\x\.agent-browser\browsers\chrome-1\chrome.exe"),
        P(5, "chrome.exe", "", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        P(6, "node.exe", r"node ComfyUI\main.py"),
        P(7, "python", r"python /opt/ComfyUI\main.py"),
    ]
    assert mw.matching_pids(procs) == [1, 3, 4, 7]


def test_matching_pids_tolerates_missing_fields():
    assert mw.matching_pids([{"pid": 9, "name": None, "cmd": None, "path": None}]) == []


class Fakes:
    def __init__(self, readings, procs=()):
        self.readings, self.procs = list(readings), list(procs)
        self.killed, self.posts, self.logs, self.state = [], [], [], {}

    def kwargs(self, last=None):
        self.state = {"last_alert": last} if last is not None else {}
        return dict(measure=lambda: self.readings.pop(0), list_procs=lambda: self.procs,
                    kill=self.killed.append, post=self.posts.append, log=self.logs.append,
                    state=self.state, now=NOW)


def test_run_below_warn_does_nothing_but_log():
    f = Fakes([(40 * GB, 54 * GB)])
    mw.run(**f.kwargs())
    assert (f.killed, f.posts) == ([], []) and len(f.logs) == 1


def test_run_warn_posts_once_and_records_time():
    f = Fakes([(47 * GB, 54 * GB)])  # 87%
    mw.run(**f.kwargs())
    assert len(f.posts) == 1 and f.state["last_alert"] == NOW and f.killed == []


def test_run_warn_inside_cooldown_is_quiet():
    f = Fakes([(47 * GB, 54 * GB)])
    mw.run(**f.kwargs(last=NOW - 10 * MIN))
    assert f.posts == []


def test_run_act_kills_targets_remeasures_and_posts_before_after_even_in_cooldown():
    f = Fakes([(50 * GB, 54 * GB), (30 * GB, 54 * GB)],
              [P(1, "python.exe", r"C:\ComfyUI\main.py"), P(2, "python.exe", "other.py")])
    mw.run(**f.kwargs(last=NOW - 1 * MIN))
    assert f.killed == [1]
    assert len(f.posts) == 1 and "50.0" in f.posts[0] and "30.0" in f.posts[0]


def test_run_act_with_nothing_to_stop_still_posts():
    f = Fakes([(50 * GB, 54 * GB), (50 * GB, 54 * GB)])
    mw.run(**f.kwargs())
    assert f.killed == [] and len(f.posts) == 1


def test_run_post_failure_is_logged_not_raised():
    f = Fakes([(47 * GB, 54 * GB)])
    kw = f.kwargs()

    def boom(_msg):
        raise OSError("no webhook")
    kw["post"] = boom
    mw.run(**kw)
    assert len(f.logs) == 1 and "no webhook" in f.logs[0]


def test_run_act_with_nothing_stopped_posts_once_per_cooldown():
    f = Fakes([(50 * GB, 54 * GB)] * 6)  # two readings per act run
    kw = f.kwargs()
    mw.run(**kw)
    mw.run(**dict(kw, now=NOW + 10 * MIN))
    assert len(f.posts) == 1
    mw.run(**dict(kw, now=NOW + 61 * MIN))
    assert len(f.posts) == 2


def test_run_act_that_stopped_something_always_posts():
    f = Fakes([(50 * GB, 54 * GB), (40 * GB, 54 * GB)], [P(1, "chrome-headless-shell.exe")])
    mw.run(**f.kwargs(last=None))
    kw = f.kwargs()
    f.state["last_act_alert"] = NOW - 1 * MIN
    f.readings = [(50 * GB, 54 * GB), (40 * GB, 54 * GB)]
    mw.run(**kw)
    assert len(f.posts) == 2


def test_kill_builds_taskkill_without_tree_flag():
    assert mw.taskkill_args(42) == ["taskkill", "/F", "/PID", "42"]


def test_main_exception_logs_and_exits_1(tmp_path):
    def broken():
        raise RuntimeError("measure failed")
    code = mw.main(home=str(tmp_path), measure=broken)
    log = (tmp_path / ".agent-jobs" / "memory-watchdog.log").read_text()
    assert code == 1 and "measure failed" in log
