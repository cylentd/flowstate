"""A look item's yes covers the test rewrites it listed: the trailer the conductor writes passes freeze.py
in a repo without `freeze.approvals`, and covers only the test it names."""
from test_freeze import check, edit, frozen_template, repo  # noqa: F401

LOOK = "per look #12 (Owner, 2026-11-21)"


def test_look_trailer_passes_the_test_it_names_and_only_that_one(repo):  # noqa: F811
    edit(repo, "assert double(2) == 4", "assert double(2) == 5")
    edit(repo, 'assert EXPECTED["b"] == 2', 'assert EXPECTED["b"] == 3',
         f"redesign\n\nTest-Reapproved: tests/test_a.py::test_one {LOOK}\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1
    assert "changed  tests/test_a.py::test_two" in out
    assert "changed  tests/test_a.py::test_one" not in out
    edit(repo, 'assert EXPECTED["b"] == 3', 'assert EXPECTED["b"] == 4',
         f"more\n\nTest-Reapproved: tests/test_a.py::test_two {LOOK}\n")
    code, lines = check(repo)
    assert code == 0, lines
    assert LOOK in "\n".join(lines)
