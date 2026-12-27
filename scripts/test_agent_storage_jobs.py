"""AC1 CLI integration. Inspect the child across real process and pipe boundaries."""
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from agent_storage_fixture import MARKER_CHILD, NORMAL, TEMP_KEYS, storage  # noqa: F401


PROBE = """
import json, os, sys
with open("probe.json", "w", encoding="utf-8") as f:
    json.dump([os.getcwd(), sys.argv[1:], [os.environ[k] for k in
               ("TMP", "TEMP", "TMPDIR", "AGENT_SCRATCH")]], f)
sys.exit(37)
"""
STREAM_PROBE = """
import os, sys
print("child stdout", os.environ["AGENT_SCRATCH"])
print("child stderr", file=sys.stderr)
sys.exit(37)
"""


def test_AC1_start_prints_a_fresh_absolute_directory(storage):
    first = Path(storage.success("start", "render-2"))
    second = Path(storage.success("start", "render-2"))
    assert first.is_dir() and second.is_dir()
    assert first.resolve() != second.resolve()
    assert storage.root in first.resolve().parents
    assert storage.root in second.resolve().parents
    assert first.is_absolute() and second.is_absolute()


@pytest.mark.parametrize("bad", ["", ".", "..", "../escaped", r"..\escaped", None, "a/b", "a b", "x:y"])
def test_AC1_rejects_invalid_job_names(storage, bad):
    outside = storage.base / "escaped"
    storage.rejected("job|slug", "start", outside if bad is None else bad)
    assert not outside.exists()
    assert not list(storage.root.iterdir())


@pytest.fixture(params=["start", "run"])
def job(request):
    if request.param == "start":
        return ("start", "render")
    return ("run", "render", "--", sys.executable, "-B", "-c", MARKER_CHILD)


def assert_blocked_job(storage, job, diagnostic):
    before = storage.snapshot()
    storage.rejected(diagnostic, *job)
    assert not (storage.base / "ran").exists()
    assert storage.snapshot() == before


@pytest.mark.parametrize("is_file", [True, False])
def test_AC1_no_fallback_for_unusable_scratch(storage, job, is_file):
    storage.root.rmdir()
    if is_file:
        storage.root.write_bytes(b"do not replace")
    assert_blocked_job(storage, job, "scratch|root|directory")
    assert not storage.root.exists() or storage.root.read_bytes() == b"do not replace"


def test_AC1_redirected_root_cannot_receive_output(storage, job):
    target = storage.base / "target"
    target.mkdir()
    storage.root.rmdir()
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(storage.root))
    else:
        storage.root.symlink_to(target, target_is_directory=True)
    storage.free[target] = NORMAL
    assert_blocked_job(storage, job, "link|junction|reparse|scratch")
    assert not list(target.iterdir())


def test_AC1_linked_ancestor_cannot_redirect_output(storage, job):
    alias = storage.base / "alias"
    alias.symlink_to(storage.home, target_is_directory=True)
    target = storage.home / "scratch"
    target.mkdir()
    root = alias / "scratch"
    storage.configure(scratch_root=str(root))
    storage.free[root] = storage.free[target] = NORMAL
    assert_blocked_job(storage, job, "link|junction|reparse|scratch")
    assert not list(target.iterdir())


def test_AC1_child_inherits_cwd_and_literal_argv_with_private_temp(storage):
    args = ["two words", "&", "%TEMP%", "$HOME", "*.json", "--flag", ""]
    parent = [os.environ[key] for key in TEMP_KEYS]
    signature = inspect.signature(subprocess.Popen)
    with patch("subprocess.Popen", wraps=subprocess.Popen) as spawn:
        result = storage.cli("run", "render", "--", sys.executable, "-B", "-c", PROBE, *args)
    assert result.returncode == 37, result.stderr
    launches = (signature.bind(*c.args, **c.kwargs).arguments for c in spawn.call_args_list)
    assert not any(call.get("shell") for call in launches)
    cwd, argv, temp = json.loads((storage.base / "probe.json").read_text(encoding="utf-8"))
    assert (Path(cwd), argv) == (storage.base, args)
    scratch = Path(temp[0])
    assert scratch.is_absolute() and scratch.is_dir() and storage.root in scratch.resolve().parents
    assert temp == [str(scratch)] * 4
    assert [os.environ[key] for key in TEMP_KEYS] == parent


def run_with_pipes(storage):
    result = storage.piped_run(STREAM_PROBE)
    assert result.returncode == 37, result.stderr
    assert result.stderr == "child stderr\n"
    assert result.stdout.startswith("child stdout ") and result.stdout.count("\n") == 1
    scratch = Path(result.stdout.removeprefix("child stdout ").removesuffix("\n"))
    assert scratch.is_absolute() and scratch.is_dir()
    assert storage.root in scratch.resolve().parents
    return scratch.resolve()


def test_AC1_run_forwards_both_streams_and_uses_fresh_directories(storage):
    first = run_with_pipes(storage)
    second = run_with_pipes(storage)
    assert first != second


def test_AC1_invalid_job_never_launches(storage):
    with patch("subprocess.Popen") as spawn:
        storage.rejected("job|slug", "run", "../bad", "--", sys.executable, "-B", "-c", MARKER_CHILD)
    spawn.assert_not_called()
    assert not (storage.base / "ran").exists()
    assert not list(storage.root.iterdir())
