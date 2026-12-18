"""#1390 U3: Impact & Test Plan brief warning and template guidance."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

REPO_ROOT = FLOWSTATE.parents[2]
LEAD_SKILL = REPO_ROOT / "shared" / "skills" / "lead" / "SKILL.md"
T3_WORKERS = FLOWSTATE / "adapters" / "t3-workers.md"

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import brief_lint  # noqa: E402

IMPACT_SECTION = """Impact & Test Plan:
- Files to touch: shared/skills/flowstate/scripts/flowstate_core/brief_lint.py
- Expected land lane / fallback risk: flowstate scoped lane (no shared run_suites.py edits)
- Lowest test layer: unit/CLI pytest on test_impact_test_plan.py
- Explicit skip/deferral: full run_suites.py deferred to land"""


@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    folder = tmp_path_factory.mktemp("checkout")
    env = sandbox_env(folder)
    for args in (
        ["init", "-q"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base"],
    ):
        subprocess.run(["git", *args], cwd=folder, env=env, check=True)
    return folder


@pytest.fixture
def start(tmp_path, checkout):
    env = sandbox_env(tmp_path)

    def attempt_start(attempt, text, *, kind="build", stage=None, task="1390",
                      provider="claude", model="claude-sonnet-4-6"):
        path = tmp_path / f"{attempt}-brief.md"
        path.write_text(text, encoding="utf-8")
        cmd = [FLOWSTATE / "scripts" / "flowstate.py", "attempt-start", attempt, "--task", task,
               "--stage", stage or kind, "--kind", kind, "--provider", provider, "--model", model,
               "--checkout", ".", "--scope", "flowstate", "--brief", path]
        return run(cmd, env, checkout)

    attempt_start.ledger = tmp_path / ".agent-conductor" / "ledger.json"
    return attempt_start


def test_build_brief_without_impact_plan_warns_non_blocking(start):
    done = start("1390-build-missing", "Attempt 1390-build-missing: implement feature.", kind="build")

    assert done.returncode == 0, done.stderr
    assert "Impact & Test Plan" in done.stderr
    assert "1390-build-missing" in json.loads(start.ledger.read_bytes())["attempts"]


def test_build_brief_with_impact_plan_is_silent(start):
    text = f"Attempt 1390-build-present: implement feature.\n\n{IMPACT_SECTION}\n"
    done = start("1390-build-present", text, kind="build")

    assert done.returncode == 0, done.stderr
    assert done.stderr == ""


def test_design_brief_warns_when_missing_and_silent_when_present(start):
    missing = start("1390-design-missing", "Attempt 1390-design-missing: design page.", kind="design")
    assert missing.returncode == 0, missing.stderr
    assert "Impact & Test Plan" in missing.stderr

    present_text = f"Attempt 1390-design-present: design page.\n\n## Impact & Test Plan\n- Files to touch: ui.tsx\n"
    present = start("1390-design-present", present_text, kind="design", task="1391")
    assert present.returncode == 0, present.stderr
    assert present.stderr == ""


@pytest.mark.parametrize("kind", ["review", "qa", "lookup", "summary"])
def test_non_build_design_brief_does_not_warn_without_impact_plan(start, kind):
    attempt = f"1390-{kind}-1"
    done = start(attempt, f"Attempt {attempt}: check candidate.", kind=kind)

    assert done.returncode == 0, done.stderr
    assert done.stderr == ""


@pytest.mark.parametrize(
    "heading",
    [
        "Impact & Test Plan:",
        "## Impact & Test Plan",
        "**Impact & Test Plan:**",
        "Impact and Test Plan:",
    ],
)
def test_impact_plan_heading_variants_suppress_warning(heading):
    text = f"Attempt 1390-b1: do work.\n{heading}\n- Files to touch: a.py\n"
    assert brief_lint.warnings(text, "build") == []


@pytest.mark.parametrize("doc_path", [LEAD_SKILL, T3_WORKERS], ids=["lead-skill", "t3-workers"])
def test_templates_document_four_line_impact_and_test_plan(doc_path: Path):
    text = doc_path.read_text(encoding="utf-8")
    assert "Impact & Test Plan" in text
    assert "Files to touch" in text
    assert "fallback risk" in text.lower()
    assert "Lowest test layer" in text
    assert "skip/deferral" in text.lower()


def test_refused_routing_attempt_start_omits_impact_plan_warning(start):
    done = start("1390-design-sol", "Attempt 1390-design-sol: design page.",
                 kind="design", provider="codex", model="gpt-6.2-sol")
    assert done.returncode == 2
    assert "Sol is unavailable" in done.stderr
    assert "Impact & Test Plan" not in done.stderr


def test_refused_play_gate_attempt_start_omits_impact_plan_warning(start):
    start.ledger.parent.mkdir(parents=True, exist_ok=True)
    items = [
        {"id": 1, "repo": "flowstate", "state": "queued", "depends_on": [2]},
        {"id": 2, "repo": "flowstate", "state": "queued", "gate": "play", "title": "Play check"},
    ]
    start.ledger.write_text(json.dumps({"items": items}), encoding="utf-8")
    done = start("1390-gated", "Attempt 1390-gated: build behind play gate.", kind="build", task="1")
    assert done.returncode == 2
    assert "play gate" in done.stderr
    assert "Impact & Test Plan" not in done.stderr
