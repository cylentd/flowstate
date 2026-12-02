#!/usr/bin/env python3
"""A review verdict and QA evidence, each bound to a branch's exact diff and merge base.

    verdict.py record --verdict pass|fail --by reviewer|user --note "<text>" [--repo PATH] [--base origin/main]
    verdict.py qa --result pass|fail|not-runnable --by qa|user --note "<text>" [--evidence FILE] [--repo PATH] [--base origin/main]
    verdict.py check [--repo PATH] [--base origin/main]

`qa` records what an independent QA run of the real product found. A pass or fail needs --evidence:
a transcript file of the commands run and their output, stored in the record (first
EVIDENCE_MAX_CHARS characters) with the whole file's sha256. `not-runnable` needs only the reason in
--note, for a change with no product to run (docs, config, tests only). QA records live under
<home>/qa/ and <home>/qa.jsonl, keyed like verdicts, so any content change voids them too.
`--by` is self-declared: it separates the roles' records, it does not prove who ran them.

The key is the sha256 of the origin remote URL (empty when none) and the bytes of
`git diff -U3 --no-renames --no-ext-diff --no-color --binary <merge-base> HEAD`, with `index ` lines
dropped and every `@@ ... @@` hunk header cut to `@@`. Any content change, a whitespace change included,
gives a new key, so it needs a new review. A record also stores its merge base: a PASS whose base
has moved is stale even when the diff reads the same.

One JSON file per key under <home>/verdicts/, and every record appended to <home>/reviews.jsonl.
<home> is $FLOWSTATE_LAND_HOME, else ~/.flowstate/land. A later record for the same key replaces the
earlier one, so a FAIL after a PASS blocks.

`check` exits 0 on a current PASS; 1 when the verdict is missing, failed or stale, with what to do;
2 on a git error.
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

HOME_ENV = "FLOWSTATE_LAND_HOME"
DEFAULT_HOME = pathlib.Path(".flowstate") / "land"
VERDICTS = "verdicts"
REVIEWS = "reviews.jsonl"
QA_DIR = "qa"
QA_LOG = "qa.jsonl"
EXIT_OK, EXIT_BLOCKED, EXIT_ERROR = 0, 1, 2
VERDICT_CHOICES = ("pass", "fail")
BY_CHOICES = ("reviewer", "user")
QA_RESULTS = ("pass", "fail", "not-runnable")
QA_NEEDS_NO_EVIDENCE = "not-runnable"
QA_BY_CHOICES = ("qa", "user")  # never "reviewer": the reviewer does not QA its own verdict
EVIDENCE_MAX_CHARS = 20000  # about 300 lines of transcript; the sha256 covers the whole file
SHORT_SHA = 12
INDEX_LINE = b"index "
HUNK_HEADER = re.compile(rb"^@@ .*$")
HUNK_MARK = b"@@"
KEY_SEPARATOR = b"\0"  # keeps the URL and the diff from sliding into each other
DIFF_ARGS = ("-U3", "--no-renames", "--no-ext-diff", "--no-color", "--binary")


class VerdictError(Exception):
    """A git or input problem; the CLI exits 2."""


def git(root, *args):
    """git's stdout as bytes; VerdictError on a non-zero exit."""
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    except OSError as exc:
        raise VerdictError(f"git failed: {exc}") from exc
    if out.returncode != 0:
        detail = (out.stderr or out.stdout).decode("utf-8", "replace").strip()
        raise VerdictError(f"git {args[0]} failed: {detail}")
    return out.stdout


def git_text(root, *args):
    return git(root, *args).decode("utf-8", "replace").strip()


def land_home():
    home = os.environ.get(HOME_ENV)
    return pathlib.Path(home) if home else pathlib.Path.home() / DEFAULT_HOME


def remote_url(root):
    try:
        return git(root, "config", "--get", "remote.origin.url").strip()
    except VerdictError:
        return b""


def target(root, base):
    """(key, fields) for HEAD against base: the merge base, HEAD and the normalised diff's hash."""
    merge_base = git_text(root, "merge-base", base, "HEAD")
    raw = git(root, "diff", *DIFF_ARGS, merge_base, "HEAD")
    diff = b"\n".join(HUNK_MARK if HUNK_HEADER.match(line) else line
                      for line in raw.split(b"\n") if not line.startswith(INDEX_LINE))
    if not diff.strip():
        raise VerdictError(f"no diff between {base} and HEAD")
    key = hashlib.sha256(remote_url(root) + KEY_SEPARATOR + diff).hexdigest()
    head = git_text(root, "rev-parse", "HEAD")
    return key, {"head": head, "base": merge_base, "diff_sha256": hashlib.sha256(diff).hexdigest()}


def identity(root):
    return {"git_common_dir": git_text(root, "rev-parse", "--path-format=absolute", "--git-common-dir"),
            "branch": git_text(root, "rev-parse", "--abbrev-ref", "HEAD")}


def save(root, base, fields_in, folder, log_name):
    """Save a record for HEAD's exact diff under folder and append it to log_name. Returns the file."""
    if not fields_in["note"].strip():
        raise VerdictError("--note is empty")
    key, fields = target(root, base)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = {**fields_in, **fields, **identity(root), "time": stamp}
    home = land_home()
    path = home / folder / f"{key}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with (home / log_name).open("a", encoding="utf-8") as log:
            log.write(json.dumps({**rec, "key": key}) + "\n")
        path.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise VerdictError(f"cannot save {folder} record: {exc}") from exc
    return path


def record(root, base, verdict, by, note):
    """Save the review verdict for HEAD's exact diff. Returns the file."""
    return save(root, base, {"verdict": verdict, "by": by, "note": note}, VERDICTS, REVIEWS)


