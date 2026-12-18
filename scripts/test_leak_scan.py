"""leak_scan: the Phosphor icon allowlist is narrow (one icon name, in the vendored icon tables only)."""
import pytest

import leak_scan

# Built from pieces so this file itself never holds the personal-name literal.
NAME = "da" + "vid"
ICON = f"star-of-{NAME}"
VENDOR_DIR = "shared/skills/synced/abc_def/iphone-widget-builder"
ICON_ROW = f"{ICON}\tjudaism,jewish,hexagram".encode()


@pytest.mark.parametrize("table, row", [
    ("phosphor-names.tsv", ICON_ROW),
    ("phosphor/aliases.tsv", ICON_ROW),
    ("phosphor/drawings.tsv", f"starof{NAME}\t\tM201.21,128,231,76A8,8".encode()),
])
def test_phosphor_icon_name_is_not_a_leak_in_the_vendored_tables(table, row):
    assert list(leak_scan.findings(f"{VENDOR_DIR}/{table}", row)) == []


def test_phosphor_icon_name_is_a_leak_outside_the_vendored_tables():
    hits = list(leak_scan.findings("shared/notes.tsv", ICON_ROW))
    assert hits == ["shared/notes.tsv:1: personal name"]


def test_other_personal_name_use_is_still_a_leak_inside_the_vendored_tables():
    name = f"{VENDOR_DIR}/phosphor-names.tsv"
    hits = list(leak_scan.findings(name, f"{ICON}\ttags\n{NAME}-owner\ttags".encode()))
    assert hits == [f"{name}:2: personal name"]
