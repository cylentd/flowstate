"""Tests for dead git_metadata pruning, compact-ledger CLI, sidecar index reads, and batch renewal."""
import json
from pathlib import Path

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief
from test_live_lead_delivery import SCRIPT, make_repo

import sys
sys.path.insert(0, str(FLOWSTATE.parent))
sys.path.insert(0, str(FLOWSTATE / "scripts"))


@pytest.fixture
def env_repo(tmp_path: Path):
    (tmp_path / "main").mkdir()
    env = sandbox_env(tmp_path)
    repo = make_repo(tmp_path / "main")
    return env, repo


def call_cli(env_repo, *args: str) -> str:
    env, repo = env_repo
    done = run([SCRIPT, *args], env, repo)
    assert done.returncode == 0, done.stderr
    return done.stdout


def read_raw_ledger(env_repo) -> tuple[Path, dict]:
    store = Path(call_cli(env_repo, "store-path").strip())
    ledger = store / "ledger.json"
    return ledger, json.loads(ledger.read_text(encoding="utf-8"))


def start_and_check(env_repo, tmp_path: Path, attempt: str, kind: str = "build", task: str = "1") -> None:
    brief = write_brief(tmp_path, attempt)
    call_cli(env_repo, "attempt-start", attempt, "--task", task, "--stage", kind, "--kind", kind,
             "--provider", "claude", "--model", "m", "--checkout", ".", "--scope", "app", "--brief", str(brief))
    call_cli(env_repo, "attempt-check", attempt, "--checkout", ".", "--scope", "app")


def test_non_accepted_and_non_builder_closes_prune_dead_git_metadata(env_repo, tmp_path: Path):
    start_and_check(env_repo, tmp_path, "b-fail", kind="build", task="t-fail")
    call_cli(env_repo, "attempt-close", "b-fail", "failed")
    start_and_check(env_repo, tmp_path, "r-ok", kind="review", task="t-rev")
    call_cli(env_repo, "attempt-close", "r-ok", "accepted")
    start_and_check(env_repo, tmp_path, "b-keep", kind="build", task="t-keep")
    call_cli(env_repo, "attempt-close", "b-keep", "accepted")
    _, data = read_raw_ledger(env_repo)
    assert "git_metadata" not in data["attempts"]["b-fail"]
    assert "git_metadata" not in data["attempts"]["r-ok"]
    assert "git_metadata" in data["attempts"]["b-keep"]


def test_landing_an_item_prunes_closed_builder_git_metadata(env_repo, tmp_path: Path):
    item_id = call_cli(env_repo, "add", "--repo", "app", "--title", "ship feature").strip()
    start_and_check(env_repo, tmp_path, "b-item", kind="build", task=item_id)
    call_cli(env_repo, "attempt-close", "b-item", "accepted")
    _, before = read_raw_ledger(env_repo)
    assert "git_metadata" in before["attempts"]["b-item"]
    call_cli(env_repo, "set", item_id, "--state", "landed")
    _, after = read_raw_ledger(env_repo)
    assert "git_metadata" not in after["attempts"]["b-item"]


def test_compact_ledger_cli_supports_dry_run_and_apply(env_repo, tmp_path: Path):
    start_and_check(env_repo, tmp_path, "b-active", kind="build", task="open-task")
    ledger, data = read_raw_ledger(env_repo)
    data["attempts"]["legacy-dead"] = dict(data["attempts"]["b-active"], outcome="failed")
    ledger.write_text(json.dumps(data, indent=2), encoding="utf-8")
    dry = json.loads(call_cli(env_repo, "compact-ledger", "--dry-run", "--json"))
    assert (dry["dry_run"], dry["pruned_baselines"]) == (True, 1)
    assert "git_metadata" in json.loads(ledger.read_text(encoding="utf-8"))["attempts"]["legacy-dead"]
    applied = json.loads(call_cli(env_repo, "compact-ledger", "--json"))
    assert (applied["dry_run"], applied["pruned_baselines"], applied["saved_bytes"] > 0) == (False, 1, True)
    _, compacted = read_raw_ledger(env_repo)
    assert ("git_metadata" in compacted["attempts"]["legacy-dead"], "git_metadata" in compacted["attempts"]["b-active"]) == (False, True)


def test_save_writes_sidecar_index_and_falls_back_when_ledger_edited_directly(env_repo):
    call_cli(env_repo, "hello", "--repo", "app", "--session", "lead-1 t3:abc")
    call_cli(env_repo, "compact-ledger")
    ledger, _ = read_raw_ledger(env_repo)
    index_file = ledger.with_name("ledger.index.json")
    assert index_file.is_file()
    index_data = json.loads(index_file.read_text(encoding="utf-8"))
    assert ("attempts" in index_data, index_data["conductors"]["app"]["session"]) == (False, "lead-1 t3:abc")
    raw = json.loads(ledger.read_text(encoding="utf-8"))
    raw["conductors"]["app"]["session"] = "lead-2 t3:xyz"
    ledger.write_text(json.dumps(raw), encoding="utf-8")
    from flowstate_core import ledger_compact
    reloaded = ledger_compact.load_index(ledger)
    assert reloaded["conductors"]["app"]["session"] == "lead-2 t3:xyz"


def test_compact_ledger_archives_aged_closed_records_and_report_reads_archive(env_repo):
    call_cli(env_repo, "hello", "--repo", "app", "--session", "lead-1 t3:abc")
    ledger, data = read_raw_ledger(env_repo)
    data["attempts"] = {
        "old-a1": {"task": "t99", "stage": "build", "kind": "build", "provider": "codex", "model": "m",
                   "outcome": "accepted", "tokens": 120, "started": "2026-01-01T00:00:00Z", "closed": "2026-01-01T01:00:00Z",
                   "expected": {"scope": "app", "tree": "/nonexistent/wt"}},
    }
    data["settled"] = {"t3:old-thr": {"scope": "app", "at": "2026-01-01T00:00:00Z"}}
    ledger.write_text(json.dumps(data), encoding="utf-8")
    res = json.loads(call_cli(env_repo, "compact-ledger", "--archive-days", "14", "--json"))
    assert (res["archived_attempts"], res["archived_settled"]) == (1, 1)
    assert "old-a1" not in read_raw_ledger(env_repo)[1]["attempts"]
    rep = json.loads(call_cli(env_repo, "attempt-report", "t99", "--include-archive"))
    assert [row["attempt"] for row in rep["attempts"]] == ["old-a1"]


def test_conductor_id_skips_disk_read_for_delegated_workers(tmp_path: Path):
    import subprocess
    store = tmp_path / "store"
    store.mkdir()
    (store / "ledger.json").write_text("{corrupt-json", encoding="utf-8")
    hook = FLOWSTATE / "hooks" / "conductor_read_cap.py"
    env = dict(sandbox_env(tmp_path), FLOWSTATE_DIR=str(store), T3CODE_THREAD_ID="thread:delegated-task:worker-1")
    payload = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "x.txt", "limit": 999}})
    done = subprocess.run([sys.executable, str(hook)], input=payload, env=env, capture_output=True, text=True)
    assert (done.returncode, done.stdout.strip()) == (0, "")


def test_batch_runs_post_command_renewal_once(monkeypatch, tmp_path: Path):
    import flowstate
    calls = []
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(flowstate.coordinator_seen, "renew", lambda *a, **kw: calls.append(1))
    code = flowstate.main(["batch", 'add --repo app --title "one"', 'add --repo app --title "two"'])
    assert (code, len(calls)) == (0, 1)
