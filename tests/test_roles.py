"""Worker roles as Claude Code reads them: every dispatched role is installed, and its tool list fits its job.

These check the agent files' frontmatter, which is what Claude Code enforces for a subagent's tools. They
are not proof of a live dispatch; see the trust boundary in .claude/skills/flowstate/README.md.
"""
import re

import pytest
from conftest import CHECKOUT

AGENTS = CHECKOUT / ".claude" / "agents"
LEAD = CHECKOUT / ".claude" / "skills" / "lead" / "SKILL.md"
WRITE_OR_DISPATCH = {"Edit", "Write", "NotebookEdit", "Agent", "Task"}


def frontmatter(role):
    text = (AGENTS / f"{role}.md").read_text(encoding="utf-8")
    block = text.split("---")[1]
    return dict(line.split(":", 1) for line in block.strip().splitlines())


def tool_set(value):
    return {name.strip() for name in value.split(",")}


def dispatched_roles():
    return sorted(set(re.findall(r"subagent_type: (\w[\w-]*)", LEAD.read_text(encoding="utf-8"))))


def test_the_lead_dispatches_builder_reviewer_and_qa():
    assert dispatched_roles() == ["builder", "qa", "reviewer"]


@pytest.mark.parametrize("role", dispatched_roles())
def test_every_dispatched_role_is_installed_under_its_own_name(role):
    assert frontmatter(role)["name"].strip() == role


@pytest.mark.parametrize("role", ["reviewer", "qa"])
def test_read_only_roles_get_an_allowlist_without_write_or_dispatch_tools(role):
    tools = tool_set(frontmatter(role)["tools"])
    assert "Bash" in tools
    assert tools & WRITE_OR_DISPATCH == set()


def test_the_builder_may_edit_but_not_dispatch():
    meta = frontmatter("builder")
    assert "tools" not in meta
    assert tool_set(meta["disallowedTools"]) == {"Agent"}
