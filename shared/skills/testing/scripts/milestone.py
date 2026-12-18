#!/usr/bin/env python3
"""One explicit milestone: every required lane, then one bounded mutation sample since the last milestone.

    milestone.py [--repo PATH] run [--base REF]
    milestone.py [--repo PATH] status

Config, `.testing.json`:

    "milestone": {"lanes": ["full", "real-data"], "reuse": {...}, "mutate_hard_s": 900,
                  "mutate_skip": "<why this repo has none>", "mutate_argv": ["<another mutation tool>"]}

The first milestone needs --base; later ones start from the newest marker that is an ancestor of HEAD. A marker
is the local ref `refs/milestones/<stamp>`, written only when every required step completed. A budget that ran
out, a red baseline, a missing tool and a hard-cap kill are incomplete evidence, never a pass. The hard cap ends
the whole process family, and a file the mutator still held comes back from its lock.

Reuse: `reuse` declares the fingerprint parts (lanes.py). A land gate that asks for mutation on identical inputs
gets the milestone's result, as long as the milestone's base is an ancestor of the land's, so its scope is at
least as wide. Exit 0 complete, 1 a check failed, 2 incomplete or a usage error.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import deadline  # noqa: E402
import land_gate as gate  # noqa: E402
import lanes  # noqa: E402
import mutate  # noqa: E402
import receipts  # noqa: E402

REF_PREFIX = "refs/milestones/"
MUTATE_BUDGET_S = 600  # mutate.py's own default budget_s, used when `.testing.json` sets none
HARD_MARGIN_S = 120  # time past the budget for the last mutant's tests to finish before the kill
EXIT_FAILED = 1
EXIT_ERROR = 2
EXIT_OF = {"passed": 0, "failed": EXIT_FAILED, "incomplete": EXIT_ERROR}


class MilestoneError(Exception):
    """A usage problem: no base, or a ref git does not know."""


def _git(root, *args):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout.strip()


def _markers(root):
    """Marker refs, newest first: (ref, commit)."""
    _, out = _git(root, "for-each-ref", "--format=%(refname) %(objectname)", REF_PREFIX)
    rows = [line.split() for line in out.splitlines()]
    return sorted(((r, c) for r, c in rows), reverse=True)


def _is_ancestor(root, older, newer):
    return _git(root, "merge-base", "--is-ancestor", older, newer)[0] == 0


def _latest_marker(root):
    return next(((r, c) for r, c in _markers(root) if _is_ancestor(root, c, "HEAD")), (None, None))


def latest(root):
    """The newest successful milestone's commit that HEAD contains, or None."""
    return _latest_marker(root)[1]


def ref_for(root):
    """The ref of that milestone."""
    return _latest_marker(root)[0]


def _resolve_base(root, base):
    if base:
        code, sha = _git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
        if code != 0:
            raise MilestoneError(f"unknown base ref '{base}'")
        return sha
    found = latest(root)
    if found is None:
        raise MilestoneError("first milestone needs --base: no earlier milestone is an ancestor of HEAD")
    return found


def _fingerprint(root, block):
    return lanes.fingerprint(root, {"argv": ["mutate"], "reuse": block.get("reuse")})


def _reusable(root, block, base):
    """A passed mutation receipt on identical inputs whose scope covers `base`, or None."""
    fp = _fingerprint(root, block)
    if fp is None:
        return None
    found = [r for r in receipts.read_all(root)[0] if r.get("kind") == "mutation" and r.get("status") == "passed"
             and r.get("fingerprint") == fp and _is_ancestor(root, r["base"], base)]
    return found[-1] if found else None


def _hard_cap(config):
    block = config.get("milestone", {})
    return block.get("mutate_hard_s",
                     config.get("mutate", {}).get("budget_s", MUTATE_BUDGET_S) + HARD_MARGIN_S)


def _recover(root):
    """Put back any file a killed mutator still held; a line saying what happened, or None."""
    lock = mutate.lock_path(str(root))
    return mutate._held_by_another(lock, root) if pathlib.Path(lock).exists() else None


def _report(text):
    """The mutator's JSON summary from its output, or None."""
    start = text.find("{")
    try:
        return json.JSONDecoder().raw_decode(text[start:])[0] if start >= 0 else None
    except ValueError:
        return None


