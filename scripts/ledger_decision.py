"""Compatibility import for the skill-local ledger_decision module."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / "skills" / "flowstate" / "scripts"))
from flowstate_core import ledger_decision as _implementation  # noqa: E402
# By-path loads star-export names; patching that shim does not patch the implementation.
from flowstate_core.ledger_decision import *  # noqa: E402,F403

if __name__ in sys.modules:
    sys.modules[__name__] = _implementation
