"""Exercise installer stub planning without configuring the machine."""

import pytest

from install_layout import plan_stubs
from install_transaction import Plan, apply
STUBS = [
    (".claude/CLAUDE.md", "claude/CLAUDE.md", "@{target}\n"),
    ("Projects/CLAUDE.md", "shared/projects/AGENTS.md", "@{target}\n"),
    ("Projects/AGENTS.md", "shared/projects/AGENTS.md", "Read `{target}` first.\n"),
]


@pytest.fixture
def stub_home(tmp_path):
    claude = tmp_path / ".claude"
    claude.mkdir()
    (claude / "CLAUDE.md").write_text("@~/Projects\x2fflowstate/claude/CLAUDE.md\n", encoding="utf-8")
    (tmp_path / "Projects").mkdir()
    return tmp_path


def run_stub_sections(home, repo_name, check=False):
    plan = Plan()
    plan_stubs(plan, home, home / repo_name, None)
    if not check:
        apply(plan)
    return plan


@pytest.mark.parametrize("relative,target,template", STUBS)
@pytest.mark.parametrize("previous,current", [("Github\x2fagent-config", "Projects\x2fflowstate"), ("Projects\x2fflowstate", "Github\x2fagent-config")])
def test_stub_rewrites_other_checkout_name(stub_home, relative, target, template, previous, current):
    stub = stub_home / relative
    stub.write_text(template.format(target=f"~/{previous}/{target}"), encoding="utf-8")

    plan = run_stub_sections(stub_home, current)
    assert plan.changes
    assert stub.read_text(encoding="utf-8-sig") == template.format(target=f"~/{current}/{target}")


def test_check_reports_stale_stub_without_writing(tmp_path):
    stub = tmp_path / ".claude" / "CLAUDE.md"
    stub.parent.mkdir()
    text = "@~/Github\x2fagent-config/claude/CLAUDE.md\n"
    stub.write_text(text, encoding="utf-8")

    plan = run_stub_sections(tmp_path, "Projects\x2fflowstate", check=True)
    assert plan.problems == 1
    assert plan.changes[0].name == str(stub)
    assert stub.read_text(encoding="utf-8") == text


def test_unrelated_file_is_not_overwritten(tmp_path):
    stub = tmp_path / ".claude" / "CLAUDE.md"
    stub.parent.mkdir()
    text = "@~/Github/other-repo/claude/CLAUDE.md\n"
    stub.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError, match="exists and is not the stub"):
        run_stub_sections(tmp_path, "Projects\x2fflowstate")
    assert stub.read_text(encoding="utf-8") == text
