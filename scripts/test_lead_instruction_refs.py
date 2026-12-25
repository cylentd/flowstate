"""Role-only rules stay accessible at their decision points, not in the global preload."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GLOBAL = ROOT / "claude/CLAUDE.md"
LEAD = ROOT / "shared/skills/lead/SKILL.md"
ADAPTERS = LEAD.parent / "reference/adapters"


@pytest.mark.parametrize("name,section,next_section,rule", [
    ("landing-authority", "## 7. Landing", "## 8.", "The authorized Lead may advance isolated staging"),
    ("context-rotation", "## 8. Context discipline", "## 9.",
     "the hook prompts a clear or points a T3 Lead registered with `hello --rotate` to the rotation procedure"),
    ("lead-reply-guard", "## 10. Asks", "## 11.", "flags a launched Lead's reply"),
])
def test_role_only_rules_are_linked_at_their_step(name, section, next_section, rule):
    global_text = GLOBAL.read_text(encoding="utf-8")
    lead_text = LEAD.read_text(encoding="utf-8")
    step = lead_text.split(section, 1)[1].split(next_section, 1)[0]
    reference = ADAPTERS / f"{name}.md"

    assert rule not in global_text
    assert f"](../{reference.relative_to(ROOT).as_posix()})" in global_text
    assert f"]({reference.relative_to(LEAD.parent).as_posix()})" in step
    assert rule in reference.read_text(encoding="utf-8")


def test_global_instructions_import_the_shared_rules():
    imports = [line[1:].strip() for line in GLOBAL.read_text(encoding="utf-8").splitlines() if line.startswith("@")]
    shared = ROOT / "shared/instructions.md"

    assert [(GLOBAL.parent / target).resolve() for target in imports] == [shared]
    assert shared.is_file()


def test_continuous_playbook_read_is_tied_to_board_work():
    lead_text = LEAD.read_text(encoding="utf-8")
    host_intro = lead_text.split("## Host adapters", 1)[1].split("## 0.", 1)[0]
    loop = lead_text.split("## 6.", 1)[1].split("## 7.", 1)[0]

    assert "continuous.md" not in host_intro
    assert "](continuous.md)" in loop


def test_claude_lead_launcher_sets_medium_effort():
    launcher = (ROOT / "bin/claude-lead.cmd").read_text(encoding="utf-8")
    command = next(line for line in launcher.splitlines() if line.startswith("claude "))
    assert " --effort medium " in command


DEFAULT_ON_PHRASES = (
    "ON by default",
    "desktop & mobile",
    "fresh & returning",
    "?flag",
    "Settings toggle",
    "unreachable tier",
    "explicitly asked to ship it disabled",
)


@pytest.mark.parametrize("rel_path,section,next_section", [
    ("shared/skills/lead/SKILL.md", "## 7. Landing", "## 8."),
    ("claude/lead-core.md", "## Review and land", "## Hard limits"),
    ("claude/agents/reviewer.md", "## Method", "## Report"),
])
def test_default_on_standing_rule_in_lead_and_reviewer_instructions(rel_path, section, next_section):
    text = (ROOT / rel_path).read_text(encoding="utf-8")
    body = text.split(section, 1)[1].split(next_section, 1)[0]
    missing = [phrase for phrase in DEFAULT_ON_PHRASES if phrase not in body]
    assert missing == [], f"{rel_path} {section} missing: {missing}"


def test_reviewer_reconciles_file_coverage_with_the_reviewed_diff():
    text = (ROOT / "claude/agents/reviewer.md").read_text(encoding="utf-8")
    method, report = text.split("## Report", 1)

    assert "git -C <worktree> diff --name-status origin/main...HEAD" in method
    assert "one checklist entry per changed file" in method
    assert "`Skipped` with a reason" in method
    assert "reviewed, skipped, and total file counts" in report.split("## Rules", 1)[0]

