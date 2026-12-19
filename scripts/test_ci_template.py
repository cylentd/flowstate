"""The adopter CI gate template ships, runs the leak scan and scoped lane, and is documented."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "shared" / "templates" / "flowstate-ci.yml"


def _text():
    assert TEMPLATE.is_file(), "adopters need shared/templates/flowstate-ci.yml"
    return TEMPLATE.read_text(encoding="utf-8")


def test_runs_on_prs_and_merge_groups_on_a_hosted_runner():
    text = _text()
    assert "pull_request:" in text and "merge_group:" in text
    assert "runs-on: ubuntu-latest" in text
    assert "self-hosted" not in text


def test_runs_leak_scan_and_scoped_lane_against_the_base():
    text = _text()
    assert "scripts/leak_scan.py --ref HEAD" in text
    assert 'scripts/run_suites.py --base "$BASE_SHA"' in text
    assert "fetch-depth: 0" in text


def test_job_name_is_stable_for_required_checks():
    assert "\n  ci:\n    name: Flowstate CI\n" in _text()


def test_template_uses_a_read_only_token():
    text = _text()
    assert "permissions:\n  contents: read" in text
    assert "persist-credentials: false" in text


def test_landing_policy_documents_the_ci_template():
    landing = (ROOT / "shared" / "landing.md").read_text(encoding="utf-8")
    assert "templates/flowstate-ci.yml" in landing
