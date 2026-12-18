"""Argument parsing and reports for the mutation check."""
import argparse

PERCENT_SCALE = 100  # A proportion of one represents 100 percent.

def score(killed, total):
    return None if not total else round(PERCENT_SCALE * killed / total, 1)


def summarize(reports, floor, target=None):
    """The run's totals. `pass` is score >= floor (or no score); `target` defaults to the floor's own."""
    target = floor if target is None else max(target, floor)
    killed, total = sum(r["killed"] for r in reports), sum(r["mutants"] for r in reports)
    s = score(killed, total)
    run = sum(r["mutants"] + r.get("invalid", 0) for r in reports)
    planned = sum(r["planned"] if r.get("budget_hit") else r["mutants"] + r.get("invalid", 0) for r in reports)
    return {"floor": floor, "target": target, "threshold": floor, "killed": killed, "mutants": total, "score": s,
            "pass": s is None or s >= floor, "files": reports,
            "usage": sum(len(r.get("usage", [])) for r in reports),
            "budget_hit": any(r.get("budget_hit") for r in reports), "run": run, "planned": planned}


def render(summary, *, c6=False):
    lines = []
    for r in summary["files"]:
        head = f"{r['path']}  [{r['status']}]"
        if r["tests"]:
            head += "  tests: " + " ".join(r["tests"])
        lines.append(head)
        for key in ("coverage_notice", "timeout_notice"):
            if r.get(key):
                lines.append(f"  {r[key]}")
        lines += [f"  | {t}" for t in r.get("baseline_tail", "").splitlines()]  # why a baseline was red
        if r["mutants"]:
            lines.append(f"  mutants {r['mutants']}  killed {r['killed']}  survived {len(r['survived'])}"
                         f"  score {score(r['killed'], r['mutants'])}%")
        if r.get("continuation_scored"):
            lines.append(f"  {r['continuation_scored']} mutants on literal continuation lines scored with the tests"
                         " of their statement's first line")
        lines += [f"{r['path']}:{s['line']}: {s['op'].upper()} {s['old']} -> {s['new']}" for s in r["survived"]]
        if c6:
            lines += render_tests(r)
        lines += [f"{r['path']}:{n}: NOMUTATE needs a reason after `nomutate:`; the line was mutated"
                  for n in r.get("usage", [])]
    if summary["score"] is None:
        lines.append("overall: no mutants" if summary["files"] else "overall: no changed source lines")
    else:
        lines.append(f"overall: {summary['killed']}/{summary['mutants']} killed = {summary['score']}% "
                     f"(floor {summary['floor']:g}%, target {summary['target']:g}%)")
        if summary["score"] < summary["target"]:
            lines.append(f"below target {summary['target']:g}%: kill the survivors above, or mark a line "
                         "`nomutate: <reason>` when its mutant is the same behaviour")
    if summary.get("seed") and summary["files"]:
        lines.append(f"sample: {summary['sampled']} of {summary['generated']} mutants, seed {summary['seed']}")
    if summary.get("budget_hit"):
        lines.append(f"(budget hit: {summary['run']} of {summary['planned']} mutants run)")
    return "\n".join(lines)


def render_tests(report):
    if not report["mutants"]:
        return []
    if not report.get("per_test"):
        return ["  per-test effectiveness unmeasured"]
    lines = []
    for test, result in report["per_test"].items():
        killed, total = result["killed"], result["mutants"]
        lines.append(f"  {test}: {killed}/{total} killed = {score(killed, total)}%")
        lines += [f"{report['path']}:{survivor['line']}: SURVIVES-MUTATION {test}: "
                  f"{survivor['op'].upper()} {survivor['old']} -> {survivor['new']}"
                  for survivor in result["survived"]]
    return lines


def judge(summary, gating, conflicts):
    """(exit code, notes for stderr): 0 ok or warned; 1 gate failed; 2 a file was edited under its mutant, or
    the gate met a red baseline."""
    if conflicts:
        return 2, []
    notes = []
    red = [r["path"] for r in summary["files"] if r["status"] == "baseline red"]
    if red:
        notes.append(f"mutate: baseline red for {', '.join(red)}: its tests fail before any mutation, so nothing "
                     "there was scored")
        if gating:
            return 2, notes
    if not summary["pass"]:
        notes.append(f"WARNING: mutation score {summary['score']}% is below the floor {summary['floor']:g}%: a test "
                     "the branch added or kept does not fail when the code it covers breaks")
    if gating and summary["usage"]:
        notes.append("mutate: a bare `nomutate:` needs a reason after the colon")
    if gating and summary["budget_hit"]:  # a run cut short proves nothing
        notes.append(f"mutate: the budget ran out after {summary['run']} of {summary['planned']} mutants, so the "
                     "score is partial; raise mutate.budget_s or narrow the diff")
    failed = not summary["pass"] or summary["usage"] or summary["budget_hit"]
    return (1 if gating and failed else 0), notes


def parser():
    ap = argparse.ArgumentParser(description="Mutate changed source and code selected by changed tests.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--base", default="origin/main", help="base ref (default: origin/main)")
    ap.add_argument("--files", nargs="+", help="mutate every line of these files instead of the diff scope")
    ap.add_argument("--gate", action="store_true", help="exit 1 below the floor")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--floor", type=float, help="percent killed below which it warns, or fails with --gate "
                                                "(config: mutate.floor, 75)")
    ap.add_argument("--threshold", type=float, help="the old name of --floor; --floor wins when both are given")
    ap.add_argument("--target", type=float, help="percent killed the repo aims for; a run below it says so "
                                                 "(config: mutate.target, 90)")
    ap.add_argument("--max-mutants", type=int, help="per file, sampled with a fixed seed (config: 30)")
    ap.add_argument("--max-total", type=int, help="in all: sampled evenly across the files, seeded by the HEAD "
                                                  "sha, so a commit always scores the same mutants (config: 60)")
    ap.add_argument("--budget", type=float, metavar="SECONDS",
                    help="a hang guard: start no new mutant after this many seconds and report the partial "
                         "score, which fails the gate (config: 600)")
    return ap
