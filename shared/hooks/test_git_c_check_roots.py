"""land.ps1 is approved under every repo root, ~/Github and ~/Projects, and nowhere else."""
import os

import pytest

from git_c_check import REPO_ROOTS, powershell_ok

HOME = os.path.expanduser("~")
PJ = os.path.join(HOME, "Projects")
REPO = PJ + "\\demo-app"
WT = REPO + "\\.claude\\worktrees\\dialog-frame"

CASES = [
    (f'& "{REPO}\\scripts\\land.ps1" -Yes', True),
    (f'& "{WT}\\scripts\\land.ps1" -Yes -Full', True),
    (f"& '{REPO.replace(chr(92), '/')}/scripts/land.ps1'", True),
    (f'& "{REPO.lower()}\\scripts\\land.ps1" -DryRun', True),
    # the root itself is not a repo
    (f'& "{PJ}\\scripts\\land.ps1" -Yes', False),
    # a sibling worktree container is not <repo>/.claude/worktrees/<name>
    (f'& "{PJ}\\demo-app-worktrees\\dialog-frame\\scripts\\land.ps1" -Yes', False),
    (f'& "{PJ}\\..\\Temp\\scripts\\land.ps1" -Yes', False),
    (f'& "{WT}\\..\\..\\..\\x\\scripts\\land.ps1"', False),
    (f'& "{REPO}\\vendor\\scripts\\land.ps1" -Yes', False),
    (f'& "{REPO}\\scripts\\land.ps1" -Yes; evil', False),
    (f'& "{REPO}\\scripts\\evil.ps1" -Yes', False),
    # a folder that only shares the name, or the prefix, of a root
    ('& "C:\\Projects\\demo-app\\scripts\\land.ps1" -Yes', False),
    (f'& "{PJ}-evil\\demo-app\\scripts\\land.ps1" -Yes', False),
    (f'& "{HOME}\\Other\\demo-app\\scripts\\land.ps1" -Yes', False),
]


@pytest.mark.parametrize("command, allowed", CASES)
def test_land_script_under_projects_root(command, allowed):
    assert powershell_ok(command) == allowed


def test_repo_roots_are_github_and_projects():
    assert REPO_ROOTS == [os.path.join(HOME, "Github"), PJ]
