#!/usr/bin/env python3
"""Stale-base land guard: refuse a land that replaces what main gained after the branch was cut.

    python stale_base.py [--base main] [--repo .]

Called by git-land.sh after its "branch contains origin/<base>" check. That check passes a
soft-reset squash made on a stale base (agent-config d8b0e57, 2026-09-26), whose tree silently
reverts everything main gained. "Gained" between two commits is `git diff <cut> <target>`: its
new-side ranges are the lines main gained, numbered as in <target>, so no per-line blame is needed.

Two layers, findings merged per path:
  reset   every `reset: moving to` entry in the branch reflog that was followed by a commit on the
          reset target is checked against its own target, not against one global cut point. Its
          cut is merge-base(tip before that reset, reset target); the lines main gained between
          cut and target that the reset-made commit removed are what it hid, counted per hunk only
          where the diff from the old tip to the commit leaves the hunk's new lines alone (a soft
          reset keeps the old tree; a hard reset plus an edit of main's line adds those lines
          there, even when the same text sits elsewhere in the tip, so it is not a squash). The commit is then
          looked for in origin/<base>..HEAD by patch-id, so a later rebase (plain, `--onto`, or a
          no-op) or a re-commit after another reset still carries it. A finding stands only while
          HEAD still removes those lines from origin/<base>, so a fixed or landed squash is quiet.
  merge-base  `git merge-base origin/<base> HEAD` as the cut for the branch's net diff. After
          git-land.sh's ancestor check this is origin/<base> itself and flags nothing; it matters
          when the guard runs on a branch that is behind. A stale squash with no reset entry (a
          clone, an expired reflog) is invisible to both layers; render() says so.

A `Replaces-Main: <what, why>` trailer on a branch commit passes the check. The guard cannot
verify Owner's recorded yes behind it and says so in its output.

Rollout (Owner, 2026-11-29): a refusal is only a warning until ENFORCE_FROM, then it stops the land.
Exit: 0 pass, warning or skipped; EXIT_REFUSED stop. Never needs the network.
"""
import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date

ENFORCE_FROM = date(2026, 12, 7)  # Owner 2026-11-29: warn 7 days, then block
EXIT_REFUSED = 5  # git-land.sh already uses 1-4
CLOCK_ENV = "STALE_BASE_TODAY"  # YYYY-MM-DD; lets a shell test fix the clock
TRAILER_KEY = "Replaces-Main"
SHOWN_FINDINGS = 8  # lines of detail in a refusal; the rest are counted
SHORT_SHA = 7
FIELD_SEP = "\t"  # between sha and subject in the reflog format
RESET_PREFIX = "reset: moving to"  # reflog subject of `git reset`
DELETED, LINES = "deleted file", "lines"  # Finding.kind
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)


@dataclass
class Finding:
    path: str
    kind: str  # LINES or DELETED
    lines: int
    first: int
    last: int


@dataclass
class ResetCheck:
    """One reset-made commit that hid main's lines and that HEAD still carries."""
    target: str  # where the reset moved the branch
    cut: str  # merge-base(tip before the reset, target)
    commit: str  # the commit made on target right after the reset
    by_patch: bool  # HEAD carries it as a different commit (rebased or re-committed)


@dataclass
class Result:
    base: str
    point: str  # merge-base of base and HEAD
    point_source: str  # "reflog" when the branch reflog has a reset entry, else "merge-base"
    findings: list = field(default_factory=list)
    trailers: list = field(default_factory=list)
    resets_checked: int = 0
    resets: list = field(default_factory=list)  # ResetCheck, only those with findings

    @property
    def refused(self):
        return bool(self.findings) and not self.trailers


class BaseMissing(Exception):
    pass


def _git(repo, *args, check=True, stdin=None):
    cmd = ["git", "-C", str(repo), "-c", "core.quotepath=off", *args]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", input=stdin)
    if check and done.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout if not done.returncode else ""


def _parent(repo, sha):
    return _git(repo, "rev-parse", "--verify", "-q", f"{sha}^", check=False).strip()


def reflog(repo, head="HEAD"):
    """[sha, subject] entries of the branch's reflog, newest first; [] when detached or expired."""
    ref = _git(repo, "symbolic-ref", "-q", head, check=False).strip()
    if not ref:
        return []
    raw = _git(repo, "reflog", "show", f"--format=%H{FIELD_SEP}%gs", ref, check=False)
    return [line.split(FIELD_SEP, 1) for line in raw.splitlines() if FIELD_SEP in line]


