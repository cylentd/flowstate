"""Every subprocess call in devserver/looks/flowstate_core passes CREATE_NO_WINDOW."""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent
CORE_DIR = SCRIPTS / "flowstate_core"
REPO = SCRIPTS.parents[3]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from flowstate_core import (  # noqa: E402
    attempt_receipts,
    coordinator_handoffs,
    git_metadata,
    observer_sources,
    store,
    worker_routing,
)

SENTINEL_NO_WINDOW = 0x08000000
SUBPROCESS_CALLS = frozenset({"run", "Popen", "call", "check_call", "check_output"})
AUDITED_FILES = [
    REPO / "scripts" / "devserver.py",
    *sorted((REPO / "scripts").glob("looks_*.py")),
    *sorted(CORE_DIR.glob("*.py")),
]


def _capture_runs(monkeypatch, *, stdout="", returncode=0, no_window=SENTINEL_NO_WINDOW):
    calls = []
    if no_window is None:
        monkeypatch.delattr(subprocess, "CREATE_NO_WINDOW", raising=False)
    else:
        monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", no_window, raising=False)

    def fake_run(cmd, *args, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=b"" if isinstance(stdout, bytes) else "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


@pytest.fixture
def neon_review_rows(tmp_path):
    repo_git = Path.home() / "Github" / worker_routing.NEON_SCOPE / ".git"
    expected_build = dict(repo=os.path.normcase(str(repo_git.resolve())), tree=str(tmp_path),
                          revision=worker_routing.NEON_REVISION, scope=worker_routing.NEON_SCOPE)
    build_row = dict(
        worker_routing.NEON_FIELDS, expected=expected_build, observed=expected_build, outcome="open",
        dispatch_claim={"at": "2026-12-06T00:00:00Z", "via": "t3"}, delivered="2026-12-06T00:01:00Z",
        report="report.md", delivered_thread=f"{worker_routing.WORKER_THREAD_PREFIX}123",
        **{worker_routing.KEY: worker_routing.RESERVE},
    )
    review_row = dict(worker_routing.NEON_REVIEW_FIELDS,
                      expected=dict(expected_build, revision=worker_routing.NEON_REVIEW_REVISION))
    return {worker_routing.NEON_ATTEMPT: build_row}, review_row


def test_observer_sources_git_output_passes_create_no_window(monkeypatch, tmp_path):
    calls = _capture_runs(monkeypatch, stdout="ok\n")
    assert observer_sources.git_output(tmp_path, "status") == "ok\n"
    assert len(calls) == 1
    assert calls[0][1].get("creationflags", 0) & SENTINEL_NO_WINDOW


def test_observer_sources_git_output_defaults_creationflags_to_zero_without_attr(monkeypatch, tmp_path):
    calls = _capture_runs(monkeypatch, stdout="ok\n", no_window=None)
    assert observer_sources.git_output(tmp_path, "status") == "ok\n"
    assert calls[0][1].get("creationflags") == 0


def test_store_git_common_dir_passes_create_no_window(monkeypatch, tmp_path):
    calls = _capture_runs(monkeypatch, stdout=f"{tmp_path}\n")
    assert store.git_common_dir(tmp_path) == tmp_path
    assert len(calls) == 1
    assert calls[0][1].get("creationflags", 0) & SENTINEL_NO_WINDOW


def test_git_metadata_config_entries_passes_create_no_window(monkeypatch, tmp_path):
    fake_git = tmp_path / "git"
    monkeypatch.setattr(git_metadata, "trusted_git", lambda: fake_git)
    calls = _capture_runs(monkeypatch, stdout=b"core.bare\nfalse\x00")
    assert git_metadata.config_entries(b"[core]\n\tbare = false\n") == [b"core.bare\nfalse"]
    assert len(calls) == 1
    assert calls[0][1].get("creationflags", 0) & SENTINEL_NO_WINDOW


def test_attempt_receipts_snapshot_passes_create_no_window(monkeypatch, tmp_path):
    calls = _capture_runs(monkeypatch, stdout=f"{tmp_path}\n")
    attempt_receipts.snapshot(str(tmp_path), "flowstate")
    assert len(calls) == 3
    assert all(kwargs.get("creationflags", 0) & SENTINEL_NO_WINDOW for _, kwargs in calls)


def test_coordinator_handoffs_send_handoff_passes_create_no_window(monkeypatch):
    monkeypatch.setenv("T3CODE_CLI_PATH", "t3-cli")
    calls = _capture_runs(monkeypatch, stdout=b"{}")
    assert coordinator_handoffs.send_handoff("thr_1234", "hello") == ("sent", None)
    assert len(calls) == 1
    assert calls[0][1].get("creationflags", 0) & SENTINEL_NO_WINDOW


def test_worker_routing_clean_candidate_branch_passes_create_no_window(monkeypatch, tmp_path):
    calls = _capture_runs(monkeypatch, stdout=f"## {worker_routing.NEON_BRANCH}\n")
    assert worker_routing.clean_candidate_branch(str(tmp_path)) is True
    assert len(calls) == 1
    assert calls[0][1].get("creationflags", 0) & SENTINEL_NO_WINDOW


def test_worker_routing_check_neon_review_candidate_passes_create_no_window(monkeypatch, neon_review_rows):
    rows, review_row = neon_review_rows
    monkeypatch.setattr(worker_routing, "clean_candidate_branch", lambda _checkout: True)
    revisions_out = f"{worker_routing.NEON_REVIEW_REVISION}\n{worker_routing.NEON_REVISION}\n"
    calls = _capture_runs(monkeypatch, stdout=revisions_out)
    worker_routing.check_neon_review_candidate(rows, review_row)
    assert len(calls) == 1
    assert calls[0][1].get("creationflags", 0) & SENTINEL_NO_WINDOW


@pytest.mark.parametrize("path", AUDITED_FILES, ids=lambda p: str(p.relative_to(REPO)))
def test_audited_subprocess_calls_pass_create_no_window(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
         and n.func.value.id == "subprocess" and n.func.attr in SUBPROCESS_CALLS)
        or (isinstance(n.func, ast.Name) and n.func.id == "Popen"))]
    missing = [f"{path.name}:{n.lineno}" for n in calls if not any(
        kw.arg == "creationflags" and "CREATE_NO_WINDOW" in ast.unparse(kw.value)
        for kw in n.keywords)]
    assert missing == []
