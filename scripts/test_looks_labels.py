"""Option runs that ignore stray numbers, and capture labels."""
import datetime

import pytest

import looks_api
from looks_text import capture_label, parse_options, question_text

Q467 = ("Trees round 5. Cherry: lit pads Lab: http://x/a and http://x/b "
        "a) both good, land with the sky b) round 6: paler cherry highlight, softer oak clump outline "
        "c) cherry round 6 only, oak good")


def test_stray_number_is_not_an_option():
    assert [o["key"] for o in parse_options(Q467)] == ["a", "b", "c"]


def test_option_text_stops_at_next_mark():
    assert parse_options(Q467)[0]["text"] == "both good, land with the sky"


def test_question_text_keeps_paragraph_before_a():
    assert question_text(Q467, "") == "Trees round 5. Cherry: lit pads Lab: http://x/a and http://x/b"


def test_no_letter_run_gives_no_options():
    assert parse_options("Trees round 5. Looks fine?") == []


@pytest.mark.parametrize("q", ["1) x 2) y", "1. x 2. y"])
def test_numeric_run(q):
    assert [o["key"] for o in parse_options(q)] == ["1", "2"]


def test_letters_out_of_order_give_none():
    assert parse_options("b) x a) y") == []


@pytest.mark.parametrize("q, keys", [
    ("Trees round 5. a) land b) another round", ["a", "b"]),   # the stray mark sits right before a)
    ("a) land round 5. b) try round 6", ["a", "b"]),
])
def test_a_stray_mark_never_hides_the_run_after_it(q, keys):
    assert [o["key"] for o in parse_options(q)] == keys


def test_a_stray_a_before_the_real_run_stays_text():
    assert [o["text"] for o in parse_options("Plan a) is odd. a) x b) y")] == ["x", "y"]


def test_the_wake_post_sends_a_plain_user_agent(monkeypatch):
    seen = {}

    class Reply:
        status = 202
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(request, timeout):
        seen["agent"] = request.get_header("User-agent")
        return Reply()
    monkeypatch.setattr(looks_api.urllib.request, "urlopen", fake_urlopen)
    assert looks_api.wake_post("https://relay.t3.codes/x", {"repo": "r", "count": 1}) == 202
    assert seen["agent"] == looks_api.WAKE_AGENT
    assert "urllib" not in seen["agent"].lower()


def test_letters_win_over_numbers():
    assert [o["key"] for o in parse_options("1) one a) x b) y")] == ["a", "b"]


@pytest.mark.parametrize("name,label", [
    ("cherry-close-back-round4.png", "Cherry close back round 4"),
    ("oak-close-r4-vs-r5.png", "Oak close round 4 vs round 5"),
    ("cherry-close-d7.6-round5.png", "Cherry close d7.6 round 5"),
    ("IMG_0001.png", "IMG 0001"),
    ("door4-bar4.png", "Door4 bar4"),
])
def test_capture_label(name, label):
    assert capture_label(name) == label


def test_payload_capture_has_label(monkeypatch):
    item = {"id": 1, "repo": "r", "title": "t", "question": "q"}
    monkeypatch.setattr(looks_api, "capture_paths", lambda it, data: ["/x/oak-round4.png"])
    payload = looks_api.build_item(item, {}, datetime.datetime(2026, 1, 1))
    assert payload["captures"][0]["label"] == "Oak round 4"
