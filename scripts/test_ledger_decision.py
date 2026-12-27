"""Decision fields on ledger items (ledger #555, Owner 2026-11-21): structured options with effect,
cost and a recommendation; labelled captures; priority and goal. Old items carry none of them.

Run: python -m pytest scripts/test_ledger_decision.py
"""
import json
import os

import pytest

from test_conductor_ledger import _add, _items, _ok, _run

BRIEF = dict(environment="Preview", build="v17", baseline="Staging unknown", changes="Brighter door",
             excluded="No audio", issues="Flicker", device="Phone", tested="Desktop only",
             checks=[dict(action="Open the door", expect="Hall lights up")])

OPTIONS = [
    {"key": "a", "text": "land the tuned numbers", "effect": "waves end sooner", "cost": "3 tests rewritten",
     "recommended": True, "why": "the bot wins 100%"},
    {"key": "b", "text": "keep D1 numbers"},
]


def _park(tmp_path, *extra):
    _add(tmp_path, "r", "t")
    return _run(tmp_path, "ask", "1", "--question", "q", "--taste-exempt", "fixture paths, no real images", *extra)


def test_ask_stores_authored_status_copy_separately_from_question(tmp_path):
    result = _park(tmp_path, "--status-summary", "Ship the preview?", "--status-why", "Unblocks review",
                   "--status-cost", "One day")
    assert result.returncode == 0, result.stderr
    item = _items(tmp_path)[0]
    assert item["question"] == "q"
    assert item["status_summary"] == {"question": "Ship the preview?", "why": "Unblocks review", "cost": "One day"}


def test_reasking_without_status_copy_clears_the_previous_summary(tmp_path):
    result = _park(tmp_path, "--status-summary", "First decision?")
    assert result.returncode == 0, result.stderr
    _ok(tmp_path, "ask", "1", "--question", "Different decision?")
    assert "status_summary" not in _items(tmp_path)[0]


def test_ask_rejects_status_impact_without_a_summary(tmp_path):
    result = _park(tmp_path, "--status-why", "Unblocks review")
    assert (result.returncode, result.stderr.strip()) == (
        2, "conductor-ledger: --status-summary is required with --status-why or --status-cost",
    )
    assert "status_summary" not in _items(tmp_path)[0]


def test_ask_stores_structured_options_with_missing_fields_filled_empty(tmp_path):
    r = _park(tmp_path, "--options", json.dumps(OPTIONS))
    assert r.returncode == 0, r.stderr
    assert _items(tmp_path)[0]["options"] == [
        OPTIONS[0],
        {"key": "b", "text": "keep D1 numbers", "effect": "", "cost": "", "recommended": False, "why": ""},
    ]


def test_ask_reads_options_from_a_json_file(tmp_path):
    path = tmp_path / "opts.json"
    path.write_text(json.dumps(OPTIONS), encoding="utf-8")
    assert _park(tmp_path, "--options", str(path)).returncode == 0
    assert [o["key"] for o in _items(tmp_path)[0]["options"]] == ["a", "b"]


@pytest.mark.parametrize("play", [None, "/preview", "http://play.example/preview", "https://"])
def test_ask_refuses_a_testable_option_without_an_absolute_https_play_link(tmp_path, play):
    option = dict(OPTIONS[0], test=True)
    if play is not None:
        option["play"] = play
    result = _park(tmp_path, "--options", json.dumps([option]))
    assert (result.returncode, result.stderr.splitlines()) == (
        2, ["conductor-ledger: option a needs an absolute https:// URL in play"],
    )


@pytest.mark.parametrize("label", ["a", "A"])
def test_ask_requires_a_play_link_for_the_option_named_by_a_capture(tmp_path, label):
    result = _park(tmp_path, "--capture-as", label, "/c/a.png", "--options", json.dumps(OPTIONS))
    assert (result.returncode, result.stderr.splitlines()) == (
        2, ["conductor-ledger: option a needs an absolute https:// URL in play"],
    )


def test_ask_accepts_a_play_link_and_leaves_the_other_option_optional(tmp_path):
    play = "https://play.example/preview?a=1#scene"
    options = [dict(OPTIONS[0], test=True, play=play, brief=BRIEF), OPTIONS[1]]
    result = _park(tmp_path, "--capture-as", "a", "/c/a.png", "--options", json.dumps(options))
    assert result.returncode == 0, result.stderr
    assert [option.get("play") for option in _items(tmp_path)[0]["options"]] == [play, None]
    assert _items(tmp_path)[0]["options"][0]["brief"] == BRIEF


