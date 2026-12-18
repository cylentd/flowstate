"""The renamed machine-specific checkout path is still nonportable."""
import pytest

from test_portability_lint import lint, skill_file


@pytest.mark.parametrize("path", ["~/Github/flowstate", r"~\Github\flowstate",
                                  "~/Projects/" "flowstate", "~\\Projects\\" "flowstate",
                                  "~/Projects/" "flowstate" "-private", "~\\Projects\\" "flowstate" "-private"])
def test_renamed_checkout_path_is_flagged(tmp_path, path):
    skill_file(tmp_path, "lead/SKILL.md", f"Run the script in {path}\n")

    assert lint.scan(tmp_path) == [f"shared/skills/lead/SKILL.md:1: checkout path: {path[2:]}"]
