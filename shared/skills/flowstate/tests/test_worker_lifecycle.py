"""Worker lifecycle regression tests through the portable CLI and ledger clock."""
import json
from datetime import datetime, timedelta

import pytest
from _fresh_helpers import write_brief
from test_live_lead_delivery import ledger_file
from test_idle_check import EXPIRY_MINUTES, attempt, invoke, item, ledger_data
from test_codex_attempt_usage import TURN, checkout, cli, close, deliver, projection, rollout, worker
from flowstate_core.attempt_receipts import expire_open
from flowstate_core.constants import EXIT_IDLE_WITH_WORK

STAMP = "2026-12-10T12:00:00Z"
OLD = "2026-12-09T12:00:00Z"


def test_compact_dispatch_includes_assignment(cli, tmp_path):
    brief = write_brief(tmp_path, "first")
    result = cli("attempt-start", "first", "--task", "first", "--stage", "build", "--provider", "codex",
                 "--model", "m", "--checkout", ".", "--scope", "app", "--brief", brief, "--compact")
    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)
    assert row["attempt"] == "first" and row["scope"] == "app"
    assert len(row["revision"]) == 40 and "expected" not in row


def test_expiration_reason_distinguishes_unreviewed_delivery():
    from flowstate_core.attempt_receipts import preview_summary
    rows = [attempt(outcome="expired"), {"outcome": "expired"}]
    report = preview_summary({"attempts": rows})
    assert [row.get("reason") for row in report["attempts"]] == ["delivery-unclosed", "no-delivery"]


def test_old_delivery_cannot_hide_eligible_queue_before_any_write(invoke):
    data = ledger_data([item(1)], {"old": attempt(EXPIRY_MINUTES + 1)})
    code, out, _ = invoke(data, "--json")
    assert code == EXIT_IDLE_WITH_WORK
    assert [row["kind"] for row in json.loads(out)] == ["idle"]


@pytest.mark.parametrize("other", [
    lambda: attempt(1),
    lambda: attempt(delivered="bad"),
    lambda: {"outcome": "open", "expected": {"scope": "plush"}},
], ids=["other0", "other1", "other2"])
def test_stale_delivery_does_not_hide_another_busy_worker(invoke, other):
    data = ledger_data([item(1)], {"old": attempt(EXPIRY_MINUTES + 1), "other": other()})
    code, _, _ = invoke(data, "--json")
    assert code == 0


def test_expiry_uses_delivery_age_and_retains_report():
    old = attempt(started=OLD, delivered=OLD, report="keep")
    recent = attempt(started="2026-12-08T12:00:00Z", delivered="2026-12-09T12:00:01Z")
    expire_open({"old": old, "recent": recent}, STAMP)
    assert (old["outcome"], old.get("closed"), old["report"]) == ("expired", STAMP, "keep")
    assert recent["outcome"] == "open"


def test_lead_verification_is_distinct_from_acceptance(worker, tmp_path):
    call, *_ = worker
    assert call("attempt-reviewed", "a1").returncode != 0
    delivered = deliver(call, tmp_path)
    result = call("attempt-reviewed", "a1")
    assert result.returncode == 0, result.stderr
    marked = json.loads(result.stdout)
    assert marked["outcome"] == "open"
    assert delivered <= marked["reviewed"]
    assert close(call)["reviewed"] == marked["reviewed"]
    assert call("attempt-reviewed", "a1").returncode != 0


def test_review_retry_preserves_first_timestamp(worker, tmp_path):
    call, *_ = worker
    delivered = deliver(call, tmp_path)
    path = ledger_file(call)
    data = json.loads(path.read_bytes())
    earlier = (datetime.fromisoformat(delivered) - timedelta(minutes=1)).isoformat()
    data["attempts"]["a1"].update(started=earlier, delivered=earlier, reviewed=earlier)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert json.loads(call("attempt-reviewed", "a1").stdout)["reviewed"] == earlier
    row = close(call)
    assert row["reviewed"] == earlier < row["closed"]


def test_late_usage_repairs_only_missing_counts(worker, tmp_path):
    call, db, path, started = worker
    delivered = deliver(call, tmp_path)
    original = close(call)
    assert original["tokens"] is None
    rollout(path, TURN)
    projection(db, started, "completed", delivered)
    result = call("attempt-usage", "a1")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["tokens"] == 121
    assert call("attempt-usage", "a1", "--tokens", "999").returncode != 0
    row, = json.loads(call("attempt-report", "a1", "--full").stdout)["attempts"]
    assert (row["tokens"], row["closed"], row["outcome"]) == (121, original["closed"], "accepted")


def test_cancel_reason_and_compact_receipt(worker):
    call, *_ = worker
    result = call("attempt-close", "a1", "cancelled", "--reason", "superseded", "--compact")
    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)
    assert row["attempt"] == "a1" and "expected" not in row
    report = json.loads(call("attempt-report", "a1").stdout)
    assert report["attempts"][0]["reason"] == "superseded"
    assert report["unknown_attempts"] == 1


def test_usage_can_only_be_filled_after_closure(worker):
    call, *_ = worker
    assert call("attempt-usage", "a1", "--tokens", "42").returncode != 0
    assert call("attempt-close", "a1", "cancelled").returncode == 0
    assert call("attempt-usage", "a1", "--tokens", "42").returncode == 0
    assert json.loads(call("attempt-report", "a1").stdout)["known_by_provider"] == {"codex": 42}
