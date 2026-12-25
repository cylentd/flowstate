#!/usr/bin/env python3
"""A review verdict for a branch's exact diff; a repo can require one before a diff that changes source lands.

    verdict.py record --verdict pass|fail --by reviewer|owner --note "<text>" [--category KEY] [--panel] [--repo PATH] [--base origin/main]
    verdict.py carry --from REVIEWED_HEAD --note "<text>" [--repo PATH] [--base origin/main]
    verdict.py count [--repo PATH] [--branch NAME] [--fail-only]
    verdict.py check [--repo PATH] [--base origin/main]
    verdict.py fails [--repo PATH] [--base origin/main]

The key is the sha256 of the origin remote URL (empty when none) and the bytes of
`git diff -U3 --no-renames --no-ext-diff --no-color --binary <merge-base> HEAD`, with `index ` lines dropped
and every `@@ ... @@` hunk header reduced to `@@`. A whitespace change or moving a changed line voids a verdict,
because the context lines change. A clean rebase that only shifts line numbers preserves the key, but can
still invalidate a base-bound PASS; one that changes a line within 3 of a hunk changes the key.
Copies of a repeated block can share a key, so on the recorded merge-base a PASS also needs the recorded HEAD tree.
On another merge-base, and for a record with no tree, only the key and any binding apply.
Two repos never share a key. One JSON file per key under `<home>/verdicts/`
(home: $AGENT_LAND_HOME, else ~/.agent-land). A later record for the same key replaces the earlier one, so a
fail after a pass blocks. Every record is also appended to the sibling reviews.jsonl, with its key.
Count reads that history for the repository and branch, not just the current verdict files. A panel
is one record, a carry is zero reviews, and --fail-only counts only failed reviews.
FAIL requires one or more category keys from verdict_categories.json;
PASS takes none. A carry is blocked by any FAIL on the reviewed head or a descendant, whatever its branch name.
`fails` is read-only: one JSON object per line (time, key, head, base, branch, by, panel, categories, note, item)
for every non-carried FAIL of the repository on any branch, in log order. `item` is the first
`#<digits>` anywhere in the note, as an int, else null. No FAILs: no output, exit 0. An unreadable log line exits 2 with no output. Git output is read as bytes, so any encoding in a diff is safe.

A repo opts in with `{"verdict": {"required": true}}` in `.testing.json`, taken from the config the gate was
given or from the base's committed copy, so a branch cannot switch the rule off. By default, a diff with
no source file needs no verdict, and a clean rebase can keep an unbound PASS. An Auto-Land trailer on
any branch commit or verdict.bind_base: true in the base ref's committed .testing.json requires a PASS
whose recorded merge-base and normalised diff hash still match. bind_base must be a JSON boolean when
set. Older records work only without binding.
`check` exits 0 on pass, 1 with the instruction when a verdict is missing or failed, 2 on a git or config error.
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import land_gate as gate  # noqa: E402

HOME_ENV = "AGENT_LAND_HOME"
DEFAULT_HOME = ".agent-land"
VERDICTS = "verdicts"
REVIEWS = "reviews.jsonl"
CONFIG = ".testing.json"
VERDICT_CONFIG = "verdict"
BIND_BASE = "bind_base"
NIT_PATHS = "nit_paths"
NEVER_NIT = "never_nit"
# #798 U5 caps a prose-only carry at 20 added plus deleted lines.
MAX_NIT_LINES = 20
INSTRUCTION_NAMES = frozenset({"skill.md", "claude.md", "agents.md"})
PROSE_MODES = frozenset({b"000000", b"100644"})
AUTO_LAND_TRAILER = "Auto-Land"
# `fails` output order, with `item` last; #812 U4 reads these fields.
FAIL_FIELDS = ("time", "key", "head", "base", "branch", "by", "panel", "categories", "note")
ITEM_PREFIX = re.compile(r"#(\d+)(?!\d)")    # first ledger item anywhere in a note; (?!\d) keeps #8123 whole
EXIT_OK, EXIT_BLOCKED, EXIT_ERROR = 0, 1, 2
VERDICT_CHOICES = ("pass", "fail")
BY_CHOICES = ("reviewer", "owner")
SCRIPT = pathlib.Path(__file__).resolve()
CATEGORY_FILE = SCRIPT.with_name("verdict_categories.json")
INDEX_LINE = b"index "
HUNK_HEADER = re.compile(rb"^@@ .*$")
HUNK_MARK = b"@@"
KEY_SEPARATOR = b"\0"    # keeps the URL and the diff from sliding into each other
DIFF_CONTEXT = "-U3"    # context pins where a change sits, since the hunk headers are dropped
NO_RENAMES = "--no-renames"    # a rename must show the old path, or moving source to a doc reads as docs only


class VerdictError(Exception):
    """A git, config or input problem; the CLI exits 2."""


class CarryRefused(VerdictError):
    """The delta or its review is not eligible to carry."""


def git(root, *args, stdin=None):
    """git's stdout as bytes; VerdictError on a non-zero exit."""
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, input=stdin)
    except OSError as exc:
        raise VerdictError(f"git failed: {exc}") from exc
    if out.returncode != 0:
        detail = (out.stderr or out.stdout).decode("utf-8", "replace").strip()
        raise VerdictError(f"git {args[0]} failed: {detail}")
    return out.stdout


