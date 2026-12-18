from copy import deepcopy
from datetime import datetime, timezone
from importlib import import_module

import pytest


@pytest.fixture
def routing():
    return import_module('model_fallback')


@pytest.mark.parametrize('model, tier', [
    ('claude-haiku-5-5', 'small'), ('LUNA', 'small'), ('claude-sonnet-5-5', 'mid'),
    ('gpt-6.2-SOL', 'mid'), ('Terra', 'mid'), ('claude-opus-5-5', 'judgment'),
    ('Fable', 'judgment'), ('gpt-6.3-astra', 'judgment'), ('fixture', None),
])
def test_tier_recognizes_full_ids_and_aliases(routing, model, tier):
    assert routing.tier_of(model) == tier


@pytest.mark.parametrize('text, expected', [
    ('usage limit reached', True), ('Claude AI usage limit reached|1764000000', True),
    ('rate_limit_error', True), ('Rate limit exceeded', True),
    ('HTTP 429 Too Many Requests', True), ('insufficient_quota', True),
    ("You've hit your limit · resets 3pm", True), ('quota exceeded', True),
    ('USAGE-LIMIT', True), ('ratelimit', True), ('status:429', True),
    ('error=429', True), ('code 429', True), ('TOO MANY REQUESTS', True),
    ('overloaded_error', False), ('529 Overloaded', False), ('ECONNRESET', False),
    ('request timed out', False), ('test failed: expected 429 got 200', False),
    ('HTTP 4290', False), ('', False), (None, False),
])
def test_limit_detection_distinguishes_limits_from_unrelated_errors(routing, text, expected):
    assert routing.is_limit_error(text) is expected


@pytest.mark.parametrize('alias, expected', [
    ('claudeAgent', 'claude'), ('Claude', 'claude'), ('Anthropic', 'claude'),
    ('CODEX', 'codex'), ('OpenAI', 'codex'), ('Custom', 'custom'),
])
def test_normalize_provider(routing, alias, expected):
    assert routing.normalize_provider(alias) == expected


@pytest.mark.parametrize('provider, model, target_provider, target_instance, target_model', [
    ('claudeAgent', 'Haiku', 'codex', 'codex', 'gpt-6-luna'),
    ('anthropic', 'claude-sonnet-5-5', 'codex', 'codex', 'gpt-6.2-sol'),
    ('claude', 'claude-opus-5-5', 'codex', 'codex', 'gpt-6.3-astra'),
    ('openai', 'gpt-6-luna', 'claude', 'claudeAgent', 'claude-haiku-5-5'),
    ('codex', 'gpt-6.2-sol', 'claude', 'claudeAgent', 'claude-sonnet-5-5'),
    ('codex', 'gpt-6.3-astra', 'claude', 'claudeAgent', 'claude-opus-5-5'),
])
def test_fallback_matches_other_provider_tier(routing, provider, model, target_provider, target_instance, target_model):
    assert routing.fallback_target(provider, model) == dict(
        provider=target_provider, providerInstanceId=target_instance, model=target_model)


@pytest.mark.parametrize('provider, model', [('custom', 'Opus'), ('codex', 'fixture')])
def test_fallback_requires_both_provider_and_tier(routing, provider, model):
    assert routing.fallback_target(provider, model) is None


TARGET = dict(provider='codex', providerInstanceId='codex', model='gpt-6.3-astra')


def attempt_row(**overrides):
    row = dict(task='744', stage='review', kind='review', expected=dict(repo='repo', scope='alpha'),
               provider='claude', model='claude-opus-5-5', outcome='open')
    return dict(row, **overrides)


def decision_has_label(decision, label):
    return isinstance(decision, dict) and decision.get('action') == label


@pytest.mark.parametrize('reserve,stage,kind,model', [
    (False, 'scene', 'design', 'gpt-6.3-astra'),
    (False, 'design', 'other', 'gpt-6.3-astra'),
    (True, 'scene', 'design', 'gpt-6.3-astra'),
    (False, 'backend', 'build', 'gpt-6.2-sol'),
])
def test_sonnet_fallback_preserves_visual_route(routing, reserve, stage, kind, model):
    rows = {'first': attempt_row(stage=stage, kind=kind, model='claude-sonnet-5-5')}

    assert routing.decide(rows, 'first', 'rate limit', reserve=reserve) == dict(
        action='switch', cause='limit', provider='codex', providerInstanceId='codex', model=model,
        from_provider='claude', from_model='claude-sonnet-5-5', same_family_review=False)


@pytest.mark.parametrize('attempt, error, switched, expected', [
    ('missing', 'test failed', True, 'unknown'), ('retry', 'test failed', True, 'not-limit'),
    ('retry', 'quota exceeded', True, 'already-switched'), ('retry', 'quota exceeded', False, 'no-target'),
])
def test_decide_applies_first_matching_guard(routing, attempt, error, switched, expected):
    rows = {'retry': attempt_row(provider='codex', model='fixture')}
    if switched:
        rows['original'] = attempt_row(outcome='limit', switched_to=TARGET.copy())
    original = deepcopy(rows)
    assert decision_has_label(routing.decide(rows, attempt, error), expected)
    assert rows == original


