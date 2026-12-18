#!/usr/bin/env python3
"""The test revamp window: Owner unfroze every repo's tests on 2026-10-30 so they can be rewritten or removed.

A branch joins with a commit trailer, `Test-Revamp: <scenario or reason>`. Its freeze and diff-assertions findings
still print, and they stop failing the land until UNTIL. A branch with no trailer stays fully protected, so ordinary
feature work cannot loosen a test while the window is open. A check error always stops the land.
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diff_assertions  # noqa: E402
import freeze  # noqa: E402
import land_gate as gate  # noqa: E402

UNTIL = datetime.date(2026, 11, 30)  # Owner's revamp; closes by itself, so a forgotten window cannot stay open
TRAILER = re.compile(r"\s*Test-Revamp:[ \t]*(\S.*)$", re.IGNORECASE)


def reason(root, base, today: datetime.date | None = None):
    """The branch's first `Test-Revamp:` reason while the window is open, else None."""
    today = today or datetime.date.today()
    if today > UNTIL:
        return None
    log = gate.git(root, "log", f"{base}..HEAD", "--format=%B").splitlines()
    return next((m.group(1).strip() for m in map(TRAILER.match, log) if m), None)


def _waived(code, lines, root, base):
    why = reason(root, base) if code == 1 else None
    return (0, [f"revamp until {UNTIL}: {why}", *lines]) if why else (code, lines)


def freeze_check(root, base, config):
    """land_gate interface: freeze, with the window applied."""
    return _waived(*freeze.gate_check(root, base, config), root, base)


def assertions_check(root, base, config):
    """land_gate interface: diff-assertions, with the window applied."""
    return _waived(*diff_assertions.gate_check(root, base, config), root, base)
