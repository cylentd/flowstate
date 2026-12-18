"""scaffold_docs.py writes the lifecycle documents once and reports what is missing or unfilled."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import scaffold_docs  # noqa: E402
from scaffold_docs import DOCS, UI_DOCS, check, main, scaffold  # noqa: E402

EXPECTED = ["AGENTS.md", "CLAUDE.md", "VISION.md", "ARCHITECTURE.md", "TODO.md",
            "docs/TEST-PLAN.md", "docs/MAINTENANCE.md"]


def fill(root):
    """Stand in for the author: replace every placeholder line's marker."""
    for rel in DOCS:
        path = root / rel
        path.write_text(path.read_text(encoding="utf-8").replace(scaffold_docs.MARKER, "done"),
                        encoding="utf-8")


def test_the_document_set_is_the_agreed_one():
    assert list(DOCS) == EXPECTED
    assert list(UI_DOCS) == ["PRODUCT.md", "DESIGN.md"]


def test_scaffold_writes_every_document_with_the_name_and_date(tmp_path):
    written, kept = scaffold(tmp_path, "paper-desk", "2026-11-16")
    assert written == EXPECTED
    assert kept == []
    for rel in EXPECTED:
        text = (tmp_path / rel).read_text(encoding="utf-8")
        assert "{{" not in text, rel
    assert "# Vision (paper-desk)" in (tmp_path / "VISION.md").read_text(encoding="utf-8")
    assert "2026-11-16" in (tmp_path / "VISION.md").read_text(encoding="utf-8")
    assert (tmp_path / "CLAUDE.md").read_text(encoding="utf-8").strip() == "@AGENTS.md"


def test_scaffold_never_overwrites_an_existing_document(tmp_path):
    (tmp_path / "VISION.md").write_text("mine\n", encoding="utf-8")
    written, kept = scaffold(tmp_path, "paper-desk", "2026-11-16")
    assert kept == ["VISION.md"]
    assert "VISION.md" not in written
    assert (tmp_path / "VISION.md").read_text(encoding="utf-8") == "mine\n"


def test_vision_template_matches_what_the_conductor_and_test_strategy_read():
    text = (scaffold_docs.TEMPLATES / "VISION.md").read_text(encoding="utf-8")
    for heading in ("## Direction", "## Scenarios", "## Decisions", "## Not doing"):
        assert heading in text
    assert "- S1: Given " in text


def test_architecture_template_has_an_interface_table():
    text = (scaffold_docs.TEMPLATES / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "## Interfaces" in text
    assert "| Interface | Direction | Producer | Consumer | Contract | Version |" in text


def test_agents_template_leaves_the_testing_section_to_scaffold_testing():
    text = (scaffold_docs.TEMPLATES / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Testing" not in text


def test_check_reports_each_unfilled_document(tmp_path):
    scaffold(tmp_path, "paper-desk", "2026-11-16")
    problems = check(tmp_path, ui=False)
    assert any(p.startswith("VISION.md: ") and "unfilled" in p for p in problems)
    assert not any("missing" in p for p in problems)


def test_check_passes_once_every_placeholder_is_filled(tmp_path):
    scaffold(tmp_path, "paper-desk", "2026-11-16")
    fill(tmp_path)
    assert check(tmp_path, ui=False) == []


def test_check_names_a_missing_document(tmp_path):
    scaffold(tmp_path, "paper-desk", "2026-11-16")
    fill(tmp_path)
    (tmp_path / "docs" / "MAINTENANCE.md").unlink()
    assert check(tmp_path, ui=False) == ["docs/MAINTENANCE.md: missing"]


def test_check_for_a_ui_project_also_needs_product_and_design(tmp_path):
    scaffold(tmp_path, "paper-desk", "2026-11-16")
    fill(tmp_path)
    assert check(tmp_path, ui=True) == ["PRODUCT.md: missing", "DESIGN.md: missing"]
    (tmp_path / "PRODUCT.md").write_text("# Product\n", encoding="utf-8")
    (tmp_path / "DESIGN.md").write_text("# Design System: x\n", encoding="utf-8")
    assert check(tmp_path, ui=True) == []


def test_a_repo_whose_instructions_are_in_claude_md_gets_no_second_instruction_file(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# old\n\n## Testing\nrun pytest\n", encoding="utf-8")
    written, kept = scaffold(tmp_path, "paper-desk", "2026-11-16")
    assert "AGENTS.md" not in written
    assert not (tmp_path / "AGENTS.md").exists()
    assert kept == ["CLAUDE.md"]
    assert "VISION.md" in written


def test_check_names_a_claude_md_that_does_not_import_agents_md(tmp_path):
    scaffold(tmp_path, "paper-desk", "2026-11-16")
    fill(tmp_path)
    (tmp_path / "CLAUDE.md").write_text("# old\nSee AGENTS.md.\n", encoding="utf-8")
    assert check(tmp_path, ui=False) == [
        "CLAUDE.md: does not import AGENTS.md (move its content there, leave the line @AGENTS.md)"]
    (tmp_path / "CLAUDE.md").write_text("# stub\n\n@AGENTS.md\n", encoding="utf-8")
    assert check(tmp_path, ui=False) == []


def test_main_tells_the_author_to_move_a_legacy_claude_md(tmp_path, capsys):
    (tmp_path / "CLAUDE.md").write_text("# old\n", encoding="utf-8")
    assert main([str(tmp_path)]) == 0
    assert "move its content" in capsys.readouterr().out
    assert main([str(tmp_path), "--check"]) == 1
    out = capsys.readouterr().out
    assert "AGENTS.md: missing" in out
    assert "CLAUDE.md: does not import AGENTS.md" in out


def test_main_exit_codes(tmp_path, capsys):
    assert main([str(tmp_path), "--name", "paper-desk"]) == 0
    assert "wrote" in capsys.readouterr().out
    assert main([str(tmp_path), "--check"]) == 1
    assert "unfilled" in capsys.readouterr().out
    fill(tmp_path)
    assert main([str(tmp_path), "--check"]) == 0


def test_main_defaults_the_name_to_the_folder(tmp_path):
    repo = tmp_path / "paper-desk"
    repo.mkdir()
    assert main([str(repo)]) == 0
    assert "# paper-desk" in (repo / "AGENTS.md").read_text(encoding="utf-8")
