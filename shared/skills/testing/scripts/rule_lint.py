#!/usr/bin/env python3
"""Lint only lines added in merge-base..HEAD with the JSON rules committed at HEAD.

Each UTF-8 rule object has an id, description, repo-relative glob, regex and message.
Exit 0 for clean, 1 for findings, or 2 if validation or scanning cannot complete.
"""
import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from unicodedata import category

try:
    from re import _parser as regex_parser
except ImportError:
    import sre_parse as regex_parser

from land_gate import GitError, git, glob_match, toplevel

DEFAULT_BASE = "origin/main"
RULE_DIR = "shared/skills/testing/rules/auto/"
REGULAR_FILE_MODES = {"100644", "100755"}
FIELDS = {"id", "description", "glob", "regex", "message"}
RULE_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(?P<start>\d+)(?:,\d+)? @@")
# Additive rules are short source checks; 512 characters leaves room for alternation and escapes.
MAX_PATTERN_CHARS = 512
# 64 Ki characters accommodates long source lines without matching against minified-sized inputs.
MAX_LINE_CHARS = 65_536
# Per-rule matching budget, including worker startup, within the cheap gate's feedback target.
RULE_MATCH_TIMEOUT_S = 2
MATCH_WORKER = "--match-worker"
REPEAT_OPS = {"MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"}
UNSAFE_TEXT_CATEGORIES = {"Cc", "Zl", "Zp"}


@dataclass(frozen=True)
class Rule:
    id: str
    glob: str
    regex: str
    message: str


def escape_output(text):
    """Escape literal backslashes, nonprintable characters and undecodable path bytes."""
    parts = []
    for char in text:
        if "\udc80" <= char <= "\udcff":
            parts.append(char.encode("utf-8", "surrogateescape").decode("ascii", "backslashreplace"))
        elif char == "\\" or not char.isprintable():
            parts.append(char.encode("unicode_escape").decode("ascii"))
        else:
            parts.append(char)
    return "".join(parts)


def git_path_output(root, *args):
    """Read NUL-delimited Git output without replacing bytes or normalizing newlines."""
    raw = git(root, *args, raw=True)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        start = raw.rfind(b"\0", 0, exc.start) + 1
        record = raw[start:].split(b"\0", 1)[0]
        path = record.partition(b"\t")[2] if args[0] == "ls-tree" else record
        display_path = path.decode("utf-8", errors="surrogateescape")
        raise GitError(f"{display_path}: path is not valid UTF-8") from exc


def merge_base(root, base):
    return git(root, "merge-base", "--", base, "HEAD").strip()


def check_repeats(nodes, repeated=False):
    for opcode, arg in nodes:
        op = str(opcode)
        if op in REPEAT_OPS:
            if repeated:
                raise ValueError("unsafe regex: nested quantifier")
            check_repeats(arg[-1], repeated=True)
        elif op in {"SUBPATTERN", "ASSERT", "ASSERT_NOT"}:
            check_repeats(arg[-1], repeated)
        elif op == "ATOMIC_GROUP":
            check_repeats(arg, repeated)
        elif op in {"BRANCH", "GROUPREF_EXISTS"}:
            branches = arg[1] if op == "BRANCH" else arg[1:]
            for branch in branches:
                if branch is not None:
                    check_repeats(branch, repeated)


def validate_pattern(pattern):
    if len(pattern) > MAX_PATTERN_CHARS:
        raise ValueError(f"pattern length exceeds {MAX_PATTERN_CHARS} characters")
    check_repeats(regex_parser.parse(pattern))
    re.compile(pattern)


