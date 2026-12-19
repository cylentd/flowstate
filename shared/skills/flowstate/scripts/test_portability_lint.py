"""The portability lint flags a person, a path, a local URL or a host-only step in the shared skills."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portability_lint as lint  # noqa: E402

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture(autouse=True)
def probe_name(monkeypatch, tmp_path_factory):
    """The personal-name list is an input: one probe name, and no lint-names file from the real home."""
    monkeypatch.setenv("FLOWSTATE_LINT_NAMES", "Ownerprobe")
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.setenv("USERPROFILE", str(tmp_path_factory.mktemp("profile")))


def skill_file(root, rel, text):
    path = root / "shared" / "skills" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("text,rule", [
    ("Ask Ownerprobe first.\n", "user name"),
    ("Run ~/Github\x2fagent-config/scripts/x.py\n", "checkout path"),
    ("Open http://localhost\x3a8000/looks/\n", "local devserver"),
    ("Then call t3_thread_launch.\n", "T3-only step"),
])
def test_prose_in_a_shared_skill_is_flagged(tmp_path, text, rule):
    skill_file(tmp_path, "lead/SKILL.md", text)

    assert [h.split(": ")[1] for h in lint.scan(tmp_path)] == [rule]


@pytest.mark.parametrize("rel", ["flowstate/adapters/t3.md", "lead/evals/evals.json", "flowstate/tests/t.py",
                                 "lead/recovery.example.md", "flowstate/recovery/prompt.txt"])
def test_adapters_evals_tests_examples_and_the_recovery_prompt_are_exempt(tmp_path, rel):
    skill_file(tmp_path, rel, "Ask Ownerprobe. localhost\x3a8000 t3_thread_send\n")

    assert lint.scan(tmp_path) == []


def test_schema_words_needs_owner_and_dash_owner_are_not_the_name(tmp_path):
    skill_file(tmp_path, "lead/SKILL.md", "state `needs-ownerprobe`; run hello --ownerprobe\n")

    assert lint.scan(tmp_path) == []


def test_python_help_text_is_flagged_but_a_comment_naming_the_user_is_not(tmp_path):
    skill_file(tmp_path, "flowstate/scripts/cli.py",
               '# Ownerprobe wrote this\nparser.add_argument("--x", help="ask Ownerprobe")\n')

    assert lint.scan(tmp_path) == ["shared/skills/flowstate/scripts/cli.py:2: user name: Ownerprobe"]


@pytest.mark.parametrize("code", [
    'raise Fail(f"{x} needs Ownerprobe first", 2)\n',
    'MESSAGE = "ask Ownerprobe"\n',
])
def test_any_python_string_literal_naming_the_user_is_flagged(tmp_path, code):
    skill_file(tmp_path, "flowstate/scripts/core.py", code)

    assert lint.scan(tmp_path) == ["shared/skills/flowstate/scripts/core.py:1: user name: Ownerprobe"]


def test_a_docstring_naming_the_user_is_allowed(tmp_path):
    skill_file(tmp_path, "flowstate/scripts/core.py",
               '"""Written for Ownerprobe."""\n\n\ndef f():\n    """Ownerprobe asked for this."""\n')

    assert lint.scan(tmp_path) == []


def test_with_no_names_configured_a_plain_owner_is_not_flagged(tmp_path, monkeypatch):
    monkeypatch.delenv("FLOWSTATE_LINT_NAMES")
    skill_file(tmp_path, "lead/SKILL.md", "Ask Owner first. Ask Ownerprobe too.\n")

    assert lint.scan(tmp_path) == []


def test_names_come_from_the_lint_names_file_one_per_line(tmp_path, monkeypatch):
    monkeypatch.delenv("FLOWSTATE_LINT_NAMES")
    (Path.home() / ".flowstate").mkdir()
    (Path.home() / ".flowstate" / "lint-names.txt").write_text("\nFilenameprobe\n", encoding="utf-8")
    skill_file(tmp_path, "lead/SKILL.md", "Ask Filenameprobe first.\n")

    assert lint.scan(tmp_path) == ["shared/skills/lead/SKILL.md:1: user name: Filenameprobe"]


def test_the_real_repo_skills_are_portable():
    assert lint.scan(REPO) == []
