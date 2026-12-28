"""impact picks the suites a diff can break. A path nobody claims runs everything: a miss costs time, never coverage.
Run: python -m pytest scripts/test_impact.py"""
import fnmatch
import json
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import impact  # noqa: E402
import run_suites  # noqa: E402

CFG = {"core": ["c/test_core.py"], "everything": ["gate.json"],
       "areas": {"hooks": {"paths": ["hooks/"], "suites": ["hooks/test_*"]},
                 "prose": {"paths": ["prose/", "NOTES.md"], "suites": []}}}
REAL_SUITES = [*(name for name, _ in run_suites.suites()), impact.TESTSCHED]


def real(*paths):
    return [name for name in REAL_SUITES if impact.chosen(name, impact.select(paths))]


def test_a_mapped_path_runs_its_area_and_the_core():
    pick = impact.select(["hooks/a.py"], CFG)

    assert pick["all"] is False
    assert pick["suites"] == ["c/test_core.py", "hooks/test_*"]
    assert pick["why"] == ["hooks/a.py: hooks"]


@pytest.mark.parametrize("path", ["prose/a.md", "NOTES.md"], ids=["directory", "file"])
def test_a_path_no_test_reads_runs_the_core(path):
    pick = impact.select([path], CFG)

    assert pick["all"] is False
    assert pick["suites"] == ["c/test_core.py"]