@pytest.mark.parametrize("bad", [None, {}, dict(BRIEF, baseline=" "), dict(BRIEF, tested=False),
                                 dict(BRIEF, checks=[]), dict(BRIEF, checks=BRIEF["checks"] * 4),
                                 dict(BRIEF, checks=[{"action": "Run"}]), dict(BRIEF, private="secret")])
def test_each_play_link_requires_its_own_valid_brief(tmp_path, bad):
    options = [dict(OPTIONS[0], play="https://example.test/a", brief=BRIEF),
               dict(OPTIONS[1], play="https://example.test/b", test=False, brief=bad)]
    result = _park(tmp_path, "--options", json.dumps(options))
    assert (result.returncode, "option b" in result.stderr, "brief" in result.stderr) == (2, True, True)
    assert "options" not in _items(tmp_path)[0]


@pytest.mark.parametrize("change", [dict(build="another"), dict(environment="Production")])
@pytest.mark.parametrize("alias", ["example.test/a", "EXAMPLE.test:443/./a", "example.test/b/%2e./a"])
def test_shared_play_rejects_conflicting_identity(tmp_path, alias, change):
    options = [dict(OPTIONS[0], play="https://example.test/a", brief=BRIEF),
               dict(OPTIONS[1], play="https://" + alias, brief=dict(BRIEF, **change))]
    result = _park(tmp_path, "--options", json.dumps(options))
    assert (result.returncode, "conflicting" in result.stderr) == (2, True)
    assert "options" not in _items(tmp_path)[0]


@pytest.mark.parametrize("suffix", ["", "?version=2", "/more", "/"])
def test_play_choices_keep_their_checks(tmp_path, suffix):
    play = "https://example.test/a"
    other = dict(BRIEF, build="another" if suffix else BRIEF["build"], checks=[dict(action="Turn", expect="Light")])
    options = [dict(OPTIONS[0], play=play, brief=BRIEF), dict(OPTIONS[1], play=play + suffix, brief=other)]
    result = _park(tmp_path, "--options", json.dumps(options))
    assert result.returncode == 0, result.stderr
    assert [o["brief"] for o in _items(tmp_path)[0]["options"]] == [BRIEF, other]


@pytest.mark.parametrize("left,right", [
    ("example.test", "example.test/"),
    ("%65xample.test/a", "example.test/a"),
    ("[0:0:0:0:0:0:0:1]/a", "[::1]/a"),
    ("example.test/caf\u00e9?q=\u00e9", "example.test/caf%C3%A9?q=%C3%A9"),
])
def test_browser_url_aliases_cannot_disagree(tmp_path, left, right):
    options = [dict(OPTIONS[0], play="https://" + left, brief=BRIEF),
               dict(OPTIONS[1], play="https://" + right, brief=dict(BRIEF, build="another"))]
    result = _park(tmp_path, "--options", json.dumps(options))
    assert (result.returncode, "conflicting" in result.stderr) == (2, True)


def test_play_without_brief_is_refused(tmp_path):
    option = dict(OPTIONS[0], play="https://example.test/a")
    result = _park(tmp_path, "--options", json.dumps([option]))
    assert (result.returncode, "brief" in result.stderr) == (2, True)


@pytest.mark.parametrize("length, exit_code", [(80, 0), (81, 2)])
def test_ask_enforces_the_title_limit(tmp_path, length, exit_code):
    _add(tmp_path, "r", "x" * length)
    result = _run(tmp_path, "ask", "1", "--question", "Which approach?")
    expected = ["conductor-ledger: ask title must be 80 characters or fewer"] if exit_code else []
    assert (result.returncode, result.stderr.splitlines()) == (exit_code, expected)


