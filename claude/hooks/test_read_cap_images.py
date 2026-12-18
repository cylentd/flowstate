"""A Lead never opens an image: one 38 KB capture costs ~13k tokens and is re-read every turn."""
import json

import pytest
from test_conductor_read_cap import BIG_BYTES, CONDUCTOR, denied, run_hook

IMAGE_SUFFIXES = [".png", ".jpg", ".jpeg", ".webp", ".gif"]
SMALL_IMAGE_BYTES = 5_000  # well under the byte cap: the suffix alone must deny


@pytest.mark.parametrize("suffix", IMAGE_SUFFIXES)
def test_conductor_image_read_is_denied_even_when_small(tmp_path, suffix):
    p = tmp_path / f"shot{suffix}"
    p.write_bytes(b"x" * SMALL_IMAGE_BYTES)
    r = run_hook(tmp_path, {"file_path": str(p)}, CONDUCTOR)
    assert denied(r)
    reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "image" in reason
    assert "taste-reviewer" in reason


@pytest.mark.parametrize("agent_type", ["taste-reviewer", "art-director", "researcher"])
def test_subagent_in_a_lead_session_may_read_an_image(tmp_path, agent_type):
    p = tmp_path / "shot.png"
    p.write_bytes(b"x" * SMALL_IMAGE_BYTES)
    caller = {"agent_id": "a1b2c3", "agent_type": agent_type}
    assert not denied(run_hook(tmp_path, {"file_path": str(p)}, CONDUCTOR, caller))


def test_lead_main_thread_image_read_is_denied_when_hook_input_names_no_agent(tmp_path):
    p = tmp_path / "shot.png"
    p.write_bytes(b"x" * SMALL_IMAGE_BYTES)
    assert denied(run_hook(tmp_path, {"file_path": str(p)}, CONDUCTOR, {"agent_id": None}))


def test_agent_type_without_agent_id_is_still_the_main_thread(tmp_path):
    p = tmp_path / "shot.png"
    p.write_bytes(b"x" * SMALL_IMAGE_BYTES)
    assert denied(run_hook(tmp_path, {"file_path": str(p)}, CONDUCTOR, {"agent_type": "lead"}))


def test_subagent_in_a_lead_session_may_read_a_big_file_whole(tmp_path):
    p = tmp_path / "big.txt"
    p.write_text("x" * BIG_BYTES, encoding="utf-8")
    assert not denied(run_hook(tmp_path, {"file_path": str(p)}, CONDUCTOR, {"agent_id": "a1"}))


def test_worker_image_read_passes(tmp_path):
    p = tmp_path / "shot.png"
    p.write_bytes(b"x" * SMALL_IMAGE_BYTES)
    assert not denied(run_hook(tmp_path, {"file_path": str(p)}))
