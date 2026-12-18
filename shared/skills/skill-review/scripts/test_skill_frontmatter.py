from pathlib import Path

import pytest
import yaml


SKILLS = Path(__file__).resolve().parents[2]
SKILL_FILES = sorted(SKILLS.glob("*/SKILL.md"))


def test_skill_files_are_found():
    assert SKILL_FILES, f"No SKILL.md files found under {SKILLS}"


@pytest.mark.parametrize("skill_path", SKILL_FILES, ids=lambda path: path.parent.name)
def test_skill_frontmatter_is_yaml_with_name_and_description(skill_path):
    lines = skill_path.read_text(encoding="utf-8").splitlines()
    assert lines and lines[0] == "---", "Missing opening frontmatter delimiter"
    assert "---" in lines[1:], "Missing closing frontmatter delimiter"

    end = lines.index("---", 1)
    frontmatter = yaml.safe_load("\n".join(lines[1:end]))

    assert isinstance(frontmatter, dict)
    assert isinstance(frontmatter.get("name"), str)
    assert isinstance(frontmatter.get("description"), str)
