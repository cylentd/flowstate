"""EA inbox question/look rows carry the Flowstate question page link, matching `fs questions`."""
import json
from pathlib import Path

import pytest
from _ea_helpers import LOOKS, mapped, portfolio  # noqa: F401
from test_ea_portfolio import report

SKILLS = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("key", "configured"), [
    ("link_url", LOOKS),
    ("looks_url", LOOKS.rstrip("/")),
], ids=["link-url", "looks-url-no-slash"])
def test_ea_inbox_question_and_look_rows_carry_the_same_link_as_questions(mapped, key, configured):
    mapped.set_config({key: configured})
    steer = mapped.ask("--decision", "priority")
    look = mapped.ask("--decision", "look-direction")
    untyped = mapped.ask()
    box = json.loads(mapped.ok("ea-inbox", thread="ea"))
    by_id = {row["id"]: row["link"] for row in json.loads(mapped.ok("questions", "--json"))}
    assert [(row["id"], row["link"]) for row in box["ea_may_answer"]] == [(int(steer), f"{LOOKS}#{steer}")]
    assert [(row["id"], row["link"]) for row in box["ask_the_user"]] == [
        (int(look), f"{LOOKS}#{look}"), (int(untyped), f"{LOOKS}#{untyped}"),
    ]
    assert {row["id"]: row["link"] for row in (*box["ea_may_answer"], *box["ask_the_user"])} == by_id


def test_ea_inbox_non_question_rows_are_unchanged_without_configured_url(mapped):
    mapped.set_config({})
    item = mapped.ok("add", "--repo", "app", "--title", "Plain item")
    mapped.ok(*report("ev-1", "terminal", "Build done"), thread="orch")
    mapped.ok("challenge", item, "--decision-id", "d1", "--conflict", "c", "--evidence", "e",
              "--alternative", "a", "--override-cost", "o", "--evidence-ref", "bench.json", thread="orch")
    box = json.loads(mapped.ok("ea-inbox", thread="ea"))
    assert len(box["events"]) == 1 and "link" not in box["events"][0]
    assert len(box["challenges"]) == 1 and "link" not in box["challenges"][0]
    assert (box["ea_may_answer"], box["ask_the_user"]) == ([], [])


def test_ea_inbox_still_delivers_events_and_questions_when_no_url_is_set(mapped):
    mapped.set_config({})
    ask = mapped.ask("--decision", "look-direction")
    mapped.ok(*report("ev-1", "terminal", "Build done"), thread="orch")
    box = json.loads(mapped.ok("ea-inbox", thread="ea"))
    assert len(box["events"]) == 1
    assert [row["id"] for row in box["ask_the_user"]] == [int(ask)]
    assert "link" not in box["ask_the_user"][0]


def test_ea_skill_instructs_including_the_question_page_link_for_owner():
    text = (SKILLS / "ea/SKILL.md").read_text(encoding="utf-8")
    assert "ea-inbox" in text and "question page" in text and "`link`" in text
