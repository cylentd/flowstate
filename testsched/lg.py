"""lg.py: the loadgate CLI (SPEC 5). claim, release, run, status, report.

Exit codes: 0 done / granted / fits, 75 busy (refused, timed out, or does not fit), 1 unknown id, 2 usage.
Reach: `python ~/.agents/testsched/lg.py ...`. Every command takes the same readers, so tests inject a fake
machine through `main(argv, readers=..., cap=..., today=...)`."""
import argparse
import atexit
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from loadgate import admit, ledger, live, report, state  # noqa: E402
from loadgate import run as lgrun  # noqa: E402

BUSY = 75
_CLASSES = ("land", "render", "dev", "browser", "study", "postland")


class _Deadline:
    """Wraps the readers so a wait never sleeps past its timeout (admit polls every 2 s)."""

    def __init__(self, readers, timeout):
        self._r, self._end = readers or live.Readers(), (None if timeout is None else time.time() + timeout + 0.05)

    def __getattr__(self, name):
        return getattr(self._r, name)

    def sleep(self, s):
        self._r.sleep(s if self._end is None else max(0.0, min(s, self._end - time.time())))


def _sizes(a):
    """The resource flags that were given."""
    got = {"cpu": a.cpu, "ram_gb": a.ram, "vram_gb": a.vram, "gpu": a.gpu}
    return {k: v for k, v in got.items() if v is not None}


def _parser():
    p = argparse.ArgumentParser(prog="lg.py", description="loadgate: one budget for heavy work")
    sub = p.add_subparsers(dest="cmd", required=True)

    def sizes(s):
        s.add_argument("--cpu", type=int)
        s.add_argument("--ram", type=float, help="GB")
        s.add_argument("--vram", type=float, help="GB")
        s.add_argument("--gpu", type=int)

    c = sub.add_parser("claim", help="claim resources, held by a pid")
    c.add_argument("--class", dest="cls", required=True, choices=_CLASSES)
    sizes(c)
    mode = c.add_mutually_exclusive_group()
    mode.add_argument("--wait", action="store_true")
    mode.add_argument("--try", dest="try_", action="store_true")
    c.add_argument("--timeout", type=float, help="seconds to wait")
    c.add_argument("--pid", type=int, help="hold the claim for this process (default: the caller)")
    c.add_argument("--label", default="")
    r = sub.add_parser("release", help="release a claim by id")
    r.add_argument("id")
    n = sub.add_parser("run", help="claim, run argv at the class priority, sample, release, log")
    n.add_argument("--class", dest="cls", required=True, choices=_CLASSES)
    sizes(n)
    n.add_argument("--timeout", type=float)
    n.add_argument("--label", default="")
    n.add_argument("argv", nargs=argparse.REMAINDER, help="-- command ...")
    s = sub.add_parser("status", help="budget, load, claims; --fits CLASS tests a request")
    s.add_argument("--json", action="store_true")
    s.add_argument("--fits", choices=_CLASSES)
    sizes(s)
    t = sub.add_parser("report", help="the knee table from runs.jsonl")
    t.add_argument("--since", default="7d")
    return p


def _claim(a, env):
    wait = True if a.wait else (False if a.try_ else None)
    readers = _Deadline(env["readers"], a.timeout if wait else None)
    pid = a.pid or os.getppid()
    c = admit.claim(a.cls, wait=wait, timeout=a.timeout, label=a.label, pid=pid, readers=readers, cap=env["cap"],
                    today=env["today"], **_sizes(a))
    if c is None:
        print(json.dumps({"id": None, "granted": None, "busy": True}))
        return BUSY
    with_exit = getattr(c, "release", None)
    if with_exit:
        atexit.unregister(with_exit)    # the claim outlives this process; its pid's death reaps it
    print(json.dumps({"id": c.id, "granted": c.granted}))
    return 0


def _release(a):
    with state.lock():
        found = any(c["id"] == a.id for c in ledger.claims())
        ledger.release_claim(a.id)
    if found:
        state.event("release", id=a.id)
    print(f"released {a.id}" if found else f"no claim {a.id}")
    return 0 if found else 1


def _status_text(st):
    f, live_, fits = st["free"], st["live"], st["fits"]
    lines = [f"budget cpu {st['budget']['cpu']}, ram {st['budget']['ram_gb']:.1f} GB, gpu slots {st['budget']['gpu_slots']}",
             f"free   cpu {f['cpu']}, ram {f['ram_gb']} GB, commit {f['commit_gb']} GB, vram {f['vram_gb']} GB, "
             f"gpu slot {f['gpu_slot']}",
             f"live   cpu busy {live_['cpu_busy']}, ram free {live_['ram_free_gb']} GB"]
    lines += [f"claim  {c['class']} pid {c['pid']} cpu {c['cpu']} ram {c['ram_gb']} GB "
              f"(charged {c['charged_gb']}, peak {c['measured_gb']})  {c['label']}" for c in st["claims"]]
    lines += [f"wait   {w['class']} {w['waited_s']} s  {w['label']}" for w in st["waiting"]]
    if fits:
        lines.append("fits: yes" if fits["ok"] else "fits: no, waiting on " + ", ".join(fits["waiting_on"]))
    return "\n".join(lines)


def _status(a, env):
    st = admit.status(a.fits, cap=env["cap"], readers=env["readers"], today=env["today"], **_sizes(a))
    print(json.dumps(st) if a.json else _status_text(st))
    return BUSY if st["fits"] and not st["fits"]["ok"] else 0


def _run(a, env):
    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
    if not argv:
        print("lg.py run: no command after --", file=sys.stderr)
        return 2
    return lgrun.run(a.cls, argv, readers=env["readers"], cap=env["cap"], today=env["today"], timeout=a.timeout,
                     label=a.label, **_sizes(a))


def main(argv=None, readers=None, cap=None, today=None):
    a = _parser().parse_args(argv)
    env = {"readers": readers, "cap": cap, "today": today}
    if a.cmd == "claim":
        return _claim(a, env)
    if a.cmd == "release":
        return _release(a)
    if a.cmd == "run":
        return _run(a, env)
    if a.cmd == "status":
        return _status(a, env)
    print(report.table(a.since))
    return 0


if __name__ == "__main__":
    sys.exit(main())
