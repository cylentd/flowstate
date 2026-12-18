"""Vendor-neutral check: is this git -C or land call safe to auto-approve?

Permission rules can't say it. `Bash(git -C * status:*)` mixes `*` with the `:*`
prefix syntax and never matches, and `Bash(git -C * status *)` lets the first `*`
swallow options such as `-c core.pager=<cmd>` or `--exec-path`, which run any
command. This check requires the token right after the path to be the subcommand.

    ~/.claude/hooks/allow-git-c.py   (Claude Code PreToolUse, Bash + PowerShell)

Allowed:
- Bash: `git -C <path> status|diff|log|show|rev-parse|merge-base|ls-files|ls-tree <args>`,
  minus `--output` (writes a file), `git -C <path> add <args>`, `git -C <path> fetch`
  from origin only, and `git -C <path> land` with no arguments.
- PowerShell: `git -C <path> land`, with a path that expands nothing.
- PowerShell: `& "<repo>\\scripts\\land.ps1"` or `& "<repo>\\.claude\\worktrees\\<name>\\scripts\\land.ps1"`
  for a repo directly under ~/Github or ~/Projects, or a T3 Code checkout `~/.t3/worktrees/<project>/t3-<hex>`,
  with switches from LAND_SWITCHES only. A Lead landing under Flowstate has nobody at the
  terminal to answer a prompt (2026-12-03).
- Both: `git -C <path> worktree remove <...>/.claude/worktrees/<name>` or a T3 Code
  checkout, never --force: the cleanup after a land.
Anything else returns False, which means "no opinion": the normal prompt runs.
"""
import os
import re
import shlex

from compound_check import check

READ_ONLY = {"status", "diff", "log", "show", "rev-parse", "merge-base", "ls-files", "ls-tree"}
NO_ARGS = {"land"}
# `git fetch <url>` picks a transport, and the `ext::` transport is any command, so a fetch
# passes only with origin, plain refs and these flags.
FETCH_FLAGS = {"--quiet", "-q", "--prune", "-p", "--tags"}
PLAIN_REF = re.compile(r"^\w[\w./-]*$")
LAND_SWITCHES = r"Yes|Full|AllowStaleData|SkipMutate|DryRun"
# The folders whose direct children are repos Owner works in; a third-party clone there passes
# too, as it always has under ~/Github. ~/Projects joined on 2026-11-16: its projects are built
# and landed by agents the same way.
REPO_ROOTS = [os.path.join(os.path.expanduser("~"), name) for name in ("Github", "Projects")]
# Where T3 Code puts a delegate_task worker's checkout: <project>/t3-<hex> (probe 2026-10-29).
T3_WORKTREES = os.path.join(os.path.expanduser("~"), ".t3", "worktrees")

# Bash runs these even inside double quotes, which compound_check strips first.
BASH_EXPANSIONS = ("`", "$(", "<(", ">(", "\n", "\r")

PS_PATH = r"""("[^"$`]*"|'[^']*'|[^\s"'$`;|&(){}<>@,-][^\s"'$`;|&(){}<>@,]*)"""
PS_LAND = re.compile(r"^git -C " + PS_PATH + r" land\s*$")
PS_WORKTREE_REMOVE = re.compile(r"^git -C " + PS_PATH + r" worktree remove " + PS_PATH + r"\s*$")
PS_LAND_SCRIPT = re.compile(
    r"^(?:&\s*)?" + PS_PATH + r"((?:\s+-(?:" + LAND_SWITCHES + r"))*)\s*$", re.IGNORECASE)
SEGMENT = re.compile(r"^[\w.-]+$")
T3_NAME = re.compile(r"^t3-[0-9a-f]+$")


def _parts(path: str) -> list[str]:
    return path.replace("\\", "/").rstrip("/").split("/")


def _plain(parts: list[str]) -> bool:
    return all(SEGMENT.match(p) and p not in (".", "..") for p in parts)


def _t3_rest(path: str) -> list[str] | None:
    """The parts after T3_WORKTREES, or None when the path is not under it. Callers
    still check the folder name with T3_NAME."""
    root, parts = _parts(T3_WORKTREES.lower()), _parts(path.lower())
    return parts[len(root):] if parts[:len(root)] == root else None


def worktree_target_ok(path: str) -> bool:
    """A path ending in .claude/worktrees/<name>, or T3_WORKTREES/<project>/<name>,
    with no . or .. anywhere."""
    t3 = _t3_rest(path)
    if t3 is not None:
        return len(t3) == 2 and _plain(t3) and bool(T3_NAME.match(t3[1]))
    parts = _parts(path)
    if len(parts) < 3 or [p.lower() for p in parts[-3:-1]] != [".claude", "worktrees"]:
        return False
    return _plain(parts[-1:]) and ".." not in parts and "." not in parts


def land_script_ok(path: str) -> bool:
    """<root>/<repo>/scripts/land.ps1 or <root>/<repo>/.claude/worktrees/<name>/scripts/land.ps1
    for a root in REPO_ROOTS, or T3_WORKTREES/<project>/<name>/scripts/land.ps1."""
    t3 = _t3_rest(path)
    if t3 is not None:
        return (len(t3) == 4 and t3[2:] == ["scripts", "land.ps1"] and _plain(t3)
                and bool(T3_NAME.match(t3[1])))
    parts = _parts(path.lower())
    roots = [_parts(r.lower()) for r in REPO_ROOTS]
    root = next((r for r in roots if parts[:len(r)] == r), None)
    if root is None:
        return False
    rest = parts[len(root):]
    if rest[-2:] != ["scripts", "land.ps1"] or not _plain(rest):
        return False
    return len(rest) == 3 or (len(rest) == 6 and rest[1:3] == [".claude", "worktrees"])


def fetch_ok(args: list[str]) -> bool:
    names = [a for a in args if a not in FETCH_FLAGS]
    return not names or (names[0] == "origin" and all(PLAIN_REF.match(n) for n in names[1:]))


def bash_ok(cmd: str) -> bool:
    if not cmd or any(s in cmd for s in BASH_EXPANSIONS) or check(cmd):
        return False
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return False
    if len(tokens) < 4 or tokens[:2] != ["git", "-C"]:
        return False
    path, sub, rest = tokens[2], tokens[3], tokens[4:]
    if not path or path.startswith("-"):
        return False
    if sub in READ_ONLY:
        return not any(t.startswith("--output") for t in rest)
    if sub == "add":
        return True
    if sub == "fetch":
        return fetch_ok(rest)
    if sub == "worktree":
        return len(rest) == 2 and rest[0] == "remove" and worktree_target_ok(rest[1])
    return sub in NO_ARGS and not rest


def _unquote(s: str) -> str:
    return s[1:-1] if s[:1] in ("'", '"') else s


def powershell_ok(cmd: str) -> bool:
    cmd = cmd or ""
    if PS_LAND.match(cmd):
        return True
    m = PS_WORKTREE_REMOVE.match(cmd)
    if m:
        return worktree_target_ok(_unquote(m.group(2)))
    m = PS_LAND_SCRIPT.match(cmd)
    return bool(m) and land_script_ok(_unquote(m.group(1)))