@pytest.mark.parametrize("options, message", [
    ([{"key": "a", "text": "x", "recommended": True}], "option a is recommended but has no why"),
    ([dict(OPTIONS[0]), dict(OPTIONS[0], key="b")], "only one option can be recommended"),
    ([{"key": "a"}], "option a needs key and text"),
    ([{"key": "a", "text": "x", "price": "1"}], "option a has unknown field price"),
    ([{"key": "a", "text": "x"}, {"key": "a", "text": "y"}], "option key a appears twice"),
    ({"key": "a"}, "--options must be a JSON list"),
    ([{"key": "a", "text": "x", "recommended": "true", "why": "w"}], "option a: recommended must be true or false"),
    ([{"key": None, "text": "x"}], "option ? needs key and text"),
    ([{"key": "a", "text": "x", "effect": {"see": 1}}], "option a: effect must be text"),
    ([{"key": 1, "text": "x"}], "option 1: key must be text"),
])
def test_ask_refuses_malformed_options_and_names_the_problem(tmp_path, options, message):
    r = _park(tmp_path, "--options", json.dumps(options))
    assert (r.returncode, message in r.stderr) == (2, True), r.stderr
    assert "options" not in _items(tmp_path)[0]


def test_ask_refuses_options_that_are_not_json(tmp_path):
    r = _park(tmp_path, "--options", "a) yes b) no")
    assert r.returncode == 2
    assert "--options is not JSON or a JSON file" in r.stderr


def test_capture_as_adds_the_path_to_captures_and_its_label_to_capture_labels(tmp_path):
    r = _park(tmp_path, "--capture", "/c/all", "--capture-as", "now", "/c/now.png", "--capture-as", "a", "/c/a.png")
    assert r.returncode == 0, r.stderr
    item = _items(tmp_path)[0]
    assert item["captures"] == [os.path.abspath(p) for p in ("/c/all", "/c/now.png", "/c/a.png")]
    assert item["capture_labels"] == {os.path.abspath("/c/now.png"): "now", os.path.abspath("/c/a.png"): "a"}


@pytest.mark.parametrize("label", ["x" * 13, ""])
def test_capture_as_refuses_an_empty_label_or_one_over_the_cap(tmp_path, label):
    r = _park(tmp_path, "--capture-as", label, "/c/a.png")
    assert r.returncode == 2
    assert "capture label must be 1 to 12 characters" in r.stderr


def test_capture_as_accepts_a_label_at_the_cap(tmp_path):
    assert _park(tmp_path, "--capture-as", "x" * 12, "/c/a.png").returncode == 0
    assert list(_items(tmp_path)[0]["capture_labels"].values()) == ["x" * 12]


def test_a_re_ask_without_options_or_labels_clears_the_old_ones(tmp_path):
    assert _park(tmp_path, "--options", json.dumps(OPTIONS), "--capture-as", "now", "/c/n.png").returncode == 0
    _ok(tmp_path, "ask", "1", "--question", "q2")
    item = _items(tmp_path)[0]
    assert (item["options"], item["capture_labels"]) == ([], {})


def test_add_and_set_store_priority_and_goal(tmp_path):
    _add(tmp_path, "r", "t", "--priority", "1", "--goal", "G6 perf")
    _ok(tmp_path, "set", "1", "--priority", "3")
    item = _items(tmp_path)[0]
    assert (item["priority"], item["goal"]) == (3, "G6 perf")


def test_an_item_added_without_priority_or_goal_has_neither_field(tmp_path):
    _add(tmp_path, "r", "t")
    assert {"priority", "goal"}.isdisjoint(_items(tmp_path)[0])


def test_priority_outside_one_to_three_is_refused(tmp_path):
    r = _run(tmp_path, "add", "--repo", "r", "--title", "t", "--priority", "4")
    assert r.returncode == 2
    assert "argument --priority: invalid choice" in r.stderr


def test_ask_reads_options_from_a_utf8_bom_json_file(tmp_path):
    path = tmp_path / "opts-bom.json"
    path.write_bytes(json.dumps(OPTIONS).encode("utf-8-sig"))
    result = _park(tmp_path, "--options", str(path))
    assert result.returncode == 0, result.stderr
    assert [o["key"] for o in _items(tmp_path)[0]["options"]] == ["a", "b"]


def test_set_needs_owner_without_ask_record_warns_to_use_ask(tmp_path):
    _add(tmp_path, "r", "t")
    result = _run(tmp_path, "set", "1", "--state", "needs-david")
    assert result.returncode == 0
    assert _items(tmp_path)[0]["state"] == "needs-david"
    assert "flowstate.py ask 1" in result.stderr


def test_set_needs_owner_with_open_ask_record_does_not_warn(tmp_path):
    assert _park(tmp_path, "--options", json.dumps(OPTIONS)).returncode == 0
    result = _run(tmp_path, "set", "1", "--state", "needs-david", "--note", "re-confirming")
    assert result.returncode == 0
    assert result.stderr == ""
