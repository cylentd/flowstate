"""Tests for conductor-context.py, the SessionStart hook for conductor sessions."""
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).with_name("conductor-context.py")


def make_world(tmp_path, repo="demo", ledger_body=None, global_lines=3, repo_lines=3):
    github = tmp_path / "Github"
    (github / "agent-config" / "shared").mkdir(parents=True)
    (github / repo).mkdir()
    (github / "agent-config" / "shared" / "VISION.md").write_text(
        "\n".join(f"global line {i}" for i in range(global_lines)) + "\n", encoding="utf-8")
    if repo_lines is not None:
        (github / repo / "VISION.md").write_text(
            "\n".join(f"repo line {i}" for i in range(repo_lines)) + "\n", encoding="utf-8")
    ledger = tmp_path / "fake-ledger.py"
    if ledger_body is None:
        ledger_body = (
            "import sys\n"
            "print('BRIEF ' + ' '.join(sys.argv[1:]))\n"
        )
    ledger.write_text(ledger_body, encoding="utf-8")
    return github, ledger


def run_hook(env_extra, payload=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_CONDUCTOR", "CLAUDE_CONDUCTOR_PATH", "CONDUCTOR_LEDGER_CMD",
                        "CONDUCTOR_GITHUB_DIR", "T3CODE_THREAD_ID", "AGENT_CONDUCTOR_DIR")}
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload or {"hook_event_name": "SessionStart", "source": "startup"}),
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
    )


