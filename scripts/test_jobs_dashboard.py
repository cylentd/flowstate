"""Exercise the dashboard's ledger section without querying scheduled tasks."""
import json
import subprocess
from pathlib import Path

import pytest

from powershell_fixture import POWERSHELL as FIXTURE_POWERSHELL

SCRIPTS = Path(__file__).resolve().parent
POWERSHELL = FIXTURE_POWERSHELL


@pytest.fixture()
def dashboard_stores(tmp_path, monkeypatch):
    for name, title in (("AGENT_CONDUCTOR_DIR", "legacy"), ("FLOWSTATE_DIR", "selected")):
        store = tmp_path / title
        store.mkdir()
        item = dict(id=1, state="running", title=title)
        (store / "ledger.json").write_text(json.dumps({"items": [item]}), encoding="utf-8")
        monkeypatch.setenv(name, str(store))
    monkeypatch.setenv("DASHBOARD_SCRIPTS", str(SCRIPTS))
    monkeypatch.setenv("AGENT_TIMELOG", str(tmp_path / "lands.jsonl"))  # The default needs USERPROFILE, which Linux lacks.


@pytest.fixture()
def ledger_command(dashboard_stores):
    source = (SCRIPTS / "jobs-dashboard.ps1").read_text(encoding="utf-8-sig")
    section = source[source.index("function Read-JsonFile"):source.index("# Land times:")]
    command = '$ErrorActionPreference = "Stop"; $PSScriptRoot = $env:DASHBOARD_SCRIPTS\n'
    return command + section + "\n$ledger | ConvertTo-Json -Depth 5 -Compress"


def test_dashboard_ledger_uses_flowstate_override(ledger_command):
    result = subprocess.run([POWERSHELL, "-NoProfile", "-Command", ledger_command],
                            cwd=SCRIPTS.parent, capture_output=True, text=True, check=True)

    assert [item["title"] for item in json.loads(result.stdout)["items"]] == ["selected"]
