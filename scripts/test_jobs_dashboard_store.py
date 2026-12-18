"""The dashboard asks the Flowstate store from the repo that holds it, and never leaks stderr."""
import json
import subprocess

import pytest
from test_jobs_dashboard import POWERSHELL, SCRIPTS

SECTION_START, SECTION_END = "function Read-JsonFile", "# Land times:"


@pytest.fixture()
def run_section(tmp_path, monkeypatch):
    source = (SCRIPTS / "jobs-dashboard.ps1").read_text(encoding="utf-8-sig")
    section = source[source.index(SECTION_START):source.index(SECTION_END)]
    command = f'$ErrorActionPreference = "Stop"; $PSScriptRoot = "{SCRIPTS}"\n{section}\n$ledger | ConvertTo-Json -Compress'
    for name in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / "elsewhere").mkdir()

    def run(config_text):
        (tmp_path / ".flowstate" / "config.json").write_text(config_text, encoding="utf-8")
        return subprocess.run([POWERSHELL, "-NoProfile", "-Command", command], cwd=tmp_path / "elsewhere",
                              capture_output=True, text=True, check=True)
    return run


def test_repo_store_resolves_from_the_dashboards_repo_not_the_working_folder(run_section):
    result = run_section(json.dumps({"store": "repo"}))

    assert json.loads(result.stdout)["error"] is None


def test_an_unresolvable_store_says_so_on_the_page_and_leaves_stderr_empty(run_section):
    result = run_section("{not json")

    assert json.loads(result.stdout)["error"] == "ledger store could not be resolved"
    assert result.stderr == ""