def test_no_env_no_output(tmp_path):
    github, ledger = make_world(tmp_path)
    r = run_hook({"CONDUCTOR_GITHUB_DIR": str(github), "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert r.stdout == ""


def test_env_set_adds_brief_visions_and_skill_line(tmp_path):
    github, ledger = make_world(tmp_path)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "BRIEF brief --repo demo" in r.stdout
    assert "global line 0" in r.stdout
    assert "repo line 0" in r.stdout
    assert "You are the demo conductor: load the conductor skill." in r.stdout


def test_repo_outside_github_reads_vision_from_its_path(tmp_path):
    github, ledger = make_world(tmp_path, repo_lines=None)
    elsewhere = tmp_path / "V" / "story_studio"
    elsewhere.mkdir(parents=True)
    (elsewhere / "VISION.md").write_text("studio line 0\n", encoding="utf-8")
    r = run_hook({"CLAUDE_CONDUCTOR": "story_studio", "CLAUDE_CONDUCTOR_PATH": str(elsewhere),
                  "CONDUCTOR_GITHUB_DIR": str(github), "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "studio line 0" in r.stdout
    assert f"Repo path: {elsewhere}" in r.stdout


def test_missing_ledger_script_still_exits_zero_with_visions(tmp_path):
    github, _ = make_world(tmp_path)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(tmp_path / "nope.py")})
    assert r.returncode == 0
    assert "BRIEF" not in r.stdout
    assert "global line 0" in r.stdout
    assert "repo line 0" in r.stdout
    assert "load the conductor skill" in r.stdout


def test_failing_ledger_script_is_skipped_silently(tmp_path):
    github, ledger = make_world(
        tmp_path, ledger_body="import sys\nprint('PARTIAL')\nsys.exit(1)\n")
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "PARTIAL" not in r.stdout
    assert "global line 0" in r.stdout


def test_missing_repo_vision_is_fine(tmp_path):
    github, ledger = make_world(tmp_path, repo_lines=None)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "global line 0" in r.stdout
    assert "repo line" not in r.stdout
    assert "load the conductor skill" in r.stdout


def test_each_part_capped_at_60_lines(tmp_path):
    big = "for i in range(200):\n    print(f'brief row {i}')\n"
    github, ledger = make_world(tmp_path, ledger_body=big, global_lines=200, repo_lines=200)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "brief row 59" in r.stdout and "brief row 60" not in r.stdout
    assert "global line 59" in r.stdout and "global line 60" not in r.stdout
    assert "repo line 59" in r.stdout and "repo line 60" not in r.stdout


def _recording_ledger(tmp_path, hello_exit=0):
    calls = tmp_path / "calls.txt"
    body = (
        "import sys\n"
        f"open({str(calls)!r}, 'a', encoding='utf-8').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1] == 'hello':\n"
        f"    sys.exit({hello_exit})\n"
        "print('BRIEF ' + ' '.join(sys.argv[1:]))\n"
    )
    return body, calls


def test_hook_says_hello_before_the_brief(tmp_path):
    body, calls = _recording_ledger(tmp_path)
    github, ledger = make_world(tmp_path, ledger_body=body)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "hello --repo demo --session conductor-demo",
        "brief --repo demo",
    ]
    assert "BRIEF brief --repo demo" in r.stdout


def test_failing_hello_does_not_stop_the_brief_or_the_exit_code(tmp_path):
    body, calls = _recording_ledger(tmp_path, hello_exit=1)
    github, ledger = make_world(tmp_path, ledger_body=body)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert "BRIEF brief --repo demo" in r.stdout
    assert "load the conductor skill" in r.stdout


def test_no_hello_when_no_conductor_env(tmp_path):
    body, calls = _recording_ledger(tmp_path)
    github, ledger = make_world(tmp_path, ledger_body=body)
    r = run_hook({"CONDUCTOR_GITHUB_DIR": str(github), "CONDUCTOR_LEDGER_CMD": str(ledger)})
    assert r.returncode == 0
    assert not calls.exists()


def test_hello_uses_the_same_ledger_store_override(tmp_path):
    store = tmp_path / "store"
    body = (
        "import os, sys\n"
        f"open({str(tmp_path / 'envs.txt')!r}, 'a').write(os.environ.get('AGENT_CONDUCTOR_DIR', '') + '\\n')\n"
        "print('BRIEF')\n"
    )
    github, ledger = make_world(tmp_path, ledger_body=body)
    r = run_hook({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                  "CONDUCTOR_LEDGER_CMD": str(ledger), "AGENT_CONDUCTOR_DIR": str(store)})
    assert r.returncode == 0
    assert (tmp_path / "envs.txt").read_text().splitlines() == [str(store), str(store)]


def t3_env(tmp_path, github, ledger, thread, conductors):
    store = tmp_path / "store"
    store.mkdir()
    (store / "ledger.json").write_text(json.dumps({"items": [], "conductors": conductors}),
                                       encoding="utf-8")
    return {"T3CODE_THREAD_ID": thread, "AGENT_CONDUCTOR_DIR": str(store),
            "CONDUCTOR_GITHUB_DIR": str(github), "CONDUCTOR_LEDGER_CMD": str(ledger)}


def test_t3_thread_in_the_ledger_gets_its_repo_brief_and_refreshes_hello(tmp_path):
    body, calls = _recording_ledger(tmp_path)
    github, ledger = make_world(tmp_path, ledger_body=body)
    r = run_hook(t3_env(tmp_path, github, ledger, "abc",
                        {"demo": {"session": "demo-5b t3:abc", "seen": "2026-10-01T00:00:00Z"}}))
    assert r.returncode == 0
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "hello --repo demo --session demo-5b t3:abc",
        "brief --repo demo",
    ]
    assert "repo line 0" in r.stdout
    assert "You are the demo conductor: load the conductor skill." in r.stdout


def test_t3_thread_not_in_the_ledger_gets_nothing(tmp_path):
    body, calls = _recording_ledger(tmp_path)
    github, ledger = make_world(tmp_path, ledger_body=body)
    r = run_hook(t3_env(tmp_path, github, ledger, "abc",
                        {"demo": {"session": "demo-5b t3:other", "seen": "2026-10-01T00:00:00Z"}}))
    assert r.returncode == 0
    assert r.stdout == ""
    assert not calls.exists()


def test_t3_thread_id_matches_whole_word_only(tmp_path):
    github, ledger = make_world(tmp_path)
    r = run_hook(t3_env(tmp_path, github, ledger, "abc",
                        {"demo": {"session": "demo-5b t3:abcd", "seen": "2026-10-01T00:00:00Z"}}))
    assert r.returncode == 0
    assert r.stdout == ""


def test_t3_worker_thread_gets_nothing_even_if_listed(tmp_path):
    thread = "thread:delegated-task:xyz"
    github, ledger = make_world(tmp_path)
    r = run_hook(t3_env(tmp_path, github, ledger, thread,
                        {"demo": {"session": f"w t3:{thread}", "seen": "2026-10-01T00:00:00Z"}}))
    assert r.returncode == 0
    assert r.stdout == ""


