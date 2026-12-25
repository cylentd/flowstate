"""Select and plan the checkout links, instruction stubs, and managed profiles."""

from codecs import BOM_UTF8
import json
import os
from pathlib import Path
import re
import sys

import codex_rules
import codex_suite_rules
from flowstate_platform.folder_links import inspect
from install_settings import BASELINE
from install_transaction import Change, git, json_bytes, link_state, ordinary, own_file, read_file, wake_state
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
RULES_LINK = ".claude/rules"
SHARED_LINKS = [link for link in LINKS if link != RULES_LINK]  # The house rules are optional; these are not.
STUBS = {
    ".claude/CLAUDE.md": "claude/CLAUDE.md",
    "Projects/CLAUDE.md": "shared/projects/AGENTS.md",
    "Projects/AGENTS.md": "shared/projects/AGENTS.md",
}
LOCAL_PROJECT_INSTRUCTIONS = ".flowstate/project-instructions.md"
CODEX_CONFIG = ".codex/config.toml"
CODEX_RULES = ".codex/AGENTS.md"
CODEX_GUARD = ".codex/rules/suite-guard.rules"  # Its header marks a home where an install wrote the Codex files.
SAVED = ".before-flowstate"  # Ends the name of the copy kept of a Codex file the first install replaced.
UPGRADE_BUNDLE = "personal-jobs"
NO_CHECKOUT = ("no checkout at {}. Move yours there, or set FLOWSTATE_HOME to its path and leave it set. "
               "To use another one just once, add --repo <path>")
WEB_SERVER = ".agents/devserver"
# What Flowstate's hooks, jobs and tools write as they run. An uninstall names these folders and leaves them.
STATE_FOLDERS = (".flowstate", ".agent-config-code", ".agent-conductor", ".agent-guard", ".agent-hooks", ".agent-jobs",
                 ".agent-land", ".agent-timelog", ".loadgate", WEB_SERVER)


def select_repo(home, upgrade_from, explicit):
    selected = explicit or repo_home(home)
    new = home / NEW_RELATIVE
    if explicit is None and upgrade_from == selected and new.is_dir():
        selected = new
    repo = selected.resolve()
    lead_settings.destination(repo)  # Refuse transient worktrees before touching user state.
    if not repo.is_dir():
        raise ValueError(f"checkout missing: {repo}" if repo != home / OLD_RELATIVE else NO_CHECKOUT.format(new))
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


def known_roots(home, repo, previous=None):
    """Every place a Flowstate checkout has lived, so a link or line from an earlier install is still known as ours."""
    return [root for root in (repo, home / OLD_RELATIVE, home / NEW_RELATIVE, previous) if root]


def already_installed(home, roots):
    return (home / ".flowstate" / BASELINE).is_file() or any(
        inspect(home / relative).points_to(root / target) for relative, target in LINKS.items() for root in roots)


def plan_links(plan, home, repo, previous, links=LINKS):
    known = known_roots(home, repo, previous)
    for relative in links:
        link, target = home / relative, LINKS[relative]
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


def remove_links(plan, home, roots, links=LINKS):
    for relative in links:
        link = home / relative
        if any(inspect(link).points_to(root / LINKS[relative]) for root in roots):
            plan.add("link", Change("link", str(link), link_state(link), None))


def home_reference(path, home):
    return "~/" + path.relative_to(home).as_posix() if path.is_relative_to(home) else path.as_posix()


def stub_heading(path):
    return f"# {path.parent.name} instructions"


def stub_line(path, reference):
    return f"@{reference}" if path.name == "CLAUDE.md" else f"Read `{reference}` before working here."


def references_local_project_instructions(path, text):
    reference = f"~/{LOCAL_PROJECT_INSTRUCTIONS}"
    if path.name == "CLAUDE.md":
        return any(line.rstrip() == f"@{reference}" for line in text.splitlines())
    return re.search(rf"^Read `{re.escape(reference)}`(?=\s|[.!?]|$)", text, re.MULTILINE) is not None


def plan_stubs(plan, home, repo, previous):
    roots = known_roots(home, repo, previous)
    for relative, target in STUBS.items():
        project_stub = relative.startswith("Projects/")
        if project_stub and not (home / "Projects").is_dir():
            continue
        path, reference = home / relative, home_reference(repo / target, home)
        old = read_file(path)
        if old is None:
            data = f"{stub_heading(path)}\n\n{stub_line(path, reference)}\n".encode("utf-8")
        else:
            text = old.decode("utf-8-sig")
            if project_stub and references_local_project_instructions(path, text):
                local_target = home / LOCAL_PROJECT_INSTRUCTIONS
                if not local_target.is_file():
                    raise ValueError(f"{path}: project instruction target missing: {local_target}")
                plan.report("stub", True, path)
                continue
            alternatives = "|".join(re.escape(home_reference(root / target, home)) for root in roots)
            updated, count = re.subn(rf"(?:{alternatives})(?=[\r\n`]|$)", lambda _: reference, text)
            if not count:
                raise ValueError(f"{path} exists and is not the stub. Add this line to it, "
                                 f"or leave out the house rules: {stub_line(path, reference)}")
            data = old if updated == text else updated.encode("utf-8-sig" if old.startswith(BOM_UTF8) else "utf-8")
        plan.file("stub", path, data)


