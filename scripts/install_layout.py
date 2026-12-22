"""Select and plan the checkout links, instruction stubs, and managed profiles."""

import json
import os
from pathlib import Path
import re
import sys

import codex_rules
import codex_suite_rules
from flowstate_platform.folder_links import inspect
from install_transaction import Change, git, json_bytes, link_state, ordinary, read_file, wake_state
import lead_settings
from personal_jobs import LEGACY_CATALOG, MANIFEST, export_personal_jobs, legacy_scripts
from repo_home import NEW_RELATIVE, OLD_RELATIVE, repo_home

LINKS = {
    ".claude/skills": "shared/skills",
    ".agents/skills": "shared/skills",
    ".agents/hooks": "shared/hooks",
    ".agents/scripts": "shared/scripts",
    ".agents/references": "packages/agent-framework/references",
    ".agents/testsched": "testsched",
    ".claude/hooks": "claude/hooks",
    ".claude/docs": "claude/docs",
    ".claude/rules": "claude/rules",
    ".claude/agents": "claude/agents",
}
STUBS = {
    ".claude/CLAUDE.md": "claude/CLAUDE.md",
    "Projects/CLAUDE.md": "shared/projects/AGENTS.md",
    "Projects/AGENTS.md": "shared/projects/AGENTS.md",
}
LOCAL_PROJECT_INSTRUCTIONS = ".flowstate/project-instructions.md"
UPGRADE_BUNDLE = "personal-jobs"


def select_repo(home, upgrade_from, explicit):
    selected = explicit or repo_home(home)
    new = home / NEW_RELATIVE
    if explicit is None and upgrade_from == selected and new.is_dir():
        selected = new
    repo = selected.resolve()
    lead_settings.destination(repo)  # Refuse transient worktrees before touching user state.
    if not repo.is_dir():
        raise ValueError(f"checkout missing: {repo}")
    git_dir = Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.strip())
    if not (repo / ".git").is_dir() or git_dir != repo / ".git":
        raise ValueError(f"expected the canonical checkout: {repo}")
    return repo, git_dir


def archive(home, source, repo, running, config_items):
    if source.resolve() in {repo, running}:
        raise ValueError("--upgrade-from requires a separate pre-upgrade checkout")
    inputs = {}
    for item in config_items:
        name, separator, path = item.partition("=")
        if not name or not separator or not path or name in inputs:
            raise ValueError("--archive-config expects distinct NAME=PATH entries")
        inputs[name] = Path(path).absolute()
    for path in [*(source / name for name in (*legacy_scripts(source), LEGACY_CATALOG)), *inputs.values()]:
        if read_file(path) is None:
            raise ValueError(f"missing pre-upgrade file: {path}")
    destination = home / ".flowstate" / UPGRADE_BUNDLE
    ordinary(destination.parent)
    bundle = export_personal_jobs(source, destination, config=inputs)
    manifest = json.loads(read_file(bundle / MANIFEST))
    expected = {MANIFEST, *manifest["files"]}
    for root, dirs, files in os.walk(bundle):
        for name in (*dirs, *files):
            ordinary(Path(root) / name)
        for name in files:
            if (Path(root) / name).relative_to(bundle).as_posix() not in expected:
                raise ValueError(f"unexpected file in personal bundle: {Path(root) / name}")
    return bundle


def plan_links(plan, home, repo, previous):
    known = {home / OLD_RELATIVE, home / NEW_RELATIVE, repo}
    if previous is not None:
        known.add(previous)
    for relative, target in LINKS.items():
        link = home / relative
        before = link_state(link)
        state = inspect(link)
        wanted = repo / target
        if not wanted.is_dir():
            raise ValueError(f"link target directory missing: {wanted}")
        if relative == ".agents/references" and not (wanted / "domains/index.md").is_file():
            raise ValueError(f"domain reference index missing: {wanted / 'domains/index.md'}")
        ordinary(wanted)
        if state.points_to(wanted) and not state.dangling:
            plan.report("link", True, link)
            continue
        if state.target is not None and not any(state.points_to(root / target) for root in known):
            raise ValueError(f"{link} points to foreign directory {state.target}")
        if previous is None and not state.dangling and state.points_to(home / OLD_RELATIVE / target):
            raise ValueError(f"{link} still targets the legacy checkout; use --upgrade-from to archive it")
        kind = "junction" if os.name == "nt" else "symlink"
        plan.add("link", Change("link", str(link), before, [kind, str(wanted)]))


