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


def test_expired_attempts_preserve_git_metadata_for_late_delivery_and_close(env_repo, tmp_path: Path):
    start_and_check(env_repo, tmp_path, "b-late", kind="build", task="t-late")
    ledger, data = read_raw_ledger(env_repo)
    data["attempts"]["b-late"]["started"] = "2026-01-01T00:00:00Z"
    ledger.write_text(json.dumps(data, indent=2), encoding="utf-8")
    # Trigger expire_open + save via another attempt-start on a different task
    start_and_check(env_repo, tmp_path, "b-other", kind="build", task="t-other")
    _, after_expire = read_raw_ledger(env_repo)
    assert after_expire["attempts"]["b-late"]["outcome"] == "expired"
    assert "git_metadata" in after_expire["attempts"]["b-late"]
    report = tmp_path / "late-report.txt"
    report.write_text("PASS\ndone\n", encoding="utf-8")
    call_cli(env_repo, "attempt-deliver", "b-late", "--checkout", ".", "--report", str(report))
    call_cli(env_repo, "attempt-close", "b-late", "accepted")
    _, after_close = read_raw_ledger(env_repo)
    assert "git_metadata" in after_close["attempts"]["b-late"]


def _aged_attempt(kind: str, *, isolated: bool, observed: dict | None, outcome: str, base_tree: str) -> dict:
    return {
        "task": "t99", "stage": kind, "kind": kind, "provider": "codex", "model": "m",
        "isolated": isolated, "observed": observed, "outcome": outcome, "tokens": 40,
        "started": "2026-01-01T00:00:00Z", "closed": "2026-01-01T01:00:00Z",
        "expected": {"scope": "app", "tree": base_tree},
    }


def test_compact_ledger_archives_aged_closed_attempts_including_shared_and_precheck_failed(env_repo):
    call_cli(env_repo, "hello", "--repo", "app", "--session", "lead-1 t3:abc")
    ledger, data = read_raw_ledger(env_repo)
    base = str(env_repo[1])
    data["attempts"] = {
        "old-a1": _aged_attempt("build", isolated=True, observed={"scope": "app", "tree": "/gone/wt", "repo": base}, outcome="accepted", base_tree=base),
        "old-rev": _aged_attempt("review", isolated=False, observed={"scope": "app", "tree": base, "repo": base}, outcome="accepted", base_tree=base),
        "old-fail": _aged_attempt("build", isolated=True, observed=None, outcome="failed", base_tree=base),
    }
    ledger.write_text(json.dumps(data), encoding="utf-8")
    res = json.loads(call_cli(env_repo, "compact-ledger", "--archive-days", "14", "--json"))
    assert res["archived_attempts"] == 3 and read_raw_ledger(env_repo)[1]["attempts"] == {}
    rep = json.loads(call_cli(env_repo, "attempt-report", "t99", "--include-archive"))
    assert sorted(row["attempt"] for row in rep["attempts"]) == ["old-a1", "old-fail", "old-rev"]


@pytest.fixture
def rotated_env_repo(env_repo):
    call_cli(env_repo, "orchestrator", "--session", "t3:root-orch")
    call_cli(env_repo, "launch", "--by", "t3:root-orch", "--to", "t3:root-lead", "--repo", "app", "--path", str(env_repo[1]), "--note", "init")
    call_cli(env_repo, "handoff", "--from", "t3:root-lead", "--to", "t3:live-lead", "--note", "rotate")
    ledger, data = read_raw_ledger(env_repo)
    data["settled"]["t3:root-lead"]["settled"] = "2026-01-01T00:00:00Z"
    data["coordinators"]["t3:live-orch"] = {"session": "t3:live-orch", "seen": "2026-12-20T00:00:00Z", "predecessor": "t3:mid-orch"}
    data["lead_rotations"] = {"rot-retired": {"id": "rot-retired", "scope": "app", "old": "t3:gone-1", "new": "t3:root-lead", "created": "2026-01-01T00:00:00Z", "restored": "2026-01-01T00:10:00Z"},
                              "rot-live": {"id": "rot-live", "scope": "app", "old": "t3:live-lead", "created": "2026-01-01T00:00:00Z", "restored_in_place": "2026-01-01T00:10:00Z"}}
    data["coordinator_rotations"] = {"crot-retired": {"id": "crot-retired", "project": "p", "status": "transferred", "old": "t3:old-orch", "new": "t3:mid-orch", "created": "2026-01-01T00:00:00Z"},
                                     "crot-live": {"id": "crot-live", "project": "p", "status": "transferred", "old": "t3:mid-orch", "new": "t3:live-orch", "created": "2026-01-01T00:00:00Z"}}
    ledger.write_text(json.dumps(data), encoding="utf-8")
    return env_repo


def test_compact_ledger_preserves_settled_chains_and_active_rotations(rotated_env_repo):
    res = json.loads(call_cli(rotated_env_repo, "compact-ledger", "--archive-days", "14", "--json"))
    assert (res["archived_settled"], res["archived_rotations"]) == (0, 2)
    _, after = read_raw_ledger(rotated_env_repo)
    assert ("t3:root-lead" in after["settled"], set(after["lead_rotations"]), set(after["coordinator_rotations"])) == (True, {"rot-live"}, {"crot-live"})
    assert call_cli(rotated_env_repo, "chain", "t3:live-lead").strip() == "t3:root-orch"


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
