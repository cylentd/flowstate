"""Standalone Agent Framework selective installer tests (zero Flowstate dependency)."""
import importlib.util
import json
import pathlib
import sys

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
REPO = PKG.parents[1]
POLICY = REPO / "shared" / "skills" / "testing" / "scripts" / "policy_check.py"

sys.path.insert(0, str(PKG))
import install as af_install  # noqa: E402


def test_framework_only_installs_atomic_rule_without_flowstate(tmp_path):
    assert af_install.main(["install", "--profile", "framework-only", "--target", str(tmp_path)]) == 0
    strategy = (tmp_path / ".agents/skills/testing/framework/strategy.md").read_text(encoding="utf-8")
    assert "### Starting state and setup" in strategy
    assert (tmp_path / ".claude/skills/testing/scripts/policy_check.py").is_file()
    assert (tmp_path / ".agents/skills/test-plan/SKILL.md").is_file()
    assert not (tmp_path / ".agents/skills/flowstate").exists()
    assert not (tmp_path / ".flowstate").exists()


def test_framework_only_passes_check_and_policy_check(tmp_path):
    assert af_install.main(["install", "--profile", "framework-only", "--target", str(tmp_path)]) == 0
    assert af_install.main(["check", "--target", str(tmp_path)]) == 0
    spec = importlib.util.spec_from_file_location("policy_check", POLICY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    code, lines = mod.check(tmp_path)
    assert code == 0
    assert lines[0].startswith("strategy ")


def test_selective_without_and_with_flags(tmp_path):
    rc = af_install.main(["install", "--profile", "minimal-standards", "--with", "board-templates",
                          "--target", str(tmp_path)])
    assert rc == 0
    assert (tmp_path / ".agents/project-management/templates/TODO.md").is_file()
    assert not (tmp_path / ".claude/rules/tests.md").exists()


def test_unknown_profile_or_excluded_dependency_exits_2(tmp_path):
    assert af_install.main(["plan", "--profile", "nope", "--target", str(tmp_path)]) == 2
    rc = af_install.main(["plan", "--profile", "framework-only", "--without", "testing-standards",
                          "--target", str(tmp_path)])
    assert rc == 2


def test_adopt_and_uninstall_restore_original_file_and_clean_state(tmp_path):
    codex = tmp_path / ".codex" / "AGENTS.md"
    codex.parent.mkdir(parents=True)
    codex.write_text("# hand-written\n", encoding="utf-8")
    assert af_install.main(["install", "--profile", "minimal-standards", "--target", str(tmp_path)]) == 3
    assert af_install.main(["install", "--profile", "minimal-standards", "--adopt", "--target", str(tmp_path)]) == 0
    assert af_install.main(["uninstall", "--target", str(tmp_path)]) == 0
    assert codex.read_text(encoding="utf-8") == "# hand-written\n"
    assert not (tmp_path / ".agent-framework").exists()


def test_check_detects_modified_installed_file(tmp_path):
    assert af_install.main(["install", "--profile", "minimal-standards", "--target", str(tmp_path)]) == 0
    (tmp_path / ".agents/skills/testing/framework/strategy.md").write_text("# tampered\n", encoding="utf-8")
    assert af_install.main(["check", "--target", str(tmp_path)]) == 1


def test_manifest_path_traversal_and_malformed_json_exit_2(tmp_path):
    manifest = tmp_path / ".agent-framework" / "install-manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{bad json", encoding="utf-8")
    assert af_install.main(["uninstall", "--target", str(tmp_path)]) == 2
    bad = {"schemaVersion": 1, "profile": "p", "modules": [],
           "files": [{"path": "../escape.txt", "sha256": "0" * 64, "previousSha256": None, "backupSha256": None}]}
    manifest.write_text(json.dumps(bad), encoding="utf-8")
    assert af_install.main(["uninstall", "--target", str(tmp_path)]) == 2


def test_uninstall_refuses_corrupt_backup(tmp_path):
    codex = tmp_path / ".codex" / "AGENTS.md"
    codex.parent.mkdir(parents=True)
    codex.write_text("# orig\n", encoding="utf-8")
    assert af_install.main(["install", "--profile", "minimal-standards", "--adopt", "--target", str(tmp_path)]) == 0
    (tmp_path / ".agent-framework/backups/.codex/AGENTS.md").write_text("# corrupt\n", encoding="utf-8")
    assert af_install.main(["uninstall", "--target", str(tmp_path)]) == 3
    assert (tmp_path / ".agents/skills/testing/framework/strategy.md").is_file()


def test_uninstall_refuses_file_replaced_by_directory(tmp_path):
    assert af_install.main(["install", "--profile", "minimal-standards", "--target", str(tmp_path)]) == 0
    target = tmp_path / ".codex" / "AGENTS.md"
    target.unlink()
    target.mkdir()
    assert af_install.main(["uninstall", "--target", str(tmp_path)]) == 3
    assert (tmp_path / ".agents/skills/testing/framework/strategy.md").is_file()


