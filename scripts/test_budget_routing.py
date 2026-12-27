"""Tests for stateless budget routing backed by shared/routing.json (#1642)."""
import json
import sys
from datetime import date, datetime, timezone
from importlib import import_module
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / 'shared' / 'hooks'
SKILLS = ROOT / 'shared' / 'skills'
_HOOKS_PREFIX = str(HOOKS).lower()
_SCRIPTS_DIR = (SKILLS / 'flowstate' / 'scripts').resolve()
_MODS = ('agent_gate', 't3_tool_gate', 'flowstate.scripts.flowstate_core.worker_routing')

_LEAD_STATE = {'conductors': {'flowstate': {'session': 't3:mcp:launch:lead-1'}}}
_TODAY = date(2026, 12, 14)
_NOW = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)


@pytest.fixture
def budget_env(monkeypatch, tmp_path):
    before = set(sys.modules)
    clean_path = [p for p in sys.path if Path(p).resolve() != _SCRIPTS_DIR]
    monkeypatch.setattr(sys, 'path', [str(HOOKS), str(SKILLS), *clean_path])
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    if not hasattr(sys.modules.get('flowstate'), '__path__'):
        monkeypatch.delitem(sys.modules, 'flowstate', raising=False)
    mods = tuple(import_module(name) for name in _MODS)
    mods[2].set_mode(mods[2].BUDGET)
    yield mods
    for name in set(sys.modules) - before:
        path = (getattr(sys.modules.get(name), '__file__', None) or '').lower()
        if name == 'flowstate' or name.startswith('flowstate.') or path.startswith(_HOOKS_PREFIX):
            sys.modules.pop(name, None)


def _t3_decide(t3_tool_gate, role, provider, model, task='Do work'):
    from worker_request_fixture import worker_request
    task, ledger = worker_request(task, _LEAD_STATE)
    payload = {
        'tool_name': 'mcp__t3-code__delegate_task',
        'tool_input': {'role': role, 'task': task, 'target': {'providerInstanceId': provider, 'model': model}},
    }
    if provider == 'antigravity':
        payload['tool_input']['target']['options'] = {'thought_level': 'medium'}
    return t3_tool_gate.decide(
        payload, 'mcp:launch:lead-1', lambda: ledger, lambda: '', today=_TODAY, now=_NOW
    )


def test_budget_mode_roundtrip(budget_env):
    _, _, worker_routing = budget_env
    assert worker_routing.active_mode() == 'budget'


@pytest.mark.parametrize('role,provider,model', [
    ('implementation', 'antigravity', 'gemini-4-neon'),
    ('research', 'antigravity', 'gemini-4-carbon'),
    ('review', 'antigravity', 'gemini-4-neon'),
    ('design', 'codex', 'gpt-6.3-astra'),
    ('implementation', 'codex', 'gpt-6.3-astra'),
    ('design', 'claudeAgent', 'claude-opus-5-5'),
    ('review', 'claudeAgent', 'claude-opus-5-5'),
    ('review', 'claudeAgent', 'claude-haiku-5-5'),
])
def test_budget_t3_allows_configured_pairs_without_ledger_claims(budget_env, role, provider, model):
    _, t3_tool_gate, _ = budget_env
    assert _t3_decide(t3_tool_gate, role, provider, model) == ('allow', '')


@pytest.mark.parametrize('role,provider,model', [
    ('implementation', 'codex', 'gpt-6.2-sol'),
    ('research', 'codex', 'gpt-6-luna'),
    ('review', 'codex', 'gpt-6.3-astra'),
    ('implementation', 'claudeAgent', 'claude-sonnet-5-5'),
    ('implementation', 'claudeAgent', 'claude-opus-5-5'),
    ('implementation', 'unknownProvider', 'foo'),
])
def test_budget_t3_denies_unconfigured_pairs(budget_env, role, provider, model):
    _, t3_tool_gate, _ = budget_env
    kind, text = _t3_decide(t3_tool_gate, role, provider, model)
    assert kind == 'deny'
    assert text.startswith('budget:')


