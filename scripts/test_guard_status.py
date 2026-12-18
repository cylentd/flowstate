"""guard-status.ps1: install.ps1 names a guard this PC has lost and says how to get it back."""
import json
import os
import subprocess

from powershell_fixture import POWERSHELL

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "guard-status.ps1")
FIREWALL = "firewall"
NPM = "npm"
BUN = "bun"
GOOD_NPMRC = "min-release-age=7\n"
GOOD_BUNFIG = "[install]\nminimumReleaseAge = 604800\n"


def status(home, rule_on=True):
    fake = "$true" if rule_on else "$false"
    # install.ps1 runs under Stop, where any error in the status code would end the install.
    code = (f"$ErrorActionPreference = 'Stop'; . '{SCRIPT}'; function Test-EgressRule {{ {fake} }}; "
            f"ConvertTo-Json -Compress @(Get-GuardStatus '{home}')")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return {row["Key"]: row for row in json.loads(done.stdout)}


def machine(home, npmrc=GOOD_NPMRC, bunfig=GOOD_BUNFIG):
    if npmrc is not None:
        (home / ".npmrc").write_text(npmrc)
    if bunfig is not None:
        (home / ".bunfig.toml").write_text(bunfig)
    return home


def test_a_machine_with_every_guard_reports_all_ok(tmp_path):
    rows = status(machine(tmp_path))
    assert {key: row["Ok"] for key, row in rows.items()} == {FIREWALL: True, NPM: True, BUN: True}


def test_a_missing_firewall_rule_is_reported_with_the_way_back(tmp_path):
    row = status(machine(tmp_path), rule_on=False)[FIREWALL]
    assert row["Ok"] is False
    assert "admin PowerShell" in row["Fix"]
    assert "egress-guard.ps1" in row["Fix"]


@pytest.mark.parametrize("key, text", [(NPM, "min-release-age=7"), (BUN, "minimumReleaseAge = 604800")])
def test_a_rebuilt_machine_with_no_files_says_what_to_add(tmp_path, key, text):
    row = status(machine(tmp_path, npmrc=None, bunfig=None))[key]
    assert row["Ok"] is False
    assert text in row["Fix"]


@pytest.mark.parametrize("npmrc", ["registry=https://example.test/\n", "# min-release-age=7\n", "min-release-age=1\n"])
def test_an_npm_wait_that_is_absent_commented_out_or_shortened_is_lost(tmp_path, npmrc):
    assert status(machine(tmp_path, npmrc=npmrc))[NPM]["Ok"] is False


@pytest.mark.parametrize("bunfig", ["[install]\n", "[install]\n# minimumReleaseAge = 604800\n",
                                    "[install]\nminimumReleaseAge = 60\n"])
def test_a_bun_wait_that_is_absent_commented_out_or_shortened_is_lost(tmp_path, bunfig):
    assert status(machine(tmp_path, bunfig=bunfig))[BUN]["Ok"] is False


@pytest.mark.parametrize("npmrc", [
    "min-release-age=7\nmin-release-age=0\n",  # npm keeps the last value
    "min-release-age=7\nmin-release-age=soon\n",
    "MIN-RELEASE-AGE=7\n",  # npm keys are case-sensitive
    "min-release-age=7x\n",
    "[other]\nmin-release-age=7\n",
])
def test_an_npm_wait_npm_would_not_apply_is_lost(tmp_path, npmrc):
    assert status(machine(tmp_path, npmrc=npmrc))[NPM]["Ok"] is False


@pytest.mark.parametrize("bunfig", [
    "minimumReleaseAge = 604800\n",  # bun reads this key from [install] only
    "[run]\nminimumReleaseAge = 604800\n",
    "[install.scopes]\nminimumReleaseAge = 604800\n",
    "[install]\nsilent = true\n[run]\nminimumReleaseAge = 604800\n",
    "[install]\nMINIMUMRELEASEAGE = 604800\n",
])
def test_a_bun_wait_bun_would_not_apply_is_lost(tmp_path, bunfig):
    assert status(machine(tmp_path, bunfig=bunfig))[BUN]["Ok"] is False


def test_an_npmrc_saved_as_utf16_is_lost(tmp_path):
    # What a PowerShell 5.1 `>` writes. npm reads the file as UTF-8, so the setting does nothing.
    (tmp_path / ".npmrc").write_bytes(GOOD_NPMRC.encode("utf-16"))
    assert status(machine(tmp_path, npmrc=None))[NPM]["Ok"] is False


def test_an_npmrc_saved_as_utf8_with_a_bom_still_counts(tmp_path):
    (tmp_path / ".npmrc").write_bytes(GOOD_NPMRC.encode("utf-8-sig"))
    assert status(machine(tmp_path, npmrc=None))[NPM]["Ok"] is True


def test_a_wait_too_large_to_read_is_a_failed_row_not_a_crash(tmp_path):
    assert status(machine(tmp_path, npmrc="min-release-age=99999999999\n"))[NPM]["Ok"] is False


def test_an_unreadable_settings_file_is_a_failed_row_not_a_crash(tmp_path):
    (tmp_path / ".npmrc").mkdir()
    assert status(machine(tmp_path, npmrc=None))[NPM]["Ok"] is False


def test_a_longer_wait_still_counts(tmp_path):
    rows = status(machine(tmp_path, npmrc="min-release-age=14\n", bunfig="[install]\nminimumReleaseAge = 1209600\n"))
    assert rows[NPM]["Ok"] is True
    assert rows[BUN]["Ok"] is True


def test_a_comment_after_the_value_still_counts(tmp_path):
    bunfig = "[install]\nminimumReleaseAge = 604800 # 7 days\n[run]\nsilent = true\n"
    assert status(machine(tmp_path, bunfig=bunfig))[BUN]["Ok"] is True


@pytest.mark.parametrize("key, name", [(FIREWALL, "agent-guard-block-odd-ports"), (NPM, ".npmrc"), (BUN, ".bunfig.toml")])
def test_a_row_reads_true_whether_or_not_the_guard_is_there(tmp_path, key, name):
    row = status(tmp_path, rule_on=False)[key]
    assert name in row["Detail"]
    assert "must" in row["Detail"]


def test_the_real_rule_check_is_what_runs_when_nothing_replaces_it(tmp_path):
    code = (f". '{SCRIPT}'; $RULE_NAME = 'agent-guard-no-such-rule'; "
            f"ConvertTo-Json -Compress @(Get-GuardStatus '{machine(tmp_path)}')")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert {row["Key"]: row["Ok"] for row in json.loads(done.stdout)}[FIREWALL] is False
