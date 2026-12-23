"""Check the Visual Direction Lead role and its workflow entry points."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROLE = "visual-direction-lead"
PLAYBOOK = ROOT / "shared/skills" / ROLE / "SKILL.md"


def test_registered_agent_preloads_the_reusable_playbook():
    agent = (ROOT / "claude/agents" / f"{ROLE}.md").read_text(encoding="utf-8")
    metadata = agent.split("---")[1]
    assert f"\nname: {ROLE}\n" in metadata
    assert f"\nskills:\n  - {ROLE}\n" in metadata
    assert f"\nname: {ROLE}\n" in PLAYBOOK.read_text(encoding="utf-8")


@pytest.mark.parametrize(("path", "link"), [
    ("shared/visual-pipeline.md", "skills/visual-direction-lead/SKILL.md"),
    ("shared/skills/lead/SKILL.md", "../visual-direction-lead/SKILL.md"),
    ("shared/skills/flowstate/SKILL.md", "../visual-direction-lead/SKILL.md"),
])
def test_visual_work_entry_points_link_to_the_playbook(path, link):
    entry = ROOT / path
    assert f"]({link})" in entry.read_text(encoding="utf-8")
    assert (entry.parent / link).resolve() == PLAYBOOK


def test_playbook_has_inline_method_and_preserves_role_boundaries():
    playbook = PLAYBOOK.read_text(encoding="utf-8")
    assert "## Inline method" in playbook
    assert "## Role boundaries" in playbook
    assert "taste.json" in playbook
    assert "Owner gives final taste approval" in playbook
