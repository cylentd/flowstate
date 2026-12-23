"""#1804: a scoped Orchestrator can attest the actual round of a sealed taste review."""
import json
from datetime import datetime, timezone

import pytest
from flowstate_core.conductor_registry import ROOT_MARK
from test_taste_gate import DOCK, ask, env, item, ledger_path, run, shot  # noqa: F401
from test_taste_item_rounds import record, second_shot  # noqa: F401

ORCHESTRATOR = "thread:registered-orchestrator"
REASON = "Verified the previous reviews for this item"


@pytest.fixture
def store(tmp_path, env, run):
    env.pop("T3CODE_THREAD_ID", None)
    path = tmp_path / "store" / "ledger.json"
    data = json.loads(path.read_bytes())
    token = f"t3:{ORCHESTRATOR}"
    data["coordinators"] = {token: {"root": ROOT_MARK, "seen": datetime.now(timezone.utc).isoformat()}}
    data["conductors"] = {"alpha": {"coordinator": token}}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def correct(run, shot, *args):
    return run("taste-correct", "--item", "1", "--capture", str(shot), *args)


def test_narrow_review_parks_on_same_item_at_attested_round(store, run, env, shot, second_shot):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    assert "round must be 2" in record(run, second_shot, 3, "--item", "1").stderr
    assert record(run, second_shot, 2, "--item", "1").returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR

    result = correct(run, second_shot, "--round", "3", "--reason", REASON)

    assert result.returncode == 0, result.stderr
    env.pop("T3CODE_THREAD_ID")
    assert ask(run, "--capture", str(second_shot)).returncode == 0
    assert item(run)["taste"]["round"] == 3


@pytest.mark.parametrize("missing_counter", [True, False], ids=["missing", "stale"])
def test_iterate_parks_at_six_with_stale_or_missing_counter(store, run, env, shot, missing_counter):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    if missing_counter:
        data = json.loads(store.read_bytes())
        del data["items"][0]["taste_rounds"]
        store.write_text(json.dumps(data), encoding="utf-8")
    assert "round must be 2" in record(run, shot, 6, "--item", "1").stderr
    assert "ITERATE at round 1" in ask(run, "--capture", str(shot)).stderr
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR

    result = correct(run, shot, "--round", "6", "--reason", REASON)

    assert result.returncode == 0, result.stderr
    assert ask(run, "--capture", str(shot)).returncode == 0
    assert item(run)["taste"]["round"] == 6


def test_attestation_preserves_original_receipt_and_keeps_audit(store, env, shot, run, tmp_path):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    receipt = shot.parent / "taste.json"
    original, permits = receipt.read_bytes(), ledger_path(tmp_path).read_bytes()
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR

    result = correct(run, shot, "--round", "6", "--reason", REASON)

    assert result.returncode == 0, result.stderr
    assert (receipt.read_bytes(), ledger_path(tmp_path).read_bytes()) == (original, permits)
    audit, = item(run)["taste_round_corrections"]
    assert {k: v for k, v in audit.items() if k != "at"} == {
        "by": f"t3:{ORCHESTRATOR}", "reason": REASON, "previous_round": 1,
        "round": 6, "receipt": json.loads(original)}
    assert datetime.fromisoformat(audit["at"]).tzinfo is not None


@pytest.mark.parametrize("caller", [None, "thread:unregistered", "thread:delegated-task:reviewer"])
def test_unattested_caller_cannot_write(store, run, env, shot, caller):
    assert record(run, shot, 1).returncode == 0
    if caller:
        env["T3CODE_THREAD_ID"] = caller
    before = store.read_bytes()

    result = correct(run, shot, "--round", "6", "--reason", REASON)

    expected = "may never run 'taste-correct'" if caller and "delegated-task" in caller else "allowed: orchestrator"
    assert expected in result.stderr.lower()
    assert result.returncode != 0
    assert store.read_bytes() == before