def home_reference(path, home):
    return "~/" + path.relative_to(home).as_posix() if path.is_relative_to(home) else path.as_posix()


def references_local_project_instructions(path, text):
    reference = f"~/{LOCAL_PROJECT_INSTRUCTIONS}"
    if path.name == "CLAUDE.md":
        return any(line.rstrip() == f"@{reference}" for line in text.splitlines())
    return re.search(rf"^Read `{re.escape(reference)}`(?=\s|[.!?]|$)", text, re.MULTILINE) is not None


def plan_stubs(plan, home, repo, previous):
    roots = (repo, home / OLD_RELATIVE, home / NEW_RELATIVE, previous)
    for relative, target in STUBS.items():
        project_stub = relative.startswith("Projects/")
        if project_stub and not (home / "Projects").is_dir():
            continue
        path, reference = home / relative, home_reference(repo / target, home)
        old = read_file(path)
        if old is None:
            line = f"@{reference}" if path.name == "CLAUDE.md" else f"Read `{reference}` before working here."
            data = f"# {path.parent.name} instructions\n\n{line}\n".encode("utf-8")
        else:
            text = old.decode("utf-8-sig")
            if project_stub and references_local_project_instructions(path, text):
                local_target = home / LOCAL_PROJECT_INSTRUCTIONS
                if not local_target.is_file():
                    raise ValueError(f"{path}: project instruction target missing: {local_target}")
                plan.report("stub", True, path)
                continue
            alternatives = "|".join(re.escape(home_reference(root / target, home)) for root in roots if root)
            updated, count = re.subn(rf"(?:{alternatives})(?=[\r\n`]|$)", lambda _: reference, text)
            if not count:
                raise ValueError(f"{path} exists and is not the stub")
            data = old if updated == text else updated.encode("utf-8-sig" if old.startswith(b"\xef\xbb\xbf") else "utf-8")
        plan.file("stub", path, data)


def plan_codex(plan, sources, home):
    codex = home / ".codex"
    config = codex / "config.toml"
    old = (read_file(config) or b"").decode("utf-8")
    plan.file("codex", config, codex_rules.with_settings(old).encode("utf-8"))
    plan.file("codex", codex / "AGENTS.md", codex_rules.joined_rules(sources).encode("utf-8"))
    plan.file("codex", codex / "rules/suite-guard.rules", codex_suite_rules.render().encode("utf-8"))


def profile(plan, label, path, fragments, sources):
    old = read_file(path)
    try:
        local = json.loads(old) if old is not None else {}
        merged = local
        for name in fragments:
            merged = lead_settings.merge(merged, json.loads((sources / "claude" / name).read_bytes()))
    except ValueError:
        plan.report(label, False, f"{path} drifted")
        return
    plan.file(label, path, old if old is not None and local == merged else json_bytes(merged))


def plan_profiles(plan, sources, home, repo):
    lead = lead_settings.FRAGMENT.name
    profile(plan, "lead", lead_settings.destination(repo), [lead], sources)
    wake = repo / lead_settings.WAKE_HOME
    path = lead_settings.wake_destination(repo)
    if wake_state(wake) is None:
        origin = git(repo, "rev-parse", "--verify", "origin/main^{commit}", check=False)
        if origin.returncode:
            print("SKIP wake origin/main is unavailable")
            return
        plan.add("wake", Change("wake", str(wake), None, [origin.stdout.strip()]))
    profile(plan, "wake", path, [lead, lead_settings.WAKE_FRAGMENT.name], sources)


def report_capabilities(sources, home, isolated):
    import subprocess

    core = subprocess.run([sys.executable, str(sources / "claude/hooks/lead-core.py"), "--check"],
                          capture_output=True, text=True, check=True)
    if os.name != "nt":
        print("UNSUPPORTED Windows guard status requires Windows")
    elif isolated:
        print("SKIP Windows guard status in an isolated home")
    else:
        report_windows_guards(sources)
    return core.stdout.strip()


def report_windows_guards(sources):
    import subprocess

    script = str(sources / "scripts/guard-status.ps1").replace("'", "''")
    command = (f". '{script}'; Get-GuardStatus $env:USERPROFILE | "
               'ForEach-Object { if ($_.Ok) { "OK guard $($_.Detail)" } '
               'else { "ADVISORY guard $($_.Detail). $($_.Fix)" } }')
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", command], check=True)
    except (OSError, subprocess.CalledProcessError):
        print("SKIP Windows guard status is unavailable")