def git_text(root, *args):
    return git(root, *args).decode("utf-8", "replace").strip()


def verdict_dir(directory=None):
    """The verdict directory: `directory`, else $AGENT_LAND_HOME/verdicts, else ~/.agent-land/verdicts."""
    if directory is not None:
        return pathlib.Path(directory)
    home = os.environ.get(HOME_ENV)
    return (pathlib.Path(home) if home else pathlib.Path.home() / DEFAULT_HOME) / VERDICTS


def base_config(root, base):
    """JSON config as committed at base ({} when the base has none)."""
    git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")    # a bad base is an error
    if not git(root, "ls-tree", base, "--", CONFIG).strip():
        return {}
    raw = git(root, "show", f"{base}:{CONFIG}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise VerdictError(f"{CONFIG} at {base}: {exc}") from exc
    if not isinstance(data, dict):
        raise VerdictError(f"{CONFIG} at {base}: must be an object")
    return data


def is_required(config):
    block = config.get(VERDICT_CONFIG, {})
    return isinstance(block, dict) and block.get("required") is True


def required(root, base):
    """True when `.testing.json` as committed at `base` holds {"verdict": {"required": true}}."""
    return is_required(base_config(root, base))


def binding_required(root, base, committed_config):
    """Only committed base policy and actual trailers on commits unique to HEAD can opt in."""
    policy = committed_config.get(VERDICT_CONFIG)
    if isinstance(policy, dict) and BIND_BASE in policy:
        bind = policy[BIND_BASE]
        if not isinstance(bind, bool):
            raise VerdictError(f"{CONFIG} at {base}: {VERDICT_CONFIG}.{BIND_BASE} must be a boolean")
        if bind:
            return True
    trailer_format = f"--format=%(trailers:key={AUTO_LAND_TRAILER},only)"
    return bool(git_text(root, "log", "--no-notes", "--no-show-signature", trailer_format, f"{base}..HEAD", "--"))


def remote_url(root):
    try:
        return git(root, "config", "--get", "remote.origin.url").strip()
    except VerdictError:
        return b""


def normalised_diff(root, base):
    """The branch's diff against the merge base with `index ` lines dropped and hunk headers cut to `@@`."""
    return _diff_at(root, git_text(root, "merge-base", base, "HEAD"), "HEAD")


def _diff_at(root, merge_base, head):
    raw = git(root, "diff", DIFF_CONTEXT, NO_RENAMES, "--no-ext-diff", "--no-color", "--binary", merge_base, head)
    lines = [HUNK_MARK if HUNK_HEADER.match(ln) else ln
             for ln in raw.split(b"\n") if not ln.startswith(INDEX_LINE)]
    return b"\n".join(lines)


def diff_key(root, base):
    """sha256 of the origin URL and the normalised diff."""
    return _key_for_diff(root, base, normalised_diff(root, base))


def _key_for_diff(root, base, diff):
    if not diff.strip():
        raise VerdictError(f"no diff between {base} and HEAD")
    return hashlib.sha256(remote_url(root) + KEY_SEPARATOR + diff).hexdigest()


def _read(key, directory):
    path = verdict_dir(directory) / f"{key}.json"
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


def validate_categories(verdict, categories):
    if verdict != "fail":
        if categories:
            raise VerdictError("--category is only allowed with --verdict fail")
        return
    if not categories:
        raise VerdictError(f"--verdict fail requires --category KEY (see {CATEGORY_FILE.name})")
    try:
        keys = [entry["key"] for entry in json.loads(CATEGORY_FILE.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise VerdictError(f"cannot read category keys from {CATEGORY_FILE}: {exc}") from exc
    for category in categories:
        if category not in keys:
            raise VerdictError(f"unknown category {category!r}; choose a key from {CATEGORY_FILE.name}")


def _reviews_path(directory):
    return verdict_dir(directory).with_name(REVIEWS)


def _common_dir(root):
    return git_text(root, "rev-parse", "--path-format=absolute", "--git-common-dir")


def _tree(root, head):
    return git_text(root, "rev-parse", f"{head}^{{tree}}")


def _branch(root):
    return git_text(root, "rev-parse", "--abbrev-ref", "HEAD")


def _review_target(root, base, head):
    merge_base = git_text(root, "merge-base", base, head)
    diff = _diff_at(root, merge_base, head)
    return _key_for_diff(root, base, diff), {
        "head": head, "base": merge_base, "diff_sha256": hashlib.sha256(diff).hexdigest(),
    }


def _save(root, directory, key, target, **fields):
    rec = {**fields, **target, "tree": _tree(root, target["head"]), "repo": str(pathlib.Path(root).resolve()), "git_common_dir": _common_dir(root),
           "branch": _branch(root), "time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    path = verdict_dir(directory) / f"{key}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = json.dumps({**rec, "key": key}) + "\n"
        with _reviews_path(directory).open("ab") as log:
            log.write(entry.encode("utf-8"))
        path.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as exc:
        raise VerdictError(f"cannot save verdict: {exc}") from exc
    return path


def record(root, base, verdict, by, note, directory=None, *, categories=(), panel=False):
    """Write the current verdict and append its history entry; return the current file."""
    validate_categories(verdict, categories)
    key, target = _review_target(root, base, git_text(root, "rev-parse", "HEAD"))
    fields = {"verdict": verdict, "by": by, "note": note}
    if verdict == "fail":
        fields["categories"] = list(categories)
    if panel:
        fields["panel"] = True
    return _save(root, directory, key, target, **fields)


def _repo_reviews(directory, common_dir, *, skip_invalid=False):
    path = _reviews_path(directory)
    try:
        with path.open("rb") as log:
            for number, line in enumerate(log, start=1):
                try:
                    rec = json.loads(line.decode("utf-8"))
                    if not isinstance(rec, dict) or rec.get("verdict") not in VERDICT_CHOICES:
                        raise ValueError("invalid review record")
                except ValueError as exc:
                    detail = f"{path}:{number}: {exc}"
                    if not skip_invalid:
                        raise VerdictError(detail) from exc
                    print(f"skipping {detail}", file=sys.stderr)
                    continue
                if rec.get("git_common_dir") == common_dir:
                    yield rec
    except FileNotFoundError:
        return
    except OSError as exc:
        raise VerdictError(f"cannot read {path}: {exc}") from exc


def review_count(root, directory=None, *, branch=None, fail_only=False):
    """Count non-carried reviews in this repository and branch, including overwritten fails."""
    branch = branch if branch is not None else _branch(root)
    reviews = _repo_reviews(directory, _common_dir(root), skip_invalid=True)
    return sum(1 for rec in reviews if rec.get("branch") == branch and not rec.get("carried_from")
               and (not fail_only or rec["verdict"] == "fail"))


def fail_records(root, directory=None):
    """Every non-carried FAIL in this repository's history, all branches, in log order."""
    rows = []
    for rec in _repo_reviews(directory, _common_dir(root)):
        if rec["verdict"] != "fail" or rec.get("carried_from"):
            continue
        note = rec.get("note")
        item = ITEM_PREFIX.search(note) if isinstance(note, str) else None
        rows.append({**{field: rec.get(field) for field in FAIL_FIELDS}, "panel": bool(rec.get("panel")),
                     "categories": rec.get("categories") or [], "item": int(item[1]) if item else None})
    return rows


def _check_review_history(root, directory, key, source_record):
    anchor = {**source_record, "key": key}
    seen = False
    branch = _branch(root)
    for review in _repo_reviews(directory, source_record["git_common_dir"]):
        if review == anchor and review.get("branch") == branch:
            seen = True
        if review["verdict"] == "fail":
            failed_head = review.get("head")
            if not isinstance(failed_head, str) or not failed_head:
                raise VerdictError("missing FAIL head in review history")
            result = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", "--",
                                     source_record["head"], failed_head], capture_output=True)
            if result.returncode == 0:
                raise CarryRefused("later FAIL on reviewed head or descendant; re-review required")
            if result.returncode != 1:
                raise VerdictError(result.stderr.decode("utf-8", "replace").strip())
    if not seen:
        raise CarryRefused("no source PASS in this branch's review history")


def _nit_paths(policy, base, key):
    paths = policy.get(key, []) if isinstance(policy, dict) else []
    if not isinstance(paths, list) or any(not isinstance(path, str) or not path for path in paths):
        raise VerdictError(f"{CONFIG} at {base}: {VERDICT_CONFIG}.{key} must be a list of glob strings")
    return paths


def _check_nit_path(path, patterns, denied):
    folded = path.casefold()
    if (folded.rsplit("/", 1)[-1] in INSTRUCTION_NAMES or any(gate.glob_match(p.casefold(), folded) for p in denied)
            or not any(gate.glob_match(p, path) for p in patterns)):
        raise CarryRefused(f"non-nit path: {path}")


def _check_nit_delta(root, base, reviewed_head, head):
    diff_args = (NO_RENAMES, "--no-ext-diff", "--no-textconv", "--no-relative", "--ignore-submodules=none",
                 "-z", reviewed_head, head)
    raw = git(root, "diff", "--raw", *diff_args)
    if not raw:
        return
    policy = base_config(root, base).get(VERDICT_CONFIG, {})
    patterns, denied = (_nit_paths(policy, base, key) for key in (NIT_PATHS, NEVER_NIT))
    fields = iter(raw.rstrip(b"\0").split(b"\0"))
    for header, name in zip(fields, fields, strict=True):
        path = name.decode("utf-8", "surrogateescape")
        _check_nit_path(path, patterns, denied)
        old_mode, new_mode, *_ = header.removeprefix(b":").split()
        if old_mode not in PROSE_MODES or new_mode not in PROSE_MODES:
            raise CarryRefused(f"not a regular prose change: {path}")
    total = 0
    for row in git(root, "diff", "--numstat", *diff_args).split(b"\0"):
        if not row:
            continue
        added, deleted, name = row.split(b"\t", maxsplit=2)
        if not added.isdigit() or not deleted.isdigit():
            raise CarryRefused(f"binary change: {name.decode('utf-8', 'replace')}")
        total += int(added) + int(deleted)
    if total > MAX_NIT_LINES:
        raise CarryRefused(f"{total} changed lines exceeds the {MAX_NIT_LINES}-line limit")
    if not git_text(root, "show", "-s", "--no-notes", "--no-show-signature",
                    "--format=%(trailers:key=Nit-Fixed,valueonly)", head):
        raise CarryRefused("content change needs a Nit-Fixed: <what> trailer on HEAD")


def _carry_source(root, directory, source_key, source, target_key, *, rebase=False):
    rec = _read(source_key, directory)
    if (not isinstance(rec, dict) or rec.get("verdict") != "pass" or rec.get("by") not in BY_CHOICES
            or rec.get("git_common_dir") != _common_dir(root)
            or any(rec.get(field) != value for field, value in source.items())):
        raise CarryRefused("no current PASS for the reviewed head and merge base")
    if rec.get("carried_from") or rebase and "carried_from" in rec:
        raise CarryRefused("cannot chain carries; re-review required")
    if rebase and (rec.get("repo") != str(pathlib.Path(root).resolve())
                   or "carry_kind" in rec or "carried_from_base" in rec):
        raise CarryRefused("source PASS must be a direct independent review in this checkout")
    current = _read(target_key, directory)
    if current and current.get("verdict") == "fail":
        raise CarryRefused("destination diff has a failed verdict; re-review required")
    _check_review_history(root, directory, source_key, rec)
    return rec


def carry(root, base, reviewed_head, note, directory=None):
    """Carry a current, direct PASS on the same merge base without widening its reviewed scope."""
    reviewed_head = git_text(root, "rev-parse", "--verify", "--end-of-options", f"{reviewed_head}^{{commit}}")
    head = git_text(root, "rev-parse", "HEAD")
    if head == reviewed_head:
        raise CarryRefused("reviewed head is already HEAD")
    source_key, source = _review_target(root, base, reviewed_head)
    target_key, target = _review_target(root, base, head)
    if source["base"] != target["base"]:
        raise CarryRefused("merge base changed; re-review required")
    rec = _carry_source(root, directory, source_key, source, target_key)
    _check_nit_delta(root, source["base"], reviewed_head, head)    # policy of the reviewed merge base, not --base
    return _save(root, directory, target_key, target, verdict="pass", by=rec["by"], note=note,
                 carried_from=reviewed_head)


def changes_source(root, base, config):
    """True when a path in base...HEAD (deletions included) classifies as source."""
    cfg = gate.parse_config(config)
    raw = git(root, "diff", "--name-only", NO_RENAMES, "-z", f"{base}...HEAD")
    paths = [gate.normalise(p.decode("utf-8", "replace")) for p in raw.split(b"\0") if p]
    return any(gate.classify(p, cfg) == "source" for p in paths)


def missing_message(root, base, rec):
    cmd = (f'python {SCRIPT.as_posix()} record --verdict pass --by reviewer --note "<one line>" '
           f'--repo "{pathlib.Path(root).resolve()}" --base {base}')
    state = (f"the last verdict for this diff is fail ({rec.get('by')}: {rec.get('note')})" if rec
             else "no review verdict exists for this exact diff")
    return (f"{state}. Run the `reviewer` agent on this branch; on a pass it records with:\n  {cmd}\n"
            "Owner's own yes is recorded the same way with `--by owner`. Any content change voids a verdict.")


def gate_check(root, base, config, directory=None, *, policy_base=None):
    """Return (code, lines), requiring a bound PASS when the binding policy applies."""
    try:
        committed_config = base_config(root, policy_base or base)
        bind = binding_required(root, base, committed_config)
        if not bind:
            if not (is_required(config) or is_required(committed_config)):
                return EXIT_OK, ["verdict not required"]
            if not changes_source(root, base, config):
                return EXIT_OK, ["no source changes: no verdict needed"]
        merge_base = git_text(root, "merge-base", base, "HEAD")
        diff = _diff_at(root, merge_base, "HEAD")
        key = _key_for_diff(root, base, diff)
        rec = _read(key, directory)
        if rec and rec.get("verdict") == "pass":
            if "carry_kind" in rec or "carried_from_base" in rec:
                from verdict_rebase import check_receipt
                requested_base = git_text(root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
                if requested_base != merge_base:
                    raise CarryRefused("carried PASS does not apply to the requested base")
                check_receipt(root, directory, key, rec, merge_base, diff)
            # Copies of a repeated block share a key; on the reviewed base the tree tells them apart.
            if rec.get("base") == merge_base and rec.get("tree") not in (None, _tree(root, "HEAD")):
                return EXIT_BLOCKED, ["Stored PASS is for a different reviewed tree on this merge-base. "
                                      "Re-review the branch and record a new PASS."]
            if bind and (rec.get("base") != merge_base or rec.get("diff_sha256") != hashlib.sha256(diff).hexdigest()):
                return EXIT_BLOCKED, ["Stored PASS does not match this merge-base and diff. "
                                      "Re-review the branch on the current base and record a new PASS."]
            return EXIT_OK, [f"verdict pass ({rec.get('by')})"]
        return EXIT_BLOCKED, missing_message(root, base, rec).splitlines()
    except CarryRefused as exc:
        return EXIT_BLOCKED, [f"{exc}. Re-review the branch on the current base and record a new PASS."]
    except (VerdictError, ValueError) as exc:
        return EXIT_ERROR, [str(exc)]


def passed(root, base, directory=None):
    """True when the diff needs no verdict or has a recorded pass, under the base's config."""
    try:
        config = base_config(root, base)
    except VerdictError:
        return False
    return gate_check(root, base, config, directory)[0] == EXIT_OK


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("record", "check", "carry", "count", "fails"):
        p = sub.add_parser(name)
        p.add_argument("--repo", default=".")
        p.add_argument("--base", default="origin/main")
        if name == "record":
            p.add_argument("--panel", action="store_true")
            p.add_argument("--verdict", required=True, choices=VERDICT_CHOICES)
            p.add_argument("--by", required=True, choices=BY_CHOICES)
            p.add_argument("--note", required=True)
            p.add_argument("--category", action="append", metavar="KEY", default=[],
                           help=f"required on FAIL; repeat for multiple keys from {CATEGORY_FILE.name}")
        elif name == "carry":
            p.add_argument("--from", dest="reviewed_head", required=True)
            p.add_argument("--note", required=True)
        elif name == "count":
            p.add_argument("--branch")
            p.add_argument("--fail-only", action="store_true")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        if args.cmd == "record":
            path = record(args.repo, args.base, args.verdict, args.by, args.note, categories=args.category, panel=args.panel)
            print(f"recorded {args.verdict} by {args.by}: {path}")
            return EXIT_OK
        if args.cmd == "carry":
            path = carry(args.repo, args.base, args.reviewed_head, args.note)
            print(f"carried pass from {args.reviewed_head}: {path}")
            return EXIT_OK
        if args.cmd == "count":
            print(review_count(args.repo, branch=args.branch, fail_only=args.fail_only))
            return EXIT_OK
        if args.cmd == "fails":
            for row in fail_records(args.repo):
                print(json.dumps(row, ensure_ascii=False))
            return EXIT_OK
        code, lines = gate_check(args.repo, args.base, base_config(args.repo, args.base))
    except CarryRefused as exc:
        print(f"carry refused: {exc}")
        return EXIT_BLOCKED
    except VerdictError as exc:
        print(f"verdict: {exc}")
        return EXIT_ERROR
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
