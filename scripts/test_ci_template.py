"""The adopter CI gate template ships, installs dependencies, runs the adopter's test command, and is mapped."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import impact  # noqa: E402

import yaml  # noqa: E402  PyYAML parses the workflow (.github/platform-requirements.txt); a missing one fails collection loudly

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "shared" / "templates" / "flowstate-ci.yml"


def _workflow():
    assert TEMPLATE.is_file(), "adopters need shared/templates/flowstate-ci.yml"
    return yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))


def _job():
    return _workflow()["jobs"]["ci"]


def test_runs_on_prs_and_merge_groups_on_a_hosted_runner():
    triggers = _workflow()[True]  # PyYAML reads the bare key `on` as True
    assert {"pull_request", "merge_group"} <= set(triggers)
    assert _job()["runs-on"] == "ubuntu-latest"


def test_token_is_read_only_and_job_name_is_stable():
    assert _workflow()["permissions"] == {"contents": "read"}
    assert _job()["name"] == "Flowstate CI"


def test_install_precedes_the_adopters_test_command():
    steps = _job()["steps"]
    names = [step.get("name", "") for step in steps]
    install = next(i for i, name in enumerate(names) if name.startswith("Install"))
    test = next(i for i, name in enumerate(names) if name.startswith("Run"))
    assert install < test
    assert "pytest" in steps[install]["run"]


def test_base_sha_and_command_reach_the_step_through_env_only():
    step = next(s for s in _job()["steps"] if s.get("name", "").startswith("Run"))
    assert "BASE_SHA" in step["env"] and "TEST_COMMAND" in step["env"]
    assert "${{" not in step["run"], "expressions in run: allow script injection"


def test_template_needs_no_flowstate_scripts():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "scripts/run_suites.py" not in text and "scripts/leak_scan.py" not in text
    assert "self-hosted" not in text


def test_landing_policy_documents_the_ci_template():
    landing = (ROOT / "shared" / "landing.md").read_text(encoding="utf-8")
    assert "templates/flowstate-ci.yml" in landing
    assert "TEST_COMMAND" in landing


@pytest.mark.parametrize("path", ["scripts/test_ci_template.py", "shared/templates/flowstate-ci.yml"])
def test_impact_maps_the_template_and_its_test(path):
    pick = impact.select([path])
    assert pick["all"] is False, pick["why"]
    assert "scripts/test_ci_template.py" in pick["suites"]

def test_adopter_checkout_does_not_persist_credentials_and_fetches_history():
    checkout, = (step for step in _job()["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] is False
    assert checkout["with"]["fetch-depth"] == 0