def unique_object(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate JSON key {key!r}")
        data[key] = value
    return data


def load_rule(root, path, position):
    try:
        raw = git(root, "cat-file", "blob", f"HEAD:{path}", raw=True)
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(data, dict) or data.keys() != FIELDS:
            raise ValueError("expected nonempty strings for id, description, glob, regex and message")
        if not isinstance(data["id"], str) or not RULE_ID.fullmatch(data["id"]):
            raise ValueError(f"rule {position}: id must match {RULE_ID.pattern}")
        if not all(isinstance(data[field], str) and data[field].strip() for field in FIELDS - {"id"}):
            raise ValueError("expected nonempty strings for id, description, glob, regex and message")
        for field in ("message", "description"):
            if any(category(char) in UNSAFE_TEXT_CATEGORIES for char in data[field]):
                raise ValueError(f"{field} contains a control character or line separator")
        glob_match(data["glob"], path)
        validate_pattern(data["regex"])
        return Rule(data["id"], data["glob"], data["regex"], data["message"])
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    except (GitError, ValueError, re.error, OverflowError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def rule_paths(root):
    entries = git_path_output(root, "ls-tree", "-r", "-z", "HEAD", "--", RULE_DIR)
    seen = {}
    paths = []
    for entry in filter(None, entries.split("\0")):
        metadata, path = entry.split("\t", 1)
        folded = path.casefold()
        if not folded.endswith(".json"):
            continue
        if folded in seen:
            raise ValueError(f"{path}: case-insensitive path collision with {seen[folded]}")
        seen[folded] = path
        if path.endswith(".json"):
            mode, _, _ = metadata.split()
            if mode not in REGULAR_FILE_MODES:
                raise ValueError(f"{path}: expected a regular rule file")
            paths.append(path)
    return paths


def load_rules(root):
    seen = {}
    for position, path in enumerate(rule_paths(root), start=1):
        rule = load_rule(root, path, position)
        if rule.id in seen:
            raise ValueError(f"{path}: duplicate rule id {rule.id!r} also used by {seen[rule.id]}")
        seen[rule.id] = path
        yield rule


def changed_files(root, base):
    changes = git_path_output(root, "diff", "--name-status", "-z", "--find-renames", "--diff-filter=AMRT",
                              base, "HEAD", "--")
    fields = iter(changes.rstrip("\0").split("\0") if changes else ())
    for status in fields:
        old_path = next(fields)
        new_path = next(fields) if status.startswith("R") else old_path
        yield old_path, new_path


def added_lines(root, base, old_path, new_path):
    refs = (base, "HEAD", "--", new_path) if old_path == new_path else (f"{base}:{old_path}", f"HEAD:{new_path}")
    diff = git(root, "--literal-pathspecs", "diff", "--unified=0", "--inter-hunk-context=0",
               "--no-color", "--no-ext-diff", "--no-textconv", "--text",
               "--output-indicator-new=+", "--output-indicator-old=-", "--output-indicator-context= ", *refs)
    line_number = None
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            line_number = None
        elif hunk := HUNK.match(line):
            line_number = int(hunk["start"])
        elif line_number is not None and line.startswith("+"):
            yield line_number, line[1:]
            line_number += 1


def scan_inputs(root, base, rules):
    inputs = {rule.id: [] for rule in rules}
    order = 0
    for old_path, path in changed_files(root, base):
        applicable = [rule for rule in rules if glob_match(rule.glob, path)]
        if not applicable:
            continue
        for line_number, line in added_lines(root, base, old_path, path):
            if len(line) > MAX_LINE_CHARS:
                ids = ", ".join(rule.id for rule in applicable)
                raise ValueError(f"{path}:{line_number}: {ids}: line length exceeds {MAX_LINE_CHARS} characters")
            for rule in applicable:
                inputs[rule.id].append((order, path, line_number, line))
            order += 1
    return inputs


def match_worker():
    pattern, lines = json.load(sys.stdin)
    search = re.compile(pattern).search
    json.dump([index for index, line in enumerate(lines) if search(line)], sys.stdout)


def match_lines(rule, lines):
    command = [sys.executable, str(Path(__file__).resolve()), MATCH_WORKER]
    try:
        result = subprocess.run(command, input=json.dumps((rule.regex, lines)), capture_output=True,
                                encoding="utf-8", timeout=RULE_MATCH_TIMEOUT_S, check=True)
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{rule.id}: match exceeded the {RULE_MATCH_TIMEOUT_S}s time budget") from exc
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise ValueError(f"{rule.id}: match worker failed: {exc}") from exc


def findings(root, base, rules):
    inputs = scan_inputs(root, base, rules)
    matches = []
    for rule in rules:
        entries = inputs[rule.id]
        if entries:
            for index in match_lines(rule, [line for _, _, _, line in entries]):
                order, path, line_number, _ = entries[index]
                matches.append((order, f"{path}:{line_number}: {rule.id}: {rule.message}"))
    return [message for _, message in sorted(matches, key=lambda match: match[0])]


def gate_check(root, base, _config):
    try:
        rules = list(load_rules(root))
        messages = findings(root, merge_base(root, base), rules) if rules else []
    except (GitError, ValueError) as exc:
        return 2, [escape_output(str(exc))]
    return int(bool(messages)), [escape_output(message) for message in messages]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=DEFAULT_BASE)
    args = parser.parse_args(argv)
    try:
        root = toplevel(".")
    except GitError as exc:
        print(escape_output(f"rule_lint: {exc}"), file=sys.stderr)
        return 2
    code, messages = gate_check(root, args.base, {})
    for message in messages:
        print(message, file=sys.stderr if code == 2 else sys.stdout)
    return code


if __name__ == "__main__":
    if sys.argv[1:] == [MATCH_WORKER]:
        match_worker()
    else:
        sys.exit(main())