def test_an_unmapped_path_runs_everything_and_names_the_path():
    pick = impact.select(["hooks/a.py", "elsewhere/b.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns elsewhere/b.py"]


def test_a_listed_shared_file_runs_everything():
    pick = impact.select(["gate.json"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["gate.json is shared by every suite"]


def test_a_gate_file_runs_everything_even_when_an_area_claims_it():
    pick = impact.select([".testsched.json"], dict(CFG, areas={"dot": {"paths": [".testsched.json"], "suites": []}}))

    assert pick["all"] is True
    assert pick["why"] == [".testsched.json is shared by every suite"]


def test_a_test_file_in_an_area_runs_itself():
    pick = impact.select(["prose/test_thing.py"], CFG)

    assert pick["all"] is False
    assert pick["suites"] == ["c/test_core.py", "prose/test_thing.py"]


TESTING_SCRIPTS = "shared/skills/testing/scripts"


def test_testing_area_test_selects_core_and_its_reader():
    cfg = impact.load()
    pick = impact.select([f"{TESTING_SCRIPTS}/test_magic_numbers.py"], cfg)

    assert not pick["all"]
    assert set(pick["suites"]) == set(cfg["core"] + cfg["areas"]["skills"]["suites"]) | {
        f"{TESTING_SCRIPTS}/test_magic_numbers.py", f"{TESTING_SCRIPTS}/test_magic_vendors.py",
    }
    assert not impact.chosen(f"{TESTING_SCRIPTS}/test_land_gate.py", pick)


def test_milestone_test_selects_the_floor_readers():
    cfg = impact.load()
    pick = impact.select([f"{TESTING_SCRIPTS}/test_milestone.py"], cfg)

    assert not pick["all"]
    assert set(pick["suites"]) == set(cfg["core"] + cfg["areas"]["skills"]["suites"]) | {
        f"{TESTING_SCRIPTS}/{name}.py"
        for name in ("test_milestone", "test_milestone_floor", "test_milestone_floor_check")
    }


def test_testing_area_expands_reader_chains_and_matches_whole_words(tmp_path, monkeypatch):
    folder = tmp_path / TESTING_SCRIPTS
    folder.mkdir(parents=True)
    (folder / "test_first.py").touch()
    (folder / "test_middle.py").write_text("from test_first import helper", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/test_last.sh").write_text("# reads test_middle", encoding="utf-8")
    (folder / "test_unrelated.py").write_text("from test_first_extra import helper", encoding="utf-8")
    monkeypatch.setattr(impact, "ROOT", tmp_path)
    cfg = impact.load()

    pick = impact.select([f"{TESTING_SCRIPTS}/test_first.py"], cfg)

    assert set(pick["suites"]) == set(cfg["core"] + cfg["areas"]["skills"]["suites"]) | {
        f"{TESTING_SCRIPTS}/test_first.py", f"{TESTING_SCRIPTS}/test_middle.py", "scripts/test_last.sh",
    }


def test_testing_area_test_selects_a_reader_in_another_directory():
    pick = impact.select([f"{TESTING_SCRIPTS}/test_land_gate.py"])

    assert impact.chosen("shared/skills/testing/tests/test_additive_rules.py", pick)
    assert not impact.chosen(f"{TESTING_SCRIPTS}/test_magic_numbers.py", pick)


@pytest.mark.parametrize("name", ["conftest.py", "pytest_limits.py", "land_gate.py"])
def test_other_testing_area_paths_keep_the_full_area(name):
    cfg = impact.load()

    pick = impact.select([f"{TESTING_SCRIPTS}/{name}"], cfg)

    assert not pick["all"]
    assert set(cfg["areas"]["testing"]["suites"]) <= set(pick["suites"])


def test_mixed_testing_area_diff_keeps_the_full_area():
    cfg = impact.load()
    paths = [f"{TESTING_SCRIPTS}/test_magic_numbers.py", f"{TESTING_SCRIPTS}/land_gate.py"]

    pick = impact.select(paths, cfg)

    assert not pick["all"]
    assert set(cfg["areas"]["testing"]["suites"]) <= set(pick["suites"])


def test_a_test_named_file_no_area_owns_runs_everything():
    pick = impact.select(["new/test_thing.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns new/test_thing.py"]


def test_an_empty_diff_runs_everything():
    pick = impact.select([], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["the diff is empty"]


def test_only_a_boolean_approval_toggle_is_narrow():
    previous = '{"freeze":{"approvals":true},"tests":["a"]}'
    assert impact.approvals_only(previous, previous.replace('true', 'false'))
    assert not impact.approvals_only(previous, previous.replace('true', 'false').replace('"a"', '"b"'))
    assert not impact.approvals_only(previous, previous.replace('true', '0'))
    assert not impact.approvals_only(previous, 'broken json')


def test_risk_classification_keeps_unrelated_gate_changes_wide():
    pick = impact.select(['.testing.json'], impact.load(), approvals_only_change=True)
    assert not pick['all'] and impact.chosen('shared/skills/testing/scripts/test_freeze.py', pick)
    assert impact.select(['.testsched.json', '.testing.json'], impact.load(), approvals_only_change=True)['all']
    assert not impact.select(['docs/new-guide.md'])['all']
    assert impact.select(['docs/new-tool.py'])['all']


@pytest.mark.parametrize(('path', 'required'), [
    ('README.md', 'scripts/test_impact.py'),
    ('claude/CLAUDE.md', 'shared/skills/testing/scripts/test_policy_check.py'),
    ('shared/projects/AGENTS.md', 'shared/skills/agentic-foundation/scripts/test_readiness.py'),
    ('bin/claude-conductor.cmd', 'claude/hooks/test_fresh_start_rotate.py'),
])
def test_role_landing_paths_select_dependencies_without_testsched(path, required):
    selected = real(path)
    assert required in selected
    assert impact.TESTSCHED not in selected


def test_global_rules_replay_selects_only_instruction_dependencies():
    paths = ['codex/AGENTS.md', 'shared/instructions.md', 'shared/landing.md',
             'shared/model-routing.md', 'shared/orchestration-budget.md']
    expected = set(real('shared/landing.md')) | {'scripts/test_codex_rules.py'}
    assert {suite for path in paths for suite in real(path)} == expected
    assert impact.TESTSCHED not in expected


def test_a_selection_of_no_suites_runs_everything():
    pick = impact.select(["prose/a.md"], dict(CFG, core=[]))

    assert pick["all"] is True
    assert pick["why"] == ["no suite was selected"]


@pytest.mark.parametrize("name, expected", [("hooks/test_a.py", True), ("other/test_b.py", False)])
def test_chosen_matches_the_selected_globs(name, expected):
    assert impact.chosen(name, impact.select(["hooks/a.py"], CFG)) is expected


def test_every_suite_is_chosen_when_the_pick_is_all():
    assert impact.chosen("other/test_b.py", impact.select(["elsewhere/b.py"], CFG)) is True


def test_every_glob_in_the_real_map_matches_a_suite():
    cfg = impact.load()
    globs = [*cfg["core"], *(g for area in cfg["areas"].values() for g in area["suites"])]

    assert [g for g in globs if not fnmatch.filter(REAL_SUITES, g)] == []


def test_every_suite_on_disk_belongs_to_an_area():
    cfg = impact.load()
    globs = [g for area in cfg["areas"].values() for g in area["suites"]]

    assert [n for n in REAL_SUITES if not any(fnmatch.fnmatch(n, g) for g in globs)] == []


def test_a_claude_agents_change_runs_the_core_only():
    assert real("claude/agents/reviewer.md") == ["scripts/test_impact.py", "scripts/test_run_suites.py",
                                                 "scripts/test_run_suites_parallel.py",
                                                 "shared/skills/skill-review/scripts/test_scan_agentic_file.py"]


@pytest.mark.parametrize("path", ["testsched/testsched/batch.py", "testsched/SPEC.md", "scripts/git-land.sh",
                                  "git-hooks/pre-push"])
def test_what_the_testsched_tests_read_selects_them(path):
    assert impact.TESTSCHED in real(path)


@pytest.mark.parametrize("path", ["shared/hooks/agent_gate.py", "scripts/timelog.py",
                                  "shared/skills/testing/scripts/land_gate.py", "claude/agents/reviewer.md"])
def test_a_change_the_testsched_tests_never_read_leaves_them_out(path):
    assert impact.TESTSCHED not in real(path)


def test_tracked_top_level_claude_files_have_impact_coverage():
    cfg = impact.load()
    tracked = subprocess.run(
        ["git", "-C", str(impact.ROOT), "ls-files", "-z", "--", ":(glob)claude/*"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    unowned = [path for path in tracked.split("\0") if path
               and not impact.owners(path, cfg["areas"])
               and path not in cfg["everything"]
               and not any(path.startswith(root) for root in cfg["documentation_roots"])]

    assert not unowned, f"Tracked Claude files lack impact coverage: {', '.join(unowned)}"


@pytest.mark.parametrize("path", ["claude/lead-core.md", "claude/lead-settings.local.json", "claude/wake-settings.local.json"])
def test_lead_file_only_diff_runs_its_readers_and_the_core(path):
    cfg = impact.load()

    pick = impact.select([path], cfg)

    assert not pick["all"], pick["why"]
    assert pick["suites"] == sorted([*cfg["core"], "claude/hooks/test_lead_core.py",
                                     "scripts/test_install_lead_settings.py"])


@pytest.mark.parametrize("path", ["shared/skills/dispatch/SKILL.md", "claude/agents/reviewer.md", "claude/docs/a.md"])
def test_any_change_runs_the_scan_of_every_skills_references(path):
    assert "shared/skills/skill-review/scripts/test_scan_agentic_file.py" in real(path)


def test_a_testsched_change_runs_the_hook_that_imports_it():
    assert "shared/hooks/test_browser_gate.py" in real("testsched/loadgate/state.py")


@pytest.mark.parametrize("path", ["scripts/impact.py", "scripts/impact.json", "scripts/run_suites.py",
                                  "scripts/conftest.py", "brand-new/file.txt"])
def test_the_selector_and_unknown_paths_run_everything_in_the_real_map(path):
    assert real(path) == REAL_SUITES


@pytest.mark.parametrize("path", [".new-dotfile", "shared/NEW.md", "scripts/new_tool.py"])
def test_new_paths_use_the_whole_suite_fallback(path):
    pick = impact.select([path])

    assert pick["why"] == [f"no area owns {path}"]
    assert real(path) == REAL_SUITES


@pytest.mark.parametrize("path", impact.GATE_FILES)
def test_shared_gate_paths_run_everything_in_the_real_map(path):
    pick = impact.select([path])

    assert pick["why"] == [f"{path} is shared by every suite"]
    assert real(path) == REAL_SUITES


@pytest.mark.parametrize("paths, readers", [
    ([".gitignore"], []),
    (["shared/VISION.md"], [
        "claude/hooks/test_conductor_context.py", "claude/hooks/test_conductor_context_roots.py",
    ]),
    (["shared/VISION.md", "shared/skills/coordinator/SKILL.md",
      "shared/skills/flowstate/adapters/t3-start.md", "shared/skills/flowstate/config.schema.json",
      "shared/skills/flowstate/reference/config.md", "shared/skills/lead/evals/evals.json",
      "shared/skills/lead/scopes.md"], [
        "claude/hooks/test_conductor_context.py", "claude/hooks/test_conductor_context_roots.py",
        "shared/skills/flowstate/scripts/test_*", "shared/skills/flowstate/hooks/test_*",
        "shared/skills/flowstate/tests/test_*", "shared/skills/flowstate/scripts/test_portability_lint.py",
        "shared/skills/skill-review/scripts/test_skill_frontmatter.py",
    ]),
    (["claude/settings.json"], ["claude/hooks/test_block_full_suite.py", "scripts/test_install*.py", "shared/hooks/test_shell_gate.py"]),
    (["claude/CLAUDE.md", "claude/settings.json"], [
        "claude/hooks/test_block_full_suite.py", "scripts/test_install*.py", "shared/hooks/test_shell_gate.py",
        "shared/skills/testing/scripts/test_policy_check.py",
    ]),
], ids=["scratch-ignore", "global-vision", "scopes-rename", "settings", "settings-and-policy"])
def test_document_and_configuration_diffs_run_only_their_readers(paths, readers):
    cfg = impact.load()
    pick = impact.select(paths, cfg)

    assert not pick["all"], pick["why"]
    assert pick["suites"] == sorted([*cfg["core"], *readers])


@pytest.mark.parametrize("paths", [
    ["scripts/looks_api.py"], ["scripts/test_looks_api.py"], ["scripts/looks_api.py", "scripts/test_looks_api.py"],
    ["scripts/looks_usage.py"], ["scripts/test_looks_usage.py"],
], ids=["api", "test", "api-and-test", "usage", "usage-test"])
def test_looks_api_diffs_run_its_python_readers_and_devserver_hash(paths):
    cfg = impact.load()
    pick = impact.select(paths, cfg)
    readers = [
        "test_devserver.py", "test_looks_api.py", "test_looks_dashboard.py", "test_looks_decision.py",
        "test_looks_labels.py", "test_looks_no_text.py", "test_looks_points.py", "test_looks_snapshot.py", "test_looks_store.py", "test_looks_text.py",
        "test_looks_ttl.py", "test_looks_usage.py", "test_looks_viewport.py", "test_looks_wake.py", "test_looks_wake_repo_store.py",
        "test_looks_wake_store.py", "test_looks_delivery.py", "test_looks_public.py",
    ]

    assert not pick["all"], pick["why"]
    assert set(real(*paths)) == set(cfg["core"]) | {f"scripts/{name}" for name in readers}


@pytest.mark.parametrize("paths, readers", [
    (["scripts/test_lead_instruction_refs.py"], ["scripts/test_lead_instruction_refs.py"]),
    (["scripts/test_lead_instruction_refs.py", "claude/CLAUDE.md", "shared/skills/flowstate/SKILL.md",
      "shared/skills/lead/SKILL.md", "shared/skills/lead/reference/adapters/context-rotation.md",
      "shared/skills/lead/reference/adapters/landing-authority.md",
      "shared/skills/lead/reference/adapters/lead-reply-guard.md"], [
        "scripts/test_lead_instruction_refs.py", "shared/skills/testing/scripts/test_policy_check.py",
        "shared/skills/flowstate/scripts/test_*", "shared/skills/flowstate/hooks/test_*",
        "shared/skills/flowstate/tests/test_*", "shared/skills/flowstate/scripts/test_portability_lint.py",
        "shared/skills/skill-review/scripts/test_skill_frontmatter.py",
    ]),
    (["scripts/stale_base.py"], ["scripts/test_stale_base.py", "scripts/test_git_land.sh",
                               "scripts/test_land.py", impact.TESTSCHED]),
    (["scripts/test_stale_base.py"], ["scripts/test_stale_base.py", "scripts/test_git_land.sh"]),
    (["scripts/stale_base.py", "scripts/test_stale_base.py", "shared/landing.md"], [
        "scripts/test_stale_base.py", "scripts/test_git_land.sh", "scripts/test_land.py", impact.TESTSCHED,
        "shared/skills/testing/scripts/test_policy_check.py",
    ]),
], ids=["lead-test", "lead-docs", "stale-base-source", "stale-base-test", "stale-base-and-policy"])
def test_lead_and_stale_base_diffs_run_only_their_readers(paths, readers):
    cfg = impact.load()
    pick = impact.select(paths, cfg)

    assert not pick["all"], pick["why"]
    assert pick["suites"] == sorted([*cfg["core"], *readers])


def test_land_stack_changes_keep_the_conservative_script_and_testsched_routes():
    paths = ["scripts/git-land.sh", "scripts/stale_base.py", "scripts/test_git_land.sh",
             "scripts/test_stale_base.py", "shared/landing.md", "testsched/testsched/gitproc.py"]
    pick = impact.select(paths)

    assert not pick["all"], pick["why"]
    assert {"scripts/test_*", "git-hooks/test_*", "shared/skills/flowstate/scripts/test_*",
            "shared/skills/testing/scripts/test_policy_check.py", "shared/hooks/test_browser_gate.py",
            impact.TESTSCHED} <= set(pick["suites"])


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


@pytest.fixture
def static_repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "trunk")
    monkeypatch.setattr(impact, "ROOT", tmp_path)

    def populate(sources):
        for name, source in sources.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        git(tmp_path, "add", ".")

    return populate


def test_unmapped_module_selects_its_direct_importer(static_repo):
    static_repo({"scripts/new_tool.py": "VALUE = 1", "scripts/test_direct.py": "import new_tool as tool",
                 "scripts/test_unrelated.py": "import new_tool_extra"})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert (pick["all"], pick["suites"]) == (False, ["c/test_core.py", "scripts/test_direct.py"])


def test_unmapped_module_follows_source_imports_then_test_readers(static_repo):
    static_repo({"scripts/parts/new_tool.py": "VALUE = 1",
                 "scripts/parts/helper.py": "from .new_tool import VALUE",
                 "scripts/test_middle.py": "from scripts.parts import helper",
                 "scripts/test_last.sh": "# invokes test_middle"})

    pick = impact.select(["scripts/parts/new_tool.py"], CFG)

    assert (pick["all"], pick["suites"]) == (
        False, ["c/test_core.py", "scripts/test_last.sh", "scripts/test_middle.py"])


def test_unmapped_module_selects_the_testsched_suite_through_a_reader(static_repo):
    static_repo({"scripts/new_tool.py": "VALUE = 1",
                 "scripts/test_direct.py": "from scripts.new_tool import VALUE",
                 "testsched/tests/test_integration.py": "# invokes test_direct"})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert (pick["all"], pick["suites"]) == (False, ["c/test_core.py", "scripts/test_direct.py", "testsched"])


@pytest.mark.parametrize("helper", [
    "from importlib import import_module\nVALUE = import_module('new_tool').VALUE",
    "from pathlib import Path\nVALUE = Path(__file__).with_name('new_tool.py').read_text()",
], ids=["dynamic-import", "file-read"])
def test_unmapped_module_selects_a_helper_reader_alongside_its_direct_importer(static_repo, helper):
    static_repo({"scripts/new_tool.py": "VALUE = 1", "scripts/test_direct.py": "import new_tool",
                 "scripts/bridge.py": helper, "scripts/test_via_bridge.py": "from bridge import VALUE",
                 "scripts/test_unrelated.py": "import json"})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert (pick["all"], pick["suites"]) == (
        False, ["c/test_core.py", "scripts/test_direct.py", "scripts/test_via_bridge.py"])


def test_implicit_pytest_reader_found_through_a_helper_runs_everything(static_repo):
    static_repo({"scripts/new_tool.py": "VALUE = 1", "scripts/test_direct.py": "import new_tool",
                 "scripts/bridge.py": "from importlib import import_module\nTOOL = import_module('new_tool')",
                 "scripts/conftest.py": "from bridge import TOOL"})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns scripts/new_tool.py"]


def test_helper_without_a_resolved_suite_reader_runs_everything(static_repo):
    static_repo({"scripts/new_tool.py": "VALUE = 1", "scripts/test_direct.py": "import new_tool",
                 "scripts/bridge.py": "from importlib import import_module\nTOOL = import_module('new_tool')",
                 "scripts/test_indirect.py": "from importlib import import_module\nimport_module('bri' + 'dge')"})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns scripts/new_tool.py"]


def test_static_helper_without_a_resolved_suite_reader_runs_everything(static_repo):
    static_repo({"scripts/new_tool.py": "VALUE = 1", "scripts/test_direct.py": "import new_tool",
                 "scripts/bridge.py": "import new_tool\nTOOL = new_tool",
                 "scripts/test_indirect.py": "from importlib import import_module\nimport_module('bri' + 'dge')"})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns scripts/new_tool.py"]


def test_package_init_selects_dynamic_package_reader_without_matching_dunder_init(static_repo):
    static_repo({"scripts/pkg/__init__.py": "VALUE = 1", "scripts/test_direct.py": "from scripts import pkg",
                 "scripts/bridge.py": "from importlib import import_module\nVALUE = import_module('pkg').VALUE",
                 "scripts/test_via_bridge.py": "from bridge import VALUE",
                 "scripts/test_unrelated.py": "class Thing:\n    def __init__(self):\n        pass",
                 "scripts/unrelated_helper.py": "class Other:\n    def __init__(self):\n        pass"})

    pick = impact.select(["scripts/pkg/__init__.py"], CFG)

    assert (pick["all"], pick["suites"]) == (
        False, ["c/test_core.py", "scripts/test_direct.py", "scripts/test_via_bridge.py"])


def test_reexported_submodule_selects_dynamic_package_reader(static_repo):
    static_repo({"scripts/pkg/sub.py": "VALUE = 1", "scripts/pkg/__init__.py": "from .sub import VALUE",
                 "scripts/test_direct.py": "from scripts.pkg.sub import VALUE",
                 "scripts/bridge.py": "from importlib import import_module\nVALUE = import_module('scripts.pkg').VALUE",
                 "scripts/test_via_bridge.py": "from bridge import VALUE"})

    pick = impact.select(["scripts/pkg/sub.py"], CFG)

    assert (pick["all"], pick["suites"]) == (
        False, ["c/test_core.py", "scripts/test_direct.py", "scripts/test_via_bridge.py"])


def test_package_init_referenced_by_conftest_pytest_plugins_runs_everything(static_repo):
    static_repo({"scripts/pkg/__init__.py": "VALUE = 1", "scripts/test_direct.py": "from scripts import pkg",
                 "scripts/conftest.py": "pytest_plugins = ['scripts.pkg']"})

    pick = impact.select(["scripts/pkg/__init__.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns scripts/pkg/__init__.py"]


def test_unmapped_module_and_runnable_suite_select_narrowly_while_non_runnable_test_falls_back(static_repo):
    static_repo({"scripts/new_tool.py": "VALUE = 1",
                 "scripts/test_new_tool.py": "import new_tool\nassert new_tool.VALUE == 1",
                 "scripts/test_unrelated.py": "import json",
                 "new/test_thing.py": "def test_ok():\n    assert True"})

    narrow = impact.select(["scripts/new_tool.py", "scripts/test_new_tool.py"], CFG)
    wide = impact.select(["new/test_thing.py"], CFG)

    assert (narrow["all"], narrow["suites"]) == (False, ["c/test_core.py", "scripts/test_new_tool.py"])
    assert wide["all"] is True
    assert wide["why"] == ["no area owns new/test_thing.py"]


@pytest.mark.parametrize("additional_sources", [
    {"scripts/test_unrelated.py": "# new_tool is mentioned here without an import"},
    {"scripts/helper.py": "import new_tool"},
    {"scripts/test_direct.py": "import new_tool", "scripts/test_broken.py": "def broken("},
    {"scripts/test_direct.py": "import new_tool", "scripts/conftest.py": "import new_tool"},
    {"scripts/test_direct.py": "import new_tool", "others/new_tool.py": "VALUE = 2"},
], ids=["text-only", "no-runnable-reader", "syntax-error", "implicit-pytest-reader", "ambiguous-import"])
def test_unmapped_module_with_incomplete_impact_runs_everything(static_repo, additional_sources):
    static_repo({"scripts/new_tool.py": "VALUE = 1", **additional_sources})

    pick = impact.select(["hooks/a.py", "scripts/new_tool.py"], CFG)

    assert pick["all"] is True
    assert pick["why"] == ["no area owns scripts/new_tool.py"]


def commit_all(root, message):
    git(root, "add", ".")
    git(root, "commit", "-qm", message)


@pytest.fixture
def branch_repo(tmp_path):
    """A repo on `feature`, one commit past `trunk`: trunk holds the map, the branch empties it and adds b.txt."""
    git(tmp_path, "init", "-q", "-b", "trunk")     # the global pre-commit hook refuses a commit on main
    (tmp_path / "scripts").mkdir()
    map_file = tmp_path / "scripts" / "impact.json"
    map_file.write_text(json.dumps(CFG), encoding="utf-8")
    commit_all(tmp_path, "one")
    git(tmp_path, "checkout", "-qb", "feature")
    map_file.write_text(json.dumps(impact.NO_MAP), encoding="utf-8")
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    commit_all(tmp_path, "two")
    return tmp_path


def test_changed_lists_the_committed_diff_from_the_fork_point(branch_repo):
    assert impact.changed("trunk", branch_repo) == ["b.txt", "scripts/impact.json"]


def test_changed_paths_keep_unicode_and_spaces(branch_repo):
    name = "a caf\N{LATIN SMALL LETTER E WITH ACUTE}.txt"
    (branch_repo / name).touch()
    commit_all(branch_repo, "add a Unicode path")

    assert impact.changed("trunk", branch_repo) == sorted([name, "b.txt", "scripts/impact.json"])


def test_the_map_comes_from_the_base_so_a_branch_cannot_shrink_its_own_selection(branch_repo):
    assert impact.base_map("trunk", branch_repo) == CFG


def test_a_base_with_no_map_runs_everything(branch_repo):
    cfg = impact.base_map("trunk~1", branch_repo)     # an unreadable ref reads like a base that predates the map

    assert impact.select(["hooks/a.py"], cfg)["all"] is True


def asking(monkeypatch, paths):
    monkeypatch.setattr(impact, "changed", lambda base, root=impact.ROOT: paths)
    monkeypatch.setattr(impact, "base_map", lambda base, root=impact.ROOT: impact.load())


@pytest.mark.parametrize("paths, code", [(["claude/agents/a.md"], 0), (["testsched/ts.py"], 1), (["brand-new"], 1)],
                         ids=["outside", "inside", "unmapped"])
def test_the_skip_question_exits_0_only_when_the_suite_is_left_out(monkeypatch, paths, code):
    asking(monkeypatch, paths)

    assert impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED]) == code


def test_the_skip_answer_names_the_reason_and_the_suites(monkeypatch, capsys):
    asking(monkeypatch, ["claude/agents/a.md"])

    impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED])

    assert capsys.readouterr().out.splitlines() == [
        "testsched skipped", "  claude/agents/a.md: agents",
        "  suites: scripts/test_impact.py, scripts/test_run_suites.py, scripts/test_run_suites_parallel.py, "
        "shared/skills/skill-review/scripts/test_scan_agentic_file.py"]


def test_the_answer_follows_the_base_map_not_the_branchs(monkeypatch):
    monkeypatch.setattr(impact, "changed", lambda base, root=impact.ROOT: ["brand-new"])
    monkeypatch.setattr(impact, "base_map", lambda base, root=impact.ROOT: {
        "core": [], "everything": [], "areas": {"new": {"paths": ["brand-new"], "suites": ["a"]}}})

    assert impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED]) == 0


def test_the_run_answer_says_everything_runs(monkeypatch, capsys):
    asking(monkeypatch, ["brand-new"])

    impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED])

    assert capsys.readouterr().out.splitlines() == ["testsched runs", "  no area owns brand-new", "  suites: everything"]


