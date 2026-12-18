"""A bare repo name resolves under ~/Github first, then under its sibling ~/Projects."""
from test_conductor_context import make_world, run_hook


def add_project(tmp_path, repo, line):
    folder = tmp_path / "Projects" / repo
    folder.mkdir(parents=True)
    (folder / "VISION.md").write_text(line + "\n", encoding="utf-8")
    return folder


def test_bare_name_found_only_under_projects_reads_its_vision(tmp_path):
    github, ledger = make_world(tmp_path)
    folder = add_project(tmp_path, "paper-desk", "projects vision line")
    r = run_hook({"CLAUDE_CONDUCTOR": "paper-desk", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "projects vision line" in r.stdout
    assert f"Repo path: {folder}" in r.stdout


def test_same_name_under_both_roots_keeps_github(tmp_path):
    github, ledger = make_world(tmp_path)
    add_project(tmp_path, "demo", "projects vision line")
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert "repo line 0" in r.stdout
    assert "projects vision line" not in r.stdout
    assert f"Repo path: {github / 'demo'}" in r.stdout


def test_an_explicit_path_wins_over_a_same_named_projects_folder(tmp_path):
    github, ledger = make_world(tmp_path)
    add_project(tmp_path, "paper-desk", "projects vision line")
    elsewhere = tmp_path / "elsewhere" / "paper-desk"
    elsewhere.mkdir(parents=True)
    (elsewhere / "VISION.md").write_text("elsewhere vision line\n", encoding="utf-8")
    r = run_hook({"CLAUDE_CONDUCTOR": "paper-desk", "CLAUDE_CONDUCTOR_PATH": str(elsewhere),
                  "CONDUCTOR_GITHUB_DIR": str(github), "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert "elsewhere vision line" in r.stdout
    assert "projects vision line" not in r.stdout
    assert f"Repo path: {elsewhere}" in r.stdout


def test_name_under_neither_root_still_names_the_github_path(tmp_path):
    github, ledger = make_world(tmp_path)
    r = run_hook({"CLAUDE_CONDUCTOR": "ghost", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert f"Repo path: {github / 'ghost'}" in r.stdout
