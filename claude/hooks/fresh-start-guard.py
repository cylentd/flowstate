"""Compatibility adapter for the portable Flowstate hook."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared" / "skills"))

try:
    from flowstate.hooks.fresh_start_guard import *  # noqa: E402,F403
except Exception:  # not only ImportError: a broken hook module must not fail the prompt
    if __name__ == "__main__":
        print("flowstate hook fresh-start-guard is off: the flowstate skill did not import (partial install?)", file=sys.stderr)
        sys.exit(0)
    raise


if __name__ == "__main__":
    try:
        main()  # noqa: F405
    except Exception:
        pass
    sys.exit(0)
