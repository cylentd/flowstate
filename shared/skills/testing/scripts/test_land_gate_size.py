"""Tests for the land_gate `size` check (1,200 soft warn / 2,500 hard cap, #1687)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land_gate import commit, gate, git, repo, run_gate  # noqa: E402,F401


def write_lines(repo, rel, count):
    """Commit `count` handwritten lines to `rel`."""
    commit(repo, {rel: "".join(f"line_{i} = {i}\n" for i in range(count))})


def test_size_check_is_registered():
    assert ("size", "land_gate", "check_size", False) in gate.CHECKS
    assert gate.resolve("land_gate", "check_size") is gate.check_size


def test_below_soft_warning_passes_cleanly(repo):
    write_lines(repo, "src/feature.py", 1199)
    r = run_gate(repo, only="size")
    assert r.returncode == 0
    assert "ok: 1199 handwritten added lines" in r.stdout
    assert "WARN:" not in r.stdout


@pytest.mark.parametrize("count", [1200, 1800, 2500])
def test_between_soft_warning_and_hard_cap_warns_and_passes(repo, count):
    write_lines(repo, "src/feature.py", count)
    r = run_gate(repo, only="size")
    assert r.returncode == 0
    assert f"WARN: {count} handwritten added lines" in r.stdout
    assert "keep commits focused" in r.stdout


def test_above_hard_cap_fails(repo):
    write_lines(repo, "src/mega.py", 2501)
    r = run_gate(repo, only="size")
    assert r.returncode == 1
    assert "FAIL: 2501 handwritten added lines exceeds hard cap of 2500" in r.stdout


@pytest.mark.parametrize("path", ["dist/bundle.js", "package-lock.json", "static/app.min.js"])
def test_generated_and_lockfiles_are_excluded(repo, path):
    write_lines(repo, path, 2600)
    r = run_gate(repo, only="size")
    assert r.returncode == 0
    assert "ok: 0 handwritten added lines" in r.stdout


def test_binary_files_are_excluded(repo):
    (repo / "assets").mkdir()
    (repo / "assets" / "sprite.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 4096)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "add binary")
    r = run_gate(repo, only="size")
    assert r.returncode == 0
    assert "ok: 0 handwritten added lines" in r.stdout


@pytest.mark.parametrize("cfg", [
    {"size": "bad"},
    {"size": {"warn": 0}},
    {"size": {"warn": 500, "max": 400}},
    {"size": {"ignore": "dist/**"}},
])
def test_malformed_size_config_returns_error(repo, cfg):
    commit(repo, {".testing.json": json.dumps(cfg)})
    r = run_gate(repo, only="size")
    assert r.returncode == 2
