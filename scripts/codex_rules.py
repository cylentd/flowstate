#!/usr/bin/env python3
"""Keep ~/.codex in step with this repo: the joined rules file and the settings Codex needs.

`after_land` in `.testsched.json` runs it, so a rule edit reaches Codex when it lands. `install.py` runs it too,
so a rebuild restores both. `--check` changes nothing and exits 1 on drift."""
import argparse
import pathlib
import re
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
RULE_SOURCES = ("shared/instructions.md", "codex/AGENTS.md")
# (section, key, TOML value). None is the top level. Leave room for repository instructions in the document chain.
SETTINGS = (
    (None, "project_doc_max_bytes", "65536"),
    ("features", "multi_agent", "false"),
    ("agents", "enabled", "false"),
)
SECTION_HEADER = re.compile(r"\s*\[\[?[^\[\]]+\]\]?\s*(#.*)?$")


def joined_rules(root):
    """Join the startup sources, which point to path rules to read before use."""
    return "\n".join((root / source).read_text(encoding="utf-8") for source in RULE_SOURCES)


def _section_body(lines, section):
    """(start, end) of a section's lines, or None when the file lacks it."""
    headers = [i for i, line in enumerate(lines) if SECTION_HEADER.match(line)]
    if section is None:
        return 0, headers[0] if headers else len(lines)
    for pos, i in enumerate(headers):
        if lines[i].strip() == f"[{section}]":
            return i + 1, headers[pos + 1] if pos + 1 < len(headers) else len(lines)
    return None


def _key_line(lines, section, key):
    """The index of the line that sets `key`, or None."""
    start, end = _section_body(lines, section) or (0, 0)
    return next((i for i in range(start, end) if re.match(rf"\s*{key}\s*=", lines[i])), None)


def _set_key(lines, section, key, value):
    entry = f"{key} = {value}"
    body = _section_body(lines, section)
    if body is None:
        while lines and not lines[-1].strip():
            lines = lines[:-1]
        return [*lines, "", f"[{section}]", entry, ""]
    at = _key_line(lines, section, key)
    if at is not None:
        return [*lines[:at], entry, *lines[at + 1:]]
    start, end = body
    while end > start and not lines[end - 1].strip():
        end -= 1
    return [*lines[:end], entry, *lines[end:]]


def with_settings(text):
    """`text` with each setting applied and every other line untouched. Raises on a config that will not parse,
    because Codex will not start on one."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    for section, key, value in SETTINGS:
        lines = _set_key(lines, section, key, value)
    result = newline.join(lines)
    tomllib.loads(result)
    return result


def without_settings(text, before=""):
    """`text` with each setting put back to its line in `before`, or dropped. A value changed since stays."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines, earlier = text.split(newline), before.splitlines()
    for section, key, value in SETTINGS:
        at, old = _key_line(lines, section, key), _key_line(earlier, section, key)
        if at is None or lines[at] != f"{key} = {value}":
            continue
        lines[at:at + 1] = [] if old is None else [earlier[old]]
        start, end = _section_body(lines, section)
        if section and not any(line.strip() for line in lines[start:end]):
            del lines[start - 1:end]  # The section held only our setting, so its header goes too.
    return newline.join(lines)


def _read(path):
    """The file's exact text, line endings included, or None when it is absent."""
    return path.read_bytes().decode("utf-8") if path.exists() else None


def _load_postland_state():
    pkg = str(ROOT / "testsched")
    if pkg not in sys.path:
        sys.path.insert(0, pkg)
    from testsched import postland_state
    return postland_state


def _head_sha(root):
    from testsched.gitproc import git_raw

    code, out = git_raw(root, "rev-parse", "HEAD")
    return out.strip() if code == 0 and out.strip() else None


def _house_rules_on(home):
    """False when this machine's installer was told to leave the house rules out."""
    sys.path.insert(0, str(ROOT / "shared" / "hooks"))
    try:
        import house_rules
    except ImportError:  # a partial copy of the checkout
        return True
    return house_rules.on(home)


def _sync_files(root, home, *, check=False, include_suite_rules=False):
    codex = (home or pathlib.Path.home()) / ".codex"
    if not codex.is_dir():
        print(f"no {codex}, so nothing to keep in step")
        return 0
    if not _house_rules_on(home):
        print(f"the house rules are off, so {codex} stays as it is")
        return 0
    config = codex / "config.toml"
    wanted = {codex / "AGENTS.md": joined_rules(root), config: with_settings(_read(config) or "")}
    stale = [path for path, text in wanted.items() if _read(path) != text]
    for path in stale:
        if check:
            print(f"stale {path}")
        else:
            path.write_bytes(wanted[path].encode("utf-8"))
            print(f"wrote {path}")
    code = 1 if check and stale else 0
    if include_suite_rules:
        import codex_suite_rules  # the suite-guard execpolicy file rides on the same land and install hooks

        suite_argv = ["--check"] if check else []
        code = max(code, codex_suite_rules.main(suite_argv, home=home))
    return code


def main(argv=None, root=ROOT, home=None, *, include_suite_rules=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report drift, change nothing")
    parser.add_argument("--sha", help="target commit SHA for serialized post-land receipt ordering")
    args = parser.parse_args(argv)
    if args.check:
        return _sync_files(root, home, check=True, include_suite_rules=include_suite_rules)
    postland_state = _load_postland_state()
    if postland_state.git_common_dir(root) is not None and not postland_state.is_lock_held_by_parent(root):
        target_sha = args.sha or _head_sha(root)
        if target_sha:
            result = postland_state.run_serialized_install(
                root,
                target_sha,
                lambda _locked: (_sync_files(root, home, check=False, include_suite_rules=include_suite_rules), ""),
                entry_point="codex_rules",
            )
            return result.exit_code
    return _sync_files(root, home, check=False, include_suite_rules=include_suite_rules)


if __name__ == "__main__":
    sys.exit(main(include_suite_rules=True))