SCOPES = {"scopes": {"rumble": {
    "paths": ["game/prototypes/rumble/**", "docs/rumble/**"],
    "vision": "game/prototypes/rumble/VISION.md", "todo": "game/prototypes/rumble/TODO.md",
    "title": "Rumble"}}}


def scoped_world(tmp_path, scopes=SCOPES, ledger_body=None):
    """A repo outside ~/Github, so only the ledger's path can find it."""
    github, ledger = make_world(tmp_path, ledger_body=ledger_body)
    repo = tmp_path / "elsewhere" / "bigrepo"
    (repo / "game" / "prototypes" / "rumble").mkdir(parents=True)
    (repo / "VISION.md").write_text("repo vision line\n", encoding="utf-8")
    (repo / "game" / "prototypes" / "rumble" / "VISION.md").write_text("rumble vision line\n", encoding="utf-8")
    if scopes is not None:
        (repo / "conductor-scopes.json").write_text(json.dumps(scopes), encoding="utf-8")
    return github, ledger, repo


def scoped_env(tmp_path, github, ledger, key, repo):
    conductors = {key: {"session": f"{key}-s t3:abc", "seen": "2026-10-01T00:00:00Z",
                        "path": str(repo)}}
    return t3_env(tmp_path, github, ledger, "abc", conductors)


def test_ledger_path_replaces_the_github_folder_for_the_repo_vision(tmp_path):
    github, ledger, repo = scoped_world(tmp_path, scopes=None)
    r = run_hook(scoped_env(tmp_path, github, ledger, "bigrepo", repo))
    assert "repo vision line" in r.stdout
    assert f"Repo path: {repo}" in r.stdout


def test_a_scope_key_reads_its_own_vision_and_lists_its_paths(tmp_path):
    github, ledger, repo = scoped_world(tmp_path)
    r = run_hook(scoped_env(tmp_path, github, ledger, "rumble", repo))
    assert "rumble vision line" in r.stdout
    assert "repo vision line" not in r.stdout
    assert "Scope: game/prototypes/rumble/**, docs/rumble/**" in r.stdout
    assert "You are the rumble conductor: load the conductor skill." in r.stdout


def test_the_scope_todo_path_is_printed(tmp_path):
    github, ledger, repo = scoped_world(tmp_path)
    r = run_hook(scoped_env(tmp_path, github, ledger, "rumble", repo))
    assert f"Todo: {repo / 'game/prototypes/rumble/TODO.md'}" in r.stdout


def assert_scope_ignored(tmp_path, bad, key):
    github, ledger, repo = scoped_world(tmp_path, scopes={"scopes": {"rumble": bad}})
    r = run_hook(scoped_env(tmp_path, github, ledger, key, repo))
    assert "load the conductor skill" in r.stdout
    assert "Scope:" not in r.stdout and "Not yours" not in r.stdout
    assert "repo vision line" in r.stdout


def test_a_string_paths_scope_is_ignored_for_both_conductors(tmp_path):
    assert_scope_ignored(tmp_path / "a", {"paths": "game/**"}, "rumble")
    assert_scope_ignored(tmp_path / "b", {"paths": "game/**"}, "bigrepo")


def test_an_int_paths_scope_is_ignored_not_fatal(tmp_path):
    assert_scope_ignored(tmp_path, {"paths": 5}, "rumble")


def test_a_paths_list_of_non_strings_is_ignored(tmp_path):
    assert_scope_ignored(tmp_path, {"paths": [1, None]}, "bigrepo")


def test_a_non_string_vision_is_ignored(tmp_path):
    assert_scope_ignored(tmp_path, {"paths": ["game/**"], "vision": 7}, "rumble")


def test_a_scope_that_is_not_an_object_is_ignored(tmp_path):
    assert_scope_ignored(tmp_path, "not a dict", "rumble")