def test_budget_native_claude_allows_taste_and_art_director_only(budget_env):
    agent_gate, _, _ = budget_env
    assert agent_gate.decide({'subagent_type': 'taste-reviewer', 'model': '', 'description': 'taste'}) is None
    assert agent_gate.decide({'subagent_type': 'art-director', 'model': 'opus', 'description': 'spec'}) is None
    denial = agent_gate.decide({'subagent_type': 'builder', 'model': 'sonnet', 'description': 'build'})
    assert denial is not None and denial.startswith('budget:')


def test_user_routing_json_override(budget_env, tmp_path):
    _, t3_tool_gate, _ = budget_env
    override = tmp_path / '.flowstate' / 'routing.json'
    override.parent.mkdir(parents=True, exist_ok=True)
    cfg = {'modes': {'budget': {
        'allow': {'codex': {'models': ['gpt-6.2-sol'], 'roles': ['implementation']}},
        'native_claude': ['taste-reviewer'],
    }}}
    override.write_text(json.dumps(cfg), encoding='utf-8')
    assert _t3_decide(t3_tool_gate, 'implementation', 'codex', 'gpt-6.2-sol') == ('allow', '')
    kind, _ = _t3_decide(t3_tool_gate, 'implementation', 'antigravity', 'gemini-4-neon')
    assert kind == 'deny'


def test_stateless_routing_json_drives_normal_mode_override(budget_env, tmp_path):
    agent_gate, t3_tool_gate, worker_routing = budget_env
    worker_routing.set_mode(worker_routing.NORMAL)
    override = tmp_path / '.flowstate' / 'routing.json'
    override.parent.mkdir(parents=True, exist_ok=True)
    cfg = {'modes': {'normal': {
        'allow': {'antigravity': {'models': ['gemini-4-neon'], 'roles': ['implementation', 'test', 'review']}},
        'native_claude': ['taste-reviewer', 'art-director'],
    }}}
    override.write_text(json.dumps(cfg), encoding='utf-8')
    assert _t3_decide(t3_tool_gate, 'test', 'antigravity', 'gemini-4-neon') == ('allow', '')
    assert _t3_decide(t3_tool_gate, 'implementation', 'codex', 'gpt-6.2-sol')[0] == 'deny'
    assert agent_gate.decide({'subagent_type': 'taste-reviewer', 'model': '', 'description': 'taste'}) is None
    assert agent_gate.decide({'subagent_type': 'builder', 'model': 'sonnet', 'description': 'build'}) is not None


def test_stateless_normal_routing_denies_omitted_delegate_target(budget_env, tmp_path):
    _, t3_tool_gate, worker_routing = budget_env
    worker_routing.set_mode(worker_routing.NORMAL)
    override = tmp_path / '.flowstate' / 'routing.json'
    override.parent.mkdir(parents=True, exist_ok=True)
    cfg = {'modes': {'normal': {'allow': {'antigravity': {'models': ['gemini-4-neon'], 'roles': ['test']}}}}}
    override.write_text(json.dumps(cfg), encoding='utf-8')
    payload = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {'role': 'test', 'task': 'Do work'}}
    kind, msg = t3_tool_gate.decide(payload, 'mcp:launch:lead-1', lambda: _LEAD_STATE, lambda: '', today=_TODAY, now=_NOW)
    assert kind == 'deny' and msg.startswith('normal:')

@pytest.mark.parametrize("models,roles,allowed", [
    ([], ["test"], False),
    (["gemini-4-neon"], [], False),
    ("*", "*", True),
])
def test_stateless_dimensions_require_a_match_or_explicit_wildcard(budget_env, monkeypatch, models, roles, allowed):
    _, _, routing = budget_env
    policy = {"allow": {"antigravity": {"models": models, "roles": roles}}}
    monkeypatch.setattr(routing, "routing_policy", lambda *a, **k: policy)
    target = {"providerInstanceId": "antigravity", "model": "gemini-4-neon"}
    target["options"] = {"thought_level": "medium"}
    assert (routing.stateless_t3_problem({"target": target, "role": "test"}) == "") is allowed


def test_budget_explicit_global_wildcard_accepts_inherited_target(budget_env, monkeypatch):
    _, _, routing = budget_env
    monkeypatch.setattr(routing, "routing_policy", lambda *a, **k: {"allow": "*"})
    assert routing.budget_t3_problem({"role": "test"}) == ""
