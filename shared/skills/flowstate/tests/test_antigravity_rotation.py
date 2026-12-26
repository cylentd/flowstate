"""Tests for Antigravity (Gemini) context measurement, in-place rotation, and launch --rotate opt-in (#1386)."""
import json
import sqlite3
import sys
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate import main
from flowstate_core import codex_context, conductor_registry, lead_rotation
from flowstate_core.conductor_registry import Fail


NOW = datetime(2026, 12, 5, 19, 30, tzinfo=timezone.utc)
STAMP = NOW.isoformat()
STARTED = "2026-12-05T19:26:00.500Z"
UPDATED = "2026-12-05T19:29:30.250Z"
OLD = "t3:lead-ag"
SCOPE = "plush-adventure"
NATIVE_OLD = "4aacf633-b55e-4d49-9886-72eac6e2769c"
NATIVE_NEW = "994dce7e-790e-4872-841f-6586d1b0a945"
DEFAULT_USAGE = {"usedTokens": 195_000, "maxTokens": 1_048_576}

SCHEMA = """
CREATE TABLE orchestration_v2_projection_threads(thread_id, active_provider_thread_id);
CREATE TABLE orchestration_v2_projection_provider_threads(provider_thread_id, thread_id, provider, status, payload_json);
CREATE TABLE orchestration_v2_projection_provider_turns(thread_id, provider_thread_id, run_attempt_id,
                                                       status, started_at, payload_json);
CREATE TABLE orchestration_v2_projection_run_attempts(attempt_id, run_id, thread_id, provider_thread_id);
CREATE TABLE orchestration_v2_projection_runs(run_id, thread_id, provider_thread_id, status, payload_json);
CREATE TABLE orchestration_v2_projection_messages(message_id, thread_id, run_id, payload_json);
"""


def insert_projection(conn, table, *values):
    fields = ",".join("?" for _ in values)
    row = tuple(json.dumps(v) if isinstance(v, dict) else v for v in values)
    conn.execute(f"INSERT INTO orchestration_v2_projection_{table} VALUES ({fields})", row)


def write_projection(path, *, thread="lead-ag", provider="antigravity", native_id=NATIVE_OLD, strength="strong",
                     context_usage=None, updated_at=UPDATED, started_at=STARTED, fresh_context=False,
                     user_message_id="message:user:1", include_context_usage=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    ref = {"driver": provider, "strength": strength, **({"nativeId": native_id} if native_id is not None else {})}
    usage = {"contextUsage": DEFAULT_USAGE if context_usage is None else context_usage} if include_context_usage else {}
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA)
        insert_projection(conn, "threads", thread, "pt-1")
        insert_projection(conn, "provider_threads", "pt-1", thread, provider, "active", dict(nativeThreadRef=ref, updatedAt=updated_at, **usage))
        turn = {"status": "running", "startedAt": started_at}
        insert_projection(conn, "provider_turns", thread, "pt-1", "att-1", "running", started_at, turn)
        insert_projection(conn, "run_attempts", "att-1", "run-1", thread, "pt-1")
        run = {"userMessageId": user_message_id, "freshContext": fresh_context}
        insert_projection(conn, "runs", "run-1", thread, "pt-1", "running", run)
        insert_projection(conn, "messages", user_message_id, thread, "run-1", {"senderThreadId": thread})
    return path


def write_transcript(userdata_dir, native_id, lines, *, profile="profile-a"):
    rel = f"providers/antigravity/{profile}/antigravity-acp/brain/{native_id}/.system_generated/logs/transcript.jsonl"
    path = userdata_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines) + "\n"
    path.write_text(body, encoding="utf-8")
    return path


def make_ledger(*, running=True, rotate=True):
    item = dict(id=11, repo=SCOPE, title="work item", state="running", owner=OLD, next="review worker output",
                authority={"root": "t3:coordinator"}, lock={"holder": OLD, "granted": STAMP},
                inbox=[], workers=[], seen=[], **{"from": ""})
    entry = dict(session=OLD, seen=STAMP, **({"rotate": True} if rotate else {}))
    items = [item] if running else []
    attempts = {"a11": dict(item=11, outcome="open", expected={"scope": SCOPE})} if running else {}
    return dict(conductors={SCOPE: entry}, items=items, attempts=attempts)


