"""An answer notifies the scope's Coordinator, and `answers --since` lists new ones (#1520)."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
import flowstate  # noqa: E402
from flowstate import main  # noqa: E402
from flowstate_core import answer_notify  # noqa: E402

COORDINATOR = "t3:coord-1"


def stamp(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def ledger(*items):
    seen = stamp(0)
    return {"coordinators": {COORDINATOR: {"session": COORDINATOR, "seen": seen, "root": "--david"[2:]}},
            "conductors": {"plush": {"session": "t3:lead-1", "seen": seen, "predecessor": COORDINATOR, "path": "x"}},
            "settled": {}, "items": list(items), "attempts": {}}


def asked(item_id=5):
    return {"id": item_id, "repo": "plush", "state": "needs-david", "title": "Dock look", "question": "Which dock?"}


def answered(item_id, minutes, via="page"):
    return {"id": item_id, "repo": "plush", "state": "queued", "title": f"Item {item_id}", "question": "Q?", "answer": f"a{item_id}",
            "answered_via": via, "answered_at": stamp(minutes)}


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    sent = []
    monkeypatch.setattr(answer_notify, "send_handoff", lambda thread, text: sent.append((thread, text)) or ("sent", None))

    def run(data, *argv):
        (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
        code = main(list(argv))
        out = capsys.readouterr()
        return code, out.out, out.err, json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    run.sent = sent
    return run


def test_a_page_answer_sends_the_coordinator_the_item_and_the_answer(cli):
    cli(ledger(asked()), "answer", "5", "--text", "a: Round dock", "--via", "page")

    thread, text = cli.sent[0]
    assert (len(cli.sent), thread) == (1, "coord-1")
    assert all(part in text for part in ("#5", "Dock look", "a: Round dock", "page"))


def test_page_answer_without_live_lead_records_the_answer_and_starts_no_turn(cli):
    data = ledger(dict(asked(), owner="t3:old-lead"))
    data["conductors"].clear()
    data["coordinator_bindings"] = {"plush": COORDINATOR}

    code, _, err, saved = cli(data, "answer", "5", "--text", "yes", "--via", "page")

    assert (code, saved["items"][0]["answer"]) == (0, "yes")
    assert err.strip() == "warning: no live Lead for plush. Answer to #5 recorded."
    assert cli.sent == []


def test_a_settled_lead_is_unavailable_even_with_a_fresh_registration(monkeypatch):
    data = ledger()
    data["settled"]["t3:lead-1"] = {"scope": "plush"}
    sent = []
    monkeypatch.setattr(answer_notify, "send_handoff", lambda thread, text: sent.append(thread) or ("sent", None))

    warning = answer_notify.notify_coordinator(data, answered(5, 0))

    assert (warning, sent) == ("warning: no live Lead for plush. Answer to #5 recorded.", [])


@pytest.mark.parametrize("data, via", [(ledger(asked()), "coordinator"), (ledger(answered(5, 3)), "page")])
def test_no_send_for_the_coordinators_own_answer_or_a_second_answer(cli, data, via):
    cli(data, "answer", "5", "--text", "x", "--via", via)

    assert cli.sent == []


def test_a_failed_send_still_records_the_answer_and_warns(cli, monkeypatch):
    monkeypatch.setattr(answer_notify, "send_handoff", lambda thread, text: ("uncertain", "timed out"))

    code, _, err, data = cli(ledger(asked()), "answer", "5", "--text", "yes", "--via", "page")

    assert (code, data["items"][0]["answer"]) == (0, "yes")
    assert "Orchestrator" in err and "timed out" in err


def test_answers_since_lists_only_newer_answers_as_json(cli):
    data = ledger(answered(1, 30), answered(2, 5), answered(3, 1, via="coordinator"), asked(4))

    _, out, _, _ = cli(data, "answers", "--since", stamp(10), "--json")

    assert [row["id"] for row in json.loads(out)] == [2, 3]


def test_answers_since_lists_a_page_answer_on_an_item_left_in_the_ask_state(cli):
    """#1936: the ask's state stayed needs-david after the page answer; the answer is 39 minutes after --since."""
    item = dict(answered(7, 0), state="needs-david", asked_at="2026-12-19T09:00:00Z",
                answered_at="2026-12-19T09:39:25Z", taste="no visual captures")

    _, out, _, _ = cli(ledger(item), "answers", "--since", "2026-12-19T09:00:00Z", "--repo", "plush", "--json")

    assert [(row["id"], row["state"]) for row in json.loads(out)] == [(7, "needs-david")]


def test_answers_since_lists_a_page_answer_recorded_in_the_same_second_as_since(cli, tmp_path, monkeypatch):
    """#1936: `answered_at` has whole-second precision, so a sub-second `--since` taken just before the answer hid it."""
    monkeypatch.setattr(flowstate, "now", lambda: "2026-12-19T10:00:00Z")
    before = "2026-12-19T10:00:00.250000+00:00"
    data = ledger({"id": 7, "repo": "plush", "state": "running", "title": "Pick a name", "note": ""})
    cli(data, "ask", "7", "--question", "Which name?", "--taste-exempt", "no visual captures")
    cli(json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8")), "answer", "7", "--text", "Alder", "--via", "page")

    _, out, _, _ = cli(json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8")),
                       "answers", "--since", before, "--repo", "plush", "--json")

    assert [(row["id"], row["answer"], row["answered_via"]) for row in json.loads(out)] == [(7, "Alder", "page")]
