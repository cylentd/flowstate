"""AC4 CLI integration. Read sweep evidence without changing any copy."""
import json

import pytest

from agent_storage_fixture import storage  # noqa: F401


def row(path, reason, outcome="keep"):
    action = {"removed": "remove", "saved": "save"}.get(outcome, outcome)
    return dict(repo="example", folder=path.name, path=str(path), branch=None,
                action=action, reason=reason, outcome=outcome)


def review(storage, rows):
    storage.report.write_text(json.dumps(dict(summary="stale", rows=rows)), encoding="utf-8")
    return json.loads(storage.success("review"))


def pairs(rows):
    return sorted((item["path"], item["reason"]) for item in rows)


def test_AC4_counts_observed_outcomes_and_omits_completed_copies(storage):
    rows = [row(storage.base / "a", "open ledger item"), row(storage.base / "b", "open T3 thread"),
            row(storage.base / "c", "locked", "skip"), row(storage.base / "d", "clean", "removed"),
            row(storage.base / "e", "dirty", "saved")]
    result = review(storage, rows)
    assert result["outcomes"] == {"keep": 2, "skip": 1, "removed": 1, "saved": 1}
    assert result["manual_review"] == []
    assert pairs(result["protected"]) == pairs(rows[:3])


@pytest.mark.parametrize("action,outcome", [("keep", "deferred"), ("remove", "deferred"),
                                             ("remove", "failed"), ("save", "failed")])
def test_AC4_unknown_outcome_is_counted_and_needs_review(storage, action, outcome):
    held = row(storage.base / "a", "clean")
    held.update(action=action, outcome=outcome, branch="feature")
    result = review(storage, [held])
    assert result["outcomes"] == {outcome: 1}
    assert pairs(result["manual_review"]) == pairs([held])
    assert result["protected"] == []


def test_AC4_manual_reasons_and_paths_preserved(storage):
    rows = [row(storage.base / "a", "kept: ignored files: only-copy.dat"),
            row(storage.base / "b", "kept: ignored files: only-copy.dat"),
            row(storage.base / "c", "kept: staged changes: draft"),
            row(storage.base / "d", "unclassified copy"),
            row(storage.base / "e", "outside known worktree homes", "skip")]
    result = review(storage, rows)
    assert pairs(result["manual_review"]) == pairs(rows)
    assert result["protected"] == []
    assert set(result) == {"outcomes", "manual_review", "protected"}
    assert all(set(item) == {"path", "reason"} for item in result["manual_review"])


def test_AC4_in_use_work_stays_protected(storage):
    rows = [row(storage.base / "a", "recent activity"),
            row(storage.base / "b", "in use by a running process", "skip"),
            row(storage.base / "c", "served by the dev server", "skip"),
            row(storage.base / "d", "mid-operation (rebase, merge, cherry-pick, revert or bisect)", "skip")]
    result = review(storage, rows)
    assert pairs(result["protected"]) == pairs(rows)
    assert result["manual_review"] == []
    assert all(set(item) == {"path", "reason"} for item in result["protected"])


def test_AC4_report_and_listed_copy_untouched(storage):
    draft = storage.base / "held" / "only-copy.dat"
    active = storage.base / "active" / "in-use.dat"
    for path, content in [(draft, b"draft"), (active, b"in progress")]:
        path.parent.mkdir()
        path.write_bytes(content)
    rows = [row(draft.parent, "kept: ignored files: only-copy.dat"), row(active.parent, "open T3 thread")]
    raw = json.dumps(dict(summary="held", rows=rows), indent=2).encode()
    storage.report.write_bytes(raw)
    before = storage.snapshot()
    result = json.loads(storage.success("review"))
    assert (pairs(result["manual_review"]), pairs(result["protected"])) == (pairs(rows[:1]), pairs(rows[1:]))
    assert storage.report.read_bytes() == raw
    assert (draft.read_bytes(), active.read_bytes()) == (b"draft", b"in progress")
    assert storage.snapshot() == before


def test_AC4_missing_report(storage):
    storage.rejected("report|sweep", "review")
    assert not storage.report.exists()


@pytest.mark.parametrize("raw", ["{", "[]", "{}", '{"summary":"x","rows":{}}',
                                 '{"summary":42,"rows":[]}', '{"rows":[]}', '{"summary":"x"}'])
def test_AC4_malformed_report_no_partial_results(storage, raw):
    storage.report.write_text(raw, encoding="utf-8")
    storage.rejected("report|sweep|rows|json", "review")
    assert storage.report.read_text(encoding="utf-8") == raw


@pytest.mark.parametrize("change", [{}, {"reason": None}, {"path": ""}, {"outcome": 42}])
def test_AC4_invalid_row_after_valid_row(storage, change):
    good = row(storage.base / "busy", "locked", "skip")
    bad = dict(good, **change) if change else {}
    assert_invalid_report(storage, [good, bad])


@pytest.mark.parametrize("field", ["repo", "folder", "action", "branch", "path", "outcome", "reason"])
@pytest.mark.parametrize("defect", ["missing", "wrong-type"])
def test_AC4_requires_well_typed_row_fields(storage, field, defect):
    bad = row(storage.base / "other", "locked", "skip")
    if defect == "missing":
        del bad[field]
    else:
        bad[field] = 42
    assert_invalid_report(storage, [row(storage.base / "busy", "locked", "skip"), bad])


def assert_invalid_report(storage, rows):
    raw = json.dumps(dict(summary="x", rows=rows))
    storage.report.write_text(raw, encoding="utf-8")
    storage.rejected("report|sweep|rows|json", "review")
    assert storage.report.read_text(encoding="utf-8") == raw