def read_evidence(result, evidence):
    """The transcript fields for a QA record; VerdictError when a run result has no real transcript."""
    if result == QA_NEEDS_NO_EVIDENCE:
        return {}
    if not evidence:
        raise VerdictError(f"QA {result} needs --evidence <file>: the commands run through the real "
                           "product and their output")
    path = pathlib.Path(evidence)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise VerdictError(f"cannot read evidence file: {exc}") from exc
    if not text.strip():
        raise VerdictError(f"evidence file is empty: {path}")
    return {"evidence": text[:EVIDENCE_MAX_CHARS], "evidence_file": str(path.resolve()),
            "evidence_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def record_qa(root, base, result, by, note, evidence):
    """Save the QA result and its transcript for HEAD's exact diff. Returns the file."""
    fields = {"result": result, "by": by, "note": note, **read_evidence(result, evidence)}
    return save(root, base, fields, QA_DIR, QA_LOG)


def read(key, folder=VERDICTS):
    try:
        return json.loads((land_home() / folder / f"{key}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def last_review(ident, log_name=REVIEWS):
    """The newest history record in log_name for this repository and branch, or None."""
    latest = None
    try:
        lines = (land_home() / log_name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and all(rec.get(k) == v for k, v in ident.items()):
            latest = rec
    return latest


def review_command(root, base):
    script = pathlib.Path(__file__).resolve().as_posix()
    return (f'python {script} record --verdict pass --by reviewer --note "<one line>" '
            f'--repo "{pathlib.Path(root).resolve().as_posix()}" --base {base}')


def check(root, base):
    """(exit code, lines) for HEAD: a current PASS, else missing, failed or stale."""
    key, fields = target(root, base)
    rec = read(key)
    again = f"Run the reviewer on this branch; on a pass it records with:\n  {review_command(root, base)}"
    if rec and rec.get("verdict") == "fail":
        return EXIT_BLOCKED, [f"verdict fail ({rec.get('by')}: {rec.get('note')}). Fix, then re-review.", again]
    if rec and rec.get("base") != fields["base"]:
        return EXIT_BLOCKED, [f"verdict stale: recorded on base {rec.get('base', '?')[:SHORT_SHA]}, the merge base "
                              f"is now {fields['base'][:SHORT_SHA]}. Re-review on the current base.", again]
    if rec and rec.get("diff_sha256") == fields["diff_sha256"]:
        return EXIT_OK, [f"verdict pass ({rec.get('by')})"]
    earlier = last_review(identity(root))
    if earlier:
        return EXIT_BLOCKED, [f"verdict stale: the last review covered {earlier.get('head', '?')[:SHORT_SHA]}, "
                              f"HEAD is now {fields['head'][:SHORT_SHA]}. Any content change voids a verdict.", again]
    return EXIT_BLOCKED, ["no review verdict exists for this exact diff.", again]


def qa_check(root, base):
    """(exit code, lines) for HEAD: current QA evidence (pass or not-runnable), else missing, failed or stale."""
    key, fields = target(root, base)
    rec = read(key, QA_DIR)
    script = pathlib.Path(__file__).resolve().as_posix()
    again = (f"Run the qa agent on this exact HEAD, after the review; it records with:\n  python {script} qa "
             f'--result pass --by qa --note "<one line>" --evidence <transcript> --repo "{pathlib.Path(root).resolve().as_posix()}"')
    if rec and rec.get("result") == "fail":
        return EXIT_BLOCKED, [f"QA fail ({rec.get('by')}: {rec.get('note')}). Fix, then review and QA again.", again]
    if rec and rec.get("base") != fields["base"]:
        return EXIT_BLOCKED, [f"QA stale: recorded on base {rec.get('base', '?')[:SHORT_SHA]}, the merge base is now "
                              f"{fields['base'][:SHORT_SHA]}.", again]
    if rec and rec.get("diff_sha256") == fields["diff_sha256"]:
        return EXIT_OK, [f"QA {rec.get('result')} ({rec.get('by')}: {rec.get('note')})"]
    earlier = last_review(identity(root), QA_LOG)
    if earlier:
        return EXIT_BLOCKED, [f"QA stale: the last QA covered {earlier.get('head', '?')[:SHORT_SHA]}, HEAD is now "
                              f"{fields['head'][:SHORT_SHA]}.", again]
    return EXIT_BLOCKED, ["no QA evidence exists for this exact diff.", again]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("record", "qa", "check"):
        p = sub.add_parser(name)
        p.add_argument("--repo", default=".")
        p.add_argument("--base", default="origin/main")
        if name == "record":
            p.add_argument("--verdict", required=True, choices=VERDICT_CHOICES)
            p.add_argument("--by", required=True, choices=BY_CHOICES)
        if name == "qa":
            p.add_argument("--result", required=True, choices=QA_RESULTS)
            p.add_argument("--by", required=True, choices=QA_BY_CHOICES)
            p.add_argument("--evidence", help="transcript file of the QA run; required for pass and fail")
        if name != "check":
            p.add_argument("--note", required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "record":
            path = record(args.repo, args.base, args.verdict, args.by, args.note)
            print(f"recorded {args.verdict} by {args.by}: {path}")
            return EXIT_OK
        if args.cmd == "qa":
            path = record_qa(args.repo, args.base, args.result, args.by, args.note, args.evidence)
            print(f"recorded QA {args.result} by {args.by}: {path}")
            return EXIT_OK
        code, lines = check(args.repo, args.base)
    except VerdictError as exc:
        print(f"verdict: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
