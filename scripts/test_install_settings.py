"""Personal settings stay out of the template, and stay on a machine that already has them."""

import json
from pathlib import Path

import pytest

from install_settings import BASELINE, SETTINGS, capture, release, remove_settings, sync_settings
from install_transaction import Plan, apply, json_bytes

ROOT = Path(__file__).resolve().parents[1]
ALLOW = "Bash(PYTHONIOENCODING=utf-8 python:*)"
SHIPPED = {"permissions": {"allow": ["WebSearch"]}, "skillOverrides": {"docx": "name-only"}, "hooks": {}}
# What the template put on every machine before personal settings left it.
EARLIER = {"remoteControlAtStartup": True, "permissions": {"allow": ["WebSearch", ALLOW]},
           "skillOverrides": {"docx": "name-only", "dataviz": "name-only"}, "hooks": {}}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def run(action, *args):
    plan = Plan()
    action(plan, *args)
    apply(plan)


@pytest.fixture
def source(tmp_path):
    """A checkout whose template holds only shipped settings."""
    write(tmp_path / "checkout" / SETTINGS, json_bytes(SHIPPED))
    write(tmp_path / "checkout/claude/statusline.py", b"# status\n")
    return tmp_path / "checkout"


@pytest.fixture
def home(tmp_path):
    """A machine set up by the earlier template."""
    write(tmp_path / "home/.claude/settings.json", json.dumps(EARLIER).encode("utf-8"))
    write(tmp_path / "home/.claude/statusline.py", b"# status\n")
    write(tmp_path / "home/.flowstate" / BASELINE, json_bytes(EARLIER))
    return tmp_path / "home"


def test_the_template_ships_no_personal_setting():
    template = json.loads((ROOT / SETTINGS).read_bytes())
    assert release(template) == template


def test_a_machine_keeps_the_personal_settings_the_template_dropped(source, home, capsys):
    before = (home / ".claude/settings.json").read_bytes()
    run(sync_settings, source, home)
    assert (home / ".claude/settings.json").read_bytes() == before
    kept, = [line for line in capsys.readouterr().out.splitlines() if line.startswith("KEPT")]
    assert "remoteControlAtStartup" in kept


def test_the_kept_settings_are_named_only_once(source, home, capsys):
    before = (home / ".claude/settings.json").read_bytes()
    run(sync_settings, source, home)
    capsys.readouterr()
    run(sync_settings, source, home)
    assert "KEPT" not in capsys.readouterr().out
    assert (home / ".claude/settings.json").read_bytes() == before


def test_capture_takes_rule_changes_and_skips_personal_settings(source, home, capsys):
    live = {**EARLIER, "theme": "dark", "hooks": {"Stop": []},
            "permissions": {"allow": ["WebSearch", ALLOW, "Read"], "ask": ["Edit"]}}
    write(home / ".claude/settings.json", json_bytes(live))
    run(capture, source, home)
    assert json.loads((source / SETTINGS).read_bytes()) == {
        "permissions": {"allow": ["WebSearch", "Read"], "ask": ["Edit"]},
        "skillOverrides": {"docx": "name-only"}, "hooks": {"Stop": []}}
    skipped, = [line for line in capsys.readouterr().out.splitlines() if line.startswith("SKIP")]
    assert "theme" in skipped and "remoteControlAtStartup" in skipped


OWN = (b'{"theme": "dark", "permissions": {"allow": ["WebSearch", "Read"]},\n'
       b' "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}]}}')


@pytest.fixture
def mine(tmp_path):
    """A home whose user already had Claude settings when Flowstate was installed."""
    write(tmp_path / "mine/.claude/settings.json", OWN)
    run(sync_settings, ROOT, tmp_path / "mine")
    return tmp_path / "mine"


def files(home):
    return {path.relative_to(home).as_posix(): path.read_bytes() for path in home.rglob("*") if path.is_file()}


def test_removal_restores_the_settings_the_first_install_found(mine):
    run(sync_settings, ROOT, mine)  # a reinstall must not replace the saved original
    assert b"shell-gate.py" in (mine / ".claude/settings.json").read_bytes()
    run(remove_settings, ROOT, mine)
    assert files(mine) == {".claude/settings.json": OWN}


def test_removal_keeps_later_edits_and_drops_an_edited_flowstate_hook(mine):
    path = mine / ".claude/settings.json"
    live = json.loads(path.read_bytes())
    live["permissions"]["allow"].append("Edit")
    live["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = 99
    write(path, json_bytes(live))
    run(remove_settings, ROOT, mine)
    expected = json.loads(OWN)
    expected["permissions"]["allow"].append("Edit")
    assert json.loads(path.read_bytes()) == expected


def test_removal_deletes_files_that_held_only_flowstate_settings(tmp_path):
    run(sync_settings, ROOT, tmp_path / "new")
    run(remove_settings, ROOT, tmp_path / "new")
    assert files(tmp_path / "new") == {}


def test_removal_keeps_an_edited_status_line_working(mine):
    status = mine / ".claude/statusline.py"
    write(status, b"# mine now\n")
    run(remove_settings, ROOT, mine)
    live = json.loads((mine / ".claude/settings.json").read_bytes())
    assert status.read_bytes() == b"# mine now\n" and status.as_posix() in live["statusLine"]["command"]


def test_removal_changes_nothing_that_was_never_installed(tmp_path):
    write(tmp_path / "other/.claude/settings.json", OWN)
    run(remove_settings, ROOT, tmp_path / "other")
    assert files(tmp_path / "other") == {".claude/settings.json": OWN}
