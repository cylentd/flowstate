"""Exercise the shipped Stop hook with an actual EA → Orchestrator → Lead launch chain."""
import json
import subprocess
import sys

import pytest
from _ea_helpers import STALE, portfolio  # noqa: F401
from _fresh_helpers import FLOWSTATE, sandbox_env


@pytest.fixture
def launched_lead(portfolio):  # noqa: F811
    world = portfolio
    root = world.roots["app"]
    host = ("--environment-id", "local", "--project-id", "app")
    world.ok("portfolio-add", "--path", root, *host, thread="ea")
    world.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    launch = json.loads(world.ok("launch-orchestrator", "prepare", "--path", root,
                                "--authorized-by", "launch-message", thread="ea"))
    world.ok("launch-orchestrator", "register", launch["id"], "--to", "t3:fresh", *host, thread="ea")
    world.ok("launch", "--by", "t3:fresh", "--to", "t3:fresh-lead", "--repo", "app", "--path", root,
             "--replace", "--note", "Deliver app", thread="fresh")
    assert "t3:ea" in world.ok("chain", "t3:fresh-lead", thread="fresh-lead")
    return world


def test_ea_descended_lead_cannot_end_idle_with_ready_work(launched_lead, tmp_path):
    item = launched_lead.ok("add", "--repo", "app", "--title", "Ready work")
    env = dict(sandbox_env(tmp_path), FLOWSTATE_DIR=str(launched_lead.store), T3CODE_THREAD_ID="fresh-lead")
    hook = FLOWSTATE / "hooks" / "lead_reply_guard.py"
    result = subprocess.run([sys.executable, str(hook)], env=env, cwd=launched_lead.roots["app"],
                            input=json.dumps({"last_assistant_message": "All caught up."}), capture_output=True,
                            text=True, encoding="utf-8", timeout=10, check=True)

    response = json.loads(result.stdout)
    assert response["decision"] == "block"
    assert f"#{item} Ready work" in response["reason"]
