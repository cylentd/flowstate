"""The `evidence` land-gate check: UI evidence that must exist before a review or a land.

Reads the `evidence` block of `.testing.json` (schema: testing SKILL.md section 4); land_gate passes it
as committed at the base. Captures, the ui-gate receipt and GATE.md are read from the working tree,
because repos keep capture images out of Git.
After a rebase, a newer base commit touching watched UI paths invalidates older evidence.
"""
import os
import re

import land_gate as gate

BLOCK = "evidence"
# part -> its required keys; "file" is a path string, every other key a list of strings.
PARTS = {
    "captures": ("viewports",),
    "ui_gate": ("file", "failing"),
    "debug": ("patterns",),
    "gate_md": ("file", "rows"),
}
REGEX_KEYS = ("failing", "patterns")
# Where a UI unit saves captures: lead SKILL.md section 2.
CAPTURE_DIR = "docs/testing/ui/{branch}"
CAPTURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
# (ref namespace, leading parts to strip for the branch name): refs/heads/ is 2, refs/remotes/<remote>/ is 3.
BRANCH_REFS = (("refs/heads", 2), ("refs/remotes", 3))
EXEMPT = re.compile(r"^\s*Evidence-Exempt:[ \t]*(\S.*)$", re.IGNORECASE | re.MULTILINE)
HUNK = re.compile(r"@@ -\S+ \+(\d+)")
FAIL_RESULT = re.compile(r"[\W_]*fail(?:ed|ing)?\b")
# Marks each commit's author time in the log output; cannot occur in a path git prints.
COMMIT_MARK = "\x01"


def strings(value, name):
    if not (isinstance(value, list) and value and all(isinstance(x, str) and x for x in value)):
        raise ValueError(f".testing.json: {name} must be a non-empty list of strings")
    return value


def known_keys(value, allowed, name):
    if not isinstance(value, dict):
        raise ValueError(f".testing.json: {name} must be an object")
    unknown = [k for k in value if k not in allowed]
    if unknown:
        raise ValueError(f".testing.json: {name} has unknown key {unknown[0]}")


def parse_part(value, name):
    """One validated part, its regex lists compiled."""
    required = PARTS[name]
    label = f"{BLOCK}.{name}"
    known_keys(value, ("paths", *required), label)
    part = {}
    if "paths" in value:
        part["paths"] = strings(value["paths"], f"{label}.paths")
    for key in required:
        if key == "file":
            part[key] = strings([value.get(key)], f"{label}.{key}")[0]
            continue
        part[key] = strings(value.get(key), f"{label}.{key}")
        if key in REGEX_KEYS:
            try:
                part[key] = [re.compile(p) for p in part[key]]
            except re.error as exc:
                raise ValueError(f".testing.json: {label}.{key} has a bad regex: {exc}") from exc
    return part


def parse_block(value):
    known_keys(value, ("paths", *PARTS), BLOCK)
    block = {"paths": strings(value.get("paths"), f"{BLOCK}.paths")}
    block.update({name: parse_part(value[name], name) for name in PARTS if name in value})
    return block


def newest_change(root, base, files, *, include_uncommitted=False):
    """Latest branch author time, with optional mtimes for files without a branch commit."""
    wanted = set(files)
    if not wanted:
        return 0
    out = gate.git(root, "-c", "core.quotepath=false", "log", f"--format={COMMIT_MARK}%at", "--name-only",
                   f"{base}..HEAD")
    newest = 0
    committed = set()
    for chunk in out.split(COMMIT_MARK)[1:]:
        stamp, *names = chunk.splitlines()
        matched = wanted & {gate.normalise(n) for n in names if n}
        if matched:
            committed.update(matched)
            newest = max(newest, int(stamp))
    if include_uncommitted:
        for rel in wanted - committed:
            try:
                newest = max(newest, int(os.path.getmtime(os.path.join(root, rel))))
            except FileNotFoundError:
                continue
    return newest


def check_rebased_evidence(root, base, branch, paths, parts):
    """Find the newest watched UI change on the base made after the evidence was authored."""
    files = []
    if "captures" in parts:
        folder = CAPTURE_DIR.replace("{branch}", branch)
        files.extend(f"{folder}/{name}" for name in capture_times(os.path.join(root, folder)))
    if "ui_gate" in parts:
        files.append(parts["ui_gate"]["file"].replace("{branch}", branch))
    evidence_date = newest_change(root, base, files, include_uncommitted=True)
    if not evidence_date:
        return []
    pathspecs = [f":(glob,exclude){gate.normalise(p[1:])}" if p.startswith(gate.NEGATE)
                 else f":(glob){gate.normalise(p)}" for p in paths]
    # Git timestamps are whole seconds and --since includes its boundary.
    # Compare merges with the previous base commit to find UI changes introduced into the base.
    commit = gate.git(root, "log", "--first-parent", f"--since=@{evidence_date + 1}", "--max-count=1",
                      "--format=%h %s", base, "--", *pathspecs).strip()
    return [f"evidence predates base UI commit {commit}. Please retake the captures "
            "and record them in a new commit"] if commit else []


def capture_times(folder):
    """{path relative to `folder`: modification time} of every image under it."""
    found = {}
    for here, _, names in os.walk(folder):
        for name in names:
            if name.lower().endswith(CAPTURE_SUFFIXES):
                path = os.path.join(here, name)
                found[gate.normalise(os.path.relpath(path, folder))] = os.path.getmtime(path)
    return found


