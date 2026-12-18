"""The art-director role is defined, ordered in the visual pipeline and read by the taste-reviewer (#1519)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "claude/agents/art-director.md"
PIPELINE = ROOT / "shared/visual-pipeline.md"
SPEC_FIELDS = ("Target", "References", "Silhouette", "Palette", "Construction", "Must not look like", "Checklist")


def read(path):
    return path.read_text(encoding="utf-8")


def test_agent_is_opus_and_cannot_run_shell_or_edit_code():
    head = read(AGENT).split("---")[1]
    fields = dict(line.split(": ", 1) for line in head.strip().splitlines())
    assert fields["name"] == "art-director"
    assert fields["model"] == "opus"
    assert "Bash" not in fields["tools"] and "Edit" not in fields["tools"]


def test_agent_spec_names_every_field_the_taste_reviewer_scores():
    body = read(AGENT)
    assert [f for f in SPEC_FIELDS if f"**{f}" not in body] == []


def test_agent_directs_before_code_and_after_each_iterate():
    body = read(AGENT)
    assert "Keyframe approval" in body
    assert "at most 5 concrete changes" in body


def test_pipeline_orders_art_direction_before_the_build_and_the_taste_check():
    section = read(PIPELINE).split("## Art direction", 1)[1].split("\n## ", 1)[0]
    steps = ["art-director spec", "keyframes", "art-director keyframe approval", "designer build", "taste-reviewer"]
    positions = [section.index(step) for step in steps]
    assert positions == sorted(positions)
    assert "pure layout" in section


def test_taste_reviewer_scores_against_the_spec_checklist_when_one_exists():
    text = read(ROOT / "claude/agents/taste-reviewer.md")
    assert "art-director spec" in text and "Checklist" in text


def test_routing_and_look_flow_name_the_role():
    assert "art-director" in read(ROOT / "shared/model-routing.md")
    assert "art-director" in read(ROOT / "shared/skills/lead/reference/asks.md")
