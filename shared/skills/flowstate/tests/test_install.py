"""install.py copies the skills, writes opt-in hook notes and a config, and never clobbers a config."""
import json
import sys
from pathlib import Path

import pytest

FLOWSTATE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOWSTATE))
import install  # noqa: E402


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))  # a default path can never be the real one
    return tmp_path / "target", tmp_path / "cfg"


def run(dirs, *extra):
    target, cfg = dirs
    return install.main(["--target", str(target), "--config-dir", str(cfg), *extra])


def test_the_three_skills_are_copied_without_their_tests(dirs):
    assert run(dirs) == 0

    skills = dirs[0] / "skills"
    assert all((skills / name / "SKILL.md").is_file() for name in install.SKILLS)
    assert not (skills / "flowstate" / "tests").exists()
    assert (skills / "flowstate" / "scripts" / "flowstate.py").is_file()


def test_a_new_config_selects_the_repo_store_and_omits_unset_urls(dirs):
    run(dirs)

    assert json.loads((dirs[1] / "config.json").read_text(encoding="utf-8")) == {"store": "repo"}


def test_given_urls_and_store_are_written(dirs):
    run(dirs, "--store", "~/ledger", "--looks-url", "http://127.0.0.1:8000/looks/", "--routing-doc", "docs/routing.md")

    assert json.loads((dirs[1] / "config.json").read_text(encoding="utf-8")) == {
        "store": "~/ledger", "looks_url": "http://127.0.0.1:8000/looks/", "routing_doc": "docs/routing.md"}


def test_an_existing_config_is_kept_unless_forced(dirs):
    dirs[1].mkdir()
    config = dirs[1] / "config.json"
    config.write_text('{"store": "~/.agent-conductor"}', encoding="utf-8")

    run(dirs)
    assert config.read_text(encoding="utf-8") == '{"store": "~/.agent-conductor"}'

    run(dirs, "--force-config")
    assert json.loads(config.read_text(encoding="utf-8")) == {"store": "repo"}


def test_hook_notes_name_the_target_and_settings_json_is_untouched(dirs):
    dirs[0].mkdir()
    settings = dirs[0] / "settings.json"
    settings.write_text("{}", encoding="utf-8")

    run(dirs)

    notes = (dirs[1] / "hooks-snippet.md").read_text(encoding="utf-8")
    assert dirs[0].as_posix() + "/skills/flowstate/hooks/conductor_read_cap.py" in notes
    assert settings.read_text(encoding="utf-8") == "{}"


def test_role_agents_are_copied_when_the_skill_ships_them(dirs, tmp_path):
    source = tmp_path / "src"
    for name in install.SKILLS:
        (source / name).mkdir(parents=True)
        (source / name / "SKILL.md").write_text("x", encoding="utf-8")
    (source / "flowstate" / "hooks").mkdir()
    (source / "flowstate" / "hooks" / "settings.snippet.json").write_text("{}", encoding="utf-8")
    (source / "flowstate" / "agents").mkdir()
    (source / "flowstate" / "agents" / "builder.md").write_text("b", encoding="utf-8")

    run(dirs, "--source", str(source))

    assert (dirs[0] / "agents" / "builder.md").read_text(encoding="utf-8") == "b"


def test_dry_run_writes_nothing(dirs):
    run(dirs, "--dry-run")

    assert not dirs[0].exists() and not dirs[1].exists()


def test_config_only_writes_the_config_and_copies_nothing(dirs):
    assert run(dirs, "--config-only", "--store", "C:/ledger") == 0

    assert json.loads((dirs[1] / "config.json").read_text(encoding="utf-8")) == {"store": "C:/ledger"}
    assert not dirs[0].exists() and not (dirs[1] / "hooks-snippet.md").exists()


def test_config_only_keeps_an_existing_config(dirs):
    dirs[1].mkdir()
    config = dirs[1] / "config.json"
    config.write_text('{"store": "~/mine"}', encoding="utf-8")

    run(dirs, "--config-only", "--store", "C:/ledger")

    assert config.read_text(encoding="utf-8") == '{"store": "~/mine"}'


def test_defaults_resolve_under_home():
    args = install.parse([])

    assert args.target.name == ".claude" and args.config_dir.name == ".flowstate"
