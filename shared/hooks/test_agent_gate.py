"""Tests for agent_gate. Run: python test_agent_gate.py"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from agent_gate import decide, MODEL_UNSET, OPUS_BUILD, LOOKUP_TYPE  # noqa: E402


def call(desc, prompt="Do the task.", model=None, kind=None):
    inp = {"description": desc, "prompt": prompt}
    if model is not None:
        inp["model"] = model
    if kind is not None:
        inp["subagent_type"] = kind
    return inp


# (case name, tool_input, expected reason or None)
CASES = [
    # unset model on a generic agent inherits the session's Opus
    ("generic, model unset", call("Build the parser", kind="general-purpose"), MODEL_UNSET),
    ("type unset, model unset", call("Build the parser"), MODEL_UNSET),
    ("claude type, model unset", call("Build the parser", kind="claude"), MODEL_UNSET),
    # a typed agent's frontmatter sets its model
    ("builder, model unset", call("Build the parser", kind="builder"), None),
    ("reviewer, model unset", call("Review branch", kind="reviewer"), None),
    # fork ignores model
    ("fork, model unset", call("Try option B", kind="fork"), None),
    # generic + opus is for judgment only
    ("generic opus build", call("Implement settings page", model="opus", kind="general-purpose"), OPUS_BUILD),
    ("generic fable build", call("Fix the scraper", model="fable"), OPUS_BUILD),
    ("generic opus review", call("Review the branch diff", model="opus", kind="general-purpose"), None),
    ("generic opus root cause", call("Root-cause the flaky test", model="opus"), None),
    ("generic opus judgment only in prompt", call("Port fluid select", prompt="Review the spec, then build.",
                                                   model="opus"), OPUS_BUILD),
    ("generic opus backtest", call("Backtest WR vs worst defenses", model="opus"), None),
    ("generic opus blind playtest", call("Blind playtest play cards", model="opus"), None),
    ("generic opus rig build", call("Rig QB role on Pixi engine", model="opus"), OPUS_BUILD),
    ("generic opus QA", call("QA pass on the live app", model="opus"), None),
    ("generic opus sim run", call("Run the 12-team sims", model="opus"), None),
    ("generic opus 'simple' is not sim", call("Add a simple cache", model="opus"), OPUS_BUILD),
    ("generic sonnet build",call("Implement settings page", model="sonnet"), None),
    ("builder opus", call("Implement settings page", model="opus", kind="builder"), None),
    # read-only lookups go to a read-only type
    ("generic haiku lookup", call("Find where tokens load", model="haiku"), LOOKUP_TYPE),
    ("generic sonnet search", call("Search repos for TODO markers", model="sonnet"), LOOKUP_TYPE),
    ("generic lookup that writes", call("Find and fix the typo", prompt="Edit the file.", model="sonnet"), None),
    ("generic lookup with scratch script", call("Sweep transcripts", prompt="Write a Python script in your scratchpad.",
                                                 model="sonnet"), None),
    ("researcher lookup", call("Find where tokens load", kind="researcher"), None),
    ("Explore lookup", call("Find where tokens load", model="haiku", kind="Explore"), None),
    # lookup words count only at the start of the description
    ("generic build mentioning find", call("Build the find dialog", model="sonnet"), None),
]


@pytest.mark.parametrize("name, tool_input, reason", CASES, ids=[c[0] for c in CASES])
def test_decide_refuses_only_the_wrong_model_or_type(name, tool_input, reason):
    assert decide(tool_input) == reason


@pytest.mark.parametrize('model', [None, 'opus', 'claude-opus-4', 'fable', 'inherit', 'unknown'])
def test_routine_requires_allowed_model_even_on_typed_agent(model):
    assert decide(call('[routine] QA checklist', model=model, kind='builder'))


@pytest.mark.parametrize('model', ['sonnet', 'haiku'])
def test_routine_allows_explicit_cheap_route(model):
    assert decide(call('[routine] QA checklist', model=model, kind='builder')) is None


def test_routine_fork_cannot_inherit_parent():
    assert decide(call('[routine] QA checklist', model='sonnet', kind='fork'))


def test_routine_prefix_preserves_lookup_check():
    assert decide(call('[routine] Find paths', model='haiku')) == LOOKUP_TYPE


def test_null_fields_count_as_an_unset_model():
    assert decide({"prompt": None, "description": None}) == MODEL_UNSET


@pytest.mark.parametrize("model", ["fable", "claude-fable-5-2", "FABLE", " fable "])
def test_normal_native_fable_needs_grant(tmp_path, monkeypatch, model):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    request = call("Design the screen", model=model, kind="designer", prompt="Worker attempt: worker")
    assert "Fable grant" in decide(request)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