@pytest.mark.parametrize('stage, kind, builder, same_family', [
    ('review', 'other', 'anthropic', False), ('worker', 'validate', 'CODEX', True),
    ('validate', 'other', 'claudeAgent', False), ('review', 'review', 'claude', False),
    ('build', 'qa', 'codex', False),
])
def test_decide_reports_switch_and_same_family_review(routing, stage, kind, builder, same_family):
    rows = {'original': attempt_row(stage=stage, kind=kind)}
    original = deepcopy(rows)
    decision = routing.decide(rows, 'original', 'rate_limit_error', builder_provider=builder)
    expected = dict(TARGET, from_provider='claude', from_model='claude-opus-5-5', same_family_review=same_family)
    assert decision_has_label(decision, 'switch')
    assert {field: decision[field] for field in expected} == expected
    assert decision['same_family_review'] is same_family
    assert rows == original


@pytest.mark.parametrize('stage, kind', [('review', 'other'), ('worker', 'review')])
@pytest.mark.parametrize('builder', ['openai', None])
def test_review_fallback_requires_a_known_different_provider(routing, stage, kind, builder):
    rows = {'original': attempt_row(stage=stage, kind=kind)}
    assert routing.decide(rows, 'original', 'rate limit', builder_provider=builder) == {'action': 'no-target'}


@pytest.mark.parametrize('overrides', [
    {'task': 'another'}, {'stage': 'validate'},
    {'expected': {'repo': 'other-repo', 'scope': 'alpha'}},
    {'expected': {'repo': 'repo', 'scope': 'beta'}},
])
def test_decide_ignores_switch_from_different_logical_stage(routing, overrides):
    rows = {'original': attempt_row(), 'other': attempt_row(outcome='limit', switched_to=TARGET.copy(), **overrides)}
    assert decision_has_label(routing.decide(rows, 'original', 'quota exceeded', 'claude'), 'switch')


def test_split_uses_closed_window_and_groups_by_scope(routing):
    cutoff = datetime(2026, 11, 24, 12, tzinfo=timezone.utc).timestamp()
    closed = dict(outcome='failed', closed='2026-11-24T12:00:00Z')
    rows = {
        'at-cutoff': attempt_row(**closed, provider='OpenAI'),
        'older': attempt_row(outcome='failed', closed='2026-11-24T11:59:59Z'),
        'legacy': attempt_row(outcome='failed'), 'open': attempt_row(closed=closed['closed']),
        'other-provider': attempt_row(**closed, provider='custom', expected=dict(repo='repo', scope='beta')),
    }
    assert routing.split(rows, cutoff) == {
        'alpha': dict(claude=0, codex=1, other=0, flagged=[]),
        'beta': dict(claude=0, codex=0, other=1, flagged=[]),
    }


@pytest.mark.parametrize('provider, model, kind, flagged', [
    ('claudeAgent', 'claude-opus-5-5', 'build', True), ('anthropic', 'Fable', 'qa', True),
    ('claude', 'Opus', 'lookup', True), ('claude', 'Opus', 'summary', True),
    ('claude', 'Sonnet', 'build', False), ('claude', 'claude-haiku-5-5', 'build', False),
    ('claude', 'fixture', 'build', True), ('claude', 'gpt-6.2-sol', 'build', True),
    ('openai', 'gpt-6.3-astra', 'build', False),
    ('claude', 'Opus', 'design', False), ('claude', 'Opus', 'review', False),
    ('claude', 'Opus', 'validate', False), ('claude', 'Opus', 'other', False),
])
def test_split_flags_invalid_claude_build_models_and_judgment_on_codex_work(routing, provider, model, kind, flagged):
    rows = {'worker': attempt_row(provider=provider, model=model, kind=kind, outcome='limit',
                                  closed='2026-11-25T12:00:00Z')}
    expected = [dict(attempt='worker', stage='review', kind=kind, model=model)] if flagged else []
    assert routing.split(rows, 0)['alpha']['flagged'] == expected


@pytest.mark.parametrize('evidence, flagged', [
    ('Hard slice: repeated-failure: Prior fixes left the retry stale.\n'
     'Independent review: Codex Astra reviews the retry diff.', []),
    ('Hard slice: cross-boundary: Reconnect overwrites persisted state.',
     [dict(attempt='worker', stage='build', kind='build', model='Opus')]),
])
def test_split_checks_recorded_hard_slice_evidence_on_opus_builds(routing, evidence, flagged):
    row = attempt_row(stage='build', kind='build', model='Opus', outcome='accepted',
                      closed='2026-11-25T12:00:00Z', hard_slice=evidence)
    assert routing.split({'worker': row}, 0)['alpha']['flagged'] == flagged
