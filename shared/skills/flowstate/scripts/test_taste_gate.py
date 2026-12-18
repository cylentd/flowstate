"""Taste gate (#1490): a look ask needs a fresh taste receipt beside its captures."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

PORTABLE = Path(__file__).resolve().parent / "flowstate.py"
PNG = b"\x89PNG\r\n\x1a\n" + b"tiny"
DOCK = "#1487 dock icons overlap the labels on all 4 buttons"
CHERRY = "#1462 Lookout cherry: bald pink sphere under the canopy, straight cone trunk"


@pytest.fixture
def env(tmp_path):
    result = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), GIT_CONFIG_NOSYSTEM="1")
    for key in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR", "PYTHONPATH", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        result.pop(key, None)
    result["FLOWSTATE_DIR"] = str(tmp_path / "store")
    return result


@pytest.fixture
def run(tmp_path, env):
    def go(*args):
        return subprocess.run([sys.executable, str(PORTABLE), *args], cwd=tmp_path, env=env,
                              capture_output=True, text=True, encoding="utf-8")
    result = go("add", "--repo", "alpha", "--title", "Plan")
    assert result.returncode == 0, result.stderr
    return go


@pytest.fixture
def shot(tmp_path):
    folder = tmp_path / "caps"
    folder.mkdir()
    path = folder / "now.png"
    path.write_bytes(PNG)
    return path


def permit(tmp_path, agent_type="taste-reviewer", age=0):
    """What the PreToolUse hook writes when it lets a taste-record call through."""
    path = tmp_path / ".flowstate" / "taste-ledger.jsonl"
    path.parent.mkdir(exist_ok=True)
    count = len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0
    line = {"id": f"p{count}", "agent_id": "a1", "agent_type": agent_type, "time": time.time() - age}
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")


def record(run, shot, verdict="PASS", round_no=1, *fixes):
    permit(shot.parent.parent)
    args = ["taste-record", "--verdict", verdict, "--round", str(round_no), "--reviewer", "taste-reviewer",
            "--capture", str(shot)]
    for fix in fixes:
        args += ["--fix", fix]
    return run(*args)


def item(run):
    return json.loads(run("list", "--json").stdout)[0]


def ask(run, *extra):
    return run("ask", "1", "--question", "Look ok?", *extra)


def test_ask_without_receipt_refused(run, shot):
    result = ask(run, "--capture", str(shot))
    assert result.returncode == 2
    assert "taste" in result.stderr


def test_pass_receipt_lets_ask_through_and_is_stored(run, shot):
    assert record(run, shot).returncode == 0
    assert ask(run, "--capture", str(shot)).returncode == 0
    taste = item(run)["taste"]
    assert (taste["verdict"], taste["round"], taste["fixes"]) == ("PASS", 1, [])


def test_labelled_capture_is_gated_too(run, shot):
    result = ask(run, "--capture-as", "now", str(shot))
    assert result.returncode == 2


def test_changed_capture_invalidates_receipt(run, shot):
    record(run, shot)
    shot.write_bytes(PNG + b"edit")
    result = ask(run, "--capture", str(shot))
    assert result.returncode == 2
    assert "changed" in result.stderr


@pytest.mark.parametrize("round_no, fix, accepted", [
    (1, DOCK, False), (2, CHERRY, False), (3, DOCK, True), (3, CHERRY, True),
])
def test_iterate_parks_only_from_round_three(run, shot, round_no, fix, accepted):
    for number in range(1, round_no + 1):
        assert record(run, shot, "ITERATE", number, fix).returncode == 0
    result = ask(run, "--capture", str(shot))
    assert (result.returncode == 0) is accepted, result.stderr
    if accepted:
        taste = item(run)["taste"]
        assert (taste["verdict"], taste["round"], taste["fixes"]) == ("ITERATE", round_no, [fix])


def test_record_refuses_a_round_that_skips_ahead(run, shot):
    first = record(run, shot, "ITERATE", 3, DOCK)
    assert first.returncode == 2
    assert "round must be 1" in first.stderr
    assert record(run, shot, "ITERATE", 1, DOCK).returncode == 0
    assert record(run, shot, "ITERATE", 3, DOCK).returncode == 2


def test_exemption_without_captures_stores_nothing(run):
    assert ask(run, "--taste-exempt", "no images").returncode == 0
    assert "taste" not in item(run)


def test_exemption_stores_reason(run, shot):
    assert ask(run, "--capture", str(shot), "--taste-exempt", "log excerpt").returncode == 0
    assert item(run)["taste"] == {"exempt": "log excerpt"}


def test_empty_exemption_reason_refused(run, shot):
    result = ask(run, "--capture", str(shot), "--taste-exempt", "  ")
    assert result.returncode == 2


def test_ask_without_captures_unchanged(run):
    assert ask(run).returncode == 0
    assert "taste" not in item(run)


def test_record_refuses_invalid_inputs(run, shot, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "b.png").write_bytes(PNG)
    base = ["--round", "1", "--reviewer", "opus"]
    cases = [
        ["--verdict", "PASS", "--capture", str(shot)] + [x for n in range(6) for x in ("--fix", f"f{n}")] + base,
        ["--verdict", "MAYBE", "--capture", str(shot), *base],
        ["--verdict", "PASS", "--capture", str(tmp_path / "missing.png"), *base],
        ["--verdict", "PASS", "--capture", str(shot), "--capture", str(other / "b.png"), *base],
        ["--verdict", "ITERATE", "--capture", str(shot), *base],
    ]
    for args in cases:
        assert run("taste-record", *args).returncode == 2, args
    assert not (shot.parent / "taste.json").exists()


def test_receipt_holds_hash_per_capture(run, shot):
    record(run, shot, "ITERATE", 1, DOCK)
    receipt = json.loads((shot.parent / "taste.json").read_text(encoding="utf-8"))
    assert set(receipt) >= {"verdict", "round", "reviewer", "fixes", "time", "captures"}
    assert len(receipt["captures"]["now.png"]) == 64


def taste_args(shot, reviewer="taste-reviewer", round_no=1, verdict="PASS", *fix):
    args = ["taste-record", "--verdict", verdict, "--round", str(round_no), "--reviewer", reviewer,
            "--capture", str(shot)]
    for text in fix:
        args += ["--fix", text]
    return args


def test_record_without_a_hook_permit_is_refused(run, shot):
    result = run(*taste_args(shot))
    assert result.returncode == 2
    assert "taste-reviewer agent" in result.stderr
    assert not (shot.parent / "taste.json").exists()


def test_record_refuses_a_permit_from_another_agent_or_a_stale_one(run, shot, tmp_path):
    permit(tmp_path, agent_type="builder")
    permit(tmp_path, age=100000)
    assert run(*taste_args(shot)).returncode == 2


def test_record_refuses_a_permit_with_a_non_numeric_time_by_naming_the_repair(run, shot, tmp_path):
    ledger = tmp_path / ".flowstate" / "taste-ledger.jsonl"
    ledger.parent.mkdir(exist_ok=True)
    ledger.write_text(json.dumps({"id": "p0", "agent_type": "taste-reviewer", "time": "soon"}) + "\n",
                      encoding="utf-8")
    result = run(*taste_args(shot))
    assert result.returncode == 2
    assert "non-numeric time" in result.stderr
    assert "delete or repair the broken line" in result.stderr
    assert "Traceback" not in result.stderr


def test_a_permit_is_used_once(run, shot, tmp_path):
    permit(tmp_path)
    assert run(*taste_args(shot, "taste-reviewer", 1, "ITERATE", DOCK)).returncode == 0
    assert run(*taste_args(shot, "taste-reviewer", 2, "ITERATE", DOCK)).returncode == 2


def test_ask_refuses_a_hand_written_receipt(run, shot):
    digest = hashlib.sha256(PNG).hexdigest()
    receipt = {"verdict": "PASS", "round": 1, "reviewer": "taste-reviewer", "fixes": [], "time": "now",
               "captures": {"now.png": digest}}
    (shot.parent / "taste.json").write_text(json.dumps(receipt), encoding="utf-8")
    result = ask(run, "--capture", str(shot))
    assert result.returncode == 2
    assert "taste-reviewer agent" in result.stderr


def test_ask_refuses_a_genuine_receipt_edited_afterwards(run, shot):
    record(run, shot, "ITERATE", 1, DOCK)
    path = shot.parent / "taste.json"
    receipt = json.loads(path.read_text(encoding="utf-8"))
    receipt.update(verdict="PASS", fixes=[])
    path.write_text(json.dumps(receipt), encoding="utf-8")
    assert ask(run, "--capture", str(shot)).returncode == 2


def test_ask_refuses_a_receipt_naming_another_reviewer(run, shot, tmp_path):
    permit(tmp_path)
    assert run(*taste_args(shot, "opus")).returncode == 0
    assert ask(run, "--capture", str(shot)).returncode == 2


def reseal(body, permit_id):
    body = {k: v for k, v in body.items() if k != "attest"}
    digest = hashlib.sha256((json.dumps(body, sort_keys=True) + permit_id).encode("utf-8")).hexdigest()
    return {**body, "attest": {"id": permit_id, "seal": digest}}


def ledger_path(tmp_path):
    return tmp_path / ".flowstate" / "taste-ledger.jsonl"


def test_genuine_receipt_is_consumed_with_its_seal_and_accepted(run, shot, tmp_path):
    assert record(run, shot, "ITERATE", 1, DOCK).returncode == 0
    attest = json.loads((shot.parent / "taste.json").read_text(encoding="utf-8"))["attest"]
    lines = [json.loads(x) for x in ledger_path(tmp_path).read_text(encoding="utf-8").splitlines()]
    assert {"consumed": attest["id"], "seal": attest["seal"]} in lines
    assert ask(run, "--capture", str(shot)).returncode == 2
    assert record(run, shot, "ITERATE", 2, DOCK).returncode == 0
    assert record(run, shot, "ITERATE", 3, DOCK).returncode == 0
    assert ask(run, "--capture", str(shot)).returncode == 0


def test_ask_refuses_an_edited_receipt_resealed_with_its_own_permit(run, shot):
    record(run, shot, "ITERATE", 1, DOCK)
    path = shot.parent / "taste.json"
    receipt = json.loads(path.read_text(encoding="utf-8"))
    forged = reseal({**receipt, "verdict": "PASS", "fixes": []}, receipt["attest"]["id"])
    path.write_text(json.dumps(forged), encoding="utf-8")
    result = ask(run, "--capture", str(shot))
    assert result.returncode == 2
    assert "taste-reviewer agent" in result.stderr


def test_ask_refuses_a_new_receipt_reusing_a_consumed_permit(run, shot, tmp_path):
    record(run, shot, "ITERATE", 1, DOCK)
    pid = json.loads((shot.parent / "taste.json").read_text(encoding="utf-8"))["attest"]["id"]
    other = tmp_path / "other"
    other.mkdir()
    shot2 = other / "now.png"
    shot2.write_bytes(PNG + b"x")
    body = {"verdict": "PASS", "round": 1, "reviewer": "taste-reviewer", "fixes": [], "time": "now",
            "captures": {"now.png": hashlib.sha256(PNG + b"x").hexdigest()}}
    (other / "taste.json").write_text(json.dumps(reseal(body, pid)), encoding="utf-8")
    result = ask(run, "--capture", str(shot2))
    assert result.returncode == 2
    assert "taste-reviewer agent" in result.stderr


def test_ask_refuses_a_permit_consumed_twice(run, shot, tmp_path):
    record(run, shot)
    attest = json.loads((shot.parent / "taste.json").read_text(encoding="utf-8"))["attest"]
    with open(ledger_path(tmp_path), "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"consumed": attest["id"], "seal": attest["seal"]}) + "\n")
    result = ask(run, "--capture", str(shot))
    assert result.returncode == 2
    assert "taste-reviewer agent" in result.stderr


def test_record_keeps_its_consumed_line_apart_from_a_cut_off_last_line(run, shot, tmp_path):
    permit(tmp_path)
    ledger = tmp_path / ".flowstate" / "taste-ledger.jsonl"
    with open(ledger, "a", encoding="utf-8") as handle:
        handle.write('{"id": "cut')
    result = run("taste-record", "--verdict", "PASS", "--round", "1", "--reviewer", "taste-reviewer",
                 "--capture", str(shot))
    assert result.returncode == 0
    assert json.loads(ledger.read_text(encoding="utf-8").splitlines()[-1])["consumed"] == "p0"


def test_ask_refuses_a_corrupt_ledger(run, shot, tmp_path):
    record(run, shot)
    with open(ledger_path(tmp_path), "a", encoding="utf-8") as handle:
        handle.write("{not json\n")
    result = ask(run, "--capture", str(shot))
    assert result.returncode == 2
    assert "delete or repair the broken line" in result.stderr
