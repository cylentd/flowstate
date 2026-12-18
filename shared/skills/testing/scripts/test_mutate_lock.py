"""Tests for the crash journal and lock in mutate.py, and for what a run does when it is hurt mid-way."""
import base64
import hashlib
import json
import os
import pathlib
import signal
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCRIPT = os.path.join(HERE, "mutate.py")

import mutate  # noqa: E402

SRC = "def f(a):\n    if a < 5:\n        return 1\n    return 2\n"
CRLF = SRC.replace("\n", "\r\n").encode()


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    """No file held, no lock owned and no conflict recorded by an earlier test."""
    monkeypatch.setattr(mutate, "_HELD", {})
    monkeypatch.setattr(mutate, "_WRITTEN", {}, raising=False)
    monkeypatch.setattr(mutate, "_CONFLICTS", [], raising=False)
    monkeypatch.setattr(mutate, "_LOCK", None, raising=False)


@pytest.fixture
def tree(tmp_path):
    """calc.py with CRLF line ends, and a test file that names it; not a git repo."""
    write(tmp_path, {"calc.py": SRC.replace("\n", "\r\n"), "tests/test_calc.py": "import calc\n"})
    return tmp_path


def write(root, files):
    for rel, text in files.items():
        p = pathlib.Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


def valid(path):
    return True


def start(tree, run, *args):
    return mutate.main(["--repo", str(tree), "--files", "calc.py", *args], run=run, valid=valid)


def run_cli(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding="utf-8")


def lock_at(root):
    return pathlib.Path(root) / ".mutate.lock"  # where a directory that is not a git repo keeps it


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def leave_lock(root, pid, held):
    """A lock as a run with this pid wrote it: every held file's original, base64, with its sha256."""
    doc = {"pid": pid, "files": {str(p): base64.b64encode(b).decode() for p, b in held.items()},
           "sha": {str(p): hashlib.sha256(b).hexdigest() for p, b in held.items()}}
    lock_at(root).write_text(json.dumps(doc), encoding="utf-8")


def boom(files):
    raise AssertionError("no test may run while another run's lock is in the way")


# ---------------------------------------------------------------- the crash journal and the lock


def test_a_run_keeps_a_lock_with_its_pid_and_every_held_original_until_it_ends(tree):
    seen = []

    def run(files):
        doc = json.loads(lock_at(tree).read_text(encoding="utf-8"))
        if doc["files"]:  # not the baseline: a mutant is in place
            seen.append((doc["pid"], base64.b64decode(doc["files"][str(tree / "calc.py")])))
        return 0
    start(tree, run, "--max-mutants", "2")
    assert seen and set(seen) == {(os.getpid(), CRLF)}
    assert not lock_at(tree).exists()


def test_a_live_runs_lock_refuses_this_run_and_leaves_the_lock_and_the_file_alone(tree, capsys):
    (tree / "calc.py").write_bytes(b"x = 1 + 2\n")  # the other run's mutant, in place right now
    leave_lock(tree, os.getpid(), {tree / "calc.py": SRC.encode()})
    assert start(tree, boom) == 2
    assert "another mutate.py run holds" in capsys.readouterr().err
    assert (tree / "calc.py").read_bytes() == b"x = 1 + 2\n" and lock_at(tree).exists()


def test_a_dead_runs_lock_is_restored_and_removed_and_the_run_exits_two(tree, capsys):
    (tree / "calc.py").write_bytes(b"x = 1 + 2\n")  # the mutant a killed run left behind
    leave_lock(tree, dead_pid(), {tree / "calc.py": SRC.encode()})
    assert start(tree, boom) == 2
    assert (tree / "calc.py").read_bytes() == SRC.encode() and not lock_at(tree).exists()
    assert "restored" in capsys.readouterr().err