def test_a_mistyped_suite_name_is_refused_not_skipped(monkeypatch):
    asking(monkeypatch, ["claude/agents/a.md"])

    with pytest.raises(SystemExit) as refused:
        impact.main(["--base", "origin/main", "--skips", "testshed"])

    assert refused.value.code == 2


def test_the_real_map_is_valid_json_with_the_three_keys():
    data = json.loads(impact.MAP.read_text(encoding="utf-8"))

    assert sorted(data) == ["approval_suites", "areas", "core", "documentation_roots", "everything"]


def test_ac4_lessons_diff_selects_exactly_the_core_suites():
    pick = impact.select(["shared/LESSONS.md"])

    assert pick["all"] is False
    assert pick["suites"] == sorted(impact.load()["core"])


def test_ac4_lessons_mixed_with_code_keeps_the_codes_suite_selection():
    code = "testsched/testsched/landtime.py"
    pick = impact.select(["shared/LESSONS.md", code])

    assert pick["all"] is False
    assert pick["suites"] == impact.select([code])["suites"]
    assert impact.chosen("testsched", pick)


def test_narrow_selection_records_no_fallback_and_emits_no_warning(monkeypatch, capsys):
    asking(monkeypatch, ["claude/agents/a.md"])

    code = impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED])
    captured = capsys.readouterr()

    assert code == 0
    assert impact.select(["claude/agents/a.md"])["fallback"] is None
    assert captured.err == ""


