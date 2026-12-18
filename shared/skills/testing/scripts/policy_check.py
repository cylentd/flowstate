#!/usr/bin/env python3
"""Is the test strategy installed where a fresh session finds it?

    policy_check.py [--home PATH]

Reads the installed copy (~/.agents/skills, a junction into agent-config's main checkout) and the generated
Codex rules. Exit 0 installed and prints the version, 1 something is missing.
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


def check(home):
    """(code, lines) for the install under `home`."""
    home = pathlib.Path(home)
    framework = home / FRAMEWORK
    problems = [f"missing {name}" for name in (*REQUIRED, PROVENANCE) if not (framework / name).is_file()]
    rules = home / CODEX_RULES
    if not rules.is_file() or POINTER not in rules.read_text(encoding="utf-8"):
        problems.append(f"{CODEX_RULES} does not point at {POINTER}")
    if problems:
        return 1, problems
    version = json.loads((framework / PROVENANCE).read_text(encoding="utf-8"))["version"]
    return 0, [f"strategy {version} installed"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check the installed test strategy.")
    ap.add_argument("--home", default=str(pathlib.Path.home()), help="home directory to check")
    code, lines = check(ap.parse_args(argv).home)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
