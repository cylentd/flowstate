"""A stranger's first run: install, file a goal, resume. One clean repo, a temp HOME, no conductors."""
import json
import subprocess

from _fresh_helpers import run, sandbox_env

GOAL = ["--repo", "project", "--title", "Add a login page", "--goal", "Users can sign in"]


def ledger_items(ledger):
    return json.loads(ledger("list", "--json").stdout)


def test_install_with_defaults_writes_a_repo_store_config_under_the_temp_home(installed_home):
    config = json.loads((installed_home / ".flowstate" / "config.json").read_text(encoding="utf-8"))

    assert config == {"store": "repo"}
    assert (installed_home / ".claude" / "skills" / "flowstate" / "SKILL.md").is_file()


def test_the_store_resolves_inside_the_repo_not_home(ledger, repo, installed_home):
    done = ledger("store-path")

    assert done.stdout.strip().replace("\\", "/") == (repo / ".flowstate").resolve().as_posix()
    assert installed_home.resolve() not in (repo / ".flowstate").resolve().parents


def test_a_linked_worktree_reads_the_same_repo_store(ledger, repo, installed_home, tmp_path):
    ledger("add", *GOAL)
    tree = tmp_path / "linked checkout"
    subprocess.run(["git", "worktree", "add", "--orphan", "-b", "work", str(tree)], cwd=repo, check=True)
    script = installed_home / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
    env = sandbox_env(installed_home)
    path = run([script, "store-path"], env, tree)
    items = run([script, "list", "--json"], env, tree)
    assert (path.returncode, items.returncode) == (0, 0), path.stderr + items.stderr
    assert path.stdout.strip() == ledger("store-path").stdout.strip()
    assert [(item["id"], item["title"]) for item in json.loads(items.stdout)] == [(1, "Add a login page")]


def test_an_ordinary_goal_is_filed_as_the_first_queued_item(ledger, repo):
    done = ledger("add", *GOAL)

    assert done.stdout.strip() == "1"
    assert [(i["id"], i["state"], i["title"], i["goal"]) for i in ledger_items(ledger)] == [
        (1, "queued", "Add a login page", "Users can sign in")]
    assert (repo / ".flowstate" / "ledger.json").is_file()


def test_the_store_is_git_ignored_so_the_repo_stays_clean(ledger, repo):
    ledger("add", *GOAL)

    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True)
    assert status.stdout.strip() == ""


def test_a_resumed_run_with_once_files_no_duplicate(ledger):
    first = ledger("add", "--once", *GOAL).stdout.strip()
    second = ledger("add", "--once", *GOAL).stdout.strip()

    assert (first, second) == ("1", "1")
    assert len(ledger_items(ledger)) == 1


def test_once_files_a_new_item_when_the_goal_differs(ledger):
    ledger("add", "--once", *GOAL)
    other = ledger("add", "--once", "--repo", "project", "--title", "Add a login page", "--goal", "Admins only")

    assert other.stdout.strip() == "2"


def test_using_the_ledger_writes_nothing_under_home(ledger, installed_home):
    before = sorted(p.relative_to(installed_home).as_posix() for p in installed_home.rglob("*"))

    ledger("add", *GOAL)
    ledger("brief", "--repo", "project")

    assert sorted(p.relative_to(installed_home).as_posix() for p in installed_home.rglob("*")) == before


def test_a_fresh_ledger_holds_no_registration_or_root_mark(ledger, repo):
    ledger("add", *GOAL)

    data = json.loads((repo / ".flowstate" / "ledger.json").read_text(encoding="utf-8"))
    assert data["conductors"] == {} and "coordinators" not in data


def test_a_lead_registered_without_a_coordinator_is_not_a_chain_root(ledger):
    ledger("hello", "--repo", "project", "--session", "Lead t3:abc", "--path", "project")

    done = ledger("chain", "t3:abc")

    assert done.returncode == 2
    assert "chain root the user did not mark" in done.stderr


def test_an_unregistered_thread_cannot_launch_a_lead(ledger):
    done = ledger("launch", "--by", "t3:nobody", "--to", "t3:lead", "--repo", "project",
                  "--path", "project", "--note", "go")

    assert done.returncode == 2
    assert "is not a registered orchestrator" in done.stderr