def reset_commits(repo, entries):
    """(target, before, commit) for every reset entry that a commit on the reset target followed,
    newest first. An entry's old value is the next-older entry's new value."""
    out = []
    for i, (target, subject) in enumerate(entries):  # newest first
        if not subject.startswith(RESET_PREFIX) or not i or i + 1 >= len(entries):
            continue
        after = entries[i - 1][0]
        if _parent(repo, after) == target:
            out.append((target, entries[i + 1][0], after))
    return out


def _ranges(diff, side):
    """Line ranges on one side of a -U0 diff: side 0 = old, 1 = new. Empty ranges dropped."""
    out = []
    for m in HUNK.finditer(diff):
        old_start, old_n, new_start, new_n = m.groups()
        start, count = (old_start, old_n) if side == 0 else (new_start, new_n)
        n = 1 if count is None else int(count)
        if n:
            out.append(range(int(start), int(start) + n))
    return out


def _line_set(ranges):
    return {n for r in ranges for n in r}


def _diff0(repo, a, b, path):
    return _git(repo, "diff", "-U0", "--no-renames", a, b, "--", f":(literal){path}")


def _removed(repo, a, b, path):
    return _line_set(_ranges(_diff0(repo, a, b, path), 0))


def _gained(repo, a, b, path):
    return _line_set(_ranges(_diff0(repo, a, b, path), 1))


def _text(repo, rev, path):
    """The file's lines at rev, 1-based by index + 1; [] when absent."""
    return _git(repo, "show", f"{rev}:{path}", check=False).split("\n")


def _changed(repo, base, head):
    """(status, path) pairs of the net change; renames are shown as delete + add."""
    raw = _git(repo, "diff", "--name-status", "-z", "--no-renames", base, head).split("\0")
    return list(zip(raw[0::2], raw[1::2]))


def _patch_ids(repo, *revs):
    """{patch-id: commit} for the commits `git log revs` lists; empty patches have none."""
    log = _git(repo, "log", "-p", "--no-renames", "--no-color", "--no-ext-diff", *revs, check=False)
    out = _git(repo, "patch-id", "--stable", stdin=log, check=False)
    return dict(line.split()[:2] for line in out.splitlines() if line.strip())


def _squashed(repo, target, commit, before, path):
    """Line numbers in target that commit removes as a squash, not an edit.

    A hunk's replacement counts as a squash only if it is untouched against the old tip: the
    diff from the old tip to the commit adds none of its lines (or the hunk has none, a pure
    removal). A soft reset keeps the old tree, so its lines are unchanged. A hard reset plus an
    edit puts lines there that diff adds, even when the same text sits elsewhere in the tip: that
    is an edit of main's line, not a squash, and it is not counted."""
    edited = _gained(repo, before, commit, path)
    out = set()
    for m in HUNK.finditer(_diff0(repo, target, commit, path)):
        old_start, old_n, new_start, new_n = m.groups()
        old_n = 1 if old_n is None else int(old_n)
        new_n = 1 if new_n is None else int(new_n)
        new_lines = range(int(new_start), int(new_start) + new_n)
        if not edited.intersection(new_lines):
            out |= set(range(int(old_start), int(old_start) + old_n))
    return out


def _hidden_texts(repo, cut, target, commit, before):
    """{path: line texts} main gained between cut and target that commit removed from target."""
    hidden = {}
    for status, path in _changed(repo, target, commit):
        if status[0] == "A":
            continue
        gained = _gained(repo, cut, target, path)
        if not gained:
            continue
        removed = gained if status[0] == "D" else _squashed(repo, target, commit, before, path)
        text = _text(repo, target, path)
        hit = {text[n - 1] for n in gained & removed if n <= len(text)}
        if hit:
            hidden[path] = hit
    return hidden


def _still_removed(repo, base, head, path, texts):
    """Line numbers in base whose text is in texts and that head's net diff removes."""
    text = _text(repo, base, path)
    return {n for n in _removed(repo, base, head, path) if n <= len(text) and text[n - 1] in texts}


def _check_reset(repo, base, head, changed, carried, reset):
    """({path: base line numbers}, ResetCheck or None) for one reset-made commit."""
    target, before, commit = reset
    ids = _patch_ids(repo, "-1", commit)
    pid = next((p for p in ids if p in carried), "")
    cut = _git(repo, "merge-base", before, target, check=False).strip() if pid else ""
    if not cut:
        return {}, None
    hits = {}
    for path, texts in _hidden_texts(repo, cut, target, commit, before).items():
        if path in changed:
            lines = _still_removed(repo, base, head, path, texts)
            if lines:
                hits[path] = lines
    found = ResetCheck(target, cut, commit, carried[pid] != commit) if hits else None
    return hits, found