def check_captures(root, base, branch, part, files):
    folder = CAPTURE_DIR.replace("{branch}", branch)
    shots = capture_times(os.path.join(root, folder))
    since = newest_change(root, base, files)
    problems = []
    for viewport in part["viewports"]:
        token = re.compile(rf"(?<!\d){re.escape(viewport)}(?!\d)")
        times = [when for name, when in shots.items() if token.search(name)]
        if not times:
            problems.append(f"no capture for viewport {viewport} under {folder}/")
        elif max(times) < since:
            problems.append(f"capture for viewport {viewport} is older than the last UI commit: retake it")
    return problems


def check_ui_gate(root, base, branch, part, files):
    rel = part["file"].replace("{branch}", branch)
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        return [f"missing ui-gate receipt {rel}"]
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    return [f"{rel}:{number}: failing ui-gate row: {line.strip()}"
            for number, line in enumerate(lines, 1) if any(rx.search(line) for rx in part["failing"])]


def added_text(root, base):
    """(path, line number, text) of every line added in base...HEAD."""
    out = gate.git(root, "-c", "core.quotepath=false", "diff", "-U0", "--no-color", "--diff-filter=ACMRT",
                   f"{base}...HEAD")
    path, number = None, None
    for line in out.split("\n"):
        if line.startswith("diff --git "):
            number = None
        elif number is None and line.startswith("+++ "):
            path = gate.normalise(line[len("+++ b/"):].split("\t")[0])
        elif line.startswith("@@"):
            number = int(HUNK.match(line).group(1))
        elif number is not None and line.startswith("+"):
            yield path, number, line[1:]
            number += 1


def check_debug(root, base, branch, part, files):
    wanted = set(files)
    return [f"{path}:{number}: debug pattern {rx.pattern!r} in an added line"
            for path, number, text in added_text(root, base) if path in wanted
            for rx in part["patterns"] if rx.search(text)]


def gate_row_ids(lines):
    """Yield first cells, omitting rows with a Fail in the Result column."""
    header = True
    result = None
    for line in map(str.strip, lines):
        if not line.startswith("|"):
            header = True
            continue
        row = line.split("|")[1:]
        cells = [cell.strip(" *`_").casefold() for cell in row]
        if header:
            result = cells.index("result") if "result" in cells else None
            header = False
        if result is None or result >= len(cells) or not FAIL_RESULT.match(cells[result]):
            yield row[0]


def check_gate_md(root, base, branch, part, files):
    """Each required row id must appear in the first cell of a table row ("L1, L2" names both)."""
    rel = part["file"].replace("{branch}", branch)
    path = os.path.join(root, rel)
    if not os.path.isfile(path):
        return [f"missing gate table {rel}"]
    try:
        with open(path, encoding="utf-8-sig") as fh:
            lines = fh.read().splitlines()
    except UnicodeDecodeError as exc:
        return [f"{rel}: not valid UTF-8 ({exc.reason} at byte {exc.start})"]
    cells = list(gate_row_ids(lines))
    return [f"{rel}: missing row {row}" for row in part["rows"]
            if not any(re.search(rf"\b{re.escape(row)}\b", cell) for cell in cells)]


CHECKS = {"captures": check_captures, "ui_gate": check_ui_gate, "debug": check_debug,
          "gate_md": check_gate_md}


def branch_name(root):
    """The checked-out branch. A detached HEAD takes the one branch pointing at it, local before remote."""
    name = gate.git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if name != "HEAD":
        return name
    names = []
    for namespace, strip in BRANCH_REFS:
        out = gate.git(root, "for-each-ref", "--points-at", "HEAD", f"--format=%(refname:lstrip={strip})",
                       namespace)
        names = sorted(set(out.split()) - {"HEAD"})
        if names:
            break
    if len(names) != 1:
        raise ValueError("detached HEAD: need exactly one branch pointing at it, found "
                         f"{', '.join(names) or 'none'}; check out the branch")
    return names[0]


def judge(root, base, block, changed):
    """(code, lines) for a diff that touches the block's paths."""
    reason = EXEMPT.search(gate.git(root, "log", f"{base}..HEAD", "--format=%B"))
    if reason:
        return 0, [f"Evidence-Exempt: {reason.group(1).strip()}"]
    branch = branch_name(root)
    problems = []
    active = {}
    for name, check in CHECKS.items():
        part = block.get(name)
        if part is None:
            continue
        files = [p for p in changed if "paths" not in part or gate.list_match(part["paths"], p)]
        if files:
            active[name] = part
            problems += check(root, base, branch, part, files)
    if "captures" in active or "ui_gate" in active:
        problems += check_rebased_evidence(root, base, branch, block["paths"], active)
    if not problems:
        return 0, [f"evidence complete for {len(changed)} changed files"]
    return 1, ([f"FAIL: {p}" for p in problems]
               + ["Fix: add the evidence, or an Evidence-Exempt: <reason> trailer to a commit message."])


def gate_check(root, base, config):
    """The land gate's `evidence` check: (code, lines)."""
    if BLOCK not in config:
        return 0, ["not configured: .testing.json has no evidence block"]
    try:
        gate.git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    except gate.GitError:
        return 2, [f"unknown base ref '{base}' (fetch it, or pass --base)"]
    try:
        block = parse_block(config[BLOCK])
        out = gate.git(root, "diff", "--name-only", "-z", "--diff-filter=ACDMRT", f"{base}...HEAD")
        changed = [gate.normalise(p) for p in out.split("\0") if p and gate.list_match(block["paths"], p)]
        if not changed:
            return 0, [f"no changed file matches {BLOCK}.paths"]
        return judge(root, base, block, changed)
    except gate.GitError as exc:
        return 2, [f"git error: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