def test_a_scope_vision_or_todo_outside_the_repo_folder_is_ignored(tmp_path):
    scopes = {"scopes": {"rumble": {
        "paths": ["game/prototypes/rumble/**"], "vision": "../outside.md", "todo": "../../x/TODO.md"}}}
    github, ledger, repo = scoped_world(tmp_path, scopes=scopes)
    (repo.parent / "outside.md").write_text("outside secret line\n", encoding="utf-8")
    r = run_hook(scoped_env(tmp_path, github, ledger, "rumble", repo))
    assert "outside secret line" not in r.stdout
    assert "repo vision line" in r.stdout
    assert "Todo:" not in r.stdout
    assert "Scope: game/prototypes/rumble/**" in r.stdout


def test_a_scope_key_missing_from_the_file_falls_back_to_the_repo_vision(tmp_path):
    github, ledger, repo = scoped_world(tmp_path, scopes={"scopes": {}})
    r = run_hook(scoped_env(tmp_path, github, ledger, "rumble", repo))
    assert "repo vision line" in r.stdout
    assert "Scope:" not in r.stdout


def test_the_repo_conductor_is_told_which_scopes_it_does_not_own(tmp_path):
    github, ledger, repo = scoped_world(tmp_path)
    r = run_hook(scoped_env(tmp_path, github, ledger, "bigrepo", repo))
    assert "repo vision line" in r.stdout
    assert "Not yours (scope conductors own them): rumble (game/prototypes/rumble/**, docs/rumble/**)" in r.stdout
    assert "Scope:" not in r.stdout


EXCLUDE_SCOPES = {"scopes": {
    "valley": {"paths": ["game/world/**"], "exclude": ["game/world/combat/**", "game/world/terrain*"]},
    "combat": {"paths": ["game/world/combat/**"]},
}}


def test_a_scope_with_an_exclude_list_names_the_carved_out_paths(tmp_path):
    github, ledger, repo = scoped_world(tmp_path, scopes=EXCLUDE_SCOPES)
    r = run_hook(scoped_env(tmp_path, github, ledger, "valley", repo))
    assert "Scope: game/world/** except game/world/combat/**, game/world/terrain*" in r.stdout


def test_the_repo_conductor_sees_a_scope_exclude_list_too(tmp_path):
    github, ledger, repo = scoped_world(tmp_path, scopes=EXCLUDE_SCOPES)
    r = run_hook(scoped_env(tmp_path, github, ledger, "bigrepo", repo))
    assert "valley (game/world/** except game/world/combat/**, game/world/terrain*); combat (game/world/combat/**)" in r.stdout


def test_a_malformed_exclude_list_drops_the_scope(tmp_path):
    assert_scope_ignored(tmp_path, {"paths": ["game/**"], "exclude": "game/x/**"}, "rumble")


def test_a_bad_scopes_file_never_fails_the_hook(tmp_path):
    github, ledger, repo = scoped_world(tmp_path, scopes=None)
    (repo / "conductor-scopes.json").write_text("{not json", encoding="utf-8")
    r = run_hook(scoped_env(tmp_path, github, ledger, "rumble", repo))
    assert r.returncode == 0
    assert "repo vision line" in r.stdout


def test_hello_passes_the_ledger_path_back_so_it_is_not_dropped(tmp_path):
    body, calls = _recording_ledger(tmp_path)
    github, ledger, repo = scoped_world(tmp_path, ledger_body=body)
    run_hook(scoped_env(tmp_path, github, ledger, "rumble", repo))
    assert calls.read_text(encoding="utf-8").splitlines()[0] == (
        f"hello --repo rumble --session rumble-s t3:abc --path {repo}")


def test_launcher_env_path_wins_over_the_ledger_path(tmp_path):
    github, ledger, repo = scoped_world(tmp_path, scopes=None)
    other = tmp_path / "other"
    other.mkdir()
    (other / "VISION.md").write_text("other vision line\n", encoding="utf-8")
    env = scoped_env(tmp_path, github, ledger, "bigrepo", repo)
    env["CLAUDE_CONDUCTOR_PATH"] = str(other)
    env["CLAUDE_CONDUCTOR"] = "bigrepo"
    r = run_hook(env)
    assert "other vision line" in r.stdout


def test_bad_stdin_never_fails(tmp_path):
    github, ledger = make_world(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONDUCTOR"}
    env.update({"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
                "CONDUCTOR_LEDGER_CMD": str(ledger)})
    r = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=30)
    assert r.returncode == 0
    assert "load the conductor skill" in r.stdout
