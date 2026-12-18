"""A `!glob` entry in a .testing.json list carves paths out of that list; agent-config uses it to keep skill Markdown source.
Run: python -m pytest shared/skills/testing/scripts/test_land_gate_negation.py"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import land_gate as gate  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[4]

# agent-config's .testing.json classification lists as of 953fefb (#818): character-class globs that
# emulate "skill Markdown is not ignored and not a test". The negation config must classify like this.
BEFORE = {
    "source": ["testsched/**/*.py", "shared/hooks/*.py", "shared/skills/**/*.py", "shared/skills/**/*.md",
               "scripts/*.py", "scripts/*.ps1", "scripts/*.sh", "scripts/impact.json", "git-hooks/pre-*",
               "install.ps1"],
    "tests": ["**/tests/**/*[!d/]", "**/tests/**/*[!m/]d", "**/tests/**/*[!./]md", "**/tests/**/d",
              "**/tests/**/md", "**/test_*.py", "scripts/test_*", "git-hooks/test_*"],
    "ignore": ["dist/**", "build/**", "*.md", "[!s/]*/**/*.md", "s[!h/]*/**/*.md", "sh[!a/]*/**/*.md",
               "sha[!r/]*/**/*.md", "shar[!e/]*/**/*.md", "share[!d/]*/**/*.md", "shared?*/**/*.md",
               "?/**/*.md", "??/**/*.md", "???/**/*.md", "????/**/*.md", "?????/**/*.md", "shared/*.md",
               "shared/[!s/]*/**/*.md", "shared/s[!k/]*/**/*.md", "shared/sk[!i/]*/**/*.md",
               "shared/ski[!l/]*/**/*.md", "shared/skil[!l/]*/**/*.md", "shared/skill[!s/]*/**/*.md",
               "shared/skills?*/**/*.md", "shared/?/**/*.md", "shared/??/**/*.md", "shared/???/**/*.md",
               "shared/????/**/*.md", "shared/?????/**/*.md", "docs/**", "**/tests/**/*.json", "**/*.css",
               "**/*.html", "**/*.min.js"],
}

FIXTURE_PATHS = [
    "README.md", "TODO.md", "AGENTS.md", "claude/CLAUDE.md", "claude/docs/guide.md",
    "shared/instructions.md", "shared/landing.md", "shared/projects/AGENTS.md",
    "shared/skills/example/SKILL.md", "shared/skills/example/reference/topic.md",
    "shared/skills/example/tests/reference.md", "shared/skills/SKILL.md", "shared/skills-old/x.md",
    "shared/skillset/deep/x.md", "project/tests/notes.md", "project/tests/d", "project/tests/md",
    "project/tests/data.json", "project/tests/helper.py", "project/tests/sub/fixture.txt",
    "shared/skills/example/scripts/tool.py", "shared/skills/example/scripts/test_tool.py",
    "shared/skills/example/tests/data.json", "shared/skills/example/tests/helper.py",
    "shared/hooks/a.py", "shared/hooks/test_a.py", "scripts/land.ps1", "scripts/test_land.ps1",
    "scripts/impact.json", "scripts/other.json", "git-hooks/pre-commit", "git-hooks/test_pre",
    "install.ps1", "testsched/testsched/x.py", "testsched/tests/test_x.py", "docs/a.py", "docs/a.md",
    "dist/a.py", "build/a.md", "site/a.css", "site/a.html", "site/a.min.js", ".testing.json",
    "tests/.frozen.json", "tests/test_a.py", "a/b/c/d/e/f/deep.md", "a/b/tests/deep.md",
    "abcde/x.md", "abcdef/x.md", "sharedx/x.md", "share/x.md", "shared/skills.md", "shared/a.md",
    "shared/abcde/x.md", "shared/abcdef/x.md", "shared/skillsx/y.md",
]


def classify_all(config, paths):
    cfg = gate.parse_config(config)
    return [(p, gate.classify(p, cfg)) for p in paths]


def test_a_negated_ignore_glob_keeps_matching_paths_out_of_the_ignore_list():
    cfg = gate.parse_config({"ignore": ["**/*.md", "!keep/**/*.md"], "source": ["keep/**/*.md"]})
    assert gate.classify("keep/a/x.md", cfg) == "source"
    assert gate.classify("other/x.md", cfg) == "ignore"


def test_a_negated_tests_glob_keeps_matching_paths_out_of_the_tests_list():
    cfg = gate.parse_config({"tests": ["**/tests/**", "!keep/**"], "source": ["keep/**/*.py"]})
    assert gate.classify("keep/tests/a.py", cfg) == "source"
    assert gate.classify("other/tests/a.py", cfg) == "test"


def test_a_list_without_a_negation_classifies_as_before():
    cfg = gate.parse_config({"ignore": ["**/*.md"]})
    assert gate.classify("a/x.md", cfg) == "ignore"


def test_a_shadowed_source_glob_is_still_found_beside_a_negation():
    config = {"ignore": ["**/*.md", "!keep/**"], "source": ["other/*.md", "keep/*.md"]}
    assert gate.shadowed(config, ["other/a.md", "keep/a.md"]) == [("source", "other/*.md", "other/a.md")]


def test_agent_config_negation_config_matches_the_character_class_config():
    live = json.loads((REPO_ROOT / ".testing.json").read_text(encoding="utf-8"))
    after = {key: live[key] for key in BEFORE}
    assert classify_all(after, FIXTURE_PATHS) == classify_all(BEFORE, FIXTURE_PATHS)


def test_agent_config_ignores_markdown_with_one_glob_and_one_negation():
    live = json.loads((REPO_ROOT / ".testing.json").read_text(encoding="utf-8"))
    markdown = [g for g in live["ignore"] if g.endswith(".md")]
    assert markdown == ["**/*.md", "!shared/skills/**/*.md"]


def test_every_tracked_path_classifies_as_the_character_class_config_did():
    tracked = subprocess.run(["git", "-C", str(REPO_ROOT), "ls-files", "-z"], capture_output=True,
                             text=True, check=True).stdout.split("\0")
    paths = [gate.normalise(p) for p in tracked if p]
    live = json.loads((REPO_ROOT / ".testing.json").read_text(encoding="utf-8"))
    after = {key: live[key] for key in BEFORE}
    assert classify_all(after, paths) == classify_all(BEFORE, paths)


@pytest.mark.parametrize("path", ["shared/skills/example/SKILL.md", "shared/skills/example/tests/reference.md"])
def test_skill_markdown_is_source(path):
    assert gate.classify(path, gate.load_config(REPO_ROOT)) == "source"
