"""Tests for shell_rules and worker_role. Run: python -m pytest test_shell_rules.py -q"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from shell_rules import ENFORCE_FROM, decide  # noqa: E402
from worker_role import first_user_text, is_any_worker, is_worker  # noqa: E402

ADAPTER = os.path.join(HERE, "..", "..", "claude", "hooks", "shell-rules.py")
AFTER = ENFORCE_FROM
BEFORE = AFTER - timedelta(days=1)
T3_FIRST = "Act as the implementation sub-agent for this task.\nDo the thing."


@pytest.fixture(autouse=True)
def warn_log(tmp_path, monkeypatch):
    path = tmp_path / "hook-warns.jsonl"
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    return path

DEV_SERVERS = [
    "python -m http.server 8000",
    "python3 -m http.server",
    "py -3 -m http.server",
    "npx serve .",
    "npx -y http-server -p 80",
    "php -S localhost:8080",
    "FOO=1 python -m http.server",
    'powershell -Command "python -m http.server 9000"',
    "bash -c 'cd x && php -S 0.0.0.0:80'",
    "bash -lc 'php -S 0.0.0.0:80'",
    "sh -ec 'python -m http.server'",
    "npx serve@14 .",
    "env -i python -m http.server",
    "sudo -u bob python -m http.server",
]

WORKER_ONLY = [
    "git push",
    "git push origin main",
    "git -C C:\\repo push",
    "git land",
    "git -c core.x=1 land",
    "git add a ; git push",
    "& '<FLOWSTATE_HOME>\\scripts\\land.ps1' -Yes",
    "./scripts/land.ps1 -Yes",
    "pwsh -File scripts/land.ps1",
    "python scripts/land.py --yes",
    "python scripts/ts.py land x",
    "claude -p 'do it'",
    "claude --print hi",
    "codex exec fix",
    'pwsh -c "git push"',
    'cmd /c git push',
    "bash -c 'git land'",
    'powershell -NoProfile -Command "& { git push }"',
    'pwsh -c "& C:\\x\\scripts\\land.ps1 -Yes"',
    'pwsh -c "C:\\x\\scripts\\land.ps1"',
    'pwsh -Command "git add a; scripts/land.ps1"',
    "bash -lc 'git push'",
    "sh -ec 'git land'",
    "env -i git push",
    "sudo -u bob git push",
]

WRAPPED_PUSHES = [
    "sudo --user bob git push",
    "sudo --group staff --user bob git push",
    "sudo --user=bob git push",
    "sudo --login-class c git push",
    "sudo -c c git push",
    'env -S "git push"',
    'env -S"git push"',
    "env --split-string 'git push'",
    'env -i -S "git land"',
    'env -S "-i git push"',
    "env --unset FOO git push",
    "env --chdir /tmp git push",
    "env -iCdir git push",
    "sudo -nDdir git push",
    "env -uX git push",
]


@pytest.mark.parametrize("cmd", WRAPPED_PUSHES)
def test_worker_push_hidden_behind_a_prefix_wrapper_option_denied(cmd):
    assert kind(cmd, True) == "deny"


@pytest.mark.parametrize("cmd", ["sudo --user bob git status", 'env -S "git status"', "env --unset FOO ls"])
def test_wrapper_options_do_not_flag_harmless_commands(cmd):
    assert kind(cmd, True) == "allow"


BUNDLED_OR_ABBREVIATED_PUSHES = [
    'env -iS "git push"',
    'env -iS"git push"',
    'env --split "git push"',
    'env --split-str "git push"',
    "sudo -D /tmp git push",
    "sudo -R /x git push",
    "sudo --chroot /x git push",
]


@pytest.mark.parametrize("cmd", BUNDLED_OR_ABBREVIATED_PUSHES)
def test_worker_push_behind_bundled_or_abbreviated_wrapper_option_denied(cmd):
    assert kind(cmd, True) == "deny"


@pytest.mark.parametrize("cmd", BUNDLED_OR_ABBREVIATED_PUSHES)
def test_non_worker_push_behind_bundled_or_abbreviated_wrapper_option_allowed(cmd):
    assert kind(cmd, False) == "allow"


@pytest.mark.parametrize("cmd", ['env -iS "git status"', "sudo -D /tmp ls", "env --split 'ls -l'"])
def test_bundled_or_abbreviated_wrapper_options_do_not_flag_harmless_commands(cmd):
    assert kind(cmd, True) == "allow"


BUNDLED_VALUE_OPTION_PUSHES = [
    "env -iC /tmp git push",
    "env -iu X git push",
    "env --ch /tmp git push",
    "sudo -nD /tmp git push",
    "sudo --chr /x git push",
]


@pytest.mark.parametrize("cmd", BUNDLED_VALUE_OPTION_PUSHES)
def test_worker_push_behind_value_option_in_a_bundle_or_abbreviation_denied(cmd):
    assert kind(cmd, True) == "deny"


@pytest.mark.parametrize("cmd", ["env -iC /tmp ls", "sudo -nD /tmp git status", "sudo --chr /x ls"])
def test_value_option_in_a_bundle_or_abbreviation_does_not_flag_harmless_commands(cmd):
    assert kind(cmd, True) == "allow"


@pytest.mark.parametrize("cmd", ["env -iCgit push", "sudo -nDgit push"])
def test_attached_value_eats_the_rest_of_the_bundle(cmd):
    assert kind(cmd, True) == "allow"


QUOTED_MENTIONS = [
    'git commit -m "never git push or python -m http.server"',
    "grep 'git push' notes.md",
    'echo "run land.ps1"',
    "git log --grep=\"claude -p\"",
    "git status",
    "python -m pytest test_x.py -q",
    "git commit -m 'codex exec is banned'\n",
    "cat scripts/land.ps1",
]


def kind(cmd, worker, today=AFTER):
    return decide(cmd, lambda: worker, today)[0]


@pytest.mark.parametrize("cmd", DEV_SERVERS)
def test_dev_server_denied_for_everyone_after_enforce_date(cmd):
    assert kind(cmd, False) == "deny"


def test_dev_server_denial_names_the_devserver_mount_command():
    assert "devserver.py add" in decide("npx serve", lambda: False, AFTER)[1]


@pytest.mark.parametrize("cmd", WORKER_ONLY)
def test_worker_publish_and_nested_agent_commands_denied(cmd):
    assert kind(cmd, True) == "deny"


@pytest.mark.parametrize("cmd", WORKER_ONLY)
def test_non_worker_may_publish_and_land(cmd):
    assert kind(cmd, False) == "allow"


@pytest.mark.parametrize("cmd", QUOTED_MENTIONS)
def test_mentions_inside_quotes_or_as_arguments_pass(cmd):
    assert kind(cmd, True) == "allow"


def test_worker_state_is_not_read_when_no_rule_matches():
    def boom():
        raise AssertionError("worker lookup ran")
    assert decide("git status", boom, AFTER)[0] == "allow"


def test_warns_but_allows_the_day_before_enforcement():
    k, text = decide("python -m http.server", lambda: False, ENFORCE_FROM - timedelta(days=1))
    assert (k, ENFORCE_FROM.isoformat() in text) == ("warn", True)


def test_worker_rule_warns_before_enforcement_and_denies_from_it():
    before = kind("git push", True, ENFORCE_FROM - timedelta(days=1))
    assert (before, kind("git push", True, ENFORCE_FROM)) == ("warn", "deny")


# -- worker_role ---------------------------------------------------------------------------------

def test_native_subagent_counts_as_worker_without_reading_the_transcript():
    def boom():
        raise AssertionError("transcript read")
    assert is_any_worker({"agent_id": "a1"}, boom) is True


@pytest.mark.parametrize("payload,text,expected", [
    ({}, T3_FIRST, True),
    ({}, "Fix the login bug", False),
    ({}, None, False),
])
def test_is_any_worker_uses_the_brief_prefix(payload, text, expected):
    assert is_any_worker(payload, lambda: text) is expected


def test_is_worker_still_excludes_native_subagents():
    assert is_worker({"agent_id": "a1"}, T3_FIRST) is False


def test_first_user_text_reads_a_transcript(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps({"type": "user", "message": {"content": "hello"}}))
    assert first_user_text(str(p)) == "hello"


# -- adapter -------------------------------------------------------------------------------------

def run_adapter(stdin, today):
    env = {**os.environ, "SHELL_RULES_TODAY": today}
    return subprocess.run([sys.executable, ADAPTER], input=stdin, capture_output=True, text=True, encoding="utf-8",
                          env=env, timeout=30)


def bash_payload(cmd, **extra):
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, **extra})


def test_adapter_bad_stdin_allows_silently():
    r = run_adapter("not json", ENFORCE_FROM.isoformat())
    assert (r.returncode, r.stdout) == (0, "")


def test_adapter_denies_after_enforcement_with_a_reason():
    r = run_adapter(bash_payload("python -m http.server"), ENFORCE_FROM.isoformat())
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert (out["permissionDecision"], "devserver.py add" in out["permissionDecisionReason"]) == ("deny", True)


def test_adapter_warns_before_enforcement_without_denying():
    r = run_adapter(bash_payload("python -m http.server"), (ENFORCE_FROM - timedelta(days=1)).isoformat())
    out = json.loads(r.stdout)
    assert ("permissionDecision" not in out["hookSpecificOutput"], "devserver.py add" in out["systemMessage"]) == (True, True)


def test_adapter_treats_a_native_subagent_as_a_worker():
    r = run_adapter(bash_payload("git push", agent_id="a1"), ENFORCE_FROM.isoformat())
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def transcript_payload(tmp_path, first_text, cmd):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"content": first_text}}))
    return bash_payload(cmd, transcript_path=str(transcript))


@pytest.mark.parametrize("cmd", ["git push", "git land", 'pwsh -c "& scripts/land.ps1 -Yes"'])
def test_adapter_lets_a_non_worker_lead_push_and_land(tmp_path, cmd):
    r = run_adapter(transcript_payload(tmp_path, "Fix the login bug", cmd), ENFORCE_FROM.isoformat())
    assert (r.returncode, r.stdout) == (0, "")


def test_adapter_denies_the_same_command_for_a_t3_worker(tmp_path):
    r = run_adapter(transcript_payload(tmp_path, T3_FIRST, "git push"), ENFORCE_FROM.isoformat())
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_adapter_fails_open_when_an_import_fails(tmp_path):
    lone = tmp_path / "hooks" / "shell-rules.py"
    lone.parent.mkdir()
    lone.write_text(open(ADAPTER, encoding="utf-8").read(), encoding="utf-8")
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    env.pop("PYTHONPATH", None)   # a PYTHONPATH holding shared/hooks would make the import succeed
    r = subprocess.run([sys.executable, str(lone)], input=bash_payload("git push", agent_id="a1"),
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
    assert (r.returncode, r.stdout) == (0, "")


def test_adapter_ignores_non_shell_tools():
    payload = json.dumps({"tool_name": "Read", "tool_input": {"command": "git push"}, "agent_id": "a1"})
    assert run_adapter(payload, ENFORCE_FROM.isoformat()).stdout == ""


@pytest.mark.parametrize("today,mode", [(BEFORE, "warn"), (AFTER, "block")])
def test_adapter_logs_one_event_for_the_first_matching_shell_rule(warn_log, today, mode):
    prefix = "npx serve " + "x" * (200 - len("npx serve "))
    cmd = prefix + "/synthetic-secret\ngit push"
    run_adapter(bash_payload(cmd, session_id="shell-session", agent_id="worker"), today.isoformat())

    assert warn_log.exists(), "the hook did not create its warning log"
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    assert datetime.fromisoformat(event.pop("ts")).utcoffset() == timezone.utc.utcoffset(None)
    assert event == {"hook": "shell_rules", "mode": mode, "rule": "dev_server",
                     "session": "shell-session", "excerpt": prefix}


def test_allowed_shell_command_does_not_log(warn_log):
    result = run_adapter(bash_payload("git push"), AFTER.isoformat())

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert not warn_log.exists()


@pytest.mark.parametrize("today", [BEFORE, AFTER])
def test_shell_adapter_decision_survives_an_unwritable_log(warn_log, monkeypatch, today):
    payload = bash_payload("npx serve")
    expected = run_adapter(payload, today.isoformat())
    assert warn_log.is_file()
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(warn_log.parent))

    result = run_adapter(payload, today.isoformat())

    assert (result.returncode, result.stdout, result.stderr) == (0, expected.stdout, "")


# -- taste-record caller check (#1496) -------------------------------------------------------------

TASTE_CMD = "python ~/.agents/skills/flowstate/scripts/flowstate.py taste-record --verdict PASS --round 1"


def taste_run(tmp_path, adapter=ADAPTER, cmd=TASTE_CMD, **extra):
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    env.pop("PYTHONPATH", None)
    return subprocess.run([sys.executable, str(adapter)], input=bash_payload(cmd, **extra),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)


def taste_permits(tmp_path):
    path = tmp_path / ".flowstate" / "taste-ledger.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def test_taste_record_by_another_agent_is_denied_and_names_the_fix(tmp_path):
    r = taste_run(tmp_path, agent_id="a1", agent_type="builder")
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert (out["permissionDecision"], "taste-reviewer agent" in out["permissionDecisionReason"]) == ("deny", True)
    assert taste_permits(tmp_path) == []


def test_taste_record_by_the_taste_reviewer_is_allowed_and_leaves_a_permit(tmp_path):
    r = subagent_run(tmp_path, ADAPTER, ["claude-opus-5-5"])
    assert (r.returncode, r.stdout) == (0, "")
    (permit,) = taste_permits(tmp_path)
    assert (permit["agent_id"], permit["agent_type"]) == ("a1", "taste-reviewer")


@pytest.mark.parametrize("extra", [{}, {"agent_id": "a1"}])
def test_taste_record_with_no_agent_type_is_denied(tmp_path, extra):
    out = json.loads(taste_run(tmp_path, **extra).stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "agent_type" in out["permissionDecisionReason"]
    assert taste_permits(tmp_path) == []


def test_taste_record_denied_when_the_hook_cannot_import_its_rules(tmp_path):
    lone = tmp_path / "hooks" / "shell-rules.py"
    lone.parent.mkdir()
    lone.write_text(open(ADAPTER, encoding="utf-8").read(), encoding="utf-8")
    r = taste_run(tmp_path, lone, agent_type="taste-reviewer")
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_command_that_only_mentions_taste_record_passes(tmp_path):
    r = taste_run(tmp_path, cmd='git commit -m "run flowstate.py taste-record"')
    assert (r.returncode, r.stdout) == (0, "")


# -- T3-attributed delegated taste-reviewer (#1723) ------------------------------------------------

T3_ATTR = (
    '[T3 Code: the agent in T3 thread '
    '"mcp:launch:1fd8c179497bee7975c342af2562e2055d99d7e3cbe9f529e404bd6588932112" '
    'sent this message, not the user.]'
)
DELEGATED_TASTE_THREAD = "thread:delegated-task:taste-1723"
REVIEW_TASTE_BRIEF = "Act as the review sub-agent for this task.\n\nRole: taste-reviewer\nInspect captures."


def taste_decide(tmp_path, monkeypatch, first_text, *, thread_id=DELEGATED_TASTE_THREAD,
                 model="claude-opus-5-5", **extra):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    caller = {"thread_id": thread_id, "first_text": first_text, "model": model, **extra}
    return decide(TASTE_CMD, lambda: True, AFTER, caller=caller)


@pytest.mark.parametrize("brief", [
    REVIEW_TASTE_BRIEF,
    f"{T3_ATTR}\n\n{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\r\n\r\n   \r\n{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\n{REVIEW_TASTE_BRIEF}",
])
def test_delegated_taste_reviewer_allows_unwrapped_and_single_t3_attribution(tmp_path, monkeypatch, brief):
    assert taste_decide(tmp_path, monkeypatch, brief) == ("allow", "")
    (permit,) = taste_permits(tmp_path)
    assert (permit["agent_id"], permit["agent_type"], permit["via"], permit["model"]) == (
        DELEGATED_TASTE_THREAD, "taste-reviewer", "t3-delegate", "claude-opus-5-5",
    )


@pytest.mark.parametrize("brief", [
    f"{T3_ATTR}\n\n{T3_ATTR}\n\n{REVIEW_TASTE_BRIEF}",
    f"Preamble line\n\n{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\n\nPreamble line\n{REVIEW_TASTE_BRIEF}",
    f"\n{T3_ATTR}\n\n{REVIEW_TASTE_BRIEF}",
    f" {T3_ATTR}\n\n{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR} extra\n\n{REVIEW_TASTE_BRIEF}",
    f'[T3 Code: the agent in T3 thread "" sent this message, not the user.]\n\n{REVIEW_TASTE_BRIEF}',
    f"{T3_ATTR}\n\n   \n",
])
def test_delegated_taste_reviewer_rejects_duplicate_wrapper_or_preamble(tmp_path, monkeypatch, brief):
    decision, reason = taste_decide(tmp_path, monkeypatch, brief)
    assert decision == "deny"
    assert "taste-reviewer" in reason
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("brief", [
    f"{T3_ATTR}\n\nAct as the implementation sub-agent for this task.\nRole: taste-reviewer\n",
    f"{T3_ATTR}\n\nAct as the review sub-agent for this task.\nCheck diff.",
    f"{T3_ATTR}\n\nAct as the review sub-agent for this task.\nPlease use Role: taste-reviewer.",
])
def test_delegated_taste_reviewer_with_t3_attribution_rejects_wrong_role(tmp_path, monkeypatch, brief):
    decision, reason = taste_decide(tmp_path, monkeypatch, brief)
    assert decision == "deny"
    assert "taste-reviewer" in reason
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("overrides,expected_text", [
    ({"thread_id": ""}, "agent_type"),
    ({"thread_id": "mcp:launch:lead-1723"}, "agent_type"),
    ({"agent_id": "sub1"}, "agent_type"),
    ({"agent_id": "sub1", "agent_type": "builder"}, "taste-reviewer"),
])
def test_delegated_taste_reviewer_with_t3_attribution_rejects_wrong_identity(
    tmp_path, monkeypatch, overrides, expected_text
):
    decision, reason = taste_decide(tmp_path, monkeypatch, f"{T3_ATTR}\n\n{REVIEW_TASTE_BRIEF}", **overrides)
    assert decision == "deny"
    assert expected_text in reason
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("model", ["claude-sonnet-5-5", "claude-haiku-5-5", ""])
def test_delegated_taste_reviewer_with_t3_attribution_rejects_non_opus_model(tmp_path, monkeypatch, model):
    decision, reason = taste_decide(tmp_path, monkeypatch, f"{T3_ATTR}\n\n{REVIEW_TASTE_BRIEF}", model=model)
    assert decision == "deny"
    assert "Opus" in reason
    assert taste_permits(tmp_path) == []


# -- taste-record from a main taste-reviewer session (#2124) ---------------------------------------

GATE_ADAPTER = os.path.join(os.path.dirname(ADAPTER), "shell-gate.py")


def session_run(tmp_path, adapter, models, **extra):
    """Run taste-record through an adapter, over a transcript with one assistant turn per model."""
    lines = [{"type": "user", "message": {"content": "Review the captures"}}]
    lines += [{"type": "assistant", "message": {"model": model}} for model in models]
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    return taste_run(tmp_path, adapter, transcript_path=str(transcript), **extra)


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
@pytest.mark.parametrize("models", [
    ["claude-sonnet-5-5"],
    ["claude-haiku-5-5"],
    [],
    ["claude-opus-5-5", "claude-sonnet-5-5"],
    ["claude-sonnet-5-5", "claude-opus-5-5"],
])
def test_agent_session_is_denied_unless_every_turn_is_opus(tmp_path, adapter, models):
    r = session_run(tmp_path, adapter, models, agent_type="taste-reviewer")
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert (out["permissionDecision"], "Opus" in out["permissionDecisionReason"]) == ("deny", True)
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
def test_agent_session_on_opus_is_allowed_and_leaves_a_permit(tmp_path, adapter):
    r = session_run(tmp_path, adapter, ["claude-opus-5-5", "<synthetic>"], agent_type="taste-reviewer")
    assert (r.returncode, r.stdout) == (0, "")
    (permit,) = taste_permits(tmp_path)
    assert (permit["agent_id"], permit["agent_type"]) == (None, "taste-reviewer")


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
@pytest.mark.parametrize("extra", [{}, {"agent_type": "builder"}], ids=["lead", "builder"])
def test_opus_session_that_is_not_the_taste_reviewer_is_denied(tmp_path, adapter, extra):
    r = session_run(tmp_path, adapter, ["claude-opus-5-5"], **extra)
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert taste_permits(tmp_path) == []


# -- newer T3 attribution line (#2124) -------------------------------------------------------------

T3_TOOLS_ATTR = (
    "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]"
)


def test_delegated_taste_reviewer_allows_the_newer_attribution_line(tmp_path, monkeypatch):
    assert taste_decide(tmp_path, monkeypatch, f"{T3_TOOLS_ATTR}\n\n{REVIEW_TASTE_BRIEF}") == ("allow", "")


@pytest.mark.parametrize("opening", [
    f"{T3_TOOLS_ATTR}\n\n{T3_TOOLS_ATTR}",
    f"{T3_TOOLS_ATTR}\n\n{T3_ATTR}",
    f"{T3_TOOLS_ATTR} extra",
    f" {T3_TOOLS_ATTR}",
    T3_TOOLS_ATTR.replace("tools", "apps"),
    f"{T3_TOOLS_ATTR}\n\nPreamble line",
])
def test_delegated_taste_reviewer_rejects_near_misses_of_the_newer_line(tmp_path, monkeypatch, opening):
    decision, _ = taste_decide(tmp_path, monkeypatch, f"{opening}\n\n{REVIEW_TASTE_BRIEF}")
    assert (decision, taste_permits(tmp_path)) == ("deny", [])


# -- fail closed on ambiguous evidence (#2124 round 1) ---------------------------------------------

OPUS_ROW = b'{"type": "assistant", "isSidechain": false, "message": {"model": "claude-opus-5-5"}}'


def rows_run(tmp_path, adapter, *rows):
    """Run taste-record through an adapter, over a transcript with exactly these raw rows."""
    transcript = tmp_path / "session.jsonl"
    transcript.write_bytes(b"\n".join(rows) + b"\n")
    return taste_run(tmp_path, adapter, transcript_path=str(transcript), agent_type="taste-reviewer")


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
@pytest.mark.parametrize("row", [
    b'{"type": "assistant", "message": {"model": "claude-son',
    b'{"type": "assistant", "message": {"model": null}}',
    b'{"type": "assistant", "message": {}}',
    b'{"type": "assistant", "message": {"model": ""}}',
    b'{"type": "assistant", "message": null}',
    b'{"type": "assistant", "isSidechain": "false", "message": {"model": "claude-sonnet-5-5"}}',
    b'{"message": {"model": "claude-sonnet-5-5"}}',
    b'[1]',
    b'{"type": "user", "message": "\xff"}',
], ids=["truncated", "null-model", "no-model", "empty-model", "null-message", "string-sidechain",
        "no-type", "not-an-object", "bad-utf8"])
def test_agent_session_with_an_ambiguous_row_is_denied(tmp_path, adapter, row):
    r = rows_run(tmp_path, adapter, OPUS_ROW, row)
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
def test_agent_session_with_the_harmless_rows_of_a_real_transcript_is_allowed(tmp_path, adapter):
    r = rows_run(
        tmp_path, adapter,
        b'{"type": "custom-title", "customTitle": "t"}',
        b'{"type": "user", "isSidechain": false, "message": {"content": "Review"}}',
        b'{"type": "attachment", "isSidechain": false}',
        OPUS_ROW,
        b'{"type": "assistant", "isSidechain": true, "message": {"model": "claude-sonnet-5-5"}}',
        b'{"type": "assistant", "isSidechain": false, "message": {"model": "<synthetic>"}}',
        b'{"type": "assistant", "message": {"model": "claude-opus-5-6"}}',
        b"",
    )
    assert (r.returncode, r.stdout) == (0, "")


LOOKALIKE_MODELS = ["not-opus", "opus-not", "claude-sonnet-opus", "claude-opus-5-5-not", "my-claude-opus-5-5"]


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
@pytest.mark.parametrize("model", LOOKALIKE_MODELS)
def test_agent_session_on_a_model_that_only_contains_opus_is_denied(tmp_path, adapter, model):
    r = session_run(tmp_path, adapter, [model], agent_type="taste-reviewer")
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("model", LOOKALIKE_MODELS)
def test_delegated_taste_reviewer_on_a_model_that_only_contains_opus_is_denied(tmp_path, monkeypatch, model):
    decision, reason = taste_decide(tmp_path, monkeypatch, REVIEW_TASTE_BRIEF, model=model)
    assert (decision, "Opus" in reason, taste_permits(tmp_path)) == ("deny", True, [])


@pytest.mark.parametrize("brief", [
    f"{T3_ATTR}\v{REVIEW_TASTE_BRIEF}",
    f"{T3_TOOLS_ATTR}\v{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\f{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\r{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\u2028{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\n\v{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\n\v\n{REVIEW_TASTE_BRIEF}",
    f"{T3_ATTR}\v\n{REVIEW_TASTE_BRIEF}",
    "Act as the review \vsub-agent for this task.\nRole: taste-reviewer\n",
], ids=["vt", "tools-line-vt", "ff", "cr", "u2028", "vt-before-opening", "vt-blank-line", "vt-trailing",
        "vt-inside-opening"])
def test_delegated_taste_reviewer_rejects_other_line_breaks(tmp_path, monkeypatch, brief):
    decision, _ = taste_decide(tmp_path, monkeypatch, brief)
    assert (decision, taste_permits(tmp_path)) == ("deny", [])


# -- taste-record from a native taste-reviewer subagent (#2127) ------------------------------------


def subagent_run(tmp_path, adapter, models, parent_model="claude-opus-5-5"):
    """Run taste-record as subagent a1: its own sidechain transcript sits under the session's folder."""
    session = tmp_path / "session.jsonl"
    session.write_text(json.dumps({"type": "assistant", "message": {"model": parent_model}}) + "\n",
                       encoding="utf-8")
    if models is not None:
        own = tmp_path / "session" / "subagents" / "agent-a1.jsonl"
        own.parent.mkdir(parents=True)
        own.write_text("".join(json.dumps({"type": "assistant", "isSidechain": True, "message": {"model": m}}) + "\n"
                               for m in models), encoding="utf-8")
    return taste_run(tmp_path, adapter, transcript_path=str(session), agent_id="a1", agent_type="taste-reviewer")


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
@pytest.mark.parametrize("models", [
    ["claude-sonnet-5-5"],
    ["claude-haiku-5-5"],
    ["claude-opus-5-5", "claude-sonnet-5-5"],
    [],
    None,
], ids=["sonnet", "haiku", "switched", "no-turns", "no-transcript"])
def test_taste_subagent_is_denied_unless_every_turn_of_its_own_is_opus(tmp_path, adapter, models):
    r = subagent_run(tmp_path, adapter, models)
    assert r.stdout, "the call was allowed"
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert (out["permissionDecision"], "Opus" in out["permissionDecisionReason"]) == ("deny", True)
    assert taste_permits(tmp_path) == []


