#!/usr/bin/env python3
"""Compare pytest process-tree CPU across two checkouts."""

import argparse
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from cpu_job import run


# Issue #276 test-file speed-cut policy.
DEFAULT_RUNS = 5
MIN_CPU_REDUCTION = 0.05
MAX_OUT_OF_ORDER_PAIRS = 1
MAX_WALL_RATIO = 1.25


def decide(base_cpu, cand_cpu, base_wall, cand_wall):
    """Return (accepted, reason) for nonempty samples from a completed A/B run."""
    base_cpu_median, cand_cpu_median = median(base_cpu), median(cand_cpu)
    if not base_cpu_median or cand_cpu_median > base_cpu_median * (1 - MIN_CPU_REDUCTION):
        return False, (
            f"CPU median {cand_cpu_median:.3f}s vs {base_cpu_median:.3f}s "
            f"did not show a {MIN_CPU_REDUCTION:.0%} cut"
        )

    out_of_order = sum(candidate >= base for candidate in cand_cpu for base in base_cpu)
    pair_count = len(base_cpu) * len(cand_cpu)
    ordering = f"{out_of_order} of {pair_count} CPU pairs out of order"
    if out_of_order > MAX_OUT_OF_ORDER_PAIRS:
        return False, f"{ordering} (maximum {MAX_OUT_OF_ORDER_PAIRS})"

    base_wall_median, cand_wall_median = median(base_wall), median(cand_wall)
    if cand_wall_median > base_wall_median * MAX_WALL_RATIO:
        return False, (
            f"wall median {cand_wall_median:.3f}s vs {base_wall_median:.3f}s "
            f"exceeds {MAX_WALL_RATIO:g}x"
        )

    return True, (
        f"CPU median {cand_cpu_median:.3f}s vs {base_cpu_median:.3f}s, "
        f"{ordering}, wall median {cand_wall_median:.3f}s vs {base_wall_median:.3f}s"
    )


def main(argv=None, *, runner=run):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--cand-dir", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, help="runs per checkout")
    parser.add_argument("--allow-short", action="store_true", help="suppress the short-run warning")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.runs < DEFAULT_RUNS and not args.allow_short:
        print(
            f"WARNING: The default {DEFAULT_RUNS ** 2}-pair ordering check cannot fail "
            f"with {args.runs} runs per checkout. The available pairs are still checked."
        )

    pytest_args = args.pytest_args
    if pytest_args[:1] == ["--"]:
        pytest_args = pytest_args[1:]
    base_cpu, cand_cpu, base_wall, cand_wall = [], [], [], []
    checkouts = (
        ("base", args.base_dir, base_cpu, base_wall),
        ("cand", args.cand_dir, cand_cpu, cand_wall),
    )
    for sample in range(1, args.runs + 1):
        for label, directory, cpu_samples, wall_samples in checkouts:
            with TemporaryDirectory(prefix="ab-time-") as basetemp:
                command = [
                    sys.executable, "-m", "pytest", *pytest_args,
                    "-p", "no:cacheprovider", "--basetemp", basetemp,
                ]
                cpu, wall, code, leaked = runner(command, cwd=directory)
            print(f"{label} {sample}: CPU {cpu:.6f}s, wall {wall:.6f}s", flush=True)
            if leaked:
                print(f"WARNING: {label} run {sample} terminated {leaked} leaked process(es)")
            if code:
                print(f"ab_time: REJECT {label} run {sample} exited {code}")
                return 2
            cpu_samples.append(cpu)
            wall_samples.append(wall)

    accepted, reason = decide(base_cpu, cand_cpu, base_wall, cand_wall)
    verdict = "ACCEPT" if accepted else "REJECT"
    print(
        f"ab_time: {verdict} {reason} | CPU min-max: "
        f"base {min(base_cpu):.3f}..{max(base_cpu):.3f}s, "
        f"cand {min(cand_cpu):.3f}..{max(cand_cpu):.3f}s"
    )
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
