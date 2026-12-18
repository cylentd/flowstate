"""The cost line of a test run (SPEC 8): what `lg.py run` writes for its child, written for the pytest
children of a ts.py run or a batch land, so `lg.py report` counts test runs and finds the knee.

The line is run.py's own (`_log`), same fields; `tests` is the count pytest printed, `timeouts` stays null.
Wall, CPU s and peak RSS come from run.py's Meter over this process's descendants, sampled in a thread. A
child that starts and exits between two samples is missed, so CPU s is a floor on very short runs."""
import contextlib
import os
import re
import threading
import time

from loadgate import capacity, run as lgrun, state

SAMPLE_S = 0.1
_COUNT = re.compile(r"(\d+) (?:passed|failed|errors?)\b")


def count_tests(text):
    """Tests pytest reported in `text` (passed + failed + errors); None when it printed no summary."""
    found = [int(n) for n in _COUNT.findall(text or "")]
    return sum(found) if found else None


class _Children(lgrun.Meter):
    """Meter over the descendants of a root, not the root: the runner's own memory is not the tests' cost."""

    def _tree(self):
        return super()._tree()[1:]


class Cost:
    """Context manager around a claimed test run. Set `.tests` (an int or None) and `.code` before exit."""

    def __init__(self, kind, claim, label, argv, lg=None):
        self.kind, self.claim, self.label, self.argv = kind, claim, label, list(argv)
        self.lg = lg or {}
        self.tests, self.code = None, None
        self._on = claim is not None and state.enabled()

    def __enter__(self):
        if self._on:
            self._t0, self._started = time.time(), time.monotonic()
            self._meter, self._stop = _Children(os.getpid()), threading.Event()
            self._thread = threading.Thread(target=self._sample, daemon=True)
            self._thread.start()
        return self

    def _sample(self):
        while not self._stop.wait(SAMPLE_S):
            self._meter.sample()

    def __exit__(self, *exc):
        if not self._on:
            return False
        self._stop.set()
        self._thread.join()
        self._meter.sample()
        with contextlib.suppress(Exception):    # a cost line must never fail a test run
            cap = self.lg.get("cap") or capacity.read()
            lgrun._log(self.kind, self.claim, self.label, self.argv, self._t0, self._started, self._meter, 0.0,
                       self.code if self.code is not None else (1 if exc[0] else 0), cap, self.lg.get("cfg"),
                       self.lg.get("today"), tests=self.tests)
        return False
