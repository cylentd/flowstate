"""Select the checkout across the agent-config to Flowstate rename."""

from __future__ import annotations  # The macOS system Python is 3.9.

import argparse
import json
import os
import sys
from pathlib import Path

from flowstate_platform.folder_links import inspect

OLD_RELATIVE = "Github/" + "agent-config"
NEW_RELATIVE = "Projects/" + "flowstate"


def _select(home: Path | None) -> tuple[Path, str]:
    override = os.environ.get("FLOWSTATE_HOME")
    if override:
        return Path(override), ""
    root = Path.home() if home is None else Path(home)
    old, new = root / OLD_RELATIVE, root / NEW_RELATIVE
    if not new.is_dir():
        return old, ""

    state = inspect(old)
    if state.kind == "directory":
        return old, f"warning: both {old} and {new} are real directories; using {old}"
    if state.kind == "other":
        return old, f"warning: {old} is occupied; using {old}"
    if state.target is not None and not state.points_to(new):
        return new, f"warning: {old} points to {state.target}; using {new}"
    return new, ""


def repo_home(home: Path | None = None) -> Path:
    path, warning = _select(home)
    if warning:
        print(warning, file=sys.stderr)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-home", type=Path)
    parser.add_argument("--json", action="store_true", help="Return the path and warning as JSON.")
    args = parser.parse_args()
    if args.json:
        path, warning = _select(args.user_home)
        print(json.dumps({"path": str(path), "warning": warning}))
    else:
        print(repo_home(args.user_home))


if __name__ == "__main__":
    main()
