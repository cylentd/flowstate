"""Shared builders for the `daily-retro` tests."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from flowstate_core.conductor_registry import ROOT_MARK

NOW = datetime.now(timezone.utc).replace(microsecond=0)
REPO = "demo-app"
CLI = Path(__file__).resolve().parents[1] / "scripts" / "flowstate.py"


@pytest.fixture(autouse=True)
def isolate_land_home(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LAND_HOME", str(tmp_path / "isolated-land"))


def _iso(delta: timedelta) -> str:
    return (NOW + delta).isoformat().replace("+00:00", "Z")


def _base_ledger() -> dict:
    return {
        "coordinators": {"t3:orch-1": {"session": "t3:orch-1", "seen": _iso(timedelta(minutes=-5)),
                                       "registered": _iso(timedelta(days=-2)), "root": ROOT_MARK}},
        "conductors": {
            REPO: {"session": "t3:lead-1", "seen": _iso(timedelta(minutes=-5)),
                   "predecessor": "t3:orch-1", "last_activity": _iso(timedelta(minutes=-45))},
        },
        "coordinator_bindings": {REPO: "t3:orch-1"},
        "items": [],
        "attempts": {},
        "lead_rotations": {},
        "coordinator_rotations": {},
        "settled": {},
        "incidents": {},
    }


def _pr_node(number: int, merged_delta: timedelta, conclusions: list[str] | None, *,
             updated_delta: timedelta | None = None) -> dict:
    rollup = None
    if conclusions is not None:
        rollup = {"state": "FAILURE" if any(c in ("FAILURE", "TIMED_OUT") for c in conclusions) else "SUCCESS",
                  "contexts": {"nodes": [{"__typename": "CheckRun", "name": f"ci-{i}", "conclusion": c}
                                         for i, c in enumerate(conclusions)]}}
    return {"number": number, "mergedAt": _iso(merged_delta),
            "updatedAt": _iso(merged_delta if updated_delta is None else updated_delta),
            "headRefName": f"t3/pr-{number}",
            "commits": {"nodes": [{"commit": {"oid": f"sha{number}", "statusCheckRollup": rollup}}]}}


def _page(nodes: list, *, next_cursor: str | None = None) -> dict:
    return {"data": {"repository": {"name": REPO, "pullRequests": {
        "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor}, "nodes": nodes}}}}


def _replay(*pages: dict):
    """A GraphQL runner that answers each call with the next page and records the commands."""
    queue = iter(pages)

    def run(cmd):
        run.calls.append(cmd)
        return json.dumps(next(queue))

    run.calls = []
    return run


def _write_wake_log(path: Path, entries: list[tuple[timedelta, dict]], *, extra_lines: list[str] = (),
                    since: timedelta = timedelta(days=-8),
                    silent: tuple[timedelta, timedelta] = (timedelta(0), timedelta(0))) -> Path:
    """A detector log with a run every 20 minutes from `since`, except strictly inside `silent`."""
    every = timedelta(minutes=20)
    runs = (since + every * index for index in range(-since // every))
    lines = [f"{_iso(run)} run: observations=0 new=0" for run in runs if not silent[0] < run < silent[1]]
    lines.extend(f"{_iso(delta)} ledger-observation (not a confirmed missed delivery): {json.dumps(row, sort_keys=True)}"
                 for delta, row in entries)
    lines.extend(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _write_verdict(directory: Path, name: str, delta: timedelta, verdict: str, categories: list[str], *,
                   repo: str = REPO, note: str | None = None) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    record = {"time": _iso(delta), "verdict": verdict, "by": "reviewer", "repo": repo,
              "categories": categories, "note": note or f"finding {name}"}
    (directory / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")
