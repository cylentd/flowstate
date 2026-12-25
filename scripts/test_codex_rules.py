"""Tests for codex_rules.py: Codex must get the shared rules and its settings, and no other line may change."""
import pathlib
import sys
import tomllib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import codex_rules  # noqa: E402

CONFIG = 'model = "gpt-6-luna"\n\n[desktop]\nopen = true\n\n[windows]\nsandbox = "elevated"\n'


def _files(tmp_path):
    """A repo with both rule sources and a home with a ~/.codex holding the sample config."""
    root = tmp_path / "repo"
    (root / "shared").mkdir(parents=True)
    (root / "codex").mkdir()
    (root / "shared" / "instructions.md").write_text("# Shared\n", encoding="utf-8")
    (root / "codex" / "AGENTS.md").write_text("## Codex\n", encoding="utf-8")
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text(CONFIG, encoding="utf-8")
    return root, home


def test_rules_are_the_shared_file_then_the_codex_file(tmp_path):
    root, _ = _files(tmp_path)
    assert codex_rules.joined_rules(root) == "# Shared\n\n## Codex\n"


def _rule(root, name, body):
    folder = root / "claude" / "rules"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(body, encoding="utf-8")


def test_path_rules_stay_out_of_startup_even_when_present(tmp_path):
    root, _ = _files(tmp_path)
    _rule(root, "b.md", '---\npaths:\n  - "**/*.py"\n---\n\n# B rule\n')
    _rule(root, "a.md", "---\npaths:\n  - x\n---\n# A rule\n")
    assert codex_rules.joined_rules(root) == "# Shared\n\n## Codex\n"


@pytest.mark.parametrize(("name", "action"), [
    ("agent-files.md", "agent files"),
    ("architecture.md", "source or style"),
    ("tests.md", "test files"),
])
def test_startup_points_to_each_rule_before_the_action(name, action):
    root = pathlib.Path(__file__).resolve().parents[1]
    installed = f"~/.claude/rules/{name}"
    pointers = [line for line in codex_rules.joined_rules(root).splitlines() if installed in line]
    assert len(pointers) == 1
    assert pointers[0].startswith("- Before ") and action in pointers[0]
    assert (root / "claude" / "rules" / name).is_file()


def test_no_rules_folder_adds_no_path_rules_heading(tmp_path):
    root, _ = _files(tmp_path)
    assert "Path rules" not in codex_rules.joined_rules(root)


def test_settings_turn_subagents_off_and_raise_the_doc_limit():
    parsed = tomllib.loads(codex_rules.with_settings(CONFIG))
    assert parsed["features"]["multi_agent"] is False
    assert parsed["agents"]["enabled"] is False
    assert parsed["project_doc_max_bytes"] == 65536


def test_settings_leave_every_existing_line_in_order():
    before = [line for line in CONFIG.splitlines() if line]
    after = codex_rules.with_settings(CONFIG).splitlines()
    assert [line for line in after if line in before] == before


def test_a_top_level_key_lands_before_the_first_section():
    parsed = tomllib.loads(codex_rules.with_settings(CONFIG))
    assert "project_doc_max_bytes" not in parsed["desktop"]


def test_an_existing_value_is_replaced_not_duplicated():
    config = "project_doc_max_bytes = 1\n\n[features]\nmulti_agent = true\nother = 1\n\n[windows]\nsandbox = 1\n"
    parsed = tomllib.loads(codex_rules.with_settings(config))
    assert parsed["features"] == {"multi_agent": False, "other": 1}
    assert parsed["project_doc_max_bytes"] == 65536


def test_a_key_is_added_inside_its_existing_section():
    config = '[features]\nother = 1\n\n[windows]\nsandbox = "elevated"\n'
    parsed = tomllib.loads(codex_rules.with_settings(config))
    assert parsed["features"] == {"other": 1, "multi_agent": False}
    assert parsed["windows"] == {"sandbox": "elevated"}


def test_a_nested_section_is_not_mistaken_for_its_parent():
    config = "[agents.reviewer]\nenabled = true\n"
    parsed = tomllib.loads(codex_rules.with_settings(config))
    assert parsed["agents"]["reviewer"] == {"enabled": True}
    assert parsed["agents"]["enabled"] is False


def test_settings_are_already_right_the_second_time():
    once = codex_rules.with_settings(CONFIG)
    assert codex_rules.with_settings(once) == once


def test_crlf_line_endings_are_kept():
    text = codex_rules.with_settings(CONFIG.replace("\n", "\r\n"))
    assert "\n" not in text.replace("\r\n", "")


def test_a_config_that_will_not_parse_is_refused(tmp_path):
    root, home = _files(tmp_path)
    (home / ".codex" / "config.toml").write_text("model = [\n", encoding="utf-8")
    with pytest.raises(tomllib.TOMLDecodeError):
        codex_rules.main([], root, home)
    assert (home / ".codex" / "config.toml").read_text(encoding="utf-8") == "model = [\n"
    assert not (home / ".codex" / "AGENTS.md").exists()


def test_main_writes_both_files_and_says_so(tmp_path, capsys):
    root, home = _files(tmp_path)
    assert codex_rules.main([], root, home) == 0
    assert (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8") == "# Shared\n\n## Codex\n"
    assert tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))["agents"]["enabled"] is False
    assert capsys.readouterr().out.count("wrote") == 2


def test_check_reports_drift_and_changes_nothing(tmp_path, capsys):
    root, home = _files(tmp_path)
    assert codex_rules.main(["--check"], root, home) == 1
    assert not (home / ".codex" / "AGENTS.md").exists()
    assert (home / ".codex" / "config.toml").read_text(encoding="utf-8") == CONFIG
    assert capsys.readouterr().out.count("stale") == 2


def test_check_passes_after_a_write(tmp_path):
    root, home = _files(tmp_path)
    codex_rules.main([], root, home)
    assert codex_rules.main(["--check"], root, home) == 0


def test_codex_files_stay_when_the_house_rules_are_off(tmp_path):
    root, home = _files(tmp_path)
    (home / ".flowstate").mkdir()
    (home / ".flowstate" / "config.json").write_text('{"install": {"extras": []}}', encoding="utf-8")
    assert codex_rules.main([], root, home) == 0
    assert [path.name for path in (home / ".codex").iterdir()] == ["config.toml"]
    assert (home / ".codex" / "config.toml").read_text(encoding="utf-8") == CONFIG


def test_a_machine_with_no_codex_is_left_alone(tmp_path):
    root, home = _files(tmp_path)
    no_codex = tmp_path / "other"
    no_codex.mkdir()
    assert codex_rules.main([], root, no_codex) == 0
    assert list(no_codex.iterdir()) == []
