"""Owned-process checks with disposable processes and independent PID observation."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time

import psutil
import pytest

import bounded_land
import flake
import process_tree
from process_tree import spawn_owned, stop_tree

WAIT_S = 5
POLL_S = 0.02
BLOCK = "import threading; threading.Event().wait(30)"
START_ORPHAN = (
    "import pathlib, subprocess, sys; "
    f"child = subprocess.Popen([sys.executable, '-c', {BLOCK!r}]); "
    "pathlib.Path(sys.argv[1]).write_text(str(child.pid))"
)
START_DETACHED = (
    "import os, pathlib, subprocess, sys; "
    "options = {'creationflags': subprocess.DETACHED_PROCESS} if os.name == 'nt' "
    "else {'start_new_session': True}; "
    f"child = subprocess.Popen([sys.executable, '-c', {BLOCK!r}], **options); "
    "pathlib.Path(sys.argv[1]).write_text(str(child.pid))"
)
SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parents[3]


def stopped(process):
    if process is None:
        return True
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        try:
            if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        threading.Event().wait(POLL_S)
    return False


def clean_up(process):
    if process is None:
        return
    try:
        process.kill()
    except psutil.NoSuchProcess:
        return
    stopped(process)


def process_from(marker):
    try:
        return psutil.Process(int(marker.read_text()))
    except (FileNotFoundError, psutil.NoSuchProcess):
        return None


@pytest.fixture
def orphan(tmp_path):
    marker = tmp_path / "child.pid"
    root = bounded_land.start_process([sys.executable, "-c", START_ORPHAN, str(marker)], tmp_path)
    child = None
    try:
        assert root.wait(timeout=WAIT_S) == 0
        child = process_from(marker)
        assert child is not None
        yield root, child
    finally:
        # Also clean up when running against the original, broken cancellation path.
        bounded_land.stop_process(root)
        clean_up(child)


def test_cancellation_after_parent_exit_stops_grandchild_only(orphan):
    root, grandchild = orphan
    with subprocess.Popen([sys.executable, "-c", BLOCK]) as sibling:
        try:
            bounded_land.stop_process(root)
            assert stopped(grandchild), f"owned grandchild PID {grandchild.pid} survived"
            assert sibling.poll() is None
        finally:
            sibling.kill()


def test_successful_land_preserves_detached_child(tmp_path):
    marker = tmp_path / "detached.pid"
    command = [sys.executable, "-c", START_DETACHED, str(marker)]
    try:
        assert bounded_land.run_step("land", command, tmp_path, bounded_land.Checkpoint()) == 0
        child = process_from(marker)
        assert child is not None
        assert child.status() != psutil.STATUS_ZOMBIE
    finally:
        clean_up(process_from(marker))


def test_real_interrupt_during_checkpoint_cleans_up_after_parent_exit(orphan, tmp_path, monkeypatch):
    root, grandchild = orphan
    checkpoint = bounded_land.Checkpoint()
    original_wait = root.wait

    def wait(*, timeout):
        if timeout == 0:
            raise subprocess.TimeoutExpired("checkpoint probe", timeout)
        return original_wait(timeout)
    monkeypatch.setattr(bounded_land, "start_process", lambda *args: root)
    monkeypatch.setattr(root, "wait", wait)
    checkpoint.remaining = lambda: 0
    checkpoint.report = lambda *args: signal.raise_signal(signal.SIGINT)
    assert bounded_land.run_step("cancellation probe", ["disposable"], tmp_path, checkpoint) == 130
    assert stopped(grandchild)


@pytest.fixture
def failed_launch(tmp_path, monkeypatch, request):
    opened = []
    if os.name != "nt":
        # A POSIX spawn that cannot enter its working directory never runs the command.
        return tmp_path / "absent", "No such file or directory", opened
    import process_tree_windows as windows

    def fail_assignment(job, process):
        opened.append(psutil.Process(process.pid))
        request.addfinalizer(lambda: clean_up(opened[0]))
        raise OSError("injected job assignment failure")

    monkeypatch.setattr(windows, "assign_job", fail_assignment)
    return tmp_path, "injected job assignment failure", opened


def test_failed_launch_never_runs_command(tmp_path, failed_launch):
    cwd, error_text, processes = failed_launch
    marker = tmp_path / "resumed"
    argv = [sys.executable, "-c", "from pathlib import Path; import sys; Path(sys.argv[1]).touch()", str(marker)]
    with pytest.raises(OSError, match=error_text):
        bounded_land.start_process(argv, cwd)
    assert all(stopped(process) for process in processes)
    assert not marker.exists()


@pytest.fixture
def force_backend(monkeypatch):
    if os.name == "nt":
        import process_tree_windows as windows

        monkeypatch.setattr(windows, "assign_job", lambda job, process: False)


def test_force_stop_for_live_owner(tmp_path, force_backend, request):
    argv = [sys.executable, "-c", f"import subprocess, sys; "
            f"print(subprocess.Popen([sys.executable, '-c', {BLOCK!r}]).pid, flush=True); {BLOCK}"]
    child = spawn_owned(argv, cwd=tmp_path, stdout=subprocess.PIPE, text=True)
    request.addfinalizer(child.process.stdout.close)
    request.addfinalizer(lambda: stop_tree(child))
    grandchild = psutil.Process(int(child.process.stdout.readline()))
    request.addfinalizer(lambda: clean_up(grandchild))
    stop_tree(child)
    assert stopped(grandchild)
    assert child.poll() is not None


@pytest.mark.parametrize(("options", "check"), [
    ({"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS},
     lambda pid: psutil.Process(pid).nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS)
] if os.name == "nt" else [
    ({}, lambda pid: os.getsid(pid) == pid)
])
def test_owned_launch_configures_native_process_options(options, check, request):
    child = spawn_owned([sys.executable, "-c", BLOCK], **options)
    request.addfinalizer(lambda: stop_tree(child))
    assert check(child.pid)


def test_owned_launch_preserves_stdio_cwd_and_env(tmp_path, request):
    command = ("import os, sys; print(input()); "
               "print(os.environ['PROCESS_TREE_PROBE'], file=sys.stderr); print(os.getcwd())")
    child = spawn_owned([sys.executable, "-c", command], cwd=tmp_path,
                        env={**os.environ, "PROCESS_TREE_PROBE": "passed"},
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    request.addfinalizer(lambda: stop_tree(child))
    out, err = child.process.communicate("preserved\n", timeout=WAIT_S)
    assert out.splitlines() == ["preserved", str(tmp_path)]
    assert err.splitlines() == ["passed"]


def test_flake_collects_result_and_kills_orphan_holding_output(tmp_path, monkeypatch, request):
    marker = tmp_path / "child.pid"
    (tmp_path / "test_orphan.py").write_text(
        "import pathlib, subprocess, sys\n"
        "def test_disposable():\n"
        f"    child = subprocess.Popen([sys.executable, '-c', {BLOCK!r}])\n"
        f"    pathlib.Path({str(marker)!r}).write_text(str(child.pid))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    request.addfinalizer(lambda: clean_up(process_from(marker)))
    outcomes, _, error = flake.run_once(tmp_path, seed=1, args=[], timeout_s=WAIT_S)
    assert (outcomes, error) == ({"test_orphan::test_disposable": "pass"}, None)
    assert stopped(process_from(marker))


@pytest.fixture(scope="module")
def isolated_scripts(tmp_path_factory):
    target = tmp_path_factory.mktemp("installed skills")
    installer = REPO / "packages/agent-framework/install.py"
    subprocess.run([sys.executable, "-I", str(installer), "install", "--target", str(target)],
                   cwd=target, check=True, capture_output=True, timeout=WAIT_S * 4)
    shipped = target / ".agents/skills/testing/scripts"
    exported = shutil.copytree(shipped, target / "isolated scripts")
    return shipped, exported


@pytest.fixture
def refused_signal(monkeypatch):
    """Make group signals fail with EPERM and let a test choose the platform and the `ps` listing."""
    def refuse(platform, listing):
        def killpg(pid, signum):
            raise PermissionError("injected EPERM")

        monkeypatch.setattr(os, "killpg", killpg, raising=False)
        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(subprocess, "run",
                            lambda argv, **options: subprocess.CompletedProcess(argv, 0, stdout=listing))

    return refuse


@pytest.mark.parametrize("listing", ["4242 Z\n", "4242 Z+\n 4242 ?Es\n", " 999 S\n"],
                         ids=["zombie", "zombie and exiting", "no members"])
def test_macos_refusal_for_an_exited_group_counts_as_gone(refused_signal, listing):
    refused_signal("darwin", listing)
    assert process_tree._signal_group(4242, 0) is False


@pytest.mark.parametrize(("platform", "listing"), [("darwin", "4242 S\n"), ("darwin", "4242 Z\n4242 R+\n"),
                                                   ("linux", "4242 Z\n")],
                         ids=["running", "running beside a zombie", "linux"])
def test_a_refusal_with_a_possibly_running_member_is_an_error(refused_signal, platform, listing):
    refused_signal(platform, listing)
    with pytest.raises(PermissionError, match="injected EPERM"):
        process_tree._signal_group(4242, 0)


@pytest.mark.parametrize("destination", ["installed", "exported"])
def test_entrypoints_import_in_isolation(isolated_scripts, tmp_path, destination):
    source = dict(zip(("installed", "exported"), isolated_scripts))[destination]
    probe = (
        "import pathlib, sys; "
        "path = pathlib.Path(sys.argv[1]); sys.path.insert(0, str(path)); "
        "import bounded_land, deadline, flake, process_tree; "
        "assert all(pathlib.Path(m.__file__).parent == path "
        "for m in [bounded_land, deadline, flake, process_tree]); "
        "print(deadline.run_bounded([sys.executable, '-c', 'print(42)'], 5).output.strip())"
    )
    result = subprocess.run([sys.executable, "-I", "-c", probe, str(source)], cwd=tmp_path,
                            check=True, capture_output=True, text=True, timeout=WAIT_S)
    assert result.stdout.strip() == "42"