def test_a_lock_whose_original_fails_its_sha_is_not_written_back(tree, capsys):
    (tree / "calc.py").write_bytes(b"x = 1 + 2\n")
    leave_lock(tree, dead_pid(), {tree / "calc.py": SRC.encode()})
    doc = json.loads(lock_at(tree).read_text(encoding="utf-8"))
    doc["sha"][str(tree / "calc.py")] = "0" * 64
    lock_at(tree).write_text(json.dumps(doc), encoding="utf-8")
    assert start(tree, boom) == 2 and (tree / "calc.py").read_bytes() == b"x = 1 + 2\n"
    assert "sha" in capsys.readouterr().err


HANGS = {"m.py": "x = 1 + 2\n", "tests/test_m.py": "import m\n",
         "tests/probe.py": "import time\nif '1 + 2' not in open('m.py').read():\n    time.sleep(60)\n",
         ".testing.json": json.dumps({"mutate": {"timeout_s": 2, "test_command": {"py": "python tests/probe.py"}}})}


def test_a_mutant_that_alone_hangs_past_timeout_s_is_counted_killed(tmp_path):
    write(tmp_path, HANGS)
    doc = json.loads(run_cli("--repo", str(tmp_path), "--files", "m.py", "--max-mutants", "2", "--json").stdout)
    assert doc["files"][0]["status"] == "ok"  # the baseline passed: only the mutants hang
    assert (doc["mutants"], doc["killed"]) == (2, 2)
    assert (tmp_path / "m.py").read_text(encoding="utf-8") == "x = 1 + 2\n"


def test_a_hard_killed_run_leaves_a_mutant_that_the_next_run_restores_first(tmp_path):
    probe = (
        "import json, os\nfrom pathlib import Path\n"
        "if '1 + 2' not in Path('m.py').read_bytes().decode():\n"
        "    owner = json.loads(Path('.mutate.lock').read_bytes())['pid']\n"
        "    os.kill(owner, 9)\n"
    )
    write(tmp_path, {**HANGS, "tests/probe.py": probe})
    first = run_cli("--repo", str(tmp_path), "--files", "m.py")
    assert first.returncode != 0 and (tmp_path / "m.py").read_text(encoding="utf-8") != "x = 1 + 2\n"
    assert lock_at(tmp_path).exists()
    second = run_cli("--repo", str(tmp_path), "--files", "m.py")
    assert second.returncode == 2 and "restored" in second.stderr
    assert (tmp_path / "m.py").read_text(encoding="utf-8") == "x = 1 + 2\n" and not lock_at(tmp_path).exists()


# ---------------------------------------------------------------- crashes, edits and signals during a run


def test_any_other_exception_is_exit_two_with_the_file_and_lock_restored(tree, capsys):
    def run(files):
        if (tree / "calc.py").read_bytes() != CRLF:
            raise RuntimeError("the test runner fell over")
        return 0
    assert start(tree, run) == 2
    assert "mutate: the test runner fell over" in capsys.readouterr().err
    assert (tree / "calc.py").read_bytes() == CRLF and not lock_at(tree).exists()


def test_a_file_edited_during_its_mutant_run_is_not_overwritten_and_the_original_is_kept_beside_it(tree, capsys):
    def run(files):  # the baseline passes; a mutant is in place: the user saves their own edit over it
        if (tree / "calc.py").read_bytes() != CRLF:
            (tree / "calc.py").write_bytes(b"# the user's edit\n")
        return 0
    assert start(tree, run) == 2
    assert (tree / "calc.py").read_bytes() == b"# the user's edit\n"
    assert (tree / "calc.py.mutate-orig").read_bytes() == CRLF
    assert "calc.py.mutate-orig" in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(signal, "SIGBREAK"), reason="SIGBREAK exists on Windows only")
def test_sigbreak_is_trapped_during_a_run_and_restored_after(tree):
    before, seen = signal.getsignal(signal.SIGBREAK), []
    start(tree, lambda f: seen.append(signal.getsignal(signal.SIGBREAK)) or 0, "--max-mutants", "1")
    assert seen and seen[0] is mutate._die and signal.getsignal(signal.SIGBREAK) == before