def test_tampered_seal_cannot_write(store, run, env, shot):
    assert record(run, shot, 1).returncode == 0
    receipt = shot.parent / "taste.json"
    payload = json.loads(receipt.read_bytes())
    payload["attest"]["seal"] = "invalid"
    receipt.write_text(json.dumps(payload), encoding="utf-8")
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    before = store.read_bytes()

    result = correct(run, shot, "--round", "6", "--reason", REASON)

    assert result.returncode == 2 and "was not written by the taste-reviewer" in result.stderr
    assert store.read_bytes() == before


@pytest.mark.parametrize(("round_args", "message"), [
    (("--round", "1"), "must exceed"), (("--round", "2"), "must exceed"),
    (("--round", "0"), "positive integer"), (("--round", "-1"), "positive integer"),
    (("--round", "true"), "invalid int value"), (("--round", "3.5"), "invalid int value"),
    (("--round", "later"), "invalid int value"), ((), "required: --round"),
])
def test_invalid_round_cannot_write(store, run, env, shot, round_args, message):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    assert record(run, shot, 2, "--item", "1").returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    before = store.read_bytes()

    result = correct(run, shot, *round_args, "--reason", REASON)

    assert result.returncode == 2 and message in result.stderr
    assert store.read_bytes() == before


@pytest.mark.parametrize("counter", [True, "1", 1.5, None, -1])
def test_malformed_stored_counter_cannot_write(store, run, env, shot, counter):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    data = json.loads(store.read_bytes())
    data["items"][0]["taste_rounds"] = counter
    store.write_text(json.dumps(data), encoding="utf-8")
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    before = store.read_bytes()

    result = correct(run, shot, "--round", "6", "--reason", REASON)

    assert result.returncode == 2 and "invalid taste round counter" in result.stderr
    assert store.read_bytes() == before


def test_correction_only_applies_to_the_attested_item(store, run, env, shot):
    assert run("add", "--repo", "alpha", "--title", "Another look").returncode == 0
    assert record(run, shot, 1, "--item", "1").returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    assert correct(run, shot, "--round", "6", "--reason", REASON).returncode == 0
    before = store.read_bytes()

    result = run("ask", "2", "--question", "Look ok?", "--capture", str(shot))

    assert result.returncode == 2 and "receipt must be recorded for item #2" in result.stderr
    assert store.read_bytes() == before


def test_duplicate_correction_cannot_write(store, run, env, shot):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    assert correct(run, shot, "--round", "6", "--reason", REASON).returncode == 0
    before = store.read_bytes()

    result = correct(run, shot, "--round", "6", "--reason", REASON)

    assert result.returncode == 2 and "corrected round must exceed 6" in result.stderr
    assert store.read_bytes() == before


@pytest.mark.parametrize(("binding", "ask_error"), [
    (("--item", "1"), "receipt must be recorded for item #2"),
    ((), "ITERATE at round 2"),
], ids=["other-item", "unbound"])
def test_correction_requires_receipt_bound_to_target(store, run, env, shot, binding, ask_error):
    assert run("add", "--repo", "alpha", "--title", "Another look").returncode == 0
    assert record(run, shot, 1, *binding).returncode == 0
    assert record(run, shot, 2, *binding).returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    before = store.read_bytes(), store.stat().st_mtime_ns

    correction = run("taste-correct", "--item", "2", "--capture", str(shot), "--round", "6", "--reason", REASON)
    assert correction.returncode == 2 and "receipt must be recorded for item #2" in correction.stderr
    after_correction = store.read_bytes(), store.stat().st_mtime_ns

    parked = run("ask", "2", "--question", "Look ok?", "--capture", str(shot))
    assert parked.returncode == 2 and ask_error in parked.stderr
    assert (store.read_bytes(), store.stat().st_mtime_ns) == after_correction == before


def test_item_counts_the_next_review_from_its_corrected_round(store, run, env, shot, second_shot):
    assert record(run, shot, 1, "--item", "1").returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    assert correct(run, shot, "--round", "6", "--reason", REASON).returncode == 0

    result = record(run, second_shot, 7, "--item", "1")

    assert result.returncode == 0, result.stderr
    assert item(run)["taste_rounds"] == 7
