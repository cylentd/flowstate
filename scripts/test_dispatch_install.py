"""Worker setup reruns the installer on the Flowstate checkout this machine is installed from.

Run: python -m pytest scripts/test_dispatch_install.py -q
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import install_settings
from test_live_checkout_sync import commit, git, pair, sync  # noqa: F401
from testsched.gitproc import using_process_runner

INSTALLER = """import pathlib, sys
pathlib.Path.home().joinpath("ran").write_text(sys.executable, encoding="utf-8")
print("OK  settings same")
print("FIX codex AGENTS.md")
"""
SYNC = Path(__file__).with_name("live_checkout_sync.py")
MAC_PYTHON = Path("/usr/bin/python3")  # Python 3.9 on macOS, older than the one the hooks use.
SYSTEM_PYTHON = MAC_PYTHON if MAC_PYTHON.exists() else Path(sys.executable)
FAILING = 'import sys\nsys.exit("install: AGENTS.md is occupied")\n'


@pytest.fixture
def home(tmp_path, monkeypatch, pair):  # noqa: F811
    """A user whose hooks were installed from the live checkout by this Python."""
    folder = tmp_path / "home"
    (folder / ".flowstate").mkdir(parents=True)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setenv("FLOWSTATE_HOME", str(pair[1]))
    command = f'"{Path(sys.executable).as_posix()}" "{(folder / ".claude/hooks/gate.py").as_posix()}"'
    saved = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": command}]}]}}
    (folder / ".flowstate/claude-settings-baseline.json").write_text(json.dumps(saved), encoding="utf-8")
    return folder


def publish(other, installer):
    """Land this install.py on origin's main."""
    (other / "install.py").write_text(installer, encoding="utf-8")
    git(other, "add", "install.py")
    commit(other, "remote")
    git(other, "push", "-q", "origin", "HEAD:main")


def prepare(live, capsys):
    code = sync.main(["--repo", str(live), "--before-dispatch"])
    return code, capsys.readouterr().out


def test_setup_runs_the_updated_installer_with_the_python_the_hooks_use(pair, home, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    code, output = prepare(live, capsys)
    assert code == 0 and "FIX codex AGENTS.md" in output and "Mac worker setup ready" in output
    assert Path((home / "ran").read_text(encoding="utf-8")).samefile(sys.executable)


def test_setup_runs_the_installer_when_the_checkout_was_already_updated_by_hand(pair, home, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    git(live, "pull", "-q", "--ff-only", "origin", "main")
    code, output = prepare(live, capsys)
    assert code == 0 and "already level" in output and (home / "ran").exists(), output


def test_setup_runs_the_installer_when_the_checkout_path_is_relative(pair, home, monkeypatch, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    monkeypatch.chdir(live.parent)
    code, output = prepare(live.name, capsys)
    assert code == 0 and "FIX codex AGENTS.md" in output


@pytest.mark.parametrize("mode, installs", [(["--before-dispatch"], True), ([], False)])
def test_both_modes_work_with_the_system_python(pair, home, mode, installs):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    done = subprocess.run([SYSTEM_PYTHON, SYNC, "--repo", live, *mode], capture_output=True, text=True)
    assert (done.returncode, "FIX codex AGENTS.md" in done.stdout) == (0, installs), done.stderr


def test_installer_code_that_cannot_load_does_not_block_workers(pair, home, monkeypatch, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    monkeypatch.delattr(install_settings, "BASELINE")
    code, output = prepare(live, capsys)
    assert code == 0 and "Mac worker setup ready" in output
    assert "FLOWSTATE INSTALL OUT OF DATE" in output and "install_settings" in output


def test_failed_install_is_reported_and_does_not_block_workers(pair, home, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, FAILING)
    code, output = prepare(live, capsys)
    assert code == 0 and "Mac worker setup ready" in output
    assert "FLOWSTATE INSTALL OUT OF DATE" in output and "AGENTS.md is occupied" in output


def test_slow_install_is_stopped_and_does_not_block_workers(pair, home, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)

    def hang(argv, **kwargs):
        if str(argv[-1]).endswith("install.py"):
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return subprocess.run(argv, **kwargs)

    with using_process_runner(hang):
        code, output = prepare(live, capsys)
    assert code == 0 and "FLOWSTATE INSTALL OUT OF DATE" in output and "timed out" in output


def test_setup_of_another_project_does_not_run_an_installer(pair, home, tmp_path, monkeypatch, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    monkeypatch.setenv("FLOWSTATE_HOME", str(tmp_path / "flowstate"))
    assert prepare(live, capsys)[0] == 0
    assert not (home / "ran").exists()


@pytest.mark.parametrize("saved, warned", [(None, False), ("{broken", True), ('{"hooks": {}}', False)])
def test_machine_without_a_usable_install_record_is_left_alone(pair, home, capsys, saved, warned):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    record = home / ".flowstate/claude-settings-baseline.json"
    record.unlink() if saved is None else record.write_text(saved, encoding="utf-8")
    code, output = prepare(live, capsys)
    assert (code, "FLOWSTATE INSTALL OUT OF DATE" in output) == (0, warned)
    assert not (home / "ran").exists()


def test_refused_setup_does_not_run_the_installer(pair, home, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    git(live, "switch", "-q", "-c", "side")
    assert prepare(live, capsys)[0] == 1
    assert not (home / "ran").exists()


def test_scheduled_sync_does_not_run_the_installer(pair, home, capsys):  # noqa: F811
    _, live, other = pair
    publish(other, INSTALLER)
    assert sync.main(["--repo", str(live)]) == 0
    assert git(live, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")
    assert not (home / "ran").exists()
