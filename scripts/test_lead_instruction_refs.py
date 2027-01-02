"""Role-only rules stay accessible at their decision points, not in the global preload."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GLOBAL = ROOT / "claude/CLAUDE.md"
LEAD = ROOT / "shared/skills/lead/SKILL.md"
ADAPTERS = LEAD.parent / "reference/adapters"
HIGH_RISK = ("saves", "money", "access", "data loss", "safety", "multiplayer")  # reference/test-cadence.md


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


def section_text(rel_path, section, next_section):
    return (ROOT / rel_path).read_text(encoding="utf-8").split(section, 1)[1].split(next_section, 1)[0]


@pytest.mark.parametrize("rel_path,section,next_section", [
    ("shared/instructions.md", "## Tests: test first", "## Memory"),
    ("shared/projects/AGENTS.md", "## Lifecycle", "## Start a project"),
    ("shared/visual-pipeline.md", "## 5-Stage Feature Pipeline", "\n## "),
    ("shared/skills/coordinator/SKILL.md", "## 1. A goal from the user", "## 2."),
    ("shared/skills/lead/SKILL.md", "## 1. Size every request first", "## 2."),
    ("shared/skills/lead/SKILL.md", "## 7. Landing", "## 8."),
    ("shared/skills/lead/reference/domains/game.md", "## Day-one requirements", "## Player entry checks"),
    ("shared/skills/lead/reference/domains/game.md", "## Play gates", "## Reference shelves"),
    ("shared/skills/dispatch/SKILL.md", "## 2a.", "## 3."),
    ("shared/skills/flowstate/adapters/successor-card.md", "## When a step comes up", "\n## "),
    ("claude/lead-core.md", "## Review and land", "## Hard limits"),
    ("claude/agents/builder.md", "## Look test", "## Boundaries"),
    ("claude/agents/designer.md", "## Look test", "## Boundaries"),
])
def test_each_step_a_look_test_changes_links_the_rule(rel_path, section, next_section):
    assert "look-tests.md" in section_text(rel_path, section, next_section)


@pytest.mark.parametrize("rel_path,section,next_section", [
    ("claude/docs/reference/look-tests.md", "## A new game is a look test", "\n## "),
    ("shared/instructions.md", "**A new game starts as a look test**", "\n"),
    ("shared/skills/lead/SKILL.md", "**A new game is a look test", "\n"),
    ("shared/skills/dispatch/SKILL.md", "A look test round (a new game", "\n"),
    ("claude/agents/builder.md", "## Look test", "## Boundaries"),
    ("claude/agents/designer.md", "## Look test", "## Boundaries"),
    ("packages/agent-framework/references/domains/game-brief.md", "CHECK STEPS 2 AND 3", "CHECK ALL OTHER STEPS"),
])
def test_a_look_test_keeps_full_checks_on_high_risk_work(rel_path, section, next_section):
    rule = section_text(rel_path, section, next_section)
    assert [risk for risk in HIGH_RISK if risk not in rule] == []


def test_a_ticket_wake_look_test_still_reviews_high_risk_work():
    rule = section_text("claude/lead-core.md", "Look test round (", "\n")
    assert "review/QA only for high-risk work" in rule


@pytest.mark.parametrize("rel_path,section,kept", [
    ("claude/docs/reference/look-tests.md", "The rounds are Stage 3", "with their usual checks: a new repo's day-one setup"),
    ("shared/instructions.md", "**A new game starts as a look test**", "Rounds skip tests first"),
    ("shared/skills/lead/SKILL.md", "**A new game is a look test", "in each round's brief"),
    ("shared/skills/dispatch/SKILL.md", "A look test round (", "A new repo's day-one setup keeps them too"),
    ("shared/projects/AGENTS.md", "A new game is a look test", "Set it up as below, with the gates above"),
])
def test_a_new_games_repo_setup_keeps_its_usual_checks(rel_path, section, kept):
    assert kept in section_text(rel_path, section, "\n")


@pytest.mark.parametrize("rel_path,line,limit", [
    ("claude/docs/reference/look-tests.md", "A look test is a prototype Owner is still judging",
     "Only a new game's rounds skip test-first work, test validation, review and QA"),
    ("claude/docs/reference/look-tests.md", "A game already playable on `main` counts as kept",
     "or the method for judging a look when Owner calls it a look test"),
    ("claude/docs/reference/look-tests.md", "2. Build each round", "Put `Look test (new game)` in the brief"),
    ("claude/agents/builder.md", "When the prompt calls the unit a look test", "Any other look test keeps every step"),
    ("claude/agents/builder.md", "Keep the report under 15 lines", "A new game's look test without high-risk code replaces"),
    ("claude/agents/designer.md", "Under 15 lines:", "A flagged change adds its one capture and `Not checked:`"),
    ("claude/lead-core.md", "- Batch related approved-scope fixes", "review, QA gates apply (new game: see below)"),
    ("shared/skills/lead/SKILL.md", "**A new game is a look test", "`Look test (new game)` in each round's brief"),
    ("shared/skills/lead/SKILL.md", "Batch related fixes within the approved scope",
     "gates to the batch. In a new game's look test round, only high-risk work needs review and QA"),
    ("shared/skills/lead/SKILL.md", "When a builder reports completion",
     "In a new game's look test round, review only high-risk work and park the play ask"),
    ("shared/skills/lead/reference/domains/game.md", "- **First playable.**",
     "before handing it over (for a new game, once Owner says \"keep it\")"),
    ("shared/skills/lead/reference/domains/game.md", "Run every applicable check on both phone",
     "on the first playable (for a new game, once Owner says \"keep it\")"),
    ("shared/skills/lead/reference/domains/game.md", "Log pauses and wrong touches",
     "A new game is the exception until Owner says \"keep it\""),
])
def test_only_a_new_game_skips_checks(rel_path, line, limit):
    assert limit in section_text(rel_path, line, "\n")


@pytest.mark.parametrize("rel_path,requirement,end,exception", [
    ("claude/agents/designer.md", "**Geometry gets a test", "\n", "new game"),
    ("claude/agents/designer.md", "**One capture.**", "\n", "new game"),
    ("claude/agents/designer.md", "**No gates.**", "\n", "unless a new game needs one to play"),
    ("claude/agents/designer.md", "## Report", "## Rules", "look test without high-risk code"),
    ("claude/agents/builder.md", "## Report", "## Rules", "look test without high-risk code"),
    ("claude/agents/builder.md", "## Look test", "\n- ", "`testing` skill's setup and test-first loop"),
    ("claude/docs/reference/look-tests.md", "# Look tests", "\n## ", "Only a flagged prototype needs"),
    ("claude/docs/reference/look-tests.md", "2. Build each round", "\n", "`Impact & Test Plan:` block says"),
    ("claude/docs/reference/look-tests.md", "2. Build each round", "\n", "A high-risk unit fills in both"),
    ("claude/docs/reference/look-tests.md", "2. Build each round", "\n", "this page wins until \"keep it\""),
    ("claude/docs/reference/look-tests.md", "| Not this round |", "\n", "unless a new game needs one to play"),
    ("claude/docs/reference/look-tests.md", "## A look round runs no gates", "\n## ", "flagged prototype"),
    ("shared/projects/AGENTS.md", "## Lifecycle", "## Start a project", "High-risk work keeps every gate"),
    ("packages/agent-framework/references/domains/game-brief.md", "CHECK STEPS 2 AND 3", "```",
     "ALL OTHER STEPS THAT HAVE A PLAYABLE BUILD"),
])
def test_a_standing_requirement_names_its_look_test_exception(rel_path, requirement, end, exception):
    assert exception in section_text(rel_path, requirement, end)


def test_reviewer_reconciles_file_coverage_with_the_reviewed_diff():
    text = (ROOT / "claude/agents/reviewer.md").read_text(encoding="utf-8")
    method, report = text.split("## Report", 1)

    assert "git -C <worktree> diff --name-status origin/main...HEAD" in method
    assert "one checklist entry per changed file" in method
    assert "`Skipped` with a reason" in method
    assert "reviewed, skipped, and total file counts" in report.split("## Rules", 1)[0]

