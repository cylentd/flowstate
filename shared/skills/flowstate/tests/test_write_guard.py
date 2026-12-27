"""A delegated worker must not write the real ledger: refuse its mutating commands unless FLOWSTATE_DIR is set."""
import io
import sys
from datetime import timedelta

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import write_guard  # noqa: E402

WORKER = {"T3CODE_THREAD_ID": "thread:delegated-task:abc"}
LEAD = {"T3CODE_THREAD_ID": "thread:top-level-lead"}
BEFORE = write_guard.ENFORCE_FROM - timedelta(days=1)
FROM_DATE = write_guard.ENFORCE_FROM


def test_worker_write_is_refused_and_names_the_fix():
    message = write_guard.refusal("set", WORKER)
    assert "Set FLOWSTATE_DIR to a temporary folder first" in message


@pytest.mark.parametrize("command", sorted(write_guard.WORKER_ALLOWED_COMMANDS))
def test_worker_read_is_allowed(command):
    assert write_guard.refusal(command, WORKER) is None


@pytest.mark.parametrize("override", ["FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR"])
def test_worker_with_store_override_is_allowed(override):
    assert write_guard.refusal("set", {**WORKER, override: "/tmp/ledger"}) is None


@pytest.mark.parametrize("command", sorted(write_guard.PRIVILEGED_COMMANDS))
def test_worker_with_store_override_is_still_refused_a_privileged_command(command):
    assert write_guard.guard(command, {**WORKER, "FLOWSTATE_DIR": "/tmp/ledger"}, BEFORE, io.StringIO()) == \
        write_guard.EXIT_REFUSED


@pytest.mark.parametrize("env", [LEAD, {}])
def test_non_worker_write_is_allowed(env):
    assert write_guard.refusal("set", env) is None


def test_ticket_write_is_refused_but_ticket_read_is_allowed():
    assert write_guard.refusal("ticket open", WORKER) is not None
    assert write_guard.refusal("ticket stale", WORKER) is None


def test_worker_cannot_check_landing_authority_even_with_private_store():
    err = io.StringIO()
    assert write_guard.guard("landing-authority", {**WORKER, "FLOWSTATE_DIR": "/tmp/ledger"}, BEFORE, err) == \
        write_guard.EXIT_REFUSED
    assert "may never run 'landing-authority'" in err.getvalue()


def test_before_enforce_date_a_refused_write_warns_and_proceeds():
    err = io.StringIO()
    assert write_guard.guard("set", WORKER, BEFORE, err) is None
    assert "Set FLOWSTATE_DIR to a temporary folder first" in err.getvalue()
    assert "from 2026-12-07" in err.getvalue()


def test_from_enforce_date_a_refused_write_exits_non_zero():
    err = io.StringIO()
    assert write_guard.guard("set", WORKER, FROM_DATE, err) == write_guard.EXIT_REFUSED
    assert "Set FLOWSTATE_DIR to a temporary folder first" in err.getvalue()


@pytest.mark.parametrize("today", [BEFORE, FROM_DATE])
def test_allowed_command_prints_nothing_in_either_period(today):
    err = io.StringIO()
    assert write_guard.guard("list", WORKER, today, err) is None
    assert err.getvalue() == ""


def test_dispatch_warns_a_worker_write_in_a_temp_home(tmp_path):
    env = {**sandbox_env(tmp_path), **WORKER}  # HOME is the temp dir, so the real ledger is never reached
    done = run([FLOWSTATE / "scripts" / "flowstate.py", "set", "1", "--note", "x"], env, tmp_path)
    assert "Set FLOWSTATE_DIR to a temporary folder first" in done.stderr
    assert "warning only" not in done.stderr
    assert done.returncode == write_guard.EXIT_REFUSED


# Classify every parser command as worker-allowed, writing, or a privileged read-only check.
RESTRICTED_CHECKS = {"landing-authority", "rotation-check"}
WRITING = {
    "add", "answer", "ask", "attempt-claim-fable", "attempt-close", "attempt-fallback",
    "attempt-review-miss", "attempt-start", "attempt-reviewed", "attempt-usage",
    "attempt-remote-assign", "attempt-remote-import", "cloud-create", "cloud-record",
    "challenge", "ea", "ea-ack", "ea-action", "ea-brief", "ea-inbox", "ea-report", "hold", "hold-lift", "holds-migrate",
    "launch-ea", "launch-orchestrator", "override", "portfolio-add", "relay-owner", "replace-orchestrator",
    "compact-ledger",
    "coordinator", "coordinator-report", "orchestrator", "orchestrator-report",
    "fable-grant",
    "handoff", "hello", "land-record", "launch", "move", "rekey",
    "plan-set",
    "incident-record",
    "rotate-coordinator", "rotate-orchestrator", "rotate-lead",
    "routing-copy", "routing-set", "set","takeover", "taste-correct", "taste-migrate", "thread-settled", "verify",
    "ticket ack", "ticket event", "ticket open", "ticket release", "ticket update", "ticket wake",
}


def test_every_parser_subcommand_is_classified_exactly_once():
    import argparse
    from flowstate import build_parser

    def choices(parser):
        return next(a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    top = choices(build_parser())
    families = {"ticket"}
    commands = set(top) - families
    commands.update(f"{group} {n}" for group in families for n in choices(top[group]))
    groups = (write_guard.WORKER_ALLOWED_COMMANDS, WRITING, RESTRICTED_CHECKS)
    unclassified = {c for c in commands if sum(c in group for group in groups) != 1}
    assert unclassified == set(), "classify as worker-allowed, writing, or a privileged check"


@pytest.mark.parametrize("command", sorted(WRITING))
def test_worker_is_refused_every_writing_command(command):
    assert write_guard.refusal(command, WORKER) is not None
