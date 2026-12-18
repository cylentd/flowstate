"""git_land marks its push, so the global pre-push hook lets a `ts.py land` through to main."""
import pathlib
import subprocess

import pytest

from testsched import gitproc

GIT_LAND = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "git-land.sh"
OLDER_GIT_LAND = """\
#!/usr/bin/env bash
set -euo pipefail
base="${1:-main}"
git fetch --quiet origin "$base"
git push --quiet origin "HEAD:refs/heads/$base"
"""


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("AGENT_TIMELOG", str(tmp_path / "lands.jsonl"))
    monkeypatch.delenv("AGENT_LAND_RUN", raising=False)
    monkeypatch.delenv("AGENT_LAND_TIMER", raising=False)


def _commit(root, files, message):
    for name, content in files.items():
        (root / name).write_text(content, encoding="utf-8")
    _git(root, "add", *files)
    _git(root, "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def pinned_repo(tmp_path, isolated_git):
    origin, main, wt = tmp_path / "origin.git", tmp_path / "main", tmp_path / "wt"
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "--quiet", str(origin), str(main)], check=True)
    _git(main, "config", "alias.land", f"!bash '{GIT_LAND.as_posix()}'")
    base = _commit(main, {"base.txt": "base\n", ".testing.json": '{"mutate": {"floor": 50}}\n'}, "base")
    _git(main, "push", "-q", "origin", "HEAD:main")
    _git(main, "worktree", "add", "-q", "-b", "task", str(wt), "origin/main")
    return origin, main, wt, base, _commit(wt, {"feat.txt": "feat\n"}, "task")


def test_run_replaces_invalid_utf8_and_preserves_exit_code(tmp_path):
    child = (
        "import sys; sys.stdout.buffer.write(b'caf\\xc3\\xa9 \\x81\\x8d\\x8f\\x90\\x9d'); "
        "sys.stderr.write('stderr'); sys.exit(7)"
    )

    code, output = gitproc.run(["python", "-c", child], tmp_path)

    assert code == 7
    assert output == "caf\u00e9 \ufffd\ufffd\ufffd\ufffd\ufffdstderr"


@pytest.mark.parametrize("capture", ["run", "git_raw"])
@pytest.mark.parametrize("stdout, stderr", [(None, "captured"), ("captured", None)])
def test_capture_helpers_treat_missing_streams_as_empty(tmp_path, monkeypatch, capture, stdout, stderr):
    def completed_process(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout, stderr)

    monkeypatch.setattr(gitproc.subprocess, "run", completed_process)

    result = gitproc.run(["python"], tmp_path) if capture == "run" else gitproc.git_raw(tmp_path, "status")

    assert result == (0, "captured")


def test_git_raw_returns_text_when_a_real_git_child_prints_invalid_utf8(tmp_path):
    gitproc.git_raw(tmp_path, "init", "-q")
    blob = subprocess.run(["git", "-C", str(tmp_path), "hash-object", "-w", "--stdin"],
                          input=b"caf\xc3\xa9 \x81\x8d\x8f\x90\x9d\n", capture_output=True, check=True)
    sha = blob.stdout.decode().strip()

    code, out = gitproc.git_raw(tmp_path, "cat-file", "blob", sha)

    assert code == 0
    assert out.startswith("café")


def test_git_land_runs_git_land_with_the_land_marker_set(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LAND_VIA", raising=False)
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "alias.land", "!echo via=$LAND_VIA"], check=True)

    code = gitproc.git_land(tmp_path)

    assert code == 0
    assert "via=ts.py" in capsys.readouterr().out


def test_git_land_refuses_checked_head_mismatch(pinned_repo):
    origin, _, wt, base, _ = pinned_repo

    code = gitproc.git_land(wt, checked_head="0" * 40, checked_base=base)

    assert code == 1
    assert _git(origin, "rev-parse", "main") == base


def test_git_land_refuses_checked_base_mismatch(pinned_repo):
    origin, main, wt, base, head = pinned_repo
    (main / "upstream.txt").write_text("moved\n", encoding="utf-8")
    _git(main, "add", "upstream.txt")
    _git(main, "commit", "-qm", "upstream")
    _git(main, "push", "-q", "origin", "HEAD:main")
    moved = _git(origin, "rev-parse", "main")

    code = gitproc.git_land(wt, checked_head=head, checked_base=base)

    assert code == 3
    assert _git(origin, "rev-parse", "main") == moved


def test_git_land_suppresses_floor_proposal_when_pinned(pinned_repo, tmp_path, monkeypatch):
    origin, _, wt, base, head = pinned_repo
    skill, called = tmp_path / "skill", tmp_path / "floor_called"
    skill.mkdir()
    script = f"from pathlib import Path\nPath({str(called)!r}).write_text('x')\nprint('{{\"mutate\": {{\"floor\": 99}}}}')\n"
    (skill / "milestone.py").write_text(script, encoding="utf-8")
    monkeypatch.setenv("TESTING_SKILL", str(skill))

    code = gitproc.git_land(wt, checked_head=head, checked_base=base)

    assert code == 0
    assert _git(origin, "rev-parse", "main") == head
    assert not called.exists()


def test_git_land_fails_closed_against_older_git_land_without_pinning(pinned_repo, tmp_path):
    origin, main, wt, base, head = pinned_repo
    older = tmp_path / "older-git-land.sh"
    older.write_text(OLDER_GIT_LAND, encoding="utf-8", newline="\n")
    _git(main, "config", "alias.land", f"!bash '{older.as_posix()}'")

    code = gitproc.git_land(wt, checked_head=head, checked_base=base)

    assert code != 0
    assert _git(origin, "rev-parse", "main") == base
