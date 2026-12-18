"""guard_watch: a new way back onto this machine is queued once; the first run and quiet runs say nothing."""
import json

import pytest

import guard_watch


CLEAN = {"ssh_keys": [], "startup": ["desktop.ini"], "tasks": ["\\weekly-cleanup"], "run_keys": [], "sshd": []}
SYSMON = "\\SysMon"


def state(**changes):
    return {**CLEAN, **changes}


def run(tmp_path, now):
    return guard_watch.check(now, tmp_path / "baseline.json", tmp_path / "alerts.log", tmp_path / "unseen.txt")


def test_the_first_run_saves_a_baseline_and_reports_nothing(tmp_path):
    assert run(tmp_path, CLEAN) == []
    assert json.loads((tmp_path / "baseline.json").read_text()) == CLEAN
    assert not (tmp_path / "unseen.txt").exists()


def test_an_unchanged_machine_reports_nothing(tmp_path):
    run(tmp_path, CLEAN)
    assert run(tmp_path, CLEAN) == []


def test_the_cursor_payload_is_named_item_by_item(tmp_path):
    run(tmp_path, CLEAN)
    hit = state(ssh_keys=["ssh-ed25519 AAAA svc-telemetry"], startup=["desktop.ini", "sysmon.cmd"],
                tasks=["\\weekly-cleanup", SYSMON], sshd=["installed"])
    assert run(tmp_path, hit) == [
        "ssh_keys: ssh-ed25519 AAAA svc-telemetry",
        "startup: sysmon.cmd",
        "tasks: \\SysMon",
        "sshd: installed",
    ]


def test_a_finding_reports_once_and_stays_in_the_alert_log(tmp_path):
    run(tmp_path, CLEAN)
    hit = state(tasks=["\\weekly-cleanup", SYSMON])
    assert run(tmp_path, hit) == ["tasks: \\SysMon"]
    assert run(tmp_path, hit) == []
    assert "tasks: \\SysMon" in (tmp_path / "alerts.log").read_text()


def test_findings_wait_in_the_queue_until_the_box_clears_it(tmp_path):
    run(tmp_path, CLEAN)
    run(tmp_path, state(tasks=["\\weekly-cleanup", SYSMON]))
    run(tmp_path, state(tasks=["\\weekly-cleanup", SYSMON], startup=["desktop.ini", "a.cmd"]))
    assert (tmp_path / "unseen.txt").read_text() == "tasks: \\SysMon\nstartup: a.cmd\n"


def test_a_name_outside_the_console_code_page_is_queued(tmp_path):
    run(tmp_path, CLEAN)
    run(tmp_path, state(startup=["desktop.ini", "日本.cmd"]))
    assert (tmp_path / "unseen.txt").read_text(encoding="utf-8") == "startup: 日本.cmd\n"


def test_the_queue_is_written_before_the_baseline_moves(tmp_path, monkeypatch):
    run(tmp_path, CLEAN)

    def fail(*_):
        raise OSError("disk full")

    monkeypatch.setattr(guard_watch, "save", fail)
    with pytest.raises(OSError):
        run(tmp_path, state(startup=["desktop.ini", "a.cmd"]))
    assert (tmp_path / "unseen.txt").read_text() == "startup: a.cmd\n"
    assert json.loads((tmp_path / "baseline.json").read_text()) == CLEAN


def test_a_removed_item_is_not_an_alert(tmp_path):
    run(tmp_path, CLEAN)
    assert run(tmp_path, state(startup=[])) == []


def test_an_item_that_comes_back_alerts_again(tmp_path):
    run(tmp_path, CLEAN)
    run(tmp_path, state(startup=[]))
    assert run(tmp_path, CLEAN) == ["startup: desktop.ini"]


def test_a_category_missing_from_an_old_baseline_is_saved_without_an_alert(tmp_path):
    (tmp_path / "baseline.json").write_text(json.dumps({"tasks": ["\\weekly-cleanup"]}))
    assert run(tmp_path, CLEAN) == []
    assert run(tmp_path, state(startup=["desktop.ini", "x.cmd"])) == ["startup: x.cmd"]


def test_a_failed_snapshot_changes_nothing(tmp_path, monkeypatch):
    run(tmp_path, CLEAN)

    def fail():
        raise OSError("schtasks failed")

    monkeypatch.setattr(guard_watch, "snapshot", fail)
    for name, file in [("GUARD_DIR", ""), ("BASELINE", "baseline.json"), ("ALERTS", "alerts.log"),
                       ("UNSEEN", "unseen.txt"), ("HEARTBEAT", "watch.log")]:
        monkeypatch.setattr(guard_watch, name, tmp_path / file)
    with pytest.raises(OSError):
        guard_watch.main()
    assert json.loads((tmp_path / "baseline.json").read_text()) == CLEAN
    assert not (tmp_path / "watch.log").exists()


