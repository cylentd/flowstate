import os
import shutil
from pathlib import Path

import pytest

from scan_agentic_file import scan


def _write(tmp_path, text, name="SKILL.md"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")

    return str(p)


def _severities(findings):
    return {f["severity"] for f in findings}


def _messages(findings):
    return " | ".join(f["message"] for f in findings)


def _matching(findings, text):
    return [finding for finding in findings if text in finding["message"]]


def _frontmatter():
    return "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"


def test_clean_skill_has_no_breaking(tmp_path):
    text = (
        "---\n"
        "name: good-skill\n"
        "description: Does one thing well. Activate when asked. NOT for other things.\n"
        "---\n\n"
        "# Good Skill\n\nBody.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "breaking" not in _severities(findings)


def test_missing_frontmatter_is_breaking(tmp_path):
    findings = scan(_write(tmp_path, "# No frontmatter\n\nBody.\n"))
    assert "breaking" in _severities(findings)


def test_missing_name_and_description_breaking(tmp_path):
    text = "---\nlicense: MIT\n---\n\n# Body\n"
    findings = scan(_write(tmp_path, text))
    msgs = _messages(findings)
    assert "missing 'name'" in msgs
    assert "missing 'description'" in msgs


def test_angle_bracket_placeholder_in_description_not_flagged(tmp_path):
    # <path>-style placeholders are legitimate; the angle-bracket check was removed.
    text = (
        "---\nname: x\n"
        "description: Handles <path> now. NOT for others.\n---\n\n# X\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "angle bracket" not in _messages(findings)


def test_non_kebab_name_flagged(tmp_path):
    text = "---\nname: BadName\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "kebab-case" in _messages(findings)


def test_unresolved_reference_flagged(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "See `references/missing.md` for depth.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "unresolved cross-reference" in _messages(findings)
    assert _matching(findings, "unresolved cross-reference")[0]["kind"] == "finding"


def test_resolved_reference_not_flagged(tmp_path):
    os.makedirs(tmp_path / "references")
    (tmp_path / "references" / "here.md").write_text("x", encoding="utf-8")
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "See `references/here.md` for depth.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "unresolved cross-reference" not in _messages(findings)


def test_dispatch_mode_phrase_emits_caller_contract_lead(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "# X\n\nRun as a fresh non-fork subagent on the flagship tier.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "caller-contract" in _messages(findings)


def test_no_dispatch_phrase_no_caller_contract_lead(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "# X\n\nDo the thing, then report.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "caller-contract" not in _messages(findings)


def test_bundled_gate_without_error_handling_emits_fail_open_lead(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "gate.py").write_text(
        "import subprocess\nsubprocess.run(['git', 'diff'])\n", encoding="utf-8"
    )
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "fail-open" in _messages(findings)


def test_bundled_gate_with_check_true_no_fail_open_lead(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "gate.py").write_text(
        "import subprocess\nsubprocess.run(['git', 'diff'], check=True)\n",
        encoding="utf-8",
    )
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "fail-open" not in _messages(findings)


def test_bundled_gate_with_spaced_check_no_fail_open_lead(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "gate.py").write_text(
        "import subprocess\nsubprocess.run(['git', 'diff'], check = True)\n",
        encoding="utf-8",
    )
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "fail-open" not in _messages(findings)


def test_json_duplicate_key_flagged(tmp_path):
    text = (
        '{\n  "hooks": {\n'
        '    "PreToolUse": [{"a": 1}],\n'
        '    "PreToolUse": [{"b": 2}]\n'
        "  }\n}\n"
    )
    findings = scan(_write(tmp_path, text, name="agent-hooks.json"))
    msgs = _messages(findings)
    assert "duplicate JSON key" in msgs
    assert "PreToolUse" in msgs
    assert _matching(findings, "duplicate JSON key")[0]["kind"] == "finding"


def test_json_unique_keys_no_duplicate_finding(tmp_path):
    text = '{\n  "hooks": {\n    "PreToolUse": [{"a": 1}],\n    "Stop": [{"b": 2}]\n  }\n}\n'
    findings = scan(_write(tmp_path, text, name="agent-hooks.json"))
    assert "duplicate JSON key" not in _messages(findings)


def test_jsonc_or_invalid_json_does_not_crash(tmp_path):
    text = '{\n  // a comment, not strict JSON\n  "hooks": {}\n}\n'
    findings = scan(_write(tmp_path, text, name="settings.json"))
    assert "duplicate JSON key" not in _messages(findings)
    assert "strict JSON" in _messages(findings)
    assert _matching(findings, "strict JSON")[0]["kind"] == "lead"


def test_json_os_override_inconsistency_flagged(tmp_path):
    text = (
        '{\n  "hooks": {\n'
        '    "Stop": [{"type": "command", "command": "a.sh", "windows": "a.ps1"}],\n'
        '    "PreToolUse": [{"type": "command", "command": "b.sh"}]\n'
        "  }\n}\n"
    )
    findings = scan(_write(tmp_path, text, name="agent-hooks.json"))
    assert "OS override" in _messages(findings)


def test_json_os_override_consistent_not_flagged(tmp_path):
    text = (
        '{\n  "hooks": {\n'
        '    "Stop": [{"type": "command", "command": "a.sh", "windows": "a.ps1"}],\n'
        '    "PreToolUse": [{"type": "command", "command": "b.sh", "windows": "b.ps1"}]\n'
        "  }\n}\n"
    )
    findings = scan(_write(tmp_path, text, name="agent-hooks.json"))
    assert "OS override" not in _messages(findings)


def test_json_no_os_overrides_anywhere_not_flagged(tmp_path):
    text = (
        '{\n  "hooks": {\n'
        '    "Stop": [{"type": "command", "command": "a.sh"}],\n'
        '    "PreToolUse": [{"type": "command", "command": "b.sh"}]\n'
        "  }\n}\n"
    )
    findings = scan(_write(tmp_path, text, name="agent-hooks.json"))
    assert "OS override" not in _messages(findings)


def test_unresolved_script_reference_flagged(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "Run `scripts/missing_tool.py` first.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "unresolved cross-reference: scripts/missing_tool.py" in _messages(findings)


def test_unresolved_sibling_skill_reference_flagged(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "Steer to `.claude/skills/env-health/env-health.py` for probing.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "env-health" in _messages(findings)


def test_claude_skills_reference_resolves_via_shared_skills_source(tmp_path):
    # Skills live once at shared/skills/<name>/ and are junction-linked as both
    # ~/.claude/skills/<name>/ and ~/.agents/skills/<name>/ — a reference to the
    # .claude form resolves when the shared/skills source exists.
    os.makedirs(tmp_path / "shared" / "skills" / "sib")
    (tmp_path / "shared" / "skills" / "sib" / "SKILL.md").write_text("y", encoding="utf-8")
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "See `.claude/skills/sib/SKILL.md`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert "unresolved cross-reference: .claude/skills/sib/SKILL.md" not in _messages(findings)


def test_agents_skills_reference_resolves_via_shared_skills_source(tmp_path):
    os.makedirs(tmp_path / "shared" / "skills" / "sib")
    (tmp_path / "shared" / "skills" / "sib" / "SKILL.md").write_text("y", encoding="utf-8")
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "See `~/.agents/skills/sib/SKILL.md`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert "unresolved cross-reference" not in _messages(findings)


def test_missing_shared_skills_reference_flagged(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "See `shared/skills/missing/SKILL.md`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert "unresolved cross-reference: shared/skills/missing/SKILL.md" in _messages(findings)


def test_absolute_and_nested_paths_are_not_truncated(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "Run `/Users/person/repo/scripts/missing.py` or `docs/scripts/missing.py`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert "unresolved cross-reference" not in _messages(findings)


def test_glob_reference_is_not_reported_as_a_truncated_path(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "Read `.claude/rules/qa-*.md`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert "unresolved cross-reference" not in _messages(findings)


def test_design_reference_resolves_and_missing_reference_is_flagged(tmp_path):
    os.makedirs(tmp_path / "designs")
    (tmp_path / "designs" / "current.md").write_text("y", encoding="utf-8")
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "Read `designs/current.md` and `docs/designs/missing.md`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    messages = _messages(findings)
    assert "unresolved cross-reference: designs/current.md" not in messages
    assert "unresolved cross-reference: docs/designs/missing.md" in messages


def test_skill_slash_invocation_needs_no_command_file(tmp_path):
    text = (
        "---\nname: weather-report\n"
        "description: A digest. NOT for other things.\n---\n\n"
        "# Weather Report\n\nScope a run with `/weather-report <env>`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert "slash trigger" not in _messages(findings)


def test_bundled_script_without_paired_test_flagged(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "tool.py").write_text("x = 1\n", encoding="utf-8")
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "no paired test (test_tool.py)" in _messages(findings)
    assert _matching(findings, "no paired test")[0]["kind"] == "lead"


def test_bundled_script_with_flat_paired_test_not_flagged(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "tool.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "scripts" / "test_tool.py").write_text("def test_x(): pass\n", encoding="utf-8")
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "no paired test (test_tool.py)" not in _messages(findings)


def test_bundled_script_with_nested_tests_dir_not_flagged(tmp_path):
    os.makedirs(tmp_path / "scripts" / "tests")
    (tmp_path / "scripts" / "tool.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "scripts" / "tests" / "test_tool.py").write_text(
        "def test_x(): pass\n", encoding="utf-8"
    )
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "no paired test (test_tool.py)" not in _messages(findings)


def test_support_and_alternate_test_files_are_not_bundled_scripts(tmp_path):
    os.makedirs(tmp_path / "scripts")
    for name in ("__init__.py", "conftest.py", "setup.py", "tool_test.py"):
        (tmp_path / "scripts" / name).write_text("x = 1\n", encoding="utf-8")
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "no paired test" not in _messages(findings)


def test_non_utf8_bundled_script_does_not_abort_scan(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "tool.py").write_bytes(b"x = '\xff'\n")
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "no paired test (test_tool.py)" in _messages(findings)


def test_non_utf8_target_does_not_abort_scan(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_bytes(
        b"---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n\xff\n"
    )
    findings = scan(str(path))
    assert "breaking" not in _severities(findings)


def test_duplicate_helper_across_scripts_flagged(tmp_path):
    os.makedirs(tmp_path / "scripts")
    body = "def _shared_parse(x):\n    return x\n"
    (tmp_path / "scripts" / "a.py").write_text(body, encoding="utf-8")
    (tmp_path / "scripts" / "b.py").write_text(body, encoding="utf-8")
    (tmp_path / "scripts" / "test_a.py").write_text("def test_x(): pass\n", encoding="utf-8")
    (tmp_path / "scripts" / "test_b.py").write_text("def test_x(): pass\n", encoding="utf-8")
    text = "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n# X\n"
    findings = scan(_write(tmp_path, text))
    assert "_shared_parse() defined in 2 bundled scripts" in _messages(findings)
    assert _matching(findings, "_shared_parse()")[0]["kind"] == "lead"


def test_dead_doc_citation_outside_the_allowlisted_shapes_is_flagged(tmp_path):
    text = _frontmatter() + "Constraint detail in `docs/reference/uiauto-worktree-naming.md`.\n"
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert _matching(findings, "docs/reference/uiauto-worktree-naming.md")


def test_dead_ide_and_script_citations_are_flagged(tmp_path):
    text = _frontmatter() + (
        "See `agents/ide/claude/CLAUDE.md` and `agents/scripts/gate.sh`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert _matching(findings, "agents/ide/claude/CLAUDE.md")
    assert _matching(findings, "agents/scripts/gate.sh")


def test_resolvable_broad_citation_not_flagged(tmp_path):
    os.makedirs(tmp_path / "docs" / "reference")
    (tmp_path / "docs" / "reference" / "here.md").write_text("y", encoding="utf-8")
    text = _frontmatter() + "Detail in `docs/reference/here.md`.\n"
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert not _matching(findings, "docs/reference/here.md")


def test_broad_citation_is_a_lead_not_a_finding(tmp_path):
    text = _frontmatter() + "See `docs/reference/gone.md`.\n"
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    hits = _matching(findings, "docs/reference/gone.md")
    assert hits and all(h["kind"] == "lead" for h in hits)


def test_urls_placeholders_and_globs_are_not_treated_as_citations(tmp_path):
    text = _frontmatter() + (
        "Docs at `https://example.com/a/b.md`, path `<workspace-root>/.worktrees/x.md`, "
        "env `$HOME/cfg.yaml`, glob `agents/rules/*.md`, absolute `/etc/hosts.txt`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert not _matching(findings, "does not resolve here")


def test_placeholder_rooted_rule_files_are_not_cut_down_to_absolute_paths(tmp_path):
    # `<FLOWSTATE_HOME>/shared/instructions.md` names a shape; the rule-file pattern must not
    # start matching at the `/` after the placeholder and report `/shared/instructions.md`.
    text = _frontmatter() + (
        "Judge it against `<FLOWSTATE_HOME>/shared/instructions.md`, "
        "`{repo}/claude/CLAUDE.md` and `$HOME/shared/instructions.md`.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert not _matching(findings, "unresolved cross-reference")


def test_extensionless_and_unbackticked_paths_are_not_treated_as_citations(tmp_path):
    text = _frontmatter() + (
        "Directory `agents/tools/ndp_rest/` and bare docs/reference/loose.md in prose.\n"
    )
    findings = scan(_write(tmp_path, text), repo_root=str(tmp_path))
    assert not _matching(findings, "does not resolve here")


def test_untwinned_file_emits_no_parity_lead(tmp_path):
    # No twin-surface concept remains: a single-source layout has nothing to check
    # in parity with.
    findings = scan(_write(tmp_path, _frontmatter() + "Body.\n"), repo_root=str(tmp_path))
    assert not _matching(findings, "twinned surface")


def test_frontmatter_allowlist_accepts_argument_hint_and_when_to_use(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n"
        "when_to_use: Use this when asked. NOT for other things.\n"
        "argument-hint: [path]\n---\n\n# X\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "unknown frontmatter key" not in _messages(findings)


def test_frontmatter_allowlist_rejects_unknown_key(tmp_path):
    text = (
        "---\nname: x\ndescription: A skill. NOT for others.\n"
        "totally-made-up: yes\n---\n\n# X\n"
    )
    findings = scan(_write(tmp_path, text))
    assert "unknown frontmatter key: 'totally-made-up'" in _messages(findings)


def test_combined_description_and_when_to_use_over_limit_flagged(tmp_path):
    text = (
        "---\nname: x\n"
        f"description: {'a' * 900} NOT for others.\n"
        f"when_to_use: {'b' * 900}\n---\n\n# X\n"
    )
    findings = scan(_write(tmp_path, text))
    hits = _matching(findings, "over 1536")
    assert hits and hits[0]["severity"] == "needed"


def test_reduced_line_budget_applies_to_claude_md(tmp_path):
    lines = "\n".join(f"line {i}" for i in range(220))
    text = _frontmatter() + lines + "\n"
    findings = scan(_write(tmp_path, text, name="CLAUDE.md"))
    hits = _matching(findings, "> 200")
    assert hits


def test_skill_directory_scans_without_not_found_finding(tmp_path):
    (tmp_path / "SKILL.md").write_text(
        "---\nname: x\ndescription: A skill. NOT for others.\n---\n\n"
        "See `references/here.md` and `scripts/tool.py`.\n",
        encoding="utf-8",
    )
    os.makedirs(tmp_path / "references")
    (tmp_path / "references" / "here.md").write_text("y", encoding="utf-8")
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "tool.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "scripts" / "test_tool.py").write_text("def test_x(): pass\n", encoding="utf-8")

    findings = scan(str(tmp_path))
    assert not _matching(findings, "file not found")
    assert not _matching(findings, "SKILL.md not found")
    assert "unresolved cross-reference" not in _messages(findings)


def test_skill_directory_without_skill_md_yields_finding(tmp_path):
    os.makedirs(tmp_path / "scripts")
    (tmp_path / "scripts" / "tool.py").write_text("x = 1\n", encoding="utf-8")

    findings = scan(str(tmp_path))
    assert _matching(findings, "SKILL.md not found")


def test_always_never_named_as_pattern_not_counted(tmp_path):
    text = _frontmatter() + (
        "no cargo-culted ALWAYS/NEVER here, just prose about the `ALWAYS/NEVER` pattern.\n"
    )
    findings = scan(_write(tmp_path, text))
    assert not _matching(findings, "ALWAYS/NEVER")


def test_four_always_directives_trigger_lead(tmp_path):
    text = _frontmatter() + (
        "ALWAYS do the first thing.\n"
        "ALWAYS do the second thing.\n"
        "ALWAYS do the third thing.\n"
        "ALWAYS do the fourth thing.\n"
    )
    findings = scan(_write(tmp_path, text))
    hits = _matching(findings, "all-caps ALWAYS/NEVER")
    assert hits and hits[0]["kind"] == "lead"


@pytest.fixture
def installed_corpus(tmp_path, monkeypatch):
    parents = Path(__file__).resolve().parents
    repo_root = next((parent for parent in parents if (parent / "shared/skills").is_dir()), None)
    if repo_root is None:
        return None
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(tmp_path))
    legacy = tmp_path / "Github" / "agent-config"
    for relative in ("shared/instructions.md", "claude/CLAUDE.md"):
        destination = legacy / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo_root / relative, destination)
    shutil.copytree(repo_root / "claude/rules", tmp_path / ".claude/rules")
    return repo_root


def test_repository_skill_corpus_has_no_unresolved_reference_findings(installed_corpus):
    repo_root = installed_corpus
    if repo_root is None:
        return
    skills = sorted((repo_root / "shared" / "skills").glob("*/SKILL.md"))
    assert skills
    unresolved = [f"{skill.parent.name}: {finding['message']}"
                  for skill in skills for finding in scan(str(skill), repo_root=str(repo_root))
                  if "unresolved cross-reference" in finding["message"]]

    assert unresolved == []