def _status_of(done, summary):
    """(status, reason) of a finished mutation run."""
    if done.timed_out:
        return "incomplete", f"hard cap reached after {done.seconds:.0f} s"
    if done.missing:
        return "incomplete", f"missing tool: {done.output}"
    if summary is None:
        return "incomplete", "no mutation report"
    if summary.get("budget_hit"):
        return "incomplete", "mutation budget ran out, so the score is partial"
    if done.code == 0:
        return "passed", None
    return ("failed", "below the floor") if done.code == 1 else ("incomplete", "red baseline or tool error")


def _survivors(summary):
    return [{"path": f["path"], "line": s["line"], "op": s["op"]}
            for f in summary.get("files", []) for s in f.get("survived", [])]


def run_mutation(root, base, config):
    """One bounded mutation run, or a reused one; (status, reason) in a dict, always with a receipt."""
    block = config.get("milestone", {})
    found = _reusable(root, block, base)
    if found:
        return {"status": "cached", "reason": None, "cached_from": found["run_id"]}
    script = str(pathlib.Path(HERE) / "mutate.py")
    argv = block.get("mutate_argv") or [sys.executable, script, "--repo", str(root), "--base", base, "--gate", "--json"]
    done = deadline.run_bounded(argv, _hard_cap(config), cwd=str(root),
                                grace_s=block.get("mutate_grace_s", deadline.GRACE_S))
    recovered = _recover(root) if done.timed_out else None
    summary = _report(done.output)
    status, reason = _status_of(done, summary)
    summary = summary or {}
    if config.get("mutate", {}).get("c6") and status == "passed" and summary.get("score") is not None:
        if summary["score"] < mutate.config_from(config)["mutate"]["floor"]:
            status, reason = "failed", "below the floor"
    run_id = receipts.write(root, {"kind": "mutation", "status": status, "reason": reason, "recovered": recovered,
                          "base": _git(root, "rev-parse", base)[1], "head": receipts.head(root),
                          "fingerprint": _fingerprint(root, block), "seconds": done.seconds, "exit": done.code,
                          "eligible": summary.get("generated"), "sampled": summary.get("sampled"),
                          "run": summary.get("run"), "seed": summary.get("seed"), "killed": summary.get("killed"),
                          "mutants": summary.get("mutants"), "score": summary.get("score"),
                          "floor": summary.get("floor"), "survivors": _survivors(summary)})
    return {"status": status, "reason": reason, "run_id": run_id}


def _base_floor(root, base):
    """The floor `base` already holds, so a branch that lowered it cannot be raised from the lowered value.
    The default floor when the base has no mutate block (or no config); ValueError when the base config is unreadable."""
    code, text = _git(root, "show", f"{base}:.testing.json")
    return mutate.config_from(json.loads(text) if code == 0 else {})["mutate"]["floor"]


def floor_check(root, base, config):
    """The land gate's `floor` check: the branch's committed `mutate.floor` never sits below the base's.
    A hand edit cannot lower it; only git land raises it. (0, lines) passes, 1 fails, 2 is an unreadable config."""
    code, text = _git(root, "show", "HEAD:.testing.json")
    try:
        held = mutate.config_from(json.loads(text) if code == 0 else {})["mutate"]["floor"]
    except ValueError as exc:
        return EXIT_ERROR, [f"cannot read .testing.json at HEAD: {exc}"]
    try:
        base_floor = _base_floor(root, base)
    except ValueError as exc:  # fail closed: a broken base cannot prove the floor held
        return EXIT_ERROR, [f"cannot read .testing.json at {base}: {exc}"]
    if held < base_floor:
        return EXIT_FAILED, [f"mutate.floor lowered: {base_floor:g} -> {held:g}; the floor only goes up (git land raises it)"]
    return 0, ["mutate.floor not lowered"]


