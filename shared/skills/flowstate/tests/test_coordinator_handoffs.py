"""Terminal reports through the real CLI with a private ledger and fake T3 delivery."""
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _fresh_helpers import FLOWSTATE


REPORT = "The change is ready."
ACTION = "Accept the reviewed change."
HANDOFF = "assigned-run-7"


@pytest.fixture
def fake_send(cli, monkeypatch):
    from flowstate_core import coordinator_handoffs as transport

    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setenv("T3CODE_CLI_PATH", "fake")
    monkeypatch.setattr(transport.subprocess, "run", run)
    return run


@pytest.fixture(params=[(True, True, []), None], ids=["waiting", "unreadable"])
def held(fake_send, monkeypatch, request):
    from flowstate_core import coordinator_handoffs as transport

    views = iter([request.param, (True, False, [])])
    monkeypatch.setattr(transport, "read_thread", lambda thread, count: next(views))
    return fake_send


@pytest.mark.parametrize("detail, guidance", [
    ("unreadable", "Check that the T3 CLI runs and can read the recipient with thread show."),
    ("waiting for user input", "Wait for the user to respond."),
])
def test_hold_guidance_distinguishes_recipient_states(detail, guidance):
    from flowstate_core.coordinator_reports import fallback_line

    line = fallback_line(1, HANDOFF, dict(status="pending", detail=detail))
    assert guidance in line
    assert "Retry the same handoff ID only after confirming the thread is clear." in line


def test_held_report_retries_without_direct_fallback(cli, held, tmp_path, capsys):
    bind(cli, "current")
    report(cli)
    held.assert_not_called()
    assert handoff(tmp_path / "ledger.json")["status"] == "pending"
    assert "t3_thread_send" not in capsys.readouterr().err
    report(cli)
    assert handoff(tmp_path / "ledger.json")["status"] == "sent"
    held.assert_called_once()


def test_held_event_remains_pending_until_retry(held):
    from flowstate_core import ea_events

    row = dict(status="pending", by="t3:lead", kind="decision", text="Review", project="app")
    data = {"ea_events": {"ev": row}, "executives": {"t3:ea": {"seen": "9999-01-01"}}}
    args = ("ev", "stamp", nullcontext, lambda: data, lambda data: None)
    assert ea_events.deliver(*args)["status"] == "pending"
    held.assert_not_called()
    assert ea_events.deliver(*args)["status"] == "sent"
    held.assert_called_once()


def test_held_answer_warns_but_clear_orchestrator_receives_notice(cli, held, tmp_path):
    from flowstate_core import answer_notify

    bind(cli, "current")
    data = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    item = dict(data["items"][0], answer="yes", answered_via="page")
    warning = answer_notify.notify_coordinator(data, item, replaced=True)
    held.assert_called_once()
    assert held.call_args.args[0][-2] == "current"
    assert "Lead not notified" in warning


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(FLOWSTATE / "scripts"))
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead")
    import flowstate
    assert flowstate.main(["hello", "--repo", "app", "--session", "Lead t3:lead"]) == 0
    assert flowstate.main(["add", "--repo", "app", "--title", "Assigned change"]) == 0

    def invoke(argv, *, caller=None):
        with monkeypatch.context() as identity:
            if caller is not None:
                identity.setenv("T3CODE_THREAD_ID", caller)
            return flowstate.main(argv)

    return invoke


@pytest.fixture
def transport(cli, monkeypatch):
    from flowstate_core import coordinator_reports

    fake = Mock(return_value=("sent", None))
    monkeypatch.setattr(coordinator_reports, "send_handoff", fake, raising=False)
    return fake


def bind(cli, thread):
    assert cli(["coordinator", "--session", f"Coordinator t3:{thread}", "--repo", "app"], caller=thread) == 0


def report(cli, text=REPORT, *options):
    return cli(["coordinator-report", "1", "--text", text, "--handoff", HANDOFF, "--next-action", ACTION,
                *options])


def handoff(ledger):
    return json.loads(ledger.read_text(encoding="utf-8"))["items"][0]["coordinator_handoffs"][HANDOFF]


def test_quiet_report_skips_the_transport(cli, transport):
    bind(cli, "current")
    assert cli(["coordinator-report", "1", "--text", "Tests are running."]) == 0
    transport.assert_not_called()


def test_actionable_report_persists_the_action_before_delivery(cli, transport, tmp_path):
    bind(cli, "current")
    ledger = tmp_path / "ledger.json"
    observed = []
    transport.side_effect = lambda *_: (observed.append(handoff(ledger)) or "sent", None)

    assert report(cli) == 0
    target, message = transport.call_args.args
    assert target == "current"
    assert ACTION in message
    assert observed[0]["next_action"] == ACTION
    assert handoff(ledger)["status"] == "sent"


def test_reworded_terminal_reports_send_only_once(cli, transport):
    bind(cli, "current")
    assert report(cli) == 0
    assert report(cli, "The reviewed branch is ready for acceptance.") == 0
    transport.assert_called_once()


