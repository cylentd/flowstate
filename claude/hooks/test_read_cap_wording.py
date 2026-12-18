"""The read-cap denial says Lead, never Conductor (#711 wording)."""
import json

from test_conductor_read_cap import BIG_BYTES, CONDUCTOR, make_file, run_hook


def test_big_read_denial_says_lead_not_conductor(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, BIG_BYTES)}, CONDUCTOR)
    reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.startswith("Lead read capped")


def test_line_limit_denial_says_lead_not_conductor(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, 10), "limit": 2000}, CONDUCTOR)
    reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.startswith("Lead read capped")
