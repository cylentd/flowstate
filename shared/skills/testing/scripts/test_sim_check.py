"""One booted simulator per host: a second check is refused, and a check shuts down only its own."""
import json
import signal
import subprocess
from pathlib import Path

import pytest
import sim_check

SHARED = Path(__file__).resolve().parents[3]


class Simctl:
    """A fake `xcrun simctl` holding the host's device states."""

    def __init__(self, fail=None, **states):
        self.states, self.fail, self.calls = states, fail, []

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == self.fail:
            return 1, "simctl broke"
        if args[0] == "list":
            rows = [{"udid": udid, "name": udid, "state": state} for udid, state in self.states.items()]
            return 0, json.dumps({"devices": {"runtime": rows}})
        if args[0] in ("boot", "shutdown"):
            self.states[args[1]] = "Booted" if args[0] == "boot" else "Shutdown"
        return 0, ""


@pytest.fixture
def check(tmp_path):
    """check(simctl, run) wraps a command in a check of device `mine`, under one host lock."""
    def start(simctl, run=lambda command: 0):
        return sim_check.main(["--device", "mine", "--", "xcodebuild", "test"],
                              simctl=simctl, run=run, lock=tmp_path / "host" / "sim.lock")
    return start


def test_a_check_boots_runs_and_shuts_down_its_own_simulator(check):
    simctl, seen = Simctl(mine="Shutdown"), []
    code = check(simctl, lambda command: seen.append((command, simctl.states["mine"])) or 3)
    assert code == 3
    assert seen == [(["xcodebuild", "test"], "Booted")]
    assert simctl.states == {"mine": "Shutdown"}


@pytest.mark.parametrize("states", [{"mine": "Shutdown", "other": "Booted"}, {"mine": "Booted"},
                                    {"mine": "Shutdown", "other": "Booting"},
                                    {"mine": "Shutdown", "other": "Shutting Down"}],
                         ids=["another-device", "the-same-device", "still-booting", "still-shutting-down"])
def test_a_check_is_refused_while_any_simulator_is_up(check, states, capsys):
    simctl, ran = Simctl(**dict(states)), []
    assert check(simctl, ran.append) == sim_check.BUSY
    assert ran == [] and simctl.states == states
    assert [args[0] for args in simctl.calls] == ["list"]
    assert "already" in capsys.readouterr().err


def test_a_second_check_is_refused_before_the_first_has_booted(check):
    """Both would read an empty device list, so the host lock has to stop the second."""
    simctl, second = Simctl(mine="Shutdown"), []

    def while_first_holds_the_host(command):
        simctl.states["mine"] = "Shutdown"
        second.append(check(Simctl(mine="Shutdown")))
        return 0

    assert check(simctl, while_first_holds_the_host) == 0
    assert second == [sim_check.BUSY]


def test_the_host_is_free_again_after_a_check_ends(check):
    simctl = Simctl(mine="Shutdown")
    assert check(simctl) == 0
    assert check(simctl) == 0
    assert [args[0] for args in simctl.calls].count("boot") == 2


@pytest.mark.parametrize("step", ["list", "boot"])
def test_a_check_that_boots_nothing_runs_and_shuts_down_nothing(check, step):
    simctl, ran = Simctl(fail=step, mine="Shutdown"), []
    assert check(simctl, ran.append) == sim_check.FAILED
    assert ran == []
    assert "shutdown" not in [args[0] for args in simctl.calls]


def test_a_boot_that_never_finishes_is_shut_down(check):
    simctl, ran = Simctl(fail="bootstatus", mine="Shutdown"), []
    assert check(simctl, ran.append) == sim_check.FAILED
    assert ran == [] and simctl.states == {"mine": "Shutdown"}


@pytest.mark.parametrize("end", [KeyboardInterrupt(), OSError("no such command")],
                         ids=["interrupted", "command-missing"])
def test_a_check_that_raises_still_shuts_down_its_simulator(check, end):
    simctl = Simctl(mine="Shutdown")

    seen = []

    def broken(command):
        seen.append(simctl.states["mine"])
        raise end

    with pytest.raises(type(end)):
        check(simctl, broken)
    assert seen == ["Booted"]
    assert simctl.states == {"mine": "Shutdown"}


def test_a_terminated_check_still_shuts_down_its_simulator(check):
    simctl, before = Simctl(mine="Shutdown"), signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        check(simctl, lambda command: signal.raise_signal(signal.SIGTERM))
    assert simctl.states == {"mine": "Shutdown"}
    assert signal.getsignal(signal.SIGTERM) == before


def test_a_second_signal_does_not_stop_the_shutdown(check):
    simctl = Simctl(mine="Shutdown")

    def signalled_during_shutdown(*args):
        if args[0] == "shutdown":
            signal.raise_signal(signal.SIGTERM)
        return simctl(*args)

    assert check(signalled_during_shutdown) == 0
    assert simctl.states == {"mine": "Shutdown"}


def test_a_boot_that_times_out_is_shut_down(check):
    """The device may be booting still, so it is this check's to shut down."""
    simctl = Simctl(mine="Shutdown")

    def slow_boot(*args):
        if args[0] == "boot":
            simctl(*args)
            return sim_check.TIMED_OUT, "timed out"
        return simctl(*args)

    assert check(slow_boot) == sim_check.FAILED
    assert simctl.states == {"mine": "Shutdown"}


def test_a_simctl_call_that_runs_out_of_time_says_so(monkeypatch):
    def hang(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(sim_check.subprocess, "run", hang)

    code, _ = sim_check.xcrun_simctl("boot", "mine")

    assert code == sim_check.TIMED_OUT


@pytest.mark.parametrize("argv",[[], ["--device", "mine"], ["--device", "mine", "--"], ["--", "xcodebuild"]])
def test_a_call_without_a_device_and_a_command_touches_no_simulator(argv, tmp_path):
    simctl = Simctl()
    assert sim_check.main(argv, simctl=simctl, lock=tmp_path / "sim.lock") == 2
    assert simctl.calls == []


@pytest.mark.parametrize("doc", ["instructions.md", "skills/flowstate/adapters/t3-workers.md"])
def test_the_rules_and_worker_briefs_require_the_check(doc):
    assert "sim_check.py" in (SHARED / doc).read_text(encoding="utf-8")
