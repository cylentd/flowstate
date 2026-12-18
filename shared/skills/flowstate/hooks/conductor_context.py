"""Claude Code SessionStart hook for conductor sessions.

Does nothing unless env CLAUDE_CONDUCTOR names a repo (set by bin/claude-conductor.cmd),
or this is a T3 Code thread (env T3CODE_THREAD_ID) the ledger lists as a conductor; then
`hello` re-sends that ledger session, which keeps a T3 conductor from going stale.
CLAUDE_CONDUCTOR_PATH, also set by the launcher, is the repo's folder; else the `path` the ledger
stored with `hello --path` (a scope key); else a matching working directory or a legacy project
folder. When <path>/flowstate.json
or the legacy conductor-scopes.json declares the key, its vision file replaces VISION.md,
a `Scope:` line lists its paths and a `Todo:`
line names its board (a vision or todo outside the repo folder is ignored); the repo's
own conductor gets one line naming the scopes it does not own.
Then records the conductor with the ledger (`hello`, silent on failure) and prints, as plain stdout (which SessionStart adds to the session context, on
startup, resume, clear and compact alike): the ledger brief, the global VISION.md,
the repo's VISION.md, and one line telling the session to load the conductor skill.
A resume whose transcript still holds that output (after the last compaction) says
`hello` and prints nothing.
Each part is capped at 60 lines. Never fails a session start: always exits 0.

Test overrides: CONDUCTOR_LEDGER_CMD (path to the ledger script),
CONDUCTOR_GITHUB_DIR (replaces ~/Github; its sibling `Projects` folder replaces ~/Projects).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"

from . import BUNDLED_CLI, LEDGER_TIMEOUT_SECONDS, SHARED_DIRECTORY_DEPTH  # noqa: E402
from ..scripts.flowstate_core.aliases import canon  # noqa: E402
from .conductor_id import read_ledger, retired_notice, t3_conductor  # noqa: E402

CAP = 60
# Claude Code's transcript records, as seen in real transcripts on 2026-12-12.
RESUME_SOURCE = "resume"
SESSION_START_EVENT = "SessionStart"
COMPACT_BOUNDARY = "compact_boundary"


def brief_marker(repo: str) -> str:
    """The brief's last line: printed by every brief for this repo, and by nothing else."""
    return f"You are the {repo} conductor: load the conductor skill."


def is_brief(entry: dict, marker: str) -> bool:
    if entry.get("isSidechain"):
        return False  # a subagent's context, not the one being resumed
    attached = entry.get("attachment") or {}
    return attached.get("hookEvent") == SESSION_START_EVENT and any(
        marker in str(attached.get(field) or "") for field in ("content", "stdout"))


