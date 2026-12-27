"""`Owner named model:` on attempt receipts, and the dispatch that follows one."""
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SHARED / "hooks"))
import t3_tool_gate  # noqa: E402  (first: the scripts folder's flowstate.py would shadow its package)

sys.path.insert(0, str(SHARED / "skills/flowstate/scripts"))
from flowstate_core import attempt_receipts  # noqa: E402

SPEC = importlib.util.spec_from_file_location("owner_named_cli", SHARED / "skills/flowstate/scripts/flowstate.py")
flowstate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flowstate)

FABLE, SONNET, LUNA = "claude-fable-5-2", "claude-sonnet-5-6", "gpt-6-luna"
ATTEMPT = "unit-1"
SOURCE = "Owner message in thread t-1, 2026-12-25"
REVISION = "00c0ffee" * 5


@pytest.fixture
def home(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE", "FLOWSTATE_DIR"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch, home):
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead")
    monkeypatch.delenv("CLAUDE_CONDUCTOR", raising=False)
    monkeypatch.setattr(attempt_receipts, "snapshot", lambda checkout, scope: dict(
        repo=checkout, tree=checkout, revision=REVISION, scope=scope))
    lead = dict(session="t3:lead", seen=datetime.now(timezone.utc).isoformat())  # registered, so gates apply
    (tmp_path / "ledger.json").write_text(json.dumps(dict(items=[dict(id=17, repo="app")],
                                                          conductors=dict(app=lead))), encoding="utf-8")
    (tmp_path / ".flowstate").mkdir()
    return tmp_path


def line(name, task=17):
    return f"Owner named model: {name}; task #{task}; {SOURCE}"


def start(folder, mode, model, *, provider="claude", kind="build", named=None, attempt=ATTEMPT, flags=()):
    (folder / ".flowstate/config.json").write_text(json.dumps(dict(worker_routing_mode=mode)), encoding="utf-8")
    brief = folder / f"{attempt}.md"
    brief.write_text((line(named) + "\n" if named else "") + f"Worker attempt: {attempt}\n"
                     "## Impact & Test Plan\nLook: <https://example.invalid/looks/app>\n", encoding="utf-8")
    return flowstate.main(["attempt-start", attempt, "--task", "17", "--stage", kind, "--scope", "app",
                           "--checkout", str(folder), "--isolated", "--brief", str(brief),
                           "--provider", provider, "--model", model, *flags])


def saved(folder):
    return json.loads((folder / "ledger.json").read_text(encoding="utf-8"))


def mark_plan(folder, plan, state):
    until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    (folder / ".flowstate/plans.json").write_text(json.dumps({plan: dict(state=state, until=until)}),
                                                  encoding="utf-8")


START_REFUSALS = [
    pytest.param("reserve", "claude", SONNET, "build", id="reserve-claude-build"),
    pytest.param("reserve", "codex", LUNA, "build", id="reserve-small-build"),
    pytest.param("reserve", "claude", "claude-opus-5-5", "design", id="reserve-opus-design"),
    pytest.param("normal", "claude", "claude-opus-5-5", "build", id="opus-build-without-evidence"),
    pytest.param("normal", "codex", "gpt-6.2-sol", "design", id="sol-design"),
]


@pytest.mark.parametrize("mode, provider, model, kind", START_REFUSALS)
def test_unmarked_attempt_is_still_refused(sandbox, mode, provider, model, kind):
    assert start(sandbox, mode, model, provider=provider, kind=kind) == 2


@pytest.mark.parametrize("mode, provider, model, kind", START_REFUSALS)
def test_marked_attempt_starts_and_records_where_the_owner_said_it(sandbox, mode, provider, model, kind):
    assert start(sandbox, mode, model, provider=provider, kind=kind, named=model) == 0
    assert saved(sandbox)["attempts"][ATTEMPT]["owner_named"] == line(model)


def test_low_plan_takes_a_marked_attempt_and_an_out_plan_does_not(sandbox):
    mark_plan(sandbox, "claude", "low")
    assert start(sandbox, "plans", SONNET) == 2
    assert start(sandbox, "plans", SONNET, named=SONNET) == 0
    mark_plan(sandbox, "claude", "out")
    assert start(sandbox, "plans", SONNET, named=SONNET, attempt="unit-2") == 2


def test_marked_fable_attempt_records_its_own_grant(sandbox):
    assert start(sandbox, "normal", FABLE, kind="design") == 2

    assert start(sandbox, "normal", FABLE, kind="design", named=FABLE) == 0

    grant = saved(sandbox)["fable_grants"]["17"][ATTEMPT]
    assert (grant["model"], grant["by"]) == (FABLE, line(FABLE))


def test_grant_from_one_attempt_does_not_carry_to_the_next(sandbox):
    assert start(sandbox, "normal", FABLE, kind="design", named=FABLE) == 0
    assert flowstate.main(["attempt-close", ATTEMPT, "failed"]) == 0

    assert start(sandbox, "normal", FABLE, kind="design", attempt="unit-2") == 2


def test_marked_review_of_the_reviewers_own_vendor_is_refused(sandbox, capsys):
    build = dict(task="17", stage="build", kind="build", provider="claude", model=SONNET, outcome="accepted",
                 observed={}, expected=dict(repo=str(sandbox), tree=str(sandbox), scope="app"))
    data = saved(sandbox)
    (sandbox / "ledger.json").write_text(json.dumps(dict(data, attempts=dict(built=build))), encoding="utf-8")

    assert start(sandbox, "reserve", SONNET, kind="review", named=SONNET, attempt="unit-2",
                 flags=("--builder-attempt", "built")) == 2
    assert "own work" in capsys.readouterr().err


def request(folder, model, role, *, named, provider="claudeAgent"):
    task = (f"{line(named)}\n" if named else "") + f"Worker attempt: {ATTEMPT}\nDo it"
    script = SHARED / "skills/flowstate/scripts/flowstate.py"
    task += (f"\npython '{script.as_posix()}' attempt-check {ATTEMPT} --checkout . "
             "--assigned-checkout 'WORKTREE_PATH' --scope app")
    tool_input = dict(role=role, task=task, isolation="worktree", target=dict(
        providerInstanceId=provider, model=model, environmentId="host-1", options=dict(effort="medium")))
    path = folder / "request.json"
    path.write_text(json.dumps(tool_input), encoding="utf-8")
    return tool_input, ("--dispatch-request", str(path), "--worker-host", "host-1", "--reasoning-effort", "medium")


def dispatch(folder, tool_input):
    now = datetime.now(timezone.utc)
    call = dict(tool_name="mcp__t3-code__delegate_task", tool_input=tool_input)
    return t3_tool_gate.decide(call, "lead", lambda: saved(folder), lambda: "", now.date(), now)


@pytest.mark.parametrize("mode, model, role", [
    ("reserve", SONNET, "implementation"), ("budget", SONNET, "implementation"), ("reserve", FABLE, "design"),
])
def test_marked_receipt_and_dispatch_pass_the_gate(sandbox, mode, model, role):
    tool_input, flags = request(sandbox, model, role, named=model)
    kind = "build" if role == "implementation" else role
    flags = () if mode == "reserve" else flags  # reserve has no policy to verify a request against
    assert start(sandbox, mode, model, kind=kind, named=model, flags=flags) == 0

    assert dispatch(sandbox, tool_input) == ("allow", "")


def test_dispatch_that_drops_the_marker_is_refused(sandbox):
    _, flags = request(sandbox, SONNET, "implementation", named=SONNET)
    assert start(sandbox, "budget", SONNET, named=SONNET, flags=flags) == 0
    unmarked, _ = request(sandbox, SONNET, "implementation", named=None)

    kind, text = dispatch(sandbox, unmarked)

    assert (kind, "owner_named" in text) == ("deny", True)


def test_request_marked_without_a_marked_brief_writes_no_receipt(sandbox, capsys):
    _, flags = request(sandbox, SONNET, "implementation", named=SONNET)

    assert start(sandbox, "budget", SONNET, flags=flags) == 2
    assert "owner_named" in capsys.readouterr().err


def test_brief_marked_for_another_task_refuses_the_attempt(sandbox, capsys):
    brief = sandbox / "other.md"
    brief.write_text(f"{line(SONNET, task=99)}\nWorker attempt: {ATTEMPT}\n## Impact & Test Plan\n"
                     "Look: <https://example.invalid/looks/app>\n", encoding="utf-8")

    code = flowstate.main(["attempt-start", ATTEMPT, "--task", "17", "--stage", "build", "--scope", "app",
                           "--checkout", str(sandbox), "--isolated", "--brief", str(brief),
                           "--provider", "claude", "--model", SONNET])

    assert (code, "task #99" in capsys.readouterr().err) == (2, True)


@pytest.mark.parametrize("mode", ["normal", "budget", "reserve", "plans"])
def test_marked_review_without_a_builder_attempt_is_refused(sandbox, mode, capsys):
    assert start(sandbox, mode, SONNET, kind="review", named=SONNET) == 2
    assert "--builder-attempt" in capsys.readouterr().err


def test_marked_review_of_another_vendors_build_records_the_builder(sandbox):
    build = dict(task="17", stage="build", kind="build", provider="codex", model="built-model", outcome="accepted",
                 observed={}, expected=dict(repo=str(sandbox), tree=str(sandbox), scope="app"))
    data = saved(sandbox)
    (sandbox / "ledger.json").write_text(json.dumps(dict(data, attempts=dict(built=build))), encoding="utf-8")

    assert start(sandbox, "normal", SONNET, kind="review", named=SONNET, attempt="unit-2",
                 flags=("--builder-attempt", "built")) == 0

    assert saved(sandbox)["attempts"]["unit-2"]["builder_attempt"] == "built"
