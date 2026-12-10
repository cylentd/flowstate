"""Doc contract: the test-disclosure guidance exists, and its example runs for real."""
import subprocess
import sys

from conftest import CHECKOUT, git_env

README = CHECKOUT / ".claude" / "skills" / "flowstate" / "README.md"
SKILL = CHECKOUT / ".claude" / "skills" / "flowstate" / "SKILL.md"
DEMO = CHECKOUT / "examples" / "test-disclosure" / "demo.py"
LOG_COMMAND = "git log --extended-regexp --grep='^(Test-Reapproved|Test-Tightened):' --format='%h %s%n%b'"


def section():
    text = README.read_text(encoding="utf-8")
    assert "## Test disclosures" in text, "README has no 'Test disclosures' section"
    body = text.split("## Test disclosures", 1)[1]
    return body.split("\n## ", 1)[0]


def test_section_names_both_trailers_and_the_review_checks():
    body = section()
    assert "Test-Tightened: ENTRY" in body
    assert "Test-Reapproved: ENTRY" in body
    assert "not a personal sign-off" in body
    for check in ("skipped cases", "removed assertions", "widened tolerances"):
        assert check in body, check


def test_section_states_the_escalation_rule():
    body = section()
    assert "unsettled product behavior" in body
    assert "token gate" in body
    assert "off by default" in body
    assert "per-test token" in body


def test_skill_points_at_the_section():
    assert "README.md#test-disclosures" in SKILL.read_text(encoding="utf-8")


def test_readme_lists_the_log_command_the_example_runs():
    assert LOG_COMMAND in section()


def test_example_lists_the_disclosed_test_change(tmp_path):
    env = git_env(tmp_path)
    done = subprocess.run([sys.executable, str(DEMO), str(tmp_path / "demo")], env=env,
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert "Test-Tightened: test_count" in done.stdout
    assert LOG_COMMAND in done.stdout
