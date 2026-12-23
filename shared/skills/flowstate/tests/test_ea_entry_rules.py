"""EA host entry contract and the ledger checks behind successor registration."""
from pathlib import Path
from shutil import copyfile
import subprocess
import sys

import pytest
from _ea_helpers import STALE, mapped, portfolio  # noqa: F401
from _fresh_helpers import sandbox_env

SKILLS = Path(__file__).resolve().parents[2]
SUCCESSOR = "mcp:launch:successor"
EA_FILES = ("flowstate/SKILL.md", "ea/SKILL.md", "flowstate/adapters/t3-ea.md")


def successor(world, *, sender="t3:ea", message="owner-request", thread=SUCCESSOR):
    return world("ea", "--session", f"EA t3:{thread}", "--replace", "--from-ea", sender,
                 "--authorized-by", message, thread=thread)


def test_ordinary_entry_keeps_the_exact_direct_user_command(mapped):
    adapter = (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")
    assert 'createdBy: "user"' in adapter and 'exact `/flowstate ea`' in adapter
    assert mapped.ok("ea", "--session", "EA t3:ea", thread="ea") == "ea t3:ea"


@pytest.mark.parametrize(("message", "rule"), [
    ("original-request", "explicitly requests a new EA thread"),
    ("successor-takeover", "explicitly takes over in the successor itself"),
])
def test_successor_records_the_verified_owner_request_and_live_ea(mapped, message, rule):
    result = successor(mapped, message=message)
    assert result.code == 0, result.err
    provenance = mapped.data()["executives"][f"t3:{SUCCESSOR}"]["root_provenance"]
    assert (provenance["from"], provenance["message"]) == ("t3:ea", message)
    assert rule in (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("sender", ["t3:orch", "t3:replacement", "t3:ea"])
def test_non_live_ea_launchers_are_refused(mapped, sender):
    mapped.ok("ea", "--session", "EA t3:replacement", "--replace", thread="replacement")
    if sender == "t3:replacement":
        mapped.edit(lambda data: data["executives"][sender].update(seen=STALE))
    before = mapped.path.read_bytes()
    assert "live mapped EA" in successor(mapped, sender=sender).err
    assert mapped.path.read_bytes() == before


def test_replaying_a_successor_request_is_refused(mapped):
    assert successor(mapped).code == 0
    before = mapped.path.read_bytes()
    result = successor(mapped, sender=f"t3:{SUCCESSOR}", thread="mcp:launch:another")
    assert "already used" in result.err
    assert mapped.path.read_bytes() == before


def test_agent_launch_cannot_use_the_ordinary_replacement_path(mapped):
    result = mapped("ea", "--session", f"EA t3:{SUCCESSOR}", "--replace", thread=SUCCESSOR)
    assert "verified successor" in result.err


@pytest.mark.parametrize("required", [
    "parentThreadId: null", "relationshipToParent: null", "delegatedFrom: null",
    'createdBy: "agent"', "senderThreadId", "non-guest", "forwarded", "quoted",
])
def test_adapter_requires_host_provenance_before_registration(required):
    assert required in (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")


def test_successor_entry_is_exclusive_to_ea():
    flowstate = (SKILLS / "flowstate/SKILL.md").read_text(encoding="utf-8")
    ea = (SKILLS / "ea/SKILL.md").read_text(encoding="utf-8")
    orchestrator = (SKILLS / "flowstate/adapters/t3-coordinator.md").read_text(encoding="utf-8")
    lead = (SKILLS / "flowstate/adapters/t3-start.md").read_text(encoding="utf-8")
    assert "verified EA successor" in flowstate and "verified EA successor" in ea
    assert 'createdBy` is `"user"' in orchestrator and "no-checkpoint" in orchestrator
    assert 'createdBy: "user"' in lead and "parentThreadId: null" in lead


@pytest.fixture(scope="module")
def isolated_ea_install(tmp_path_factory):
    temp = tmp_path_factory.mktemp("ea-install")
    home, checkout = temp / "home", temp / "flowstate"
    home.mkdir()
    env = sandbox_env(home)
    subprocess.run(["git", "clone", "--quiet", "--local", str(SKILLS.parents[1]), str(checkout)],
                   env=env, check=True)
    for entry in EA_FILES:
        copyfile(SKILLS / entry, checkout / "shared/skills" / entry)
    result = subprocess.run([sys.executable, str(checkout / "install.py"), "--user-home", str(home),
                             "--repo", str(checkout)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return home / ".agents/skills"


@pytest.mark.parametrize("entry", EA_FILES)
def test_isolated_install_exposes_the_current_ea_entry_rules(isolated_ea_install, entry):
    installed = isolated_ea_install / entry
    assert installed.read_bytes() == (SKILLS / entry).read_bytes()
