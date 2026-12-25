#!/usr/bin/env python3
"""Is the test strategy installed where a fresh session finds it?

    policy_check.py [--home PATH] [--skip-codex]

Reads the installed copy (~/.agents/skills, a junction into agent-config's main checkout) and the generated
Codex rules, which only an install with the house rules writes. Exit 0 installed and prints the version, 1
something is missing.
"""
import argparse
import json
import pathlib
import sys

POINTER = "~/.agents/skills/testing/framework/strategy.md"
CODEX_RULES = ".codex/AGENTS.md"
FRAMEWORK = pathlib.PurePosixPath(".agents/skills/testing/framework")
REQUIRED = ("strategy.md", "test-reporting.md", "repository-rollout.md")
PROVENANCE = "PROVENANCE.json"


def check(home, codex=True):
    """(code, lines) for the install under `home`."""
    home = pathlib.Path(home)
    framework = home / FRAMEWORK
    problems = [f"missing {name}" for name in (*REQUIRED, PROVENANCE) if not (framework / name).is_file()]
    rules = home / CODEX_RULES
    if codex and (not rules.is_file() or POINTER not in rules.read_text(encoding="utf-8")):
        problems.append(f"{CODEX_RULES} does not point at {POINTER}")
    if problems:
        return 1, problems
    version = json.loads((framework / PROVENANCE).read_text(encoding="utf-8"))["version"]
    return 0, [f"strategy {version} installed"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check the installed test strategy.")
    ap.add_argument("--home", default=str(pathlib.Path.home()), help="home directory to check")
    ap.add_argument("--skip-codex", action="store_true", help="the install leaves the Codex rules out")
    args = ap.parse_args(argv)
    code, lines = check(args.home, codex=not args.skip_codex)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