def test_antigravity_sample_reads_live_context_usage(tmp_path):
    db = write_projection(tmp_path / "userdata" / "statev2.sqlite", context_usage={"usedTokens": 162_500, "maxTokens": 1_048_576})
    assert codex_context.sample(db, "lead-ag", NOW) == (162_500, NATIVE_OLD)
    assert codex_context.provider(db, "lead-ag") == "antigravity"
    assert codex_context.sample(db, "other-thread", NOW) == (None, None)


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"updated_at": "2026-12-05T19:25:00Z"}, (None, NATIVE_OLD)),
        ({"updated_at": "2026-12-05T19:20:00Z"}, (None, NATIVE_OLD)),
        ({"updated_at": "2026-12-05T19:31:00Z"}, (None, NATIVE_OLD)),
        ({"updated_at": "2026-12-05T19:29:30"}, (None, NATIVE_OLD)),
        ({"context_usage": {"usedTokens": 2_000_000, "maxTokens": 1_048_576}}, (None, NATIVE_OLD)),
        ({"context_usage": {"usedTokens": -1, "maxTokens": 1_048_576}}, (None, NATIVE_OLD)),
        ({"context_usage": {"usedTokens": True, "maxTokens": 1_048_576}}, (None, NATIVE_OLD)),
        ({"context_usage": "corrupt"}, (None, NATIVE_OLD)),
        ({"strength": "weak"}, (None, None)),
        ({"provider": "claudeAgent"}, (None, None)),
    ],
)
def test_antigravity_sample_fails_closed_on_invalid_or_stale_projection(tmp_path, kwargs, expected):
    db = write_projection(tmp_path / "userdata" / "statev2.sqlite", **kwargs)
    assert codex_context.sample(db, "lead-ag", NOW) == expected


def test_antigravity_transcript_fallback_sums_latest_planner_step(tmp_path):
    userdata = tmp_path / "userdata"
    db = write_projection(userdata / "statev2.sqlite", include_context_usage=False)
    steps = [
        {"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-05T19:26:01Z"},
        {"step_index": 1, "created_at": "2026-12-05T19:27:00Z", "input_tokens": 5_000, "cache_read_tokens": 90_000, "output_tokens": 500},
        {"step_index": 2, "created_at": "2026-12-05T19:29:10Z", "input_tokens": 4_000, "cache_read_tokens": 150_000, "output_tokens": 1_200},
    ]
    write_transcript(userdata, NATIVE_OLD, steps)
    assert codex_context.sample(db, "lead-ag", NOW) == (155_200, NATIVE_OLD)


BAD_TRANSCRIPTS = {
    "missing": [],
    "corrupt-json": [("profile-a", ["{not valid json"])],
    "non-dict": [("profile-a", ["[]"])],
    "stale": [("profile-a", [{"created_at": "2026-12-05T19:24:00Z", "input_tokens": 1000, "cache_read_tokens": 180_000, "output_tokens": 500}])],
    "bad-tokens": [("profile-a", [{"created_at": "2026-12-05T19:29:00Z", "input_tokens": -5, "cache_read_tokens": 180_000, "output_tokens": 500}])],
    "ambiguous": [
        ("profile-a", [{"created_at": "2026-12-05T19:29:00Z", "input_tokens": 1000, "cache_read_tokens": 180_000, "output_tokens": 500}]),
        ("profile-b", [{"created_at": "2026-12-05T19:29:00Z", "input_tokens": 1000, "cache_read_tokens": 180_000, "output_tokens": 500}]),
    ],
    "traversal": [],
}


@pytest.mark.parametrize("case", list(BAD_TRANSCRIPTS))
def test_antigravity_transcript_fallback_fails_closed(tmp_path, case):
    userdata = tmp_path / "userdata"
    native = "../escape" if case == "traversal" else NATIVE_OLD
    db = write_projection(userdata / "statev2.sqlite", native_id=native, include_context_usage=False)
    for profile, lines in BAD_TRANSCRIPTS[case]:
        write_transcript(userdata, NATIVE_OLD, lines, profile=profile)
    assert codex_context.sample(db, "lead-ag", NOW) == (None, native)


