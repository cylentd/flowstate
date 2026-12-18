#!/usr/bin/env python3
"""Shrink-only backlog: the violations a check tolerates until someone fixes them.

    backlog.py [--repo PATH] [--base origin/main]

A new check lands with the repo's current violations listed in `.testing-backlog.json` at the repo root,
so it can block new ones from day one without fixing every old test first:

    {"lint": ["tests/test_a.py::test_x::NOASSERT", ...], "limits": ["tests/test_b.py::test_y", ...]}

One key per check, one string per tolerated violation. Each check owns its entry format; an entry
should not hold a line number, so an edit elsewhere in the file does not churn it.

The list can only shrink. `gate_check` (run by land_gate.py as the `backlog` check) fails when the
committed file at HEAD lists an entry the merge base did not. A key absent there is a new check's
first backlog and passes, once. It also fails an entry whose path (the text before the first `::`) is
not a file tracked at HEAD. Exit 0 ok, 1 an entry was added or stale, 2 usage, git or JSON error.
"""
import argparse
import json
import os
import subprocess
import sys

FILE = ".testing-backlog.json"


def parse(text, where):
    """{check: [entry, ...]} from JSON text; ValueError naming `where` when malformed."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{where}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{where}: must be an object")
    for key, value in data.items():
        if not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
            raise ValueError(f"{where}: '{key}' must be a list of strings")
    return data


def load(root):
    """The working tree's backlog, {} when the file is absent."""
    path = os.path.join(str(root), FILE)
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return parse(fh.read(), FILE)


def entries(root, check):
    """The set of entries the working tree's backlog tolerates for `check`."""
    return set(load(root).get(check, []))


def load_at(root, ref):
    """The backlog as committed at `ref`, {} when the file is absent there."""
    proc = subprocess.run(["git", "-C", str(root), "show", f"{ref}:{FILE}"], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return {}
    return parse(proc.stdout, f"{ref}:{FILE}")


def tracked_at(root, ref):
    """The set of paths committed at `ref`."""
    proc = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only", ref],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise ValueError(f"git error: {proc.stderr.strip() or 'ls-tree failed'}")
    return {p.replace("\\", "/") for p in proc.stdout.split("\0") if p}


def partition(found, known):
    """(new, stale): findings the backlog does not tolerate, and backlog entries no longer found."""
    found = set(found)
    return sorted(found - known), sorted(known - found)


def write(root, check, items):
    """Replace `check`'s list with `items`, sorted, keeping every other key."""
    data = load(root)
    data[check] = sorted(set(items))
    path = os.path.join(str(root), FILE)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")


def growth(old, new):
    """[(check, entry)] listed in `new` but not in `old`; a check absent from `old` is a first backlog."""
    added = []
    for check, items in sorted(new.items()):
        if check not in old:
            continue
        before = set(old[check])
        added += [(check, e) for e in sorted(set(items)) if e not in before]
    return added


def gate_check(root, base, config):
    """land_gate interface: (code, lines). Fails when HEAD's backlog added an entry the merge base lacked,
    or lists an entry whose file is not tracked at HEAD."""
    try:
        fork = subprocess.run(["git", "-C", str(root), "merge-base", base, "HEAD"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        if fork.returncode != 0:
            return 2, [f"git error: {fork.stderr.strip() or 'no merge base with ' + base}"]
        old, new = load_at(root, fork.stdout.strip()), load_at(root, "HEAD")
        tracked = tracked_at(root, "HEAD")
    except (ValueError, OSError) as exc:
        return 2, [str(exc)]
    stale = [(c, e) for c, items in sorted(new.items()) for e in sorted(set(items))
             if e.split("::")[0] not in tracked]
    if stale:
        lines = [f"FAIL: {len(stale)} backlog entries name a file that is not tracked at HEAD:"]
        lines += [f"  {c}: {e}" for c, e in stale]
        lines.append("Fix: remove or correct these entries.")
        return 1, lines
    added = growth(old, new)
    firsts = sorted(set(new) - set(old))
    lines = [f"first backlog for '{c}': {len(new[c])} entries" for c in firsts]
    if added:
        lines.append(f"FAIL: {len(added)} backlog entries added; the backlog only shrinks:")
        lines += [f"  {c}: {e}" for c, e in added]
        lines.append("Fix: make the new violation pass its check instead of listing it.")
        return 1, lines
    shrunk = sum(len(set(old[c]) - set(new.get(c, []))) for c in old)
    lines.append(f"ok: {sum(len(v) for v in new.values())} entries, {shrunk} fixed on this branch")
    return 0, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fail when the shrink-only backlog grew.")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", default="origin/main")
    args = ap.parse_args(argv)
    code, lines = gate_check(os.path.abspath(args.repo), args.base, {})
    for line in lines:
        print(line, file=sys.stderr if code == 2 else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
