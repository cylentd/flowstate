"""Disposable-process integration coverage for landing cancellation."""
import json
import os
import subprocess
import sys
import time
import venv
from contextlib import suppress
from pathlib import Path
from unittest.mock import Mock

import psutil
import pytest

import bounded_land as subject


@pytest.fixture
def private_python(tmp_path):
    root = tmp_path / "venv"
    venv.create(root, with_pip=False)
    site = next(root.rglob("site-packages"))
    (site / "dependencies.pth").write_text(str(Path(psutil.__file__).parents[1]) + "\n", encoding="utf-8")
    return root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def test_registered_venv_launcher_runs_command(private_python, tmp_path, monkeypatch):
    marker = tmp_path / "started"
    log = tmp_path / "lands.jsonl"
    monkeypatch.setenv("AGENT_TIMELOG", str(log))
    monkeypatch.setattr(sys, "executable", str(private_python))
    command = [sys.executable, "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()", str(marker)]
    with subject.land_run.recording(Path.cwd(), recovery_log=log) as path:
        launcher = subject.start_process(command, tmp_path, path, require_registration=True)
        try:
            subject.land_recovery.track_child(path, launcher.pid)
            result = launcher.wait(timeout=10)
        finally:
            subject.stop_tree(launcher)
    assert result == 0
    assert marker.is_file()


@pytest.fixture
def captured_popen(monkeypatch):
    original_popen = subprocess.Popen

    def captured_process(command, **options):
        options.setdefault("stdout", subprocess.PIPE)
        options.setdefault("stdin", subprocess.PIPE)
        options.setdefault("text", True)
        return original_popen(command, **options)

    monkeypatch.setattr(subject.subprocess, "Popen", captured_process)


@pytest.fixture
def owned_process_tree(tmp_path, captured_popen):
    child_code = "import sys; sys.stdin.read()"
    parent_code = (
        "import subprocess,sys; "
        f"child=subprocess.Popen([sys.executable, '-c', {child_code!r}], stdin=subprocess.PIPE); "
        "print(child.pid, flush=True); sys.stdin.read()"
    )
    process = subject.start_process([sys.executable, "-c", parent_code], tmp_path)
    try:
        child_pid = int(process.process.stdout.readline())
        yield process, child_pid
    finally:
        subject.stop_process(process)
        process.process.stdin.close()
        process.process.stdout.close()


def test_cancellation_reaps_owned_child_and_grandchild(owned_process_tree):
    process, child_pid = owned_process_tree
    subject.stop_process(process)

    assert process.poll() is not None
    if os.name == "nt":
        children = subprocess.run(
            ["tasklist", "/FI", f"PID eq {child_pid}", "/FO", "CSV", "/NH"],
            text=True, capture_output=True, check=True,
        )
        assert f'"{child_pid}"' not in children.stdout
    else:
        child = subprocess.run(["ps", "-o", "stat=", "-p", str(child_pid)], text=True, capture_output=True, check=False)
        assert child.returncode in (0, 1)
        assert not child.stdout.strip() or child.stdout.strip().startswith("Z")


@pytest.fixture
def unpublished_registration(tmp_path, monkeypatch):  # shape: allow private hard-kill probe and teardown
    log = tmp_path / "lands.jsonl"
    marker = tmp_path / "started"
    monkeypatch.setenv("AGENT_TIMELOG", str(log))
    child = "import pathlib,sys; pathlib.Path(sys.argv[1]).touch(); sys.stdin.read()"
    probe = f"""
import json, os, sys
sys.path.insert(0, {str(Path(subject.__file__).resolve().parent)!r})
import bounded_land as land
if os.name == 'nt':
    import process_tree_windows
    process_tree_windows.assign_job = lambda *_: False
def hold(path, pid):
    path.with_suffix('.child.tmp').write_text(json.dumps({{'pid': pid}}))
    print(os.getpid(), pid, flush=True)
    sys.stdin.read()
land.land_recovery.track_child = hold
with land.land_run.recording(land.Path.cwd(), recovery_log=land.land_run.log_path()) as path:
    checkpoint = land.Checkpoint()
    checkpoint.state = path
    land.run_step('probe', [sys.executable, '-c', {child!r}, {str(marker)!r}], land.Path.cwd(), checkpoint)
"""
    with subprocess.Popen([sys.executable, "-c", probe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as runner:
        launcher = None
        try:
            assert runner.stdout.readline().startswith("landing phase: probe:")
            owner_pid, launcher_pid = map(int, runner.stdout.readline().split())
            launcher = psutil.Process(launcher_pid)
            owner = runner if runner.pid == owner_pid else psutil.Process(owner_pid)
            yield owner, launcher, marker, log
        finally:
            with suppress(psutil.NoSuchProcess):
                if launcher is not None and launcher.is_running():
                    launcher.kill()
                    launcher.wait(timeout=10)
            runner.stdin.close()
            runner.wait(timeout=10)


def test_killed_runner_cannot_release_unpublished_command(unpublished_registration):
    runner, launcher, marker, log = unpublished_registration
    runner.kill()
    runner.wait(timeout=10)

    subject.land_recovery.reconcile()
    launcher.wait(timeout=10)

    assert not marker.exists()
    assert json.loads(log.read_bytes())["result"] == "killed"
    assert list(log.parent.glob("land-*.child*")) == []


@pytest.mark.parametrize("error", [psutil.AccessDenied(), OSError("parent vanished")])
def test_direct_registration_survives_unreadable_redirector(tmp_path, monkeypatch, error):
    import land_launch
    path = tmp_path / "land-direct.run"
    subject.land_run.write_state(path, {"owner": {"pid": os.getpid(), "recorded_at": time.time()}})
    subject.land_recovery.track_child(path, os.getpid())
    monkeypatch.setattr(land_launch, "os", type("Windows", (), {"name": "nt", "getpid": os.getpid}))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(psutil.Process, "parent", Mock(side_effect=error))
    assert land_launch.wait_for_registration(path)
