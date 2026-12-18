"""egress-guard.ps1: the block list covers every TCP port except the allowed ones, on public addresses only."""
import ipaddress
import json
import os
import subprocess

from powershell_fixture import POWERSHELL

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "egress-guard.ps1")
TOP_PORT = 65535
ALLOWED = {53, 80, 443, 2099, 5222, 5223, 5228, 5229, 5230, 8088} | set(range(8393, 8401)) | set(range(27015, 27051))
CURSOR_PAYLOAD_PORTS = {22, 8099}
LOCAL_ADDRESSES = ["10.0.0.5", "100.64.0.0", "100.100.100.100", "100.127.255.255", "127.0.0.1", "169.254.1.1",
                   "172.16.0.1", "172.31.255.1", "192.168.1.1"]
PUBLIC_ADDRESSES = ["8.8.8.8", "11.0.0.1", "100.63.255.255", "100.128.0.0", "134.209.82.225", "172.15.0.1",
                    "172.32.0.1", "192.167.0.1", "192.169.0.1", "223.255.255.255", "2606:4700::1"]


def from_script(expression):
    code = f". '{SCRIPT}'; ConvertTo-Json -Compress @({expression})"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def expand(ranges):
    ports = set()
    for item in ranges:
        low, _, high = item.partition("-")
        ports.update(range(int(low), int(high or low) + 1))
    return ports


def in_ranges(address, ranges):
    target = ipaddress.ip_address(address)
    for item in ranges:
        low, high = (ipaddress.ip_address(end) for end in item.split("-"))
        if low.version == target.version and low <= target <= high:
            return True
    return False


def test_the_script_and_this_test_agree_on_the_allowed_ports():
    assert set(from_script("$ALLOWED_PORTS")) == ALLOWED


def test_the_cursor_tunnel_and_beacon_ports_are_blocked():
    assert CURSOR_PAYLOAD_PORTS <= expand(from_script("Get-BlockedPorts"))


def test_every_port_outside_the_list_is_blocked():
    assert expand(from_script("Get-BlockedPorts")) == set(range(1, TOP_PORT + 1)) - ALLOWED


def test_local_and_tailnet_addresses_are_outside_the_rule():
    ranges = from_script("$PUBLIC_RANGES")
    assert [address for address in LOCAL_ADDRESSES if in_ranges(address, ranges)] == []


def test_public_addresses_are_inside_the_rule():
    ranges = from_script("$PUBLIC_RANGES")
    assert [address for address in PUBLIC_ADDRESSES if not in_ranges(address, ranges)] == []


def rule_is_on(fake_rules):
    code = f". '{SCRIPT}'; function Get-NetFirewallRule {{ {fake_rules} }}; Test-EgressRule"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_an_enabled_rule_counts_as_on():
    assert rule_is_on("[pscustomobject]@{Enabled='True'}") == "True"


def test_a_disabled_rule_counts_as_off():
    assert rule_is_on("[pscustomobject]@{Enabled='False'}") == "False"


def test_a_missing_rule_counts_as_off():
    assert rule_is_on("") == "False"


def test_one_disabled_copy_counts_as_off():
    assert rule_is_on("[pscustomobject]@{Enabled='True'}; [pscustomobject]@{Enabled='False'}") == "False"


def test_a_real_lookup_of_a_rule_that_does_not_exist_needs_no_admin():
    code = f". '{SCRIPT}'; $RULE_NAME = 'agent-guard-no-such-rule'; Test-EgressRule"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


def test_dot_sourcing_the_script_changes_nothing():
    code = f". '{SCRIPT}'; 'loaded'"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "loaded"