def _merge_base_hits(repo, point, base, head, status, path):
    """Base line numbers the net diff removes that main gained since point."""
    if status[0] == "A":
        return set()
    gained = _gained(repo, point, base, path)
    return gained if status[0] == "D" else _removed(repo, base, head, path) & gained


def _trailers(repo, base, head):
    out = _git(repo, "log", f"{base}..{head}",
               f"--format=%(trailers:key={TRAILER_KEY},valueonly)")
    return [line.strip() for line in out.splitlines() if line.strip()]


def check(repo, base="origin/main", head="HEAD"):
    if not _git(repo, "rev-parse", "--verify", "--quiet", base, check=False).strip():
        raise BaseMissing(base)
    point = _git(repo, "merge-base", base, head).strip()
    entries = reflog(repo, head)
    resets = reset_commits(repo, entries)
    has_reset = any(subject.startswith(RESET_PREFIX) for _, subject in entries)
    result = Result(base, point, "reflog" if has_reset else "merge-base",
                    resets_checked=len(resets))
    changed = {path: status for status, path in _changed(repo, base, head)}
    hits = {path: _merge_base_hits(repo, point, base, head, status, path)
            for path, status in changed.items()}
    carried = _patch_ids(repo, f"{base}..{head}") if resets else {}
    for reset in resets:
        found_hits, found = _check_reset(repo, base, head, changed, carried, reset)
        for path, lines in found_hits.items():
            hits[path] |= lines
        if found:
            result.resets.append(found)
    for path, lines in hits.items():
        if lines:
            kind = DELETED if changed[path][0] == "D" else LINES
            result.findings.append(Finding(path, kind, len(lines), min(lines), max(lines)))
    result.trailers = _trailers(repo, base, head)
    return result


def _detail(finding):
    if finding.kind == DELETED:
        return f"  {finding.path}: deleted file, {finding.lines} lines main gained"
    return f"  {finding.path}: {finding.lines} lines main gained (now {finding.first}-{finding.last})"


def _details(result):
    shown = [_detail(f) for f in result.findings[:SHOWN_FINDINGS]]
    extra = len(result.findings) - len(shown)
    return shown + ([f"  ...and {extra} more"] if extra > 0 else [])


def _reset_note(reset):
    via = ", carried by patch through a later rebase or re-commit" if reset.by_patch else ""
    return f"reset to {reset.target[:SHORT_SHA]}, cut at {reset.cut[:SHORT_SHA]}{via}"


def _source_note(result):
    point = result.point[:SHORT_SHA]
    if result.point_source != "reflog":
        return (f"(no reset in the branch reflog; cut point taken as {point} from the merge-base "
                f"with {result.base}, which cannot see a stale squash)")
    flagged = "; ".join(_reset_note(r) for r in result.resets)
    return (f"({result.resets_checked} reset-made commit(s) in the branch reflog, each checked "
            f"against its own target: {flagged or 'none hid main lines'}; "
            f"rest checked from the merge-base {point})")


def render(result, today):
    """The text for stderr; empty when there is nothing to say."""
    lines = []
    if result.findings and result.trailers:
        lines.append(f"stale-base: {TRAILER_KEY} trailer found: " + "; ".join(result.trailers))
        lines.append(f"This land removes work {result.base} gained after the branch was cut:")
        lines += _details(result)
        lines.append("It needs Owner's recorded yes. This guard cannot verify that yes; "
                     "check it is recorded before the land counts.")
    elif result.findings:
        warn = today < ENFORCE_FROM
        head = (f"stale-base WARNING (a refusal from {ENFORCE_FROM}; landing continues): "
                if warn else "stale-base: refusing the land: ")
        lines.append(head + f"the branch removes work {result.base} gained after it was cut:")
        lines += _details(result)
        lines.append(f"Fix: rebase onto {result.base} and redo the change on top; never squash on a "
                     f"stale base. To replace main's work on purpose, add a `{TRAILER_KEY}: "
                     "<what, why>` trailer; that needs Owner's recorded yes, which this guard "
                     "cannot verify.")
    if result.findings or result.point_source != "reflog":
        lines.append(_source_note(result))
    return "\n".join(lines)


def _today(injected):
    if injected:
        return injected
    fixed = os.environ.get(CLOCK_ENV)
    return date.fromisoformat(fixed) if fixed else date.today()


def main(argv=None, today=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default="main")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    base, today = f"origin/{args.base}", _today(today)
    try:
        result = check(args.repo, base)
    except BaseMissing:
        print(f"stale-base: {base} not found; check skipped.", file=sys.stderr)
        return 0
    text = render(result, today)
    if text:
        print(text, file=sys.stderr)
    return EXIT_REFUSED if result.refused and today >= ENFORCE_FROM else 0


if __name__ == "__main__":
    sys.exit(main())