def floor_proposal(root, base):
    """Read-only proposal from passing milestone evidence; git land owns the write."""
    try:
        config = gate.read_json(root)
        if not config.get("mutate", {}).get("c6"):
            return "", None
        held = mutate.config_from(config)["mutate"]["floor"]
    except ValueError as exc:  # the branch's own .testing.json is malformed: one line, not a traceback
        raise MilestoneError(str(exc)) from exc
    if _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")[0] != 0:
        raise MilestoneError(f"unknown base ref '{base}'")
    try:
        base_floor = _base_floor(root, base)
    except ValueError as exc:
        raise MilestoneError(f"cannot read .testing.json at {base}: {exc}") from exc
    floor = max(held, base_floor)
    records = receipts.read_all(root)[0]
    approved = {step.get("run_id") or step.get("cached_from") for row in records
                if row.get("kind") == "milestone" and row.get("status") == "passed"
                for step in [row.get("mutation", {})]}
    key = _fingerprint(root, config.get("milestone", {}))
    scores = [row["score"] for row in records if key and row.get("kind") == "mutation"
              and row.get("status") == "passed" and row.get("fingerprint") == key
              and row.get("run_id") in approved and _is_ancestor(root, row["base"], base)
              and row.get("score") is not None]
    if not scores:
        return "floor unchanged: no matching milestone score", None
    score = max(scores)
    if score <= floor:  # the floor is never lowered
        return "floor unchanged: matching milestone score is not above the floor", None
    block = config["mutate"]
    block["floor"] = score
    if "target" in block:
        block["target"] = max(score, block["target"])
    return f"floor raised: {floor:g} -> {score:g}", config


def mutate_gate_check(root, base, config):
    """The land gate's `mutate` check. A repo with no milestone block keeps mutate.py's own check unchanged."""
    if "milestone" not in config:
        return mutate.gate_check(root, base, config)
    found = run_mutation(root, base, config)
    if found["status"] == "cached":
        return 0, [f"reused mutation run {found['cached_from']}: identical inputs, nothing ran"]
    return EXIT_OF.get(found["status"], EXIT_ERROR), [f"mutation {found['status']}: {found['reason'] or 'scored'}"]


def _overall(steps):
    statuses = [s["status"] for s in steps]
    if "failed" in statuses:
        return "failed"
    return "incomplete" if "incomplete" in statuses or not statuses else "passed"


def _mutation_step(root, base, config, lane_steps):
    block = config.get("milestone", {})
    if block.get("mutate_skip"):
        return {"status": "skipped", "reason": block["mutate_skip"]}
    if not lane_steps or _overall(lane_steps) != "passed":
        return {"status": "incomplete", "reason": "not run: baseline lanes are not green"}
    return run_mutation(root, base, config)


def run(root, base=None):
    """Run the milestone; a dict with status, base, lanes and mutation. Marks success only when all completed."""
    root = str(root)
    config = gate.read_json(root)
    base_sha = _resolve_base(root, base)
    names = config.get("milestone", {}).get("lanes", [])
    results = [lanes.run_lane(root, n, trigger="milestone") for n in names]
    steps = [{"name": n, "status": "passed" if r["status"] == "cached" else r["status"], "reason": r.get("reason")}
             for n, r in zip(names, results)]
    mutation = _mutation_step(root, base_sha, config, steps)
    counted = {**mutation, "status": "passed" if mutation["status"] in ("cached", "skipped") else mutation["status"]}
    status = _overall([*steps, counted]) if steps else "incomplete"
    marker = None
    if status == "passed":
        marker = REF_PREFIX + re.sub(r"\W", "", receipts.now())
        _git(root, "update-ref", marker, "HEAD")
    receipts.write(root, {"kind": "milestone", "status": status, "base": base_sha, "head": receipts.head(root),
                          "tree": receipts.tree_identity(root), "lanes": steps, "mutation": mutation, "marker": marker})
    return {"status": status, "base": base_sha, "lanes": steps, "mutation": mutation}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run an explicit milestone.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("run").add_argument("--base", help="commit the milestone's scope starts from")
    sub.add_parser("floor-proposal", help="read-only land input").add_argument("--base", required=True)
    sub.add_parser("status")
    a = ap.parse_args(argv)
    if a.command == "status":
        print(f"last milestone: {latest(a.repo) or 'none'}")
        return 0
    try:
        if a.command == "floor-proposal":
            message, config = floor_proposal(a.repo, a.base)
            if message:
                print(message, file=sys.stderr)
            if config is not None:
                print(json.dumps(config, indent=2))
            return 0
        result = run(a.repo, a.base)
    except MilestoneError as exc:
        print(f"milestone: {exc}", file=sys.stderr)
        return EXIT_ERROR
    for step in (*result["lanes"], {"name": "mutation", **result["mutation"]}):
        print(f"{step['name']}: {step['status']}" + (f" ({step['reason']})" if step.get("reason") else ""))
    print(f"milestone: {result['status']}")
    return EXIT_OF[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