def test_profile_downgrade_drops_before_rewriting_manifest(tmp_path):
    assert af_install.main(["install", "--profile", "framework-only", "--target", str(tmp_path)]) == 0
    assert (tmp_path / ".claude/rules/tests.md").is_file()
    assert af_install.main(["install", "--profile", "minimal-standards", "--target", str(tmp_path)]) == 0
    assert not (tmp_path / ".claude/rules/tests.md").exists()
    assert af_install.main(["check", "--target", str(tmp_path)]) == 0


def test_resolve_modules_rejects_cyclic_dependency(tmp_path):
    pf = tmp_path / "profiles.json"
    mf = tmp_path / "modules.json"
    pf.write_text(json.dumps({"profiles": {"p": {"modules": ["a"]}}}), encoding="utf-8")
    mf.write_text(json.dumps({"modules": {"a": {"dependsOn": ["b"], "entries": []},
                                          "b": {"dependsOn": ["a"], "entries": []}}}), encoding="utf-8")
    with pytest.raises(af_install.InstallError, match="cyclic"):
        af_install.resolve_modules("p", [], [], profiles_file=pf, modules_file=mf)


def test_generate_includes_atomic_tests_section_from_baseline(tmp_path):
    from app import generate as gen

    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"schemaVersion": 1, "targets": ["agents-md", "claude-code"],
                               "baseline": ["test-first", "atomic-tests", "one-authority"]}), encoding="utf-8")
    out = tmp_path / "project"
    assert gen.main(["generate", "--config", str(cfg), "--out", str(out)]) == 0
    assert gen.main(["check", "--config", str(cfg), "--out", str(out)]) == 0
    assert "strategy.md#starting-state-and-setup" in (out / "AGENTS.md").read_text(encoding="utf-8")


def test_domain_references_installed_and_portable(tmp_path):
    assert af_install.main(["install", "--profile", "framework-only", "--target", str(tmp_path)]) == 0
    domains = sorted((tmp_path / ".agents/references/domains").glob("*.md"))
    source = PKG / "references" / "domains"
    assert [p.name for p in domains] == sorted(p.name for p in source.glob("*.md"))
    assert {"index.md", "game-brief.md"} <= {p.name for p in domains}
    forbidden = ("Github/", "Projects/", "ui-taste.md", "modern-css-motion.md", "agentic-testing-framework", "agent-config")
    bad = [(p.name, tok) for p in domains for tok in forbidden if tok in p.read_text(encoding="utf-8")]
    assert bad == []


def test_overrides_dir_layers_personal_files_and_uninstalls_cleanly(tmp_path):
    ov = tmp_path / "overrides"
    (ov / ".claude/rules").mkdir(parents=True)
    (ov / ".claude/rules/personal.md").write_text("# personal rule\n", encoding="utf-8")
    target = tmp_path / "home"
    assert af_install.main(["install", "--profile", "minimal-standards", "--overrides-dir", str(ov), "--target", str(target)]) == 0
    assert (target / ".claude/rules/personal.md").read_text(encoding="utf-8") == "# personal rule\n"
    assert af_install.main(["check", "--target", str(target)]) == 0
    assert af_install.main(["uninstall", "--target", str(target)]) == 0
    assert not (target / ".claude/rules/personal.md").exists()


def test_overrides_dir_rejects_state_dir_and_junctions(tmp_path):
    ov = tmp_path / "ov_state"
    (ov / ".agent-framework").mkdir(parents=True)
    (ov / ".agent-framework/install-manifest.json").write_text("{}", encoding="utf-8")
    assert af_install.main(["plan", "--profile", "minimal-standards", "--overrides-dir", str(ov), "--target", str(tmp_path / "h1")]) == 2
    ov2 = tmp_path / "ov_junc"
    ov2.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    import subprocess
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(ov2 / "link"), str(outside)], check=True, capture_output=True)
    else:
        (ov2 / "link").symlink_to(outside, target_is_directory=True)
    assert af_install.main(["plan", "--profile", "minimal-standards", "--overrides-dir", str(ov2), "--target", str(tmp_path / "h2")]) == 2


def test_overrides_dir_expands_tilde_and_overrides_module_file(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    ov = tmp_path / "my-overrides"
    (ov / ".agents/skills/test-plan").mkdir(parents=True)
    (ov / ".agents/skills/test-plan/SKILL.md").write_text("# custom test-plan\n", encoding="utf-8")
    target = tmp_path / "installed"
    assert af_install.main(["install", "--profile", "minimal-standards", "--overrides-dir", "~/my-overrides", "--target", str(target)]) == 0
    assert (target / ".agents/skills/test-plan/SKILL.md").read_text(encoding="utf-8") == "# custom test-plan\n"
    assert af_install.main(["check", "--target", str(target)]) == 0