def test_unmapped_path_fallback_emits_warning_with_exact_paths_and_reason(monkeypatch, capsys):
    asking(monkeypatch, ["brand-new/a.txt", "brand-new/b.txt"])

    code = impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED])
    captured = capsys.readouterr()

    assert code == 1
    assert captured.err.strip() == (
        "WARNING: full-suite fallback (unmapped_path): paths=[brand-new/a.txt, brand-new/b.txt] | "
        "no area owns brand-new/a.txt; no area owns brand-new/b.txt"
    )


def test_json_output_includes_structured_fallback_metric(monkeypatch, capsys):
    asking(monkeypatch, ["brand-new/a.txt"])

    code = impact.main(["--base", "origin/main", "--skips", impact.TESTSCHED, "--json"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert (code, payload["all"], payload["runs"]) == (1, True, True)
    assert payload["fallback"] == {"reason": impact.REASON_UNMAPPED_PATH, "reasons": [impact.REASON_UNMAPPED_PATH],
                                   "paths": ["brand-new/a.txt"], "details": ["no area owns brand-new/a.txt"]}
    assert "WARNING: full-suite fallback (unmapped_path): paths=[brand-new/a.txt]" in captured.err


def test_unresolved_helper_fallback_records_specific_reason_and_warning(static_repo, monkeypatch, capsys):
    static_repo({"scripts/new_tool.py": "VALUE = 1", "scripts/test_direct.py": "import new_tool",
                 "scripts/bridge.py": "import new_tool\nTOOL = new_tool",
                 "scripts/test_indirect.py": "from importlib import import_module\nimport_module('bri' + 'dge')"})
    monkeypatch.setattr(impact, "changed", lambda base, root=impact.ROOT: ["scripts/new_tool.py"])
    monkeypatch.setattr(impact, "base_map", lambda base, root=impact.ROOT: CFG)

    pick = impact.selection_for("origin/main")
    captured = capsys.readouterr()

    assert pick["all"] is True
    assert pick["fallback"] == {"reason": impact.REASON_UNRESOLVED_HELPER, "reasons": [impact.REASON_UNRESOLVED_HELPER],
                                "paths": ["scripts/new_tool.py"], "details": ["no area owns scripts/new_tool.py"]}
    assert captured.err.strip() == (
        "WARNING: full-suite fallback (unresolved_helper): paths=[scripts/new_tool.py] | "
        "no area owns scripts/new_tool.py")


@pytest.mark.parametrize("additional_sources, expected_reason", [
    ({"scripts/test_direct.py": "import new_tool", "scripts/conftest.py": "import new_tool"},
     impact.REASON_IMPLICIT_PYTEST_READER),
    ({"scripts/test_direct.py": "import new_tool", "others/new_tool.py": "VALUE = 2"},
     impact.REASON_AMBIGUOUS_IMPORT),
    ({"scripts/test_direct.py": "import new_tool", "scripts/test_broken.py": "def broken("},
     impact.REASON_STATIC_ANALYSIS_ERROR),
], ids=["implicit-pytest-reader", "ambiguous-import", "static-analysis-error"])
def test_static_analysis_fallbacks_report_distinct_reasons(static_repo, additional_sources, expected_reason):
    static_repo({"scripts/new_tool.py": "VALUE = 1", **additional_sources})

    pick = impact.select(["scripts/new_tool.py"], CFG)

    assert pick["all"] is True
    assert pick["fallback"]["reason"] == expected_reason
    assert pick["fallback"]["paths"] == ["scripts/new_tool.py"]


@pytest.mark.parametrize("paths, cfg, expected_reason, expected_paths", [
    (["gate.json"], CFG, impact.REASON_SHARED_PATH, ["gate.json"]),
    ([], CFG, impact.REASON_EMPTY_DIFF, []),
    (["prose/a.md"], dict(CFG, core=[]), impact.REASON_EMPTY_SELECTION, []),
    (["hooks/a.py"], impact.NO_MAP, impact.REASON_NO_MAP, ["hooks/a.py"]),
], ids=["shared-path", "empty-diff", "empty-selection", "no-map"])
def test_other_full_suite_fallbacks_record_reason_and_paths(paths, cfg, expected_reason, expected_paths):
    pick = impact.select(paths, cfg)

    assert pick["all"] is True
    assert pick["fallback"]["reason"] == expected_reason
    assert pick["fallback"]["paths"] == expected_paths


@pytest.mark.parametrize("path", [
    "scripts/flowstate_page/index.html",
    "scripts/flowstate_page/timetable.js",
    "scripts/looks_dashboard.py",
    "scripts/looks_status.py",
    "scripts/looks_text.py",
    "scripts/looks_usage.py",
    "scripts/devserver.py",
    "scripts/devserver.ps1",
    "scripts/test_looks_dashboard.py",
    "scripts/test_devserver.py",
])
def test_looks_and_flowstate_page_diffs_skip_land_suites_and_fallback(path):
    pick = impact.select([path])
    selected = set(real(path))

    assert (pick["all"], pick["fallback"]) == (False, None), pick["why"]
    assert {"scripts/test_looks_dashboard.py", "scripts/test_devserver.py"} <= selected
    assert not ({"scripts/test_land.py", "scripts/test_land_safety.py", impact.TESTSCHED} & selected)


@pytest.mark.parametrize("path", ["scripts/land.py", "scripts/land_worktree.py", "scripts/land_github.py", "scripts/land.ps1"])
def test_landing_file_diffs_keep_land_and_land_safety_suites(path):
    pick = impact.select([path])
    selected = set(real(path))

    assert pick["all"] is True
    assert "scripts/test_land.py" in selected
    assert "scripts/test_land_safety.py" in selected


def _new_file_branch(tmp_path, head_cfg, extra_files):
    git(tmp_path, "init", "-q", "-b", "trunk")
    (tmp_path / "scripts").mkdir()
    base_cfg = {**CFG, "everything": [*CFG["everything"], impact.MAP_PATH]}
    (tmp_path / impact.MAP_PATH).write_text(json.dumps(base_cfg), encoding="utf-8")
    (tmp_path / "existing.txt").write_text("old", encoding="utf-8")
    commit_all(tmp_path, "base")
    git(tmp_path, "checkout", "-qb", "feature")
    (tmp_path / impact.MAP_PATH).write_text(json.dumps(head_cfg), encoding="utf-8")
    for rel, body in extra_files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    commit_all(tmp_path, "branch")
    return tmp_path


def test_new_file_mapped_on_branch_avoids_full_fallback(tmp_path, monkeypatch):
    head_cfg = {
        **CFG, "everything": [*CFG["everything"], impact.MAP_PATH],
        "areas": {**CFG["areas"], "routing": {"paths": ["shared/routing.json"], "suites": ["scripts/test_budget_routing.py"]}},
    }
    repo = _new_file_branch(tmp_path, head_cfg, {"shared/routing.json": "{}"})
    monkeypatch.setattr(impact, "ROOT", repo)
    pick = impact.selection_for("trunk")
    assert (pick["all"], pick["fallback"]) == (False, None)
    assert pick["suites"] == ["c/test_core.py", "scripts/test_budget_routing.py"]


def test_branch_mapping_existing_file_or_shrinking_area_still_runs_everything(tmp_path, monkeypatch):
    head_cfg = {
        **CFG, "everything": [*CFG["everything"], impact.MAP_PATH],
        "areas": {**CFG["areas"], "existing": {"paths": ["existing.txt"], "suites": ["c/test_core.py"]}},
    }
    repo = _new_file_branch(tmp_path, head_cfg, {"existing.txt": "edited", "shared/new.json": "{}"})
    monkeypatch.setattr(impact, "ROOT", repo)
    pick = impact.selection_for("trunk")
    assert pick["all"] is True
    assert impact.MAP_PATH in pick["fallback"]["paths"]


@pytest.mark.parametrize("bad_areas", [
    {**CFG["areas"], "routing": {"paths": ["shared/"], "suites": ["scripts/test_budget_routing.py"]}},
    {**CFG["areas"], "routing": {"paths": ["shared/routing.json"], "suites": []}},
    {"hooks": {"paths": ["hooks/"], "suites": []}},
], ids=["directory-prefix", "empty-new-area-suites", "shrunk-existing-area"])
def test_additive_new_file_map_rejects_unsafe_map_edits(bad_areas):
    base_cfg = {**CFG, "everything": [*CFG["everything"], impact.MAP_PATH]}
    head_cfg = {**base_cfg, "areas": bad_areas}
    assert impact.additive_new_file_map(base_cfg, head_cfg, {"shared/routing.json"}) is None


@pytest.mark.parametrize("bad_areas", [
    {**CFG["areas"], "prose": {"paths": ["prose/", "NOTES.md", "shared/routing.json"], "suites": []}},
    {**CFG["areas"], "prose": {"paths": ["prose/", "NOTES.md", "shared/routing.json"], "suites": ["   "]}},
    {**CFG["areas"], "routing": {"paths": ["shared/routing.json"], "suites": [""]}},
], ids=["existing-zero-suite-area", "existing-blank-suite", "new-blank-suite"])
def test_additive_new_file_map_rejects_zero_suite_and_blank_suites(bad_areas):
    base_cfg = {**CFG, "everything": [*CFG["everything"], impact.MAP_PATH]}
    head_cfg = {**base_cfg, "areas": bad_areas}
    assert impact.additive_new_file_map(base_cfg, head_cfg, {"shared/routing.json"}) is None


def test_remote_test_offload_paths_select_narrowly():
    pick = impact.select(["scripts/remote_test_offload.py", "scripts/test_remote_test_offload.py"])
    assert (pick["all"], pick["fallback"]) == (False, None)
    assert "scripts/test_remote_test_offload.py" in pick["suites"]


@pytest.mark.parametrize(("path", "suite"), [
    ("scripts/jobs.ps1", "scripts/test_job_local_xml.py"),
])
def test_shared_job_paths_select_their_tests_without_fallback(path, suite):
    pick = impact.select([path])
    assert (pick["all"], pick["fallback"]) == (False, None), pick["why"]
    assert impact.chosen(suite, pick)

@pytest.mark.parametrize(("path", "suite"), [
    ("claude/settings.json", "shared/hooks/test_shell_gate.py"),
    ("scripts/looks_api.py", "scripts/test_looks_ttl.py"),
    ("scripts/looks_snapshot.py", "scripts/test_looks_ttl.py"),
    ("shared/hooks/worker_routing_hook.py", "scripts/test_budget_routing.py"),
])
def test_indirect_consumers_are_in_the_scoped_lane(path, suite):
    pick = impact.select([path])
    assert pick["all"] is False, pick["why"]
    assert impact.chosen(suite, pick)


@pytest.mark.parametrize("path", [
    "shared/skills/flowstate/scripts/flowstate.py",
    "shared/skills/flowstate/scripts/flowstate_core/conductor_registry.py",
])
def test_ledger_cli_changes_select_legacy_entry_point_consumers(path):
    pick = impact.select([path])
    required = {"scripts/test_conductor_handoff.py", "scripts/test_conductor_handoff_scopes.py",
                "scripts/test_conductor_launch.py", "scripts/test_conductor_ledger.py", "scripts/test_lead_number.py",
                "shared/hooks/test_t3_tool_gate.py",
                "shared/skills/flowstate/tests/test_fresh_repo.py"}
    assert (pick["all"], pick["fallback"]) == (False, None)
    assert {suite for suite in required if not impact.chosen(suite, pick)} == set()


@pytest.mark.parametrize(("path", "suite"), [
    ("shared/skills/flowstate/scripts/flowstate_core/conductor_registry.py",
     "shared/skills/flowstate/tests/test_coordinator_handoffs.py"),
    ("shared/skills/flowstate/scripts/flowstate_core/coordinator_reports.py",
     "shared/skills/flowstate/tests/test_coordinator_handoffs.py"),
    ("shared/skills/flowstate/scripts/flowstate_core/coordinator_handoffs.py",
     "shared/skills/flowstate/tests/test_coordinator_handoffs.py"),
    ("git-hooks/pre-push", "scripts/test_land.py"),
    ("git-hooks/pre-push", "scripts/test_git_hooks.py"),
    ("git-hooks/pre-commit", "scripts/test_git_hooks.py"),
    ("scripts/git-land.sh", "scripts/test_land.py"),
    ("scripts/stale_base.py", "scripts/test_land.py"),
    ("scripts/leak_scan.py", "shared/skills/bug-bounty/scripts/test_skill_hygiene.py"),
])
def test_mac_full_lane_regressions_are_selected_from_their_implementation_paths(path, suite):
    pick = impact.select([path])

    assert (pick["all"], pick["fallback"]) == (False, None), pick["why"]
    assert suite in REAL_SUITES
    assert impact.chosen(suite, pick)


@pytest.mark.parametrize("path, reader", [
    ("scripts/looks_public.py", "scripts/test_looks_public.py"),
    ("scripts/looks_api.py", "scripts/test_looks_public.py"),
    ("shared/hooks/t3_tool_gate.py", "shared/skills/flowstate/tests/test_ea_entry_rules.py"),
    ("shared/hooks/t3_tool_gate.py", "shared/skills/flowstate/tests/test_owner_named.py"),
    ("shared/hooks/t3_tool_gate.py", "shared/skills/flowstate/tests/test_standing_rotation.py"),
    ("shared/skills/flowstate/scripts/flowstate_core/git_metadata.py", "scripts/test_attempt_git_metadata.py"),
    ("shared/skills/testing/framework/strategy.md", "packages/agent-framework/tests/test_framework_installer.py"),
    ("shared/skills/testing/scripts/policy_check.py", "packages/agent-framework/tests/test_framework_installer.py"),
    ("shared/skills/lead/SKILL.md", "scripts/test_lead_instruction_refs.py"),
    ("scripts/looks_snapshot.py", "scripts/test_looks_timetable_feeds.py"),
    ("shared/hooks/worker_role.py", "shared/skills/flowstate/tests/test_standing_rotation.py"),
    ("shared/hooks/worker_routing_hook.py", "shared/skills/flowstate/tests/test_owner_named.py"),
    ("shared/skills/flowstate/scripts/flowstate_core/git_metadata_receipt.py", "scripts/test_attempt_git_metadata.py"),
    ("shared/skills/flowstate/scripts/flowstate_core/attempt_receipts.py", "scripts/test_attempt_dispatch.py"),
    ("shared/skills/testing/scripts/verdict.py", "scripts/test_land_review_rebase.py"),
    ("scripts/devserver.py", "scripts/test_devserver_keeper.py"),
    ("scripts/devserver.py", "scripts/test_worktree_sweep_mac.py"),
])
def test_weekly_audit_readers_run_with_core(path, reader):
    pick = impact.select([path])
    selected = {name for name in REAL_SUITES if impact.chosen(name, pick)}

    assert (pick["all"], pick["fallback"]) == (False, None), pick["why"]
    assert selected < set(REAL_SUITES)
    assert set(impact.load()["core"]) <= selected
    assert reader in selected
