"""Audit Python file mutations against the ledger outside a test sandbox."""
import os
from pathlib import Path

PROTECTED_LEDGER_ENV = "FLOWSTATE_TEST_PROTECTED_LEDGER"
WRITE_DENIED = "a test wrote the real ledger:"
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


class LedgerWriteBlocked(OSError):
    """A guard rejection, not a retryable sharing violation."""


class LedgerWriteGuard:
    def __init__(self, ledger_path, report=None):
        self.ledger_path = ledger_path
        self.report = report

    def __call__(self, event, args):
        if self.ledger_path is None:
            return
        match event, args:
            case "open", (path, _, flags) if flags & WRITE_FLAGS:
                paths = (path,)
            case "os.rename", (source, destination, *_):
                paths = (source, destination)
            case "_winapi.CopyFile2" | "shutil.copyfile" | "os.link" | "os.symlink", (_, destination, *_):
                paths = (destination,)
            case "os.remove" | "os.truncate", (path, *_):
                paths = (path,)
            case _:
                return
        for path in paths:
            if isinstance(path, (str, bytes, os.PathLike)) and Path(os.fsdecode(path)).resolve() == self.ledger_path:
                message = f"{WRITE_DENIED} {self.ledger_path}"
                if self.report is not None:
                    self.report(message)
                raise LedgerWriteBlocked(message)
