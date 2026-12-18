"""#1961: review against a written contract; narrow scope after two failed rounds."""
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parents[3]
REPO = SHARED.parent
PANEL = SHARED / "skills" / "review-panel" / "SKILL.md"
JUDGE = SHARED / "skills" / "review-panel" / "reference" / "judge.md"
LEAD = SHARED / "skills" / "lead" / "SKILL.md"
FAILED = SHARED / "skills" / "lead" / "reference" / "failed-reviews.md"
REVIEWER = REPO / "claude" / "agents" / "reviewer.md"
TEST_PLAN = SHARED / "skills" / "test-plan" / "SKILL.md"
CEILING_DOCS = [
    PANEL, FAILED, LEAD, SHARED / "model-routing.md", REPO / "claude" / "lead-core.md",
    SHARED / "skills" / "coordinator" / "SKILL.md",
    SHARED / "skills" / "flowstate" / "adapters" / "successor-card.md",
    SHARED / "skills" / "lead" / "evals" / "evals.json", SHARED / "orchestration-budget.md",
]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", [PANEL, JUDGE, LEAD, REVIEWER, TEST_PLAN], ids=lambda p: p.name)
def test_docs_name_the_review_contract(path: Path):
    text = read(path).lower()
    assert "review contract" in text
    assert "out-of-scope" in text


@pytest.mark.parametrize("path", CEILING_DOCS, ids=lambda p: p.name)
def test_third_failure_ceiling_is_gone(path: Path):
    text = read(path).lower()
    for old in ("3-fail ceiling", "three-fail ceiling", "third material", "three material"):
        assert old not in text


@pytest.mark.parametrize("path", [PANEL, FAILED, LEAD, SHARED / "orchestration-budget.md"], ids=lambda p: p.name)
def test_two_failed_rounds_narrow_scope(path: Path):
    text = read(path).lower()
    assert "narrow" in text
    assert "second failed" in text or "two failed" in text


def test_lead_orders_visible_features_first():
    text = read(LEAD).lower()
    assert "visible features first" in text