@pytest.mark.parametrize(
    ("running", "used", "expected_status"),
    [(False, 149_999, "below-threshold"), (False, 150_000, "rotate"), (True, 189_999, "below-threshold"), (True, 190_000, "rotate")],
)
def test_antigravity_prepare_respects_150k_idle_and_190k_running_thresholds(tmp_path, monkeypatch, running, used, expected_status):
    db = write_projection(tmp_path / "userdata" / "statev2.sqlite", context_usage={"usedTokens": used, "maxTokens": 1_048_576})
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(codex_context, "projection_path", lambda: db)
    ledger = make_ledger(running=running)
    plan = lead_rotation.prepare_current(ledger, SCOPE, OLD, NOW)
    assert plan["status"] == expected_status
    if expected_status == "rotate":
        assert plan["send_request_id"] == f"rotation-refresh-{plan['id']}"
        assert ledger["lead_rotations"][plan["id"]]["provider"] == "antigravity"


@pytest.fixture
def fixed_clock(monkeypatch):
    monkeypatch.setattr(lead_rotation, "datetime", SimpleNamespace(now=lambda _: NOW))


@pytest.fixture
def ag_cli(tmp_path, fixed_clock, monkeypatch, capsys):
    store = tmp_path / "store"
    wake = store / "wake"
    wake.mkdir(parents=True)
    (wake / f"{SCOPE}.task").write_text("wake-ag-1", encoding="utf-8")
    (wake / f"{SCOPE}.thread").write_text("lead-ag\n", encoding="utf-8")
    (store / "ledger.json").write_text(json.dumps(make_ledger(running=True)), encoding="utf-8")
    db = write_projection(tmp_path / "userdata" / "statev2.sqlite")
    monkeypatch.setenv("FLOWSTATE_DIR", str(store))
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead-ag")
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    return db, wake, capsys


def test_antigravity_cli_in_place_refresh_and_replay(ag_cli):
    db, wake, capsys = ag_cli
    assert main(["rotate-lead", "--repo", SCOPE, "prepare"]) == 0
    plan = json.loads(capsys.readouterr().out)
    write_projection(db, native_id=NATIVE_NEW, fresh_context=True,
                     user_message_id=f"message:mcp:caller:thread-send:{plan['send_request_id']}",
                     context_usage={"usedTokens": 12_000, "maxTokens": 1_048_576})
    assert main(["rotate-lead", "--repo", SCOPE, "restore-in-place", plan["id"]]) == 0
    assert json.loads(capsys.readouterr().out)["work"] == [{"item": 11, "attempts": ["a11"], "next": "review worker output"}]
    assert (wake / f"{SCOPE}.thread").read_text(encoding="utf-8") == "lead-ag\n"
    assert main(["rotate-lead", "--repo", SCOPE, "restore-in-place", plan["id"]]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "already-restored"}


@pytest.mark.parametrize(("native_id", "fresh_context"), [(NATIVE_OLD, True), (NATIVE_NEW, False)])
def test_antigravity_cli_restore_rejects_unverified_session(ag_cli, native_id, fresh_context):
    db, _, capsys = ag_cli
    assert main(["rotate-lead", "--repo", SCOPE, "prepare"]) == 0
    plan = json.loads(capsys.readouterr().out)
    write_projection(db, native_id=native_id, fresh_context=fresh_context,
                     user_message_id=f"message:mcp:caller:thread-send:{plan['send_request_id']}")
    assert main(["rotate-lead", "--repo", SCOPE, "restore-in-place", plan["id"]]) == 2
    assert "fresh Antigravity session for this checkpoint is unverified" in capsys.readouterr().err


