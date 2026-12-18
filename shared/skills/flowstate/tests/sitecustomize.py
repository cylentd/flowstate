"""Arm the ledger guard at startup in sandboxed Python children only."""
import os
import sys
from pathlib import Path

from _ledger_write_guard import LedgerWriteGuard, PROTECTED_LEDGER_ENV


def report_to_parent(message):
    print(message, file=sys.stderr, flush=True)


protected_ledger = os.environ.get(PROTECTED_LEDGER_ENV)
if protected_ledger:
    sys.addaudithook(LedgerWriteGuard(Path(protected_ledger), report_to_parent))
