"""looks_text: the look page shows the title once, so a question or note that restates it loses that part."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import looks_api  # noqa: E402
import looks_text  # noqa: E402

GIANT_TITLE = ("Giant entrance: still ears, 5.5 s rise through the ground (rumble, break-out, heave in lurches, "
               "landing thump) with dirt clods and dust; no balloon")
GIANT_URL = "https://host.example/valley-giant-entrance"
GIANT_ASK = f"Walk toward the far-hill ears: {GIANT_URL}"
GIANT_RESTATE = ("Giant entrance: still ears, then a 5.5 s rise through the ground (rumble, break-out, heave, "
                 "landing thump, dirt and dust).")


@pytest.mark.parametrize("question, title, expected", [
    (f"{GIANT_RESTATE} {GIANT_ASK}", GIANT_TITLE, GIANT_ASK),
    ("Tree pass. Which bark?", "Tree pass", "Which bark?"),
    ("Is the bark too dark on the tree pass? Compare it with the old one.", "Tree pass",
     "Is the bark too dark on the tree pass? Compare it with the old one."),
    ("Walk to https://a.b.example/x.y now. Then pick.", "Other thing", "Walk to https://a.b.example/x.y now. Then pick."),
    ("It rises 5.5 s after the hill. Done?", "Unrelated", "It rises 5.5 s after the hill. Done?"),
    ("Giant entrance: still ears. Giant entrance rise.", GIANT_TITLE, ""),
    ("Tree pass\nWhich bark?", "Tree pass", "Which bark?"),
    ("Tree pass. a) warm b) cool", "Tree pass", ""),
    ("Tree pass. Which bark? a) warm b) cool", "Tree pass", "Which bark?"),
    ("", "Tree pass", ""),
    ("Which bark?", "", "Which bark?"),
    ("Is the bark colour right on the tree pass?", "Bark colour on the tree pass",
     "Is the bark colour right on the tree pass?"),  # a question that reuses the title's words is still the ask
])
def test_question_text(question, title, expected):
    assert looks_text.question_text(question, title) == expected


@pytest.mark.parametrize("note, title, expected", [
    ("Tree pass\n9cf0da96 on 83a5c23d", "Tree pass", "9cf0da96 on 83a5c23d"),
    ("Tree pass", "Tree pass", ""),
    ("", "Tree pass", ""),
    ("Other first line\nTree pass", "Tree pass", "Other first line\nTree pass"),
    (f"{GIANT_RESTATE}\n9cf0da96 on 83a5c23d", GIANT_TITLE, "9cf0da96 on 83a5c23d"),
    ("Giant entrance rise. Giant entrance ears.", GIANT_TITLE, "Giant entrance ears."),
    ("Giant entrance rise. Giant entrance ears.\n", GIANT_TITLE, "Giant entrance ears."),
])
def test_note_text(note, title, expected):
    assert looks_text.note_text(note, title) == expected


def test_looks_api_still_exposes_the_helpers():
    assert looks_api.parse_options is looks_text.parse_options
    assert looks_api.question_text is looks_text.question_text
    assert looks_api.note_text is looks_text.note_text
