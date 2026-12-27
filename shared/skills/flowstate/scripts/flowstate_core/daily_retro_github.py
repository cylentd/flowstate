"""Read merged PRs and their check contexts from GitHub GraphQL, one request at a time, for `daily-retro`."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from .conductor_registry import Fail
from .daily_retro_checks import GraphQLPR, connection_truncated
from .self_pull import _parse_utc

GITHUB_PR_LIMIT = 100  # Max merged PRs fetched per GraphQL page.
GITHUB_COMMIT_LIMIT = 20  # Initial commits per PR.
GITHUB_SUITE_LIMIT = 5  # 100 PRs * 20 commits * (50 contexts + 5 suites * 21 nodes) < 500k.
GITHUB_RUN_LIMIT = 20  # Larger histories are explicitly incomplete.
GITHUB_CONTEXT_LIMIT = 50  # Max check contexts per commit GraphQL page.
GITHUB_MAX_PR_PAGES = 10  # Cap sequential PR pages before reporting truncated/unknown.
GITHUB_MAX_SUB_PAGES = 20  # Cap sequential commit/context follow-up pages per PR or commit.
GITHUB_TIMEOUT_SECONDS = 30  # Bound a single gh api graphql call.

GITHUB_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
PR_URL_REPO_RE = re.compile(r"^https?://[^/]+/([\w.-]+/[\w.-]+)/pull/\d+")

CONTEXT_FIELDS = """
  pageInfo { hasNextPage endCursor }
  nodes {
    __typename
    ... on CheckRun { id name conclusion status }
    ... on StatusContext { context state }
  }
"""
COMMIT_FIELDS = f"""
  pageInfo {{ hasNextPage endCursor }}
  nodes {{ commit {{
    oid
    statusCheckRollup {{ state contexts(first: $contexts) {{ {CONTEXT_FIELDS} }} }}
    checkSuites(first: {GITHUB_SUITE_LIMIT}) {{
      pageInfo {{ hasNextPage }}
      nodes {{
        allRuns: checkRuns(first: {GITHUB_RUN_LIMIT}, filterBy: {{checkType: ALL}}) {{
          pageInfo {{ hasNextPage }}
          nodes {{ id name conclusion status }}
        }}
      }}
    }}
  }} }}