def test_antigravity_missing_db_fails_closed_for_prepare_and_restore(tmp_path, monkeypatch):
    missing_db = tmp_path / "userdata" / "missing.sqlite"
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(codex_context, "projection_path", lambda: missing_db)
    ledger = make_ledger(running=True)
    assert lead_rotation.prepare_current(ledger, SCOPE, OLD, NOW) == {"status": "context-unverified"}
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: None, native_id=NATIVE_OLD, provider="antigravity")
    before = deepcopy(ledger)
    with pytest.raises(Fail, match="fresh Antigravity session for this checkpoint is unverified"):
        lead_rotation.restore_in_place(ledger, SCOPE, OLD, plan["id"], NOW, codex_context.session(missing_db, "lead-ag"))
    assert ledger == before


@pytest.fixture
def coordinator_store(tmp_path, monkeypatch):
    store = tmp_path / "store"
    store.mkdir()
    data = {"conductors": {}, "items": []}
    with monkeypatch.context() as caller:
        caller.setenv("T3CODE_THREAD_ID", "coord")
        conductor_registry.register_coordinator(data, "Coordinator t3:coord", STAMP)
    (store / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(store))
    return store


@pytest.mark.parametrize(("extra_flags", "expected_rotate"), [([], True), (["--rotate"], True), (["--no-rotate"], False)])
def test_launch_opts_leads_into_rotate_by_default(coordinator_store, tmp_path, capsys, monkeypatch, extra_flags,
                                                  expected_rotate):
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    code = main(["launch", "--by", "t3:coord", "--to", OLD, "--repo", SCOPE,
                 "--path", str(tmp_path), "--note", "start standing lead", *extra_flags])
    assert code == 0, capsys.readouterr().err
    saved = json.loads((coordinator_store / "ledger.json").read_text(encoding="utf-8"))
    assert bool(saved["conductors"][SCOPE].get("rotate")) is expected_rotate


def test_antigravity_sample_accepts_over_5min_wait_inside_active_turn(tmp_path):
    started = "2026-12-05T19:15:00.500Z"
    updated = "2026-12-05T19:18:00.250Z"  # 12 min before NOW, still inside active turn
    db = write_projection(tmp_path / "userdata" / "statev2.sqlite", started_at=started, updated_at=updated,
                          context_usage={"usedTokens": 352_281, "maxTokens": 1_048_576})
    assert codex_context.sample(db, "lead-ag", NOW) == (352_281, NATIVE_OLD)


def test_antigravity_transcript_accepts_over_5min_wait_inside_active_turn(tmp_path):
    userdata = tmp_path / "userdata"
    started = "2026-12-05T19:15:00.500Z"
    db = write_projection(userdata / "statev2.sqlite", started_at=started, include_context_usage=False)
    steps = [{"step_index": 1, "created_at": "2026-12-05T19:18:00Z",
              "input_tokens": 2_000, "cache_read_tokens": 340_000, "output_tokens": 1_000}]
    write_transcript(userdata, NATIVE_OLD, steps)
    assert codex_context.sample(db, "lead-ag", NOW) == (343_000, NATIVE_OLD)


def test_ledger_checkpoint_surfaces_rotation_due_without_losing_write(ag_cli, tmp_path):
    _, _, capsys = ag_cli
    assert main(["set", "11", "--note", "saved checkpoint note"]) == 0
    err = capsys.readouterr().err
    assert "Lead rotation is due" in err
    assert f"rotate-lead --repo {SCOPE} prepare" in err
    saved = json.loads((tmp_path / "store" / "ledger.json").read_text(encoding="utf-8"))
    assert saved["items"][0]["note"] == "saved checkpoint note"
    assert saved["lead_rotations"]


def test_ledger_brief_surfaces_rotation_due_and_rotate_lead_stays_clean(ag_cli):
    _, _, capsys = ag_cli
    assert main(["brief", "--repo", SCOPE]) == 0
    out_brief = capsys.readouterr()
    assert "Lead rotation is due" in out_brief.err
    assert main(["rotate-lead", "--repo", SCOPE, "prepare"]) == 0
    out_prep = capsys.readouterr()
    assert out_prep.err == ""
    assert json.loads(out_prep.out)["status"] == "rotate"
