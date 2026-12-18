"""Tests for git_c_check. Run: python test_git_c_check.py"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from git_c_check import bash_ok, powershell_ok  # noqa: E402

# (command, expected_allowed)
BASH = [
    ("git -C ~/Github/worker-app status", True),
    ("git -C ../sample-api status --short --branch", True),
    ('git -C "C:/My Repos/x" diff --stat origin/main...HEAD', True),
    ("git -C ~/Github/x log --oneline -5", True),
    ("git -C x log --format='%h %s'", True),
    ("git -C x land", True),
    # an option between the path and the subcommand can run a command
    ("git -C x -c core.pager=evil log", False),
    ("git -C x -c alias.land=!evil land", False),
    ("git -C x --exec-path=/tmp/evil status", False),
    ("git -C x -C y status", False),
    ("git -C -c status", False),
    # land takes no arguments
    ("git -C x land --force", False),
    # writes a file
    ("git -C x diff --output=/etc/passwd", False),
    ("git -C x log --output /tmp/f", False),
    # anything that runs a second command
    ('git -C "$(evil)" status', False),
    ("git -C `evil` status", False),
    ("git -C x status && rm -rf ~", False),
    ("git -C x status; evil", False),
    ("git -C x status | evil", False),
    ("git -C x diff <(evil)", False),
    ("git -C x status\nevil", False),
    # not the shape at all
    ("git status", False),
    ("git -C x push", False),
    ("git -C x commit -m hi", False),
    ("FOO=1 git -C x status", False),
    ('git -C "unclosed status', False),
    ("", False),
    # cleanup after a land: only a worktree under .claude/worktrees, never --force
    ("git -C ~/Github/worker-app worktree remove .claude/worktrees/land-hook", True),
    ("git -C x worktree remove ~/Github/x/.claude/worktrees/y", True),
    ("git -C x worktree remove --force .claude/worktrees/y", False),
    ("git -C x worktree remove -f .claude/worktrees/y", False),
    ("git -C x worktree remove ../other", False),
    ("git -C x worktree remove .claude/worktrees/../../x", False),
    ("git -C x worktree remove .claude/worktrees/y extra", False),
    ("git -C x worktree add .claude/worktrees/y", False),
]

GH = os.path.join(os.path.expanduser("~"), "Github")
TW = GH + "\\worker-app"
WT = TW + "\\.claude\\worktrees\\agent-a3eb77a342efd75f9"
T3 = os.path.join(os.path.expanduser("~"), ".t3", "worktrees")
T3WT = T3 + "\\sales-review\\t3-87b57a38"
PS_TW = f'"{TW}"'
PS_LAND = f'{TW}\\scripts\\land.ps1'
if any(character.isspace() for character in PS_LAND):
    PS_LAND = f'& "{PS_LAND}"'
BASH_TW = TW.replace("\\", "/")
BASH_T3 = T3.replace("\\", "/")
BASH_T3WT = T3WT.replace("\\", "/")

POWERSHELL = [
    ("git -C ~\\Github\\worker-app land", True),
    ('git -C "C:\\My Repos\\x" land', True),
    ("git -C 'C:\\x' land", True),
    ("git -C x -c alias.land=!evil land", False),
    ('git -C "$(evil)" land', False),
    ('git -C "$env:X" land', False),
    ("git -C x land; evil", False),
    ("git -C @args land", False),
    ("git -C x land --force", False),
    ("git -C x status", False),
    # a repo's or a worktree's land.ps1 by absolute path, switches only
    (f'& "{WT}\\scripts\\land.ps1" -Yes', True),
    (f'& "{TW}\\scripts\\land.ps1" -Yes -Full', True),
    (f"& '{TW}/scripts/land.ps1'", True),
    (f"{PS_LAND} -yes -SkipMutate", True),
    (f'& "{TW.lower()}\\scripts\\land.ps1" -AllowStaleData -DryRun', True),
    (f'& "{TW}\\scripts\\land.ps1" -Yes; evil', False),
    (f'& "{TW}\\scripts\\land.ps1" -Base evil', False),
    (f'& "{TW}\\scripts\\land.ps1" -Yes:$false', False),
    ('& "C:\\Temp\\scripts\\land.ps1" -Yes', False),
    (f'& "{GH}\\..\\Temp\\scripts\\land.ps1" -Yes', False),
    (f'& "{TW}\\.claude\\worktrees\\..\\..\\..\\x\\scripts\\land.ps1"', False),
    (f'& "{TW}\\vendor\\scripts\\land.ps1" -Yes', False),
    ('& "$HOME\\Github\\worker-app\\scripts\\land.ps1" -Yes', False),
    (f'& "{TW}\\scripts\\evil.ps1" -Yes', False),
    # cleanup after a land
    (f"git -C {PS_TW} worktree remove .claude/worktrees/land-hook", True),
    (f"git -C {PS_TW} worktree remove --force .claude/worktrees/land-hook", False),
    # a T3 Code worker's checkout: ~/.t3/worktrees/<project>/<name>
    (f'& "{T3WT}\\scripts\\land.ps1" -Yes', True),
    (f'& "{T3}\\sales-review\\scripts\\land.ps1" -Yes', False),
    (f'& "{T3WT}\\..\\..\\x\\y\\scripts\\land.ps1" -Yes', False),
    (f'& "{T3WT}\\sub\\scripts\\land.ps1" -Yes', False),
    (f'& "{T3}\\sales-review\\mine\\scripts\\land.ps1" -Yes', False),
    (f'git -C {PS_TW} worktree remove "{T3}\\sales-review\\mine"', False),
    (f'git -C {PS_TW} worktree remove "{T3WT}"', True),
    (f'git -C {PS_TW} worktree remove --force "{T3WT}"', False),
]

BASH += [
    (f'git -C "{BASH_TW}" worktree remove "{BASH_T3WT}"', True),
    (f'git -C "{BASH_TW}" worktree remove "{BASH_T3}/sales-review"', False),
    (f'git -C "{BASH_TW}" worktree remove "{BASH_T3}/a/b/c"', False),
    ("git -C x worktree remove C:/Temp/.t3/worktrees/a/b", False),
]


@pytest.mark.parametrize("command, allowed", BASH)
def test_bash_ok_allows_only_the_approved_shapes(command, allowed):
    assert bash_ok(command) == allowed


@pytest.mark.parametrize("command, allowed", POWERSHELL)
def test_powershell_ok_allows_only_the_approved_shapes(command, allowed):
    assert powershell_ok(command) == allowed


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