def test_pending_handoff_survives_the_recent_routine_report_cutoff(cli, transport, monkeypatch, capsys):
    from flowstate_core.coordinator_reports import RECENT_REPORTS

    assert report(cli) == 0
    for item in range(2, RECENT_REPORTS + 2):
        cli(["add", "--repo", "app", "--title", f"Routine work {item}"])
        cli(["coordinator-report", str(item), "--text", "Tests are running."])
    bind(cli, "current")
    monkeypatch.setenv("T3CODE_THREAD_ID", "current")
    capsys.readouterr()
    assert cli(["coordinator-reports"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["item"] for row in rows if "pending_handoffs" in row] == [1]
    assert len(rows) == RECENT_REPORTS + 1


def test_overlapping_report_cannot_send_again_while_first_send_is_open(cli, transport):
    bind(cli, "current")

    def during_send(*_):
        assert report(cli, "Same handoff from a retried invocation.") == 0
        return "sent", None

    transport.side_effect = during_send
    assert report(cli) == 0
    transport.assert_called_once()


@pytest.mark.parametrize("had_recipient", [False, True])
def test_pending_notification_uses_the_current_recipient_at_retry(cli, transport, had_recipient, tmp_path):
    if had_recipient:
        bind(cli, "old")
    transport.side_effect = [("pending", "transport could not start"), ("sent", None)] if had_recipient else None
    assert report(cli) == 0
    assert handoff(tmp_path / "ledger.json")["status"] == "pending"

    bind(cli, "current")
    assert report(cli, "The change has been reviewed.") == 0
    assert [call.args[0] for call in transport.call_args_list] == (["old", "current"] if had_recipient else ["current"])
    assert REPORT in transport.call_args.args[1]


@pytest.mark.parametrize(("resolution", "send_count"), [("sent", 1), ("unsent", 2)])
def test_unknown_host_ack_is_not_resent_without_reconciliation(cli, transport, resolution, send_count):
    bind(cli, "current")
    transport.side_effect = [("uncertain", "transport timed out"), ("sent", None)]
    assert report(cli) == 0
    assert report(cli) == 0
    transport.assert_called_once()

    assert report(cli, REPORT, "--resolve-delivery", resolution) == 0
    assert transport.call_count == send_count


def age(ledger, thread):
    data = json.loads(ledger.read_text(encoding="utf-8"))
    data["coordinators"][f"t3:{thread}"]["seen"] = "2020-01-01T00:00:00Z"
    ledger.write_text(json.dumps(data), encoding="utf-8")


def test_pending_report_names_the_launch_thread_to_send_to_and_records_it(cli, transport, tmp_path, capsys):
    bind(cli, "launcher")
    age(tmp_path / "ledger.json", "launcher")
    capsys.readouterr()

    assert report(cli) == 0

    err = capsys.readouterr().err
    assert "t3_thread_send" in err and "launcher" in err and HANDOFF in err
    assert handoff(tmp_path / "ledger.json")["fallback_thread"] == "launcher"
    transport.assert_not_called()


def test_pending_report_without_a_launch_token_says_so(cli, transport, tmp_path, capsys):
    assert report(cli) == 0

    assert "no launch Orchestrator thread is recorded" in capsys.readouterr().err
    assert "fallback_thread" not in handoff(tmp_path / "ledger.json")


def test_failed_send_also_names_the_thread_to_send_to(cli, transport, tmp_path, capsys):
    bind(cli, "current")
    transport.return_value = ("pending", "the T3 send process could not start")
    capsys.readouterr()

    assert report(cli) == 0

    assert "t3_thread_send" in capsys.readouterr().err
    assert handoff(tmp_path / "ledger.json")["fallback_thread"] == "current"


def test_uncertain_send_asks_to_check_the_thread_before_sending(cli, transport, capsys):
    bind(cli, "current")
    transport.return_value = ("uncertain", "the T3 send timed out before acknowledgement")
    capsys.readouterr()

    assert report(cli) == 0

    err = capsys.readouterr().err
    assert f"check Orchestrator thread current for {HANDOFF}" in err
    assert "--resolve-delivery" in err
    assert "call t3_thread_send" not in err


def test_sent_report_prints_no_fallback_line(cli, transport, tmp_path, capsys):
    bind(cli, "current")
    capsys.readouterr()

    assert report(cli) == 0

    assert "t3_thread_send" not in capsys.readouterr().err
    assert "fallback_thread" not in handoff(tmp_path / "ledger.json")


@pytest.mark.parametrize("command", [["who"], ["questions"]])
def test_stale_coordinator_registration_shows_a_warning(cli, tmp_path, capsys, command):
    bind(cli, "old")
    age(tmp_path / "ledger.json", "old")
    capsys.readouterr()

    assert cli(command) == 0

    err = capsys.readouterr().err
    assert "Orchestrator t3:old" in err and "stale" in err


@pytest.mark.parametrize("command", [["who"], ["questions"]])
def test_fresh_coordinator_registration_shows_no_warning(cli, capsys, command):
    bind(cli, "current")
    capsys.readouterr()

    assert cli(command) == 0

    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("variable, config, expected", [
    ("from-env", {"t3_cli": "from-config"}, "from-env"),
    (None, {"t3_cli": "from-config"}, "from-config"),
    (None, {}, None),
])
def test_t3_cli_prefers_the_variable_then_the_user_config(monkeypatch, tmp_path, variable, config, expected):
    monkeypatch.syspath_prepend(str(FLOWSTATE / "scripts"))
    from flowstate_core import coordinator_handoffs

    for name in ("HOME", "USERPROFILE", "T3CODE_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.delenv("T3CODE_CLI_PATH", raising=False)
    if variable:
        monkeypatch.setenv("T3CODE_CLI_PATH", variable)
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "config.json").write_text(json.dumps(config), encoding="utf-8")

    assert coordinator_handoffs.t3_cli() == expected


def test_t3_transport_queues_the_message_over_stdin(monkeypatch):
    monkeypatch.syspath_prepend(str(FLOWSTATE / "scripts"))
    from flowstate_core import coordinator_handoffs

    monkeypatch.setenv("T3CODE_CLI_PATH", "t3.cmd")
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(coordinator_handoffs.subprocess, "run", run)

    assert coordinator_handoffs.send_handoff("current", "Review résumé & accept.") == ("sent", None)
    assert run.call_args.args[0] == ["t3.cmd", "thread", "send", "--json", "current", "-"]
    assert run.call_args.kwargs["input"] == "Review résumé & accept.".encode("utf-8")
