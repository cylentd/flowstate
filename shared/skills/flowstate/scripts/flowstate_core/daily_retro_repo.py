"""Which ledger, wake-log and verdict records belong to the repository `daily-retro` reports on.

One repository can hold several Flowstate scopes, so records are matched to the repository, not to one scope.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from .scope_keys import scope_key

CONDUCTOR_PATH_FIELDS = ("project_binding", "path")
CHECKOUT_SUFFIXES = (  # a git dir, a nested Claude worktree, or a `<repo>-worktrees/<name>` sibling
    re.compile(r"/\.git$"), re.compile(r"/\.claude/worktrees/[^/]+$"), re.compile(r"-worktrees/[^/]+$"),
)
T3_WORKTREE_RE = re.compile(r"/\.t3/worktrees/([^/]+)/[^/]+$")


def _checkout_root(raw: str) -> str:
    """The repository root of a git dir or worktree path; only its name for a T3 worktree."""
    path = raw.strip().replace("\\", "/").rstrip("/").casefold()
    if match := T3_WORKTREE_RE.search(path):
        return match.group(1)
    for suffix in CHECKOUT_SUFFIXES:
        path = suffix.sub("", path)
    return path


def _folder(root: str) -> str:
    return root.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Repository:
    data: dict[str, Any]
    names: frozenset[str]
    scopes: frozenset[str]
    roots: frozenset[str]

    def has_scope(self, candidate: Any) -> bool:
        return isinstance(candidate, str) and bool(candidate.strip()) and scope_key(self.data, candidate) in self.scopes

    def has_checkout(self, raw: Any) -> bool:
        if not isinstance(raw, str) or not raw.strip():
            return False
        root = _checkout_root(raw)
        if "/" not in root:
            return root in self.names or self.has_scope(root)
        return root in self.roots if self.roots else _folder(root) in self.names

    def overlaps(self, other: Repository) -> bool:
        return bool(self.scopes & other.scopes or self.names & other.names)


def resolve_repository(data: dict[str, Any], name: str) -> Repository:
    """The repository that a scope key or a repository folder name refers to."""
    conductors = [
        (scope_key(data, key), {_checkout_root(entry[field]) for field in CONDUCTOR_PATH_FIELDS
                                if isinstance(entry.get(field), str) and entry[field].strip()})
        for key, entry in (data.get("conductors") or {}).items() if isinstance(entry, dict)
    ]
    seed = scope_key(data, name)
    names = {name.casefold(), seed} | {_folder(root) for key, roots in conductors if key == seed for root in roots}
    members = [(key, roots) for key, roots in conductors
               if key in names or names & {_folder(root) for root in roots}]
    return Repository(
        data=data,
        names=frozenset(names),
        scopes=frozenset({seed, *(key for key, _ in members)}),
        roots=frozenset(root for _, roots in members for root in roots),
    )


def scope_in(repository: Repository | None, candidate: Any) -> bool:
    """No repository means the report covers every record."""
    return repository is None or repository.has_scope(candidate)


def checkout_in(repository: Repository | None, raw: Any) -> bool:
    return repository is None or repository.has_checkout(raw)


def verdict_in(repository: Repository | None, record: dict[str, Any]) -> bool:
    if repository is None:
        return True
    for field in ("git_common_dir", "repo"):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return repository.has_checkout(value)
    return False


def observed_repos(data: dict[str, Any], wake_rows: list[dict[str, Any]], verdicts: list[dict[str, Any]]) -> set[str]:
    """Distinct scope keys and repository folder names visible across ledger, wake log and verdicts."""
    seen: set[str] = set()

    def add_name(raw: Any) -> None:
        if isinstance(raw, str) and raw.strip():
            seen.add(scope_key(data, _folder(_checkout_root(raw))))

    for name in (data.get("conductors") or {}):
        add_name(name)
    for item in data.get("items") or []:
        if isinstance(item, dict):
            add_name(item.get("repo"))
    for row in (data.get("attempts") or {}).values():
        if isinstance(row, dict):
            add_name((row.get("expected") or {}).get("scope"))
    for row in (data.get("lead_rotations") or {}).values():
        if isinstance(row, dict):
            add_name(row.get("scope"))
    for row in (data.get("incidents") or {}).values():
        if isinstance(row, dict):
            add_name(row.get("project"))
    for row in wake_rows:
        add_name(row.get("scope"))
    for record in verdicts:
        add_name(record.get("git_common_dir") or record.get("repo"))
    return seen