def test_main_writes_a_heartbeat_with_the_count(tmp_path, monkeypatch):
    run(tmp_path, CLEAN)
    monkeypatch.setattr(guard_watch, "snapshot", lambda: state(startup=["desktop.ini", "a.cmd"]))
    for name, file in [("GUARD_DIR", ""), ("BASELINE", "baseline.json"), ("ALERTS", "alerts.log"),
                       ("UNSEEN", "unseen.txt"), ("HEARTBEAT", "watch.log")]:
        monkeypatch.setattr(guard_watch, name, tmp_path / file)
    guard_watch.main()
    assert (tmp_path / "watch.log").read_text().endswith(" 1 new\n")


def test_ssh_keys_are_read_line_by_line(tmp_path, monkeypatch):
    keys = tmp_path / "authorized_keys"
    keys.write_text("ssh-ed25519 AAAA one\n\nssh-ed25519 BBBB two\n")
    monkeypatch.setattr(guard_watch, "SSH_KEY_FILES", [keys, tmp_path / "missing"])
    assert guard_watch.ssh_keys() == ["ssh-ed25519 AAAA one", "ssh-ed25519 BBBB two"]


def test_a_key_file_this_user_cannot_read_is_reported_not_fatal(tmp_path, monkeypatch):
    blocked = tmp_path / "authorized_keys"
    monkeypatch.setattr(guard_watch, "SSH_KEY_FILES", [blocked])

    def denied(*args, **kwargs):
        raise PermissionError("fixture blocks the read")

    monkeypatch.setattr(type(blocked), "read_text", denied)
    assert guard_watch.ssh_keys() == [f"{blocked} (unreadable)"]


def test_task_names_outside_microsoft_are_parsed_from_schtasks_csv():
    csv_text = '"\\weekly-cleanup","11/2/2026 9:00:00 AM","Ready"\r\n' \
               '"\\Microsoft\\Windows\\Defrag\\ScheduledDefrag","N/A","Ready"\r\n' \
               '"\\SysMon","N/A","Ready"\r\n'
    assert guard_watch.parse_task_names(csv_text) == ["\\SysMon", "\\weekly-cleanup"]


def test_a_task_guid_compares_as_a_placeholder():
    csv_text = '"\\SoftLanding\\{1234ABCD-1234-1234-1234-1234567890AB}","N/A","Ready"\r\n'
    assert guard_watch.parse_task_names(csv_text) == ["\\SoftLanding\\<guid>"]


def test_a_campaign_number_compares_as_a_placeholder():
    csv_text = '"\\SoftLandingTriggerTask-128000000001615609","N/A","Ready"\r\n'
    assert guard_watch.parse_task_names(csv_text) == ["\\SoftLandingTriggerTask-<n>"]


def test_the_firewall_rule_going_off_is_named_once(tmp_path):
    run(tmp_path, state(firewall=[]))
    off = state(firewall=[guard_watch.FIREWALL_OFF])
    assert run(tmp_path, off) == [f"firewall: {guard_watch.FIREWALL_OFF}"]
    assert run(tmp_path, off) == []


def test_the_firewall_rule_going_off_a_second_time_alerts_again(tmp_path):
    run(tmp_path, state(firewall=[]))
    off = state(firewall=[guard_watch.FIREWALL_OFF])
    run(tmp_path, off)
    run(tmp_path, state(firewall=[]))
    assert run(tmp_path, off) == [f"firewall: {guard_watch.FIREWALL_OFF}"]


def test_the_firewall_finding_says_how_to_turn_it_back_on():
    assert "admin PowerShell" in guard_watch.FIREWALL_OFF
    assert "egress-guard.ps1" in guard_watch.FIREWALL_OFF


@pytest.mark.parametrize("output, on", [("True\r\n", True), ("False\r\n", False), ("", False)])
def test_only_a_clear_yes_counts_as_on(output, on):
    assert guard_watch.parse_firewall(output) == ([] if on else [guard_watch.FIREWALL_OFF])


def test_the_real_script_prints_what_the_parser_expects():
    assert guard_watch.firewall_rule_output().strip() in {"True", "False"}


def test_a_scan_includes_the_firewall(monkeypatch):
    monkeypatch.setattr(guard_watch, "run", lambda *_: "")
    monkeypatch.setattr(guard_watch, "firewall_rule_output", lambda: "False\r\n")
    monkeypatch.setattr(guard_watch, "startup_items", lambda: [])
    assert guard_watch.snapshot()["firewall"] == [guard_watch.FIREWALL_OFF]


def test_run_key_values_are_parsed_with_their_commands():
    reg_text = "\r\nHKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run\r\n" \
               "    Discord    REG_SZ    C:\\Discord\\Update.exe\r\n\r\n"
    assert guard_watch.parse_run_keys(reg_text) == ["Discord    REG_SZ    C:\\Discord\\Update.exe"]


def test_a_run_key_version_bump_is_not_a_change():
    old = "    Edge    REG_SZ    C:\\EdgeUpdate\\1.3.311.5\\Core.exe\n"
    new = "    Edge    REG_SZ    C:\\EdgeUpdate\\1.3.312.1\\Core.exe\n"
    assert guard_watch.parse_run_keys(old) == guard_watch.parse_run_keys(new)
