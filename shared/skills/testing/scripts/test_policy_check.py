"""The test strategy is reachable from an installed home, and the check says so when it is not."""
import json
import pathlib

import policy_check as policy

SKILLS = pathlib.Path(__file__).resolve().parents[2]
SHARED = SKILLS.parent


def installed_home(tmp_path, version="1.0", drop=None, instructions=None):
    """A fake home holding the installed files policy_check reads."""
    framework = tmp_path / ".agents" / "skills" / "testing" / "framework"
    framework.mkdir(parents=True)
    for name in policy.REQUIRED:
        if name != drop:
            (framework / name).write_text("# text\n", encoding="utf-8")
    (framework / "PROVENANCE.json").write_text(json.dumps({"version": version, "source": "x"}), encoding="utf-8")
    codex = tmp_path / ".codex"
    codex.mkdir()
    (codex / "AGENTS.md").write_text(instructions or f"read {policy.POINTER}\n", encoding="utf-8")
    return tmp_path


def test_complete_install_reports_its_version(tmp_path):
    code, lines = policy.check(installed_home(tmp_path, version="2.5"))
    assert code == 0
    assert lines == ["strategy 2.5 installed"]


def test_missing_strategy_file_fails_and_names_it(tmp_path):
    code, lines = policy.check(installed_home(tmp_path, drop="strategy.md"))
    assert code == 1
    assert lines == ["missing strategy.md"]


def test_codex_rules_without_the_pointer_fail(tmp_path):
    code, lines = policy.check(installed_home(tmp_path, instructions="nothing here\n"))
    assert code == 1
    assert lines == [f"{policy.CODEX_RULES} does not point at {policy.POINTER}"]


def test_codex_rules_are_not_expected_without_the_house_rules(tmp_path):
    home = installed_home(tmp_path, version="2.5", instructions="nothing here\n")
    assert policy.check(home, codex=False) == (0, ["strategy 2.5 installed"])
    assert policy.main(["--home", str(home), "--skip-codex"]) == 0


def test_shared_instructions_point_at_the_installed_path():
    assert policy.POINTER in (SHARED / "instructions.md").read_text(encoding="utf-8")


def test_repo_framework_has_every_required_file():
    framework = SKILLS / "testing" / "framework"
    assert [n for n in policy.REQUIRED if not (framework / n).is_file()] == []


def test_no_live_doc_points_at_the_old_unversioned_folder():
    docs = [SHARED / "instructions.md", *(SKILLS / "testing").glob("*.md"), *(SKILLS / "testing/references").glob("*.md")]
    assert [p.name for p in docs if "Github/agentic-testing-framework" in p.read_text(encoding="utf-8")] == []
