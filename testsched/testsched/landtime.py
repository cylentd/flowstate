"""Land time (SPEC 12): what a land spent on checks and tests, against the target. Queue wait and build
are left out. It reports and never refuses: a slow machine must not stop a fix, and a land gate on time
would push agents to cut tests. `batch` times the steps; `tests/land_times.jsonl` keeps one line per land
that landed, so a third slow land in a row can add one TODO item."""
import contextlib
import datetime as dt
import json
import os
import pathlib
import re
import threading
import time

from loadgate import state

TARGET_S = 60        # strategy.md section 4: about 60 s of test-and-check wall time per land
STREAK = 3           # one slow land can be a busy machine; three in a row is the suite
SLOWEST_SHOWN = 5
TODO_FILE = "TODO.md"
TODO_HEADING = "## Land time"
TODO_ITEM = "- Refactor slow tests:"
FALLBACK_WARNING_PREFIX = "WARNING: full-suite fallback"
_DURATION = re.compile(r"^\s*(\d+\.\d+)s (call|setup|teardown)\s+(.+?)\s*$", re.M)
_FALLBACK_LINE = re.compile(
    r"^WARNING: full-suite fallback \(([^)]+)\): paths=\[([^\]]*)\](?: \| (.*))?$"
)


def format_fallback(reason, paths=(), detail=""):
    """Format a prominent full-suite fallback warning line."""
    listed = ", ".join(paths) if paths else "<none>"
    suffix = f" | {detail}" if detail else ""
    return f"{FALLBACK_WARNING_PREFIX} ({reason}): paths=[{listed}]{suffix}"


def parse_fallbacks(output, source):
    """Extract structured fallback records from command output."""
    found = []
    for raw in (output or "").splitlines():
        match = _FALLBACK_LINE.match(raw.strip())
        if not match:
            continue
        reason, raw_paths, detail = match.groups()
        paths = [p.strip() for p in raw_paths.split(",") if p.strip() and p.strip() != "<none>"]
        entry = {"source": source, "reason": reason.strip(), "paths": paths}
        if detail:
            entry["detail"] = detail.strip()
        found.append(entry)
    return found


def log_path():
    return state.home() / "tests" / "land_times.jsonl"


def label(argv):
    """A command's short name: the first argument after the program that is not a flag, else the program."""
    target = next((a for a in argv[1:] if not a.startswith("-") and a != "run"), argv[0])
    return os.path.basename(target)


def slowest_tests(output, limit=SLOWEST_SHOWN):
    """[(seconds, "phase id")] from pytest's `--durations` section, slowest first."""
    found = [(float(s), f"{phase} {name}") for s, phase, name in _DURATION.findall(output or "")]
    return sorted(found, key=lambda item: -item[0])[:limit]


class Timing:
    """One land's seconds: `checks_s` is the total branch-check time, `tests_s` every test run added up
    (a bisect, a restack and a serial rerun are all time the land spent), `steps` each check's slowest run
    by name, `slowest` the tests pytest named, `no_tests` a batch that had no test step."""

    def __init__(self):
        self.checks_s, self.tests_s, self.steps, self.slowest = 0.0, 0.0, {}, []
        self.no_tests = False
        self.fallbacks = []
        self._lock = threading.Lock()      # branch checks report from parallel threads

    def record_fallback(self, entry):
        with self._lock:
            if entry in self.fallbacks:
                return False
            self.fallbacks.append(entry)
            return True

    @property
    def total(self):
        return self.checks_s + self.tests_s

    def step(self, argv, seconds):
        name = label(argv)
        with self._lock:
            self.steps[name] = max(seconds, self.steps.get(name, 0.0))

    def tested(self, seconds, output):
        self.tests_s += seconds
        best = {name: s for s, name in sorted([*self.slowest, *slowest_tests(output)])}
        self.slowest = sorted(((s, name) for name, s in best.items()), key=lambda item: -item[0])[:SLOWEST_SHOWN]

    def lines(self):
        """The report: one line, plus where the time went when the land is over target."""
        head = (f"land time: {self.total:.0f} s (checks {self.checks_s:.0f} s, tests {self.tests_s:.0f} s), "
                f"target {TARGET_S} s")
        if self.total <= TARGET_S:
            return [head]
        lines = [head, "land time: over target, the tests probably need refactoring"]
        if self.steps:
            ranked = sorted(self.steps.items(), key=lambda item: -item[1])
            lines.append("  checks: " + ", ".join(f"{name} {s:.0f} s" for name, s in ranked))
        if self.slowest:
            lines.append("  slowest tests: " + ", ".join(f"{s:.1f} s {name}" for s, name in self.slowest))
        return lines


def _key(repo):
    return os.path.normcase(os.path.abspath(str(repo)))


def record(repo, branches, timing):
    """Append one line for a land. A log failure must never fail a land."""
    line = {"ts": time.time(), "repo": _key(repo), "branches": list(branches), "total_s": round(timing.total, 1),
            "checks_s": round(timing.checks_s, 1), "tests_s": round(timing.tests_s, 1), "steps": timing.steps,
            "slowest": timing.slowest, **({"no_tests": True} if timing.no_tests else {}),
            **({"fallbacks": list(timing.fallbacks)} if timing.fallbacks else {})}
    with contextlib.suppress(OSError):
        log_path().parent.mkdir(parents=True, exist_ok=True)
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")


def _earlier_totals(repo):
    """This repo's land totals, oldest first. A damaged line is skipped: the log must never fail a land. So is a
    land with no test step: a docs land says nothing about test time and must not reset a streak."""
    try:
        text = log_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    totals = []
    for raw in text.splitlines():
        with contextlib.suppress(ValueError):
            row = json.loads(raw)
            if isinstance(row, dict) and row.get("repo") == _key(repo) and isinstance(row.get("total_s"), (int, float)) \
                    and not row.get("no_tests"):
                totals.append(row["total_s"])
    return totals


def over_streak(repo, total):
    """This land's `total` and the `STREAK - 1` before it when all are over target, else []."""
    recent = [*_earlier_totals(repo)[1 - STREAK:], total]
    return recent if len(recent) == STREAK and min(recent) > TARGET_S else []


def add_todo(worktree, totals, today=None):
    """Add the refactor item to the worktree's TODO.md. False when one is open or the file cannot be written."""
    path = pathlib.Path(worktree) / TODO_FILE
    try:
        text = path.read_bytes().decode("utf-8") if path.exists() else "# TODO\n"
        if TODO_ITEM in text:
            return False
        seconds = ", ".join(f"{t:.0f}" for t in totals)
        item = (f"{TODO_ITEM} the last {len(totals)} lands took {seconds} s against the {TARGET_S} s target "
                f"({today or dt.date.today().isoformat()}).")
        nl = "\r\n" if "\r\n" in text else "\n"
        if TODO_HEADING in text:      # the section outlives its last item
            text = text.replace(TODO_HEADING, f"{TODO_HEADING}{nl}{nl}{item}", 1)
        else:
            text = f"{text.rstrip()}{nl}{nl}{TODO_HEADING}{nl}{nl}{item}{nl}"
        path.write_bytes(text.encode("utf-8"))
    except (OSError, UnicodeDecodeError):
        return False
    return True