"""

MERGED_PRS_QUERY = f"""
query($owner: String!, $name: String!, $limit: Int!, $commits: Int!, $contexts: Int!, $cursor: String) {{
  repository(owner: $owner, name: $name) {{
    name
    nameWithOwner
    pullRequests(states: MERGED, first: $limit, after: $cursor, orderBy: {{field: UPDATED_AT, direction: DESC}}) {{
      pageInfo {{ hasNextPage endCursor }}
      nodes {{ number mergedAt updatedAt headRefName commits(first: $commits) {{ {COMMIT_FIELDS} }} }}
    }}
  }}
}}
""".strip()

PR_COMMITS_QUERY = f"""
query($owner: String!, $name: String!, $number: Int!, $commits: Int!, $contexts: Int!, $cursor: String!) {{
  repository(owner: $owner, name: $name) {{
    pullRequest(number: $number) {{ commits(first: $commits, after: $cursor) {{ {COMMIT_FIELDS} }} }}
  }}
}}
""".strip()

COMMIT_CONTEXTS_QUERY = f"""
query($owner: String!, $name: String!, $oid: GitObjectID!, $contexts: Int!, $cursor: String!) {{
  repository(owner: $owner, name: $name) {{
    object(oid: $oid) {{
      ... on Commit {{ statusCheckRollup {{ contexts(first: $contexts, after: $cursor) {{ {CONTEXT_FIELDS} }} }} }}
    }}
  }}
}}
""".strip()


class GitHubPRs(list):
    """PR dicts plus the repository they came from and whether the list is whole."""

    def __init__(
        self,
        items: list[dict[str, Any]],
        *,
        repo_name: str | None = None,
        truncated: bool = False,
        incomplete: bool = False,
        oldest_updated_at: datetime | None = None,
    ) -> None:
        super().__init__(items)
        self.repo_name = repo_name
        self.truncated = truncated
        self.incomplete = incomplete
        self.oldest_updated_at = oldest_updated_at


def _run_gh(cmd: list[str]) -> str:
    try:
        result = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                                timeout=GITHUB_TIMEOUT_SECONDS,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as err:
        raise Fail(f"GitHub query failed: {err}", 1) from err
    if result.returncode != 0:
        raise Fail(f"gh api graphql exited {result.returncode}: {result.stderr.strip()}", 1)
    return result.stdout


def _graphql_call(runner, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    cmd = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        if value is None:
            continue
        flag = "-F" if isinstance(value, int) and not isinstance(value, bool) else "-f"
        cmd.extend([flag, f"{key}={value}"])
    raw = (runner or _run_gh)(cmd)
    try:
        payload = json.loads(raw)
    except ValueError as err:
        raise Fail(f"GitHub GraphQL returned invalid JSON: {err}", 1) from err
    if not isinstance(payload, dict):
        raise Fail("GitHub GraphQL response must be a JSON object", 1)
    if payload.get("errors") and not payload.get("data"):
        raise Fail(f"GitHub GraphQL error: {payload['errors']}", 1)
    return payload


def _next_cursor(conn: dict[str, Any], seen: set[str]) -> str | None:
    page_info = conn.get("pageInfo")
    if not isinstance(page_info, dict) or page_info.get("hasNextPage") is not True:
        return None
    cursor = page_info.get("endCursor")
    if not isinstance(cursor, str) or not cursor or cursor in seen:
        return None
    return cursor


def _follow_pages(conn: dict[str, Any], query: str, variables: dict[str, Any], path: tuple[str, ...], runner) -> None:
    """Append later pages to `conn`. A page that fails leaves it marked as having more."""
    seen: set[str] = set()
    for _ in range(GITHUB_MAX_SUB_PAGES):
        cursor = _next_cursor(conn, seen)
        if cursor is None:
            return
        seen.add(cursor)
        payload = _graphql_call(runner, query, {**variables, "cursor": cursor})
        next_conn = payload.get("data")
        for key in ("repository", *path):
            next_conn = (next_conn or {}).get(key)
        if payload.get("errors") or not isinstance(next_conn, dict) or not isinstance(next_conn.get("nodes"), list):
            return
        conn["nodes"].extend(next_conn["nodes"])
        conn["pageInfo"] = next_conn.get("pageInfo")


def _paginate_contexts(owner: str, name: str, commit: dict[str, Any], runner) -> None:
    rollup = commit.get("statusCheckRollup")
    oid = commit.get("oid")
    if not isinstance(rollup, dict) or not isinstance(oid, str) or not oid:
        return
    contexts = rollup.get("contexts")
    if isinstance(contexts, dict) and isinstance(contexts.get("nodes"), list):
        _follow_pages(contexts, COMMIT_CONTEXTS_QUERY,
                      {"owner": owner, "name": name, "oid": oid, "contexts": GITHUB_CONTEXT_LIMIT},
                      ("object", "statusCheckRollup", "contexts"), runner)


def _paginate_pr_commits(owner: str, name: str, pr: dict[str, Any], runner) -> None:
    commits = pr.get("commits")
    number = pr.get("number")
    if not isinstance(commits, dict) or not isinstance(commits.get("nodes"), list):
        return
    if type(number) is int:
        _follow_pages(commits, PR_COMMITS_QUERY, {
            "owner": owner, "name": name, "number": number,
            "commits": GITHUB_COMMIT_LIMIT, "contexts": GITHUB_CONTEXT_LIMIT,
        }, ("pullRequest", "commits"), runner)
    for entry in commits["nodes"]:
        if isinstance(entry, dict) and isinstance(entry.get("commit"), dict):
            _paginate_contexts(owner, name, entry["commit"], runner)


def _oldest_updated(nodes: list[dict[str, Any]]) -> datetime | None:
    stamps = [ts for node in nodes if (ts := _parse_utc(node.get("updatedAt"))) is not None]
    return min(stamps) if stamps else None


def _merged_prs(raw: list[Any]) -> tuple[list[dict[str, Any]], bool]:
    """(usable PRs, whether any entry had to be dropped)."""
    kept = [node for node in raw if isinstance(node, dict) and _parse_utc(node.get("mergedAt")) is not None]
    return kept, len(kept) != len(raw)


def _extract_payload(payload: Any) -> GitHubPRs:
    if isinstance(payload, list):
        nodes, dropped = _merged_prs(payload)
        return GitHubPRs(nodes, repo_name=extract_pr_repo(nodes), incomplete=dropped)
    if isinstance(payload, dict):
        repo_obj = (payload.get("data") or {}).get("repository") or {}
        conn = repo_obj.get("pullRequests") if isinstance(repo_obj, dict) else None
        if isinstance(conn, dict) and isinstance(conn.get("nodes"), list):
            nodes, dropped = _merged_prs(conn["nodes"])
            info = conn.get("pageInfo")
            invalid_page = not isinstance(info, dict) or type(info.get("hasNextPage")) is not bool
            return GitHubPRs(
                [GraphQLPR(node) for node in nodes],
                repo_name=_repo_name_from_obj(repo_obj) or extract_pr_repo(nodes),
                truncated=connection_truncated(conn, conn["nodes"]),
                incomplete=dropped or invalid_page or bool(payload.get("errors")),
                oldest_updated_at=_oldest_updated(nodes),
            )
    raise Fail("GitHub PR payload must be a GraphQL response or a list of PR objects", 2)


def _repo_name_from_obj(repo_obj: dict[str, Any]) -> str | None:
    name = repo_obj.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    nwo = repo_obj.get("nameWithOwner")
    if isinstance(nwo, str) and "/" in nwo:
        return nwo.split("/", 1)[1].strip() or None
    return None


def pr_slug(pr: dict[str, Any]) -> str | None:
    """The repository one PR names, as OWNER/REPO when the owner is known and REPO otherwise."""
    repo_val = pr.get("repository")
    if isinstance(repo_val, dict):
        owned = repo_val.get("nameWithOwner")
        if isinstance(owned, str) and "/" in owned:
            return owned.strip()
        if name := _repo_name_from_obj(repo_val):
            return name
    elif isinstance(repo_val, str) and repo_val.strip():
        return repo_val.strip()
    url = pr.get("url")
    match = PR_URL_REPO_RE.match(url) if isinstance(url, str) else None
    return match.group(1) if match else None


def extract_pr_repo(github_prs: list[dict[str, Any]]) -> str | None:
    """The repository name every labelled PR of a payload agrees on."""
    names = {slug.rsplit("/", 1)[-1] for pr in github_prs if (slug := pr_slug(pr))}
    return next(iter(names)) if len(names) == 1 else None


def _fetch_pages(owner: str, name: str, limit: int, cutoff: datetime | None, runner):
    """(PRs, truncated, incomplete), newest update first, stopping once a page reaches past the cutoff."""
    nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor: str | None = None
    incomplete = False
    for _ in range(GITHUB_MAX_PR_PAGES):
        payload = _graphql_call(runner, MERGED_PRS_QUERY, {
            "owner": owner, "name": name, "limit": limit,
            "commits": GITHUB_COMMIT_LIMIT, "contexts": GITHUB_CONTEXT_LIMIT, "cursor": cursor,
        })
        page = _extract_payload(payload)
        nodes.extend(page)
        incomplete = incomplete or page.incomplete
        covered = cutoff is not None and page.oldest_updated_at is not None and page.oldest_updated_at < cutoff
        if not page.truncated or covered:
            return nodes, False, incomplete
        cursor = _next_cursor(payload["data"]["repository"]["pullRequests"], seen)
        if cursor is None:
            break
        seen.add(cursor)
    return nodes, True, incomplete


def fetch_github_prs(
    github_repo: str,
    *,
    limit: int = GITHUB_PR_LIMIT,
    cutoff: datetime | None = None,
    runner=None,
) -> GitHubPRs:
    """Fetch merged PRs and their commit check contexts sequentially, paginating only as needed."""
    if not GITHUB_REPO_RE.fullmatch(github_repo):
        raise Fail(f"invalid --github-repo '{github_repo}', expected OWNER/REPO", 2)
    owner, name = github_repo.split("/", 1)
    nodes, truncated, incomplete = _fetch_pages(owner, name, limit, cutoff, runner)
    for pr in nodes:
        if cutoff is None or _parse_utc(pr["mergedAt"]) >= cutoff:
            _paginate_pr_commits(owner, name, pr, runner)
    return GitHubPRs(nodes, repo_name=name, truncated=truncated, incomplete=incomplete,
                     oldest_updated_at=_oldest_updated(nodes))


def load_github_prs(path: Path) -> GitHubPRs:
    try:
        return _extract_payload(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as err:
        raise Fail(f"cannot read --github-json {path}: {err}", 2) from err
