"""loadgate: one budget for heavy work on this PC. See testsched/SPEC.md.

The SPEC 5 Python API: claim, run, status, fits, report.table, plus Claim and enabled (the one off switch).
Modules: state, procs, capacity, live, ledger, classes, admit, run, report.
"""
import sys
import types

from . import report, state
from . import run as _run_module
from .admit import Claim, claim, fits, status
from .state import enabled


class _CallableModule(types.ModuleType):
    """`loadgate.run(cls, argv, **req)` is the SPEC 5 call, while `from loadgate import run` keeps giving the
    module (lg.py and the tests call `run.run`). A function bound here would shadow the module for them."""

    def __call__(self, cls, argv, **kw):
        return self.run(cls, argv, **kw)


_run_module.__class__ = _CallableModule
run = sys.modules[__name__ + ".run"]

__all__ = ["Claim", "claim", "enabled", "fits", "report", "run", "state", "status"]