@pytest.mark.parametrize("adapter", [ADAPTER, GATE_ADAPTER])
def test_taste_subagent_on_opus_is_allowed_under_a_parent_on_another_model(tmp_path, adapter):
    r = subagent_run(tmp_path, adapter, ["claude-opus-5-5"], parent_model="claude-sonnet-5-5")
    assert (r.returncode, r.stdout) == (0, "")
    (permit,) = taste_permits(tmp_path)
    assert (permit["agent_id"], permit["agent_type"]) == ("a1", "taste-reviewer")


# -- linked-environment and scheduled-task attribution lines (#2127) --------------------------------

T3_LINKED_ATTR = ('[T3 Code: the agent in T3 thread "mcp:launch:abc" on linked environment "env-1" '
                  "sent this message, not the user.]")
T3_SCHEDULED_ATTR = ('[T3 Code: scheduled task "scheduled-task:abc" sent this prompt, '
                     "not the user typing in this chat.]")


@pytest.mark.parametrize("line", [T3_LINKED_ATTR, T3_SCHEDULED_ATTR], ids=["linked", "scheduled"])
def test_delegated_taste_reviewer_allows_the_linked_and_scheduled_lines(tmp_path, monkeypatch, line):
    assert taste_decide(tmp_path, monkeypatch, f"{line}\n\n{REVIEW_TASTE_BRIEF}") == ("allow", "")


@pytest.mark.parametrize("opening", [
    f"{T3_LINKED_ATTR}\n\n{T3_LINKED_ATTR}",
    f"{T3_SCHEDULED_ATTR}\n\n{T3_ATTR}",
    f"{T3_LINKED_ATTR} extra",
    f"{T3_SCHEDULED_ATTR} extra",
    T3_LINKED_ATTR.replace('"env-1"', '""'),
    T3_SCHEDULED_ATTR.replace('"scheduled-task:abc"', '""'),
])
def test_delegated_taste_reviewer_rejects_near_misses_of_those_lines(tmp_path, monkeypatch, opening):
    decision, _ = taste_decide(tmp_path, monkeypatch, f"{opening}\n\n{REVIEW_TASTE_BRIEF}")
    assert (decision, taste_permits(tmp_path)) == ("deny", [])
