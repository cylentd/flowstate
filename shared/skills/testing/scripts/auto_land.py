#!/usr/bin/env python3
"""Classify committed changes; never take a landing action.

Exit 0 for a nonempty diff consisting entirely of new rule files allowed at
both its merge base and the base tip, or 1 for an ineligible diff or unavailable policy.
"""
import argparse
import json
import re
import sys

from land_gate import GitError, git, glob_match, toplevel
from rule_lint import (DEFAULT_BASE, REGULAR_FILE_MODES, RULE_DIR, escape_output, git_path_output,
                       load_rules, merge_base, unique_object)

ALLOWLIST = "shared/skills/testing/scripts/auto_land_allowlist.json"


def read_allowlist(root, base):
    data = json.loads(git(root, "show", f"{base}:{ALLOWLIST}"), object_pairs_hook=unique_object)
    globs = data.get("globs") if isinstance(data, dict) else None
    if not isinstance(globs, list) or not all(isinstance(pattern, str) and pattern.strip() for pattern in globs):
        raise ValueError(f"{ALLOWLIST}: expected a list of glob strings")
    for pattern in globs:
        glob_match(pattern, ALLOWLIST)
    return globs


def policy_globs(root, revision, label):
    try:
        return read_allowlist(root, revision)
    except (GitError, ValueError, re.error) as exc:
        print(escape_output(f"auto_land: cannot use {label} allowlist: {exc}"), file=sys.stderr)
        return []


def changes(root, base):
    diff = git_path_output(root, "diff", "--raw", "-z", "--no-renames", "--ignore-submodules=none", base, "HEAD", "--")
    if diff:
        fields = iter(diff.rstrip("\0").split("\0"))
        for header, path in zip(fields, fields, strict=True):
            _old_mode, new_mode, _old_oid, _new_oid, status = header.split()
            yield status, new_mode, path


def classify(root, base):
    base_tip = git(root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip()
    policy_base = merge_base(root, base_tip)
    diff = list(changes(root, policy_base))
    base_globs = policy_globs(root, policy_base, "merge-base")
    tip_globs = base_globs if base_tip == policy_base else policy_globs(root, base_tip, "base tip")
    owner_only = [path for status, mode, path in diff if not (
        status == "A" and mode in REGULAR_FILE_MODES and path.startswith(RULE_DIR) and path.endswith(".json")
        and "\\" not in path and ".." not in path.split("/")
        and all(any(glob_match(pattern, path) for pattern in globs) for globs in (base_globs, tip_globs))
    )]
    for path in owner_only:
        print(escape_output(f"{path}: owner-only"))
    if not diff:
        print("No new rule files in the diff.")
    if len(owner_only) < len(diff):
        list(load_rules(root))
    return int(not diff or bool(owner_only))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("classify").add_argument("--base", default=DEFAULT_BASE)
    args = parser.parse_args(argv)
    try:
        return classify(toplevel("."), args.base)
    except (GitError, ValueError) as exc:
        print(escape_output(f"auto_land: {exc}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
