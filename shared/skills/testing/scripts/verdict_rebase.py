"""Rebase a checked-out one-commit branch; compare both patches before carrying its review."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys

import verdict

RE_REVIEW = 10  # testsched: blocked transition, so don't abort a possibly pre-existing rebase
REBASE_FAILED = 1  # testsched inspects conflicts and aborts the rebase it started
REBASE_STATE = ("rebase-merge", "rebase-apply")


def patch(root, base, head):
    """Raw patch bytes, including blob IDs, hunk offsets, whitespace and binary patches."""
    return verdict.git(root, "diff", verdict.DIFF_CONTEXT, verdict.NO_RENAMES, "--no-ext-diff", "--no-textconv",
                       "--no-color", "--no-relative", "--ignore-submodules=none", "--submodule=short",
                       "--binary", "--full-index", base, head, "--")


def parent(root, head):
    revision = verdict.git_text(root, "rev-list", "--parents", "-n", "1", "--end-of-options", head).split()
    if len(revision) != 2 or revision[0] != head:
        raise verdict.CarryRefused("expected a branch with one linear tip commit")
    return revision[1]


def review_needed(root, base, config):
    return verdict.binding_required(root, base, config) or (
        verdict.is_required(config) and verdict.changes_source(root, base, config))


def carry_after_rebase(root, base, head, old_base, reviewed, old_patch):
    if not old_patch or old_patch != patch(root, base, head):
        raise verdict.CarryRefused("patch bytes changed")
    source_key, source = verdict._review_target(root, old_base, reviewed)
    target_key, target = verdict._review_target(root, base, head)
    rec = verdict._carry_source(root, None, source_key, source, target_key, rebase=True)
    verdict._save(root, None, target_key, target, verdict="pass", by=rec["by"], note=rec["note"],
                  carried_from=reviewed, carried_from_base=old_base, carry_kind="rebase",
                  **({"panel": True} if rec.get("panel") else {}))
    print(f"carried source review from {reviewed} onto {base}")


def check_receipt(root, directory, key, rec, merge_base, diff):
    """Reconstruct the original direct review and its byte-for-byte link to this checkout."""
    head = verdict.git_text(root, "rev-parse", "HEAD")
    common_dir = verdict._common_dir(root)
    branch, checkout = verdict._branch(root), str(Path(root).resolve())
    if (rec.get("carry_kind") != "rebase" or rec.get("head") != head or rec.get("base") != merge_base
            or rec.get("git_common_dir") != common_dir or rec.get("branch") != branch
            or rec.get("repo") != checkout or rec.get("diff_sha256") != hashlib.sha256(diff).hexdigest()):
        raise verdict.CarryRefused("carried PASS does not match this checkout's branch, head, merge base and diff")
    source_head, source_base = (rec.get(field) for field in ("carried_from", "carried_from_base"))
    if not all(isinstance(ref, str) and ref for ref in (source_head, source_base)):
        raise verdict.CarryRefused("carried PASS is missing source review refs")
    if (source_head == head or source_base == merge_base or parent(root, head) != merge_base
            or parent(root, source_head) != source_base or patch(root, source_base, source_head) !=
            patch(root, merge_base, head)):
        raise verdict.CarryRefused("carried PASS does not match the source review refs and patch")
    source_key, source = verdict._review_target(root, source_base, source_head)
    carried_entry = {**rec, "key": key}
    anchor = None
    for entry in verdict._repo_reviews(directory, common_dir):
        if entry == carried_entry and anchor:
            verdict._check_review_history(root, directory, source_key, anchor)
            return
        if (entry.get("key") == source_key and entry.get("verdict") == "pass"
                and rec.get("by") in verdict.BY_CHOICES and entry.get("by") == rec.get("by")
                and entry.get("note") == rec.get("note")
                and entry.get("panel") == rec.get("panel") and entry.get("branch") == branch
                and entry.get("repo") == checkout
                and not any(field in entry for field in ("carried_from", "carried_from_base", "carry_kind"))
                and all(entry.get(field) == value for field, value in source.items())):
            anchor = {field: value for field, value in entry.items() if field != "key"}
    raise verdict.CarryRefused("no matching direct source PASS and carried receipt in review history")


def check(root, base, policy_base):
    config = verdict.base_config(root, policy_base)
    if review_needed(root, base, config):
        active = verdict._read(verdict.diff_key(root, base), None)
        if active and active.get("verdict") == "pass" and active.get("base") != base:
            raise verdict.CarryRefused("stored review does not match this base")
    code, lines = verdict.gate_check(root, base, config, policy_base=policy_base)
    if code:
        raise verdict.CarryRefused("\n".join(lines))


def run(root, base_ref, branch, policy_base=None, *, check_only=False):
    if branch in ("HEAD", "main", "master") or verdict._branch(root) != branch:
        raise verdict.CarryRefused("rebase requires the assigned branch checked out")
    for name in REBASE_STATE:
        path = verdict.git_text(root, "rev-parse", "--path-format=absolute", "--git-path", name)
        if Path(path).exists():
            raise verdict.CarryRefused("rebase already in progress")
    base = verdict.git_text(root, "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}")
    policy_base = policy_base or base
    reviewed = verdict.git_text(root, "rev-parse", "HEAD")
    old_base = parent(root, reviewed)
    if old_base == base:
        check(root, base, policy_base)
        return 0
    if check_only:
        raise verdict.CarryRefused("final commit is not based on the checked parent")
    old_patch = patch(root, old_base, reviewed)
    command = ["git", "-C", root, "-c", "rerere.enabled=false", "rebase", "--merge",
               "--no-autosquash", "--no-autostash", "--no-update-refs", "--onto", base, old_base]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode:
        print((result.stdout + result.stderr).decode("utf-8", "replace"), file=sys.stderr)
        return REBASE_FAILED
    head = verdict.git_text(root, "rev-parse", "HEAD")
    if verdict._branch(root) != branch or head == base or parent(root, head) != base:
        raise verdict.CarryRefused("rebase did not produce one branch commit on the requested base")
    if review_needed(root, base, verdict.base_config(root, policy_base)):
        carry_after_rebase(root, base, head, old_base, reviewed, old_patch)
    check(root, base, policy_base)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--policy-base")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    try:
        return run(args.repo, args.base, args.branch, args.policy_base, check_only=args.check_only)
    except (verdict.VerdictError, OSError, ValueError) as exc:
        print(f"review carry refused: {exc}; re-review required", file=sys.stderr)
        return RE_REVIEW


if __name__ == "__main__":
    sys.exit(main())
