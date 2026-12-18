"""#1256: the CLI records the completed Codex worker turn on its attempt receipt."""
import json
import sqlite3
from contextlib import closing

import pytest
from _fresh_helpers import run, sandbox_env, write_brief
from test_live_lead_delivery import SCRIPT, checkout, deliver_args, ledger_file

THREAD = "thread:delegated-task:worker"
SESSION = "11111111-1111-4111-8111-111111111111"
TURN = "22222222-2222-4222-8222-222222222222"
OTHER_TURN = "33333333-3333-4333-8333-333333333333"
EXPECTED = dict(input_tokens=100, output_tokens=21, total_tokens=121)
SCHEMA = """
CREATE TABLE orchestration_v2_projection_provider_threads(provider_thread_id, thread_id, provider, payload_json);
CREATE TABLE orchestration_v2_projection_provider_turns(provider_turn_id, thread_id, provider_thread_id, run_attempt_id,
                                                       status, started_at, completed_at, payload_json);
CREATE TABLE orchestration_v2_projection_run_attempts(attempt_id, run_id, thread_id, provider_thread_id);
CREATE TABLE orchestration_v2_projection_runs(run_id, thread_id, provider_thread_id, status, requested_at);
"""


def ref(kind, id_):
    return json.dumps({kind: dict(driver="codex", nativeId=id_, strength="strong")})


def projection(db, started, state, completed=None):
    tables = "orchestration_v2_projection_"
    with closing(sqlite3.connect(db)) as conn, conn:
        if state == "running":
            conn.executescript(SCHEMA)
            conn.execute(f"INSERT INTO {tables}provider_threads VALUES(?, ?, 'codex', ?)",
                         ("p", THREAD, ref("nativeThreadRef", SESSION)))
            conn.execute(f"INSERT INTO {tables}run_attempts VALUES('a', 'r', ?, 'p')", (THREAD,))
            conn.execute(f"INSERT INTO {tables}runs VALUES('r', ?, 'p', ?, ?)", (THREAD, state, started))
            conn.execute(f"INSERT INTO {tables}provider_turns VALUES('v', ?, 'p', 'a', ?, ?, ?, ?)",
                         (THREAD, state, started, completed, ref("nativeTurnRef", TURN)))
        else:
            conn.execute(f"UPDATE {tables}runs SET status=?", (state,))
            conn.execute(f"UPDATE {tables}provider_turns SET status=?, completed_at=?", (state, completed))


def rollout(path, matched_turn, *, missing_final_usage=False):
    final_answer = ("response_item", dict(type="message", role="assistant", phase="final_answer"))
    events = [
        ("session_meta", dict(id=SESSION)),
        ("event_msg", dict(type="task_started", turn_id=TURN)),
        (("response_item", dict(type="function_call")) if matched_turn == TURN else final_answer),
        usage_record(TURN, dict(input_tokens=40, output_tokens=2, total_tokens=42)),
        *([final_answer] if matched_turn == TURN else []),
        *([] if missing_final_usage else [usage_record(matched_turn, EXPECTED)]),
        ("event_msg", dict(type="task_complete", turn_id=TURN)),
        ("event_msg", dict(type="synthetic-private-marker")),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(dict(type=kind, payload=payload)) + "\n" for kind, payload in events),
                    encoding="utf-8")


def usage_record(turn, usage):
    return ("token_usage_record", dict(thread_id=SESSION, session_id=SESSION, turn_id=turn, root_turn_id=turn,
                                       turn_token_usage=usage,
                                       thread_token_usage=dict(input_tokens=900, output_tokens=100, total_tokens=1000)))


@pytest.fixture
def cli(tmp_path, checkout):
    env = sandbox_env(tmp_path)
    env["CODEX_HOME"] = str(tmp_path / ".codex")
    env["T3CODE_HOME"] = str(tmp_path / ".t3")

    def call(*args, thread=None):
        call_env = dict(env)
        call_env.pop("CODEX_THREAD_ID", None)
        if thread:
            call_env.update(T3CODE_THREAD_ID=thread, CODEX_THREAD_ID=SESSION)
        return run([SCRIPT, *args], call_env, checkout)

    return call


@pytest.fixture
def worker(tmp_path, cli):
    started = start(cli)
    db = tmp_path / ".t3" / "userdata" / "statev2.sqlite"
    db.parent.mkdir(parents=True)
    projection(db, started, "running")
    path = tmp_path / ".codex" / "sessions" / f"rollout-test-{SESSION}.jsonl"
    return cli, db, path, started


def start(cli, attempt="a1"):
    brief = write_brief(ledger_file(cli).parent, attempt)
    done = cli("attempt-start", attempt, "--task", attempt, "--stage", "build", "--provider", "codex",
               "--model", "m", "--checkout", ".", "--scope", "app", "--brief", brief)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["started"]


def deliver(cli, tmp_path, thread=THREAD, attempt="a1", checked_thread=THREAD):
    done = cli("attempt-check", attempt, "--checkout", ".", "--scope", "app", thread=checked_thread)
    assert done.returncode == 0, done.stderr
    done = cli(*deliver_args(tmp_path, attempt), thread=thread)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["delivered"]


def close(cli, attempt="a1", *flags):
    done = cli("attempt-close", attempt, "accepted", *flags)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_close_counts_only_the_completed_worker_turn_once(worker, tmp_path):
    cli, db, path, started = worker
    delivered = deliver(cli, tmp_path)
    assert cli(*deliver_args(tmp_path), thread=THREAD).returncode == 2
    rollout(path, TURN)
    projection(db, started, "completed", delivered)

    row = close(cli)
    assert (row.get("usage"), row["tokens"]) == (EXPECTED, 121)
    assert cli("attempt-close", "a1", "accepted").returncode == 2
    report = cli("attempt-report", "a1", "--full").stdout
    assert "synthetic-private-marker" not in report
    assert json.loads(report)["known_by_provider"] == {"codex": 121}


@pytest.mark.parametrize("case", ["other-worker", "running", "shared-turn", "missing-log", "malformed-log"])
def test_close_leaves_ambiguous_or_incomplete_usage_unknown(worker, tmp_path, case):
    cli, db, path, started = worker
    if case not in ("missing-log", "malformed-log"):
        rollout(path, TURN)
    if case == "malformed-log":
        path.parent.mkdir(parents=True)
        path.write_text("[]\n", encoding="utf-8")
    delivered = deliver(cli, tmp_path, thread="other" if case == "other-worker" else THREAD)
    if case == "shared-turn":
        start(cli, "a2")
        deliver(cli, tmp_path, attempt="a2")
    if case != "running":
        projection(db, started, "completed", delivered)

    row = close(cli)
    assert (row.get("usage"), row["tokens"]) == (None, None)


def test_close_ignores_a_later_usage_record_for_another_turn(worker, tmp_path):
    cli, db, path, started = worker
    delivered = deliver(cli, tmp_path)
    rollout(path, OTHER_TURN)
    projection(db, started, "completed", delivered)

    assert close(cli)["tokens"] == 42


def test_close_leaves_usage_unknown_when_final_response_record_is_missing(worker, tmp_path):
    cli, db, path, started = worker
    delivered = deliver(cli, tmp_path)
    rollout(path, TURN, missing_final_usage=True)
    projection(db, started, "completed", delivered)

    row = close(cli)
    assert (row.get("usage"), row["tokens"]) == (None, None)
