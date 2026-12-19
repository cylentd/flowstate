"""Install a global ignore file for Flowstate's local-only artifacts, and an optional repo template."""

from pathlib import Path
import subprocess

HEADER = "# Flowstate local-only artifacts, written by install.py. Edits are overwritten on the next install.\n"
INSTALL_NOTE = "# install.py copies"


def global_ignore_bytes(repo):
    """The global ignore body: the checkout's git/ignore (one source of truth) under a new header."""
    lines = (repo / "git/ignore").read_text(encoding="utf-8").splitlines()
    body = "\n".join(line for line in lines if not line.startswith(INSTALL_NOTE))
    return f"{HEADER}{body}\n".encode("utf-8")


def plan_gitignore(plan, home, repo):
    """Plan ~/.flowstate/gitignore and return its path."""
    ours = home / ".flowstate/gitignore"
    plan.file("gitignore", ours, global_ignore_bytes(repo))
    return ours


def excludes_value(config, home, environ):
    """The user's global ignore file: core.excludesFile, else Git's default $XDG_CONFIG_HOME/git/ignore
    (~/.config/git/ignore when that is unset), which Git reads only when the file exists. Empty when neither."""
    result = subprocess.run(["git", "config", "--file", str(config), "--get", "core.excludesfile"],
                            capture_output=True, text=True, encoding="utf-8")
    if result.stdout.strip():
        return result.stdout.strip()
    base = Path(environ.get("XDG_CONFIG_HOME") or home / ".config")
    default = base / "git/ignore"
    return default.as_posix() if default.is_file() else ""


def note_existing(ours, existing):
    """One line for a user whose own excludesfile was kept."""
    if Path(existing).expanduser().as_posix() != ours.as_posix():
        print(f"NOTE core.excludesfile is already {existing}; kept. To add Flowstate's patterns: "
              f"cat {ours.as_posix()} >> {existing}")


def apply_template(repo, target):
    """Create TARGET/.gitignore from the template, or append only its missing lines. Never removes a line."""
    if not target.is_dir():
        raise ValueError(f"gitignore template target is not a directory: {target}")
    template = (repo / "templates/gitignore").read_text(encoding="utf-8")
    path = target / ".gitignore"
    if not path.exists():
        path.write_text(template, encoding="utf-8")
        print(f"ADD gitignore-template created {path}")
        return
    current = path.read_text(encoding="utf-8")
    have = {line.strip() for line in current.splitlines()}
    missing = [line for line in template.splitlines() if line.strip() and line.strip() not in have]
    if not missing:
        print(f"OK  gitignore-template {path} already has every line")
        return
    lead = "\n" if current and not current.endswith("\n") else ""
    path.write_text(current + lead + "\n".join(missing) + "\n", encoding="utf-8")
    print(f"ADD gitignore-template appended {len(missing)} line(s) to {path}")