def remove_stubs(plan, home, roots):
    """Drop the line an install generated, and the file when it holds nothing else."""
    for relative, target in STUBS.items():
        path = home / relative
        lines = (own_file(path) or b"").splitlines(keepends=True)
        ours = {stub_line(path, home_reference(root / target, home)).encode("utf-8") for root in roots}
        kept = [line for line in lines if line.removeprefix(BOM_UTF8).strip() not in ours]
        if kept != lines:
            generated = all(line.strip() in (b"", stub_heading(path).encode("utf-8")) for line in kept)
            plan.file("stub", path, None if generated else b"".join(kept))


def saved_copy(path):
    return path.with_name(path.name + SAVED)


def plan_codex(plan, sources, home):
    """Write Flowstate's Codex files. A first install keeps a copy of each file it replaces."""
    config = (read_file(home / CODEX_CONFIG) or b"").decode("utf-8")
    wanted = {CODEX_CONFIG: codex_rules.with_settings(config), CODEX_RULES: codex_rules.joined_rules(sources),
              CODEX_GUARD: codex_suite_rules.render()}
    first = not codex_suite_rules.is_ours(read_file(home / CODEX_GUARD))
    for relative, text in wanted.items():
        path, data = home / relative, text.encode("utf-8")
        current, saved = read_file(path), saved_copy(path)
        if first and current not in (None, data):
            if read_file(saved) not in (None, current):
                raise ValueError(f"{saved} holds an older copy of yours; move it out of the folder first")
            plan.file("codex-saved", saved, current)
        plan.file("codex", path, data)


def restored_config(current, saved):
    """Codex's config as the first install found it plus the user's later edits, or None when none of it is theirs."""
    before = (saved or b"").decode("utf-8")
    if current is None or current == codex_rules.with_settings(before).encode("utf-8"):
        return saved
    rest = codex_rules.without_settings(current.decode("utf-8"), before)
    return rest.encode("utf-8") if rest.strip() else None


def remove_codex(plan, home):
    """Put back the Codex files the first install replaced."""
    if not codex_suite_rules.is_ours(own_file(home / CODEX_GUARD)):
        return  # An install never wrote these files.
    for relative in (CODEX_CONFIG, CODEX_RULES, CODEX_GUARD):
        path = home / relative
        saved = read_file(saved_copy(path))
        plan.file("codex", path, restored_config(read_file(path), saved) if relative == CODEX_CONFIG else saved)
        plan.file("codex-saved", saved_copy(path), None)


def plan_house_rules(plan, sources, home, repo, previous, wanted):
    """Put the house rules where Claude Code and Codex load them, or take them out."""
    if wanted:
        plan_links(plan, home, repo, previous, [RULES_LINK])
        plan_stubs(plan, home, repo, previous)
        plan_codex(plan, sources, home)
    else:
        roots = known_roots(home, repo, previous)
        remove_links(plan, home, roots, [RULES_LINK])
        remove_stubs(plan, home, roots)
        remove_codex(plan, home)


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


def lead_core_status(sources):
    import subprocess

    return subprocess.run([sys.executable, str(sources / "claude/hooks/lead-core.py"), "--check"],
                          capture_output=True, text=True, check=True).stdout.strip()


def report_windows_guards(sources, isolated):
    """The author's own advice for a Windows PC, such as a firewall rule. It goes with the house rules."""
    import subprocess

    if os.name != "nt":
        print("UNSUPPORTED Windows guard status requires Windows")
        return
    if isolated:
        print("SKIP Windows guard status in an isolated home")
        return
    script = str(sources / "scripts/guard-status.ps1").replace("'", "''")
    command = (f". '{script}'; Get-GuardStatus $env:USERPROFILE | "
               'ForEach-Object { if ($_.Ok) { "OK guard $($_.Detail)" } '
               'else { "ADVISORY guard $($_.Detail). $($_.Fix)" } }')
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", command], check=True)
    except (OSError, subprocess.CalledProcessError):
        print("SKIP Windows guard status is unavailable")
