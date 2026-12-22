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


LOCAL_PROJECT_STUBS = [
    ("Projects/CLAUDE.md", "The folder rules are local.\r\n\r\n@~/.flowstate/project-instructions.md\r\n"),
    ("Projects/AGENTS.md", "Read `~/.flowstate/project-instructions.md` before working here.\r\n"),
]


@pytest.mark.parametrize("name,line", [
    ("CLAUDE.md", "@~/Projects\x2fflowstate/shared/projects/AGENTS.md"),
    ("AGENTS.md", "Read `~/Projects\x2fflowstate/shared/projects/AGENTS.md` before working here."),
])
def test_missing_project_stub_still_uses_checkout(stub_home, name, line):
    target = stub_home / ".flowstate/project-instructions.md"
    target.parent.mkdir()
    target.write_text("# Local rules\n", encoding="utf-8")

    run_stub_sections(stub_home, "Projects\x2fflowstate")

    assert (stub_home / "Projects" / name).read_bytes() == f"# Projects instructions\n\n{line}\n".encode("utf-8")


@pytest.mark.parametrize("relative,body", LOCAL_PROJECT_STUBS)
def test_local_project_stub_is_preserved(stub_home, relative, body):
    target = stub_home / ".flowstate/project-instructions.md"
    target.parent.mkdir()
    target.write_text("# Local rules\n", encoding="utf-8")
    stub = stub_home / relative
    original = f"# Projects\r\n\r\n{body}".encode("utf-8-sig")
    stub.write_bytes(original)

    plan = run_stub_sections(stub_home, "Projects\x2fflowstate", check=True)
    assert all(change.name != str(stub) for change in plan.changes)
    run_stub_sections(stub_home, "Projects\x2fflowstate")
    assert stub.read_bytes() == original


@pytest.mark.parametrize("relative,body", LOCAL_PROJECT_STUBS)
def test_local_project_stub_requires_target(stub_home, relative, body):
    stub = stub_home / relative
    original = body.encode("utf-8")
    stub.write_bytes(original)

    with pytest.raises(ValueError, match="project instruction target missing"):
        run_stub_sections(stub_home, "Projects\x2fflowstate")
    assert stub.read_bytes() == original


@pytest.mark.parametrize("relative,body", [
    (".claude/CLAUDE.md", "@~/.flowstate/project-instructions.md\n"),
    ("Projects/CLAUDE.md", "See `~/.flowstate/project-instructions.md` for background.\n"),
    ("Projects/AGENTS.md", "See `~/.flowstate/project-instructions.md` for background.\n"),
])
def test_local_target_does_not_authorize_unrelated_stubs(stub_home, relative, body):
    target = stub_home / ".flowstate/project-instructions.md"
    target.parent.mkdir()
    target.write_text("# Local rules\n", encoding="utf-8")
    stub = stub_home / relative
    original = body.encode("utf-8")
    stub.write_bytes(original)

    with pytest.raises(ValueError, match="exists and is not the stub"):
        run_stub_sections(stub_home, "Projects\x2fflowstate")
    assert stub.read_bytes() == original
