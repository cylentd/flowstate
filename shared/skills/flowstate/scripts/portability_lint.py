#!/usr/bin/env python3
"""Fail when the shareable Flowstate skills hold one person's machine, name or host.

    python portability_lint.py [--root <repo> | --skills <folder>]    # exit 1 and one line per hit

Scans the flowstate, coordinator and lead skill folders for a hard-coded user name, a checkout path
and the local devserver URL. A T3-only tool step is flagged in prose and JSON files, not in Python.
With no option it lints the skills folder this file sits in: <repo>/shared/skills, or ~/.claude/skills
in an installed copy. It exits 1 when that folder holds no skill files, so it cannot pass by checking
nothing. Adapter folders, tests and config examples are exempt: a host or a person belongs there. A
user name is flagged in prose files and in any Python string literal; docstrings and comments may name
the person who asked for the code.
"""
import argparse
import ast
import os
import re
import sys
from pathlib import Path

SKILLS = ("flowstate", "coordinator", "lead")
SKILLS_PARENT = 2  # this file is <skills>/flowstate/scripts/portability_lint.py: the skills folder is its 2nd parent
TEXT_SUFFIXES = {".md", ".json", ".txt", ".ps1", ".snippet", ".py"}
EXEMPT_DIRS = {"adapters", "tests", "evals", "__pycache__"}  # evals replay a host flow, so they name its tools
EXEMPT_NAMES = {"config.schema.json", "portability_lint.py"}  # the lint holds the patterns it forbids
PROSE_SUFFIXES = {".md", ".txt"}
# Kept on purpose: the recovery prompt tells the model to take the conductor role, the word it was written for.
ALLOWED_FILES = {"flowstate/recovery/prompt.txt", "lead/evals/recovery/prompt.txt"}  # relative to the skills folder
PATH_RULES = {
    "checkout path": re.compile(r"Github[/\\](?:agent-config|flowstate)\b|Projects[/\\]flowstate(?:-private)?\b|C:[/\\]Users[/\\][A-Za-z]", re.IGNORECASE),
    "local devserver": re.compile(r"localhost[:]8000|\.ts\.net"),
}
T3_RULE = ("T3-only step", re.compile(r"\bt3_thread_\w+|mcp__t3\w*|\bT3CODE_THREAD_ID\b|\bdelegate_task\b"))
NAMES_ENV = "FLOWSTATE_LINT_NAMES"  # comma separated personal names to flag
NAMES_FILE = ("~", ".flowstate", "lint-names.txt")  # optional, untracked, one name per line


def configured_names():
    """Personal names to flag: the env var and the optional untracked file. Empty by default, so no name lives in the repo."""
    names = os.environ.get(NAMES_ENV, "").split(",")
    path = Path.home().joinpath(*NAMES_FILE[1:])
    if path.is_file():
        names += path.read_text(encoding="utf-8", errors="replace").splitlines()
    return sorted({n.strip() for n in names if n.strip()})


def name_rules():
    """The user-name rule for the configured names, or no rule when none are configured."""
    names = configured_names()
    if not names:
        return []
    # case-sensitive whole words, so the lowercase schema words needs-<name> / --<name> are not the name
    return [("user name", re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b"))]


def exempt(path, skills):
    rel = path.relative_to(skills).as_posix()
    parts = set(rel.split("/"))
    return (rel in ALLOWED_FILES or parts & EXEMPT_DIRS or path.name in EXEMPT_NAMES
            or path.name.startswith("test_") or ".example." in path.name)


def docstring_nodes(tree):
    """The string nodes that are a module, class or function docstring."""
    holders = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    return {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, holders) and node.body
            and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)}


def string_literals(text):
    """(line, string) for every string literal in a Python file except docstrings."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    skip = docstring_nodes(tree)
    return [(node.lineno, node.value) for node in ast.walk(tree) if isinstance(node, ast.Constant)
            and isinstance(node.value, str) and id(node) not in skip]


def lines_for(path, text):
    """(line, text, rules) groups: prose files are scanned whole, Python only for paths and string literals."""
    numbered = list(enumerate(text.splitlines(), 1))
    if path.suffix == ".py":
        return [(n, s, name_rules()) for n, s in string_literals(text)] + [(n, s, []) for n, s in numbered]
    rules = [*name_rules(), T3_RULE] if path.suffix in PROSE_SUFFIXES or path.suffix == ".json" else []
    return [(n, s, rules) for n, s in numbered]


def scan_file(path, base):
    text = path.read_text(encoding="utf-8", errors="replace")
    rel = path.relative_to(base).as_posix()
    hits = []
    for number, line, extra in lines_for(path, text):
        named = list(PATH_RULES.items()) + list(extra)
        hits += [f"{rel}:{number}: {name}: {rx.search(line).group(0)}" for name, rx in named if rx.search(line)]
    return sorted(set(hits))


def lintable(skills):
    """The files the lint reads under a skills folder."""
    skills = Path(skills)
    return [path for skill in SKILLS for path in sorted((skills / skill).rglob("*"))
            if path.is_file() and path.suffix in TEXT_SUFFIXES and not exempt(path, skills)]


def scan_skills(skills, base=None):
    """Hits for a skills folder, each path shown relative to base (default: the skills folder)."""
    base = Path(base or skills)
    return [hit for path in lintable(skills) for hit in scan_file(path, base)]


def scan(root):
    """Hits for a repository checkout: root/shared/skills, paths shown relative to root."""
    return scan_skills(Path(root) / "shared" / "skills", root)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fail on a user name, checkout path, local URL or host-only step in the shared Flowstate skills.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--root", help="repository root: scan <root>/shared/skills")
    where.add_argument("--skills", help="skills folder to scan (default: the folder this file lives in)")
    args = parser.parse_args(argv)
    if args.root:
        skills, base = Path(args.root) / "shared" / "skills", Path(args.root)
    else:
        skills = Path(args.skills or Path(__file__).resolve().parents[SKILLS_PARENT])
        base = skills
    files = lintable(skills)
    if not files:
        print(f"portability lint: no skill files found under {skills}")
        return 1
    hits = scan_skills(skills, base)
    print("\n".join(hits) if hits else f"portability lint: clean ({len(files)} files)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