def context_holds_brief(transcript: str, marker: str) -> bool:
    """True when a brief was injected after the last compaction. Unreadable means False."""
    held = False
    try:
        with open(transcript, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                if marker not in line and COMPACT_BOUNDARY not in line:
                    continue
                entry = json.loads(line)
                if entry.get("subtype") == COMPACT_BOUNDARY:
                    held = False
                elif is_brief(entry, marker):
                    held = True
    except (OSError, ValueError, AttributeError):
        return False
    return held


def read_payload() -> dict:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def cap(text: str) -> str:
    return "\n".join(text.splitlines()[:CAP])


def read_vision(path: Path) -> str:
    try:
        return cap(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return ""


def ledger_path_for(repo: str) -> str:
    """The repo folder `hello --path` stored for a scope key, else ""."""
    try:
        data = read_ledger()
        return str(((data.get("conductors") or {}).get(repo) or {}).get("path") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def inside_repo(repo_path: Path, rel: str) -> Path | None:
    """repo_path/rel, or None when it resolves outside the repo folder."""
    try:
        target = (repo_path / rel).resolve()
        return repo_path / rel if target.is_relative_to(repo_path.resolve()) else None
    except (OSError, ValueError):
        return None


def parse_scope(repo_path: Path, raw: object) -> dict | None:
    """A scope as {"paths": [str], "exclude": [str], "vision": Path|None, "todo": Path|None}; None when malformed.
    A vision or todo that leaves the repo folder is dropped, the rest of the scope kept."""
    if not isinstance(raw, dict):
        return None
    paths = raw.get("paths")
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        return None
    exclude = raw.get("exclude", [])
    if not isinstance(exclude, list) or not all(isinstance(p, str) for p in exclude):
        return None
    out: dict = {"paths": paths, "exclude": exclude}
    for field in ("vision", "todo"):
        value = raw.get(field)
        if value is not None and not isinstance(value, str):
            return None
        out[field] = inside_repo(repo_path, value) if value else None
    return out


def read_scopes(repo_path: Path) -> dict:
    """Use the current scopes when declared, otherwise read the legacy file."""
    for filename in ("flowstate.json", "conductor-scopes.json"):
        try:
            config = json.loads((repo_path / filename).read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return {}
        if not isinstance(config, dict):
            return {}
        if "scopes" not in config:
            continue
        scopes = config["scopes"]
        if not isinstance(scopes, dict):
            return {}
        parsed = {key: parse_scope(repo_path, value) for key, value in scopes.items()}
        return {key: value for key, value in parsed.items() if value}
    return {}


def scope_paths(scope: dict) -> str:
    """The scope's globs, then the `exclude` globs carved out of them for other scopes."""
    owned = ", ".join(scope["paths"])
    return f"{owned} except {', '.join(scope['exclude'])}" if scope["exclude"] else owned


def ledger_hello(script: Path, repo: str, session: str, path: str = "") -> None:
    """Record this repo's live conductor session. Failure is silent."""
    try:
        if script.is_file():
            subprocess.run(
                [sys.executable, str(script), "hello", "--repo", repo,
                 "--session", session, *(["--path", path] if path else [])],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LEDGER_TIMEOUT_SECONDS,
            )
    except Exception:
        pass


def ledger_brief(script: Path, repo: str) -> str:
    try:
        if not script.is_file():
            return ""
        r = subprocess.run(
            [sys.executable, str(script), "brief", "--repo", repo],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LEDGER_TIMEOUT_SECONDS,
        )
        return cap(r.stdout) if r.returncode == 0 else ""
    except Exception:
        return ""


def ledger_script() -> Path:
    return Path(os.environ.get("CONDUCTOR_LEDGER_CMD") or BUNDLED_CLI)


def declared_path(repo: str) -> str:
    return os.environ.get("CLAUDE_CONDUCTOR_PATH") or ledger_path_for(repo)


def build(repo: str, session: str) -> str:
    legacy_root = os.environ.get("CONDUCTOR_GITHUB_DIR")
    github = Path(legacy_root or Path.home() / "Github")
    script = ledger_script()
    given = declared_path(repo)
    # A bare name is a folder under ~/Github, else under its sibling ~/Projects (2026-11-16).
    roots = (github, github.parent / "Projects")
    cwd = Path.cwd()
    found = (cwd if not legacy_root and cwd.name == repo else
             next((r / repo for r in roots if (r / repo).is_dir()), github / repo))
    repo_path = Path(given) if given else found
    ledger_hello(script, repo, session, given)
    scopes = read_scopes(repo_path)
    scope = scopes.get(repo)
    vision = (scope["vision"] if scope else None) or repo_path / "VISION.md"
    shared = (github / "agent-config" / "shared" if legacy_root else
              Path(__file__).resolve().parents[SHARED_DIRECTORY_DEPTH])
    parts = [
        ("Ledger brief", ledger_brief(script, repo)),
        ("Global vision", read_vision(shared / "VISION.md")),
        (f"{repo} vision", read_vision(vision)),
    ]
    out = [f"## {title}\n{body}" for title, body in parts if body.strip()]
    if scope:
        out.append(f"Scope: {scope_paths(scope)}")
        if scope["todo"]:
            out.append(f"Todo: {scope['todo']}")
    elif scopes:
        others = "; ".join(f"{k} ({scope_paths(v)})" for k, v in scopes.items())
        out.append(f"Not yours (scope conductors own them): {others}")
    out.append(f"Repo path: {repo_path}")
    out.append(brief_marker(repo))
    return "\n\n".join(out)


def main() -> None:
    payload = read_payload()
    data = read_ledger()
    if notice := retired_notice(data):
        print(notice)
        return
    repo = canon(data, (os.environ.get("CLAUDE_CONDUCTOR") or "").strip())
    session = f"conductor-{repo}"
    if not repo:
        found = t3_conductor(data)
        if not found:
            return
        repo, session = found
    try:
        if payload.get("source") == RESUME_SOURCE and context_holds_brief(
                payload.get("transcript_path") or "", brief_marker(repo)):
            ledger_hello(ledger_script(), repo, session, declared_path(repo))
            return
        sys.stdout.reconfigure(encoding="utf-8")
        print(build(repo, session))
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
