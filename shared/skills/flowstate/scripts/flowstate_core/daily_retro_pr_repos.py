"""Keep only the PRs of the requested repository, or say why a PR export cannot be narrowed to one."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .daily_retro_github import GitHubPRs, pr_slug
from .daily_retro_repo import resolve_repository

MISSING_UNLABELLED_PRS = "the repository of every PR in the export (some name none, so it cannot be filtered)"
MISSING_SEVERAL_REPOS = "one repository in the PR export (it holds {}; pass --github-repo OWNER/REPO)"
MISSING_FOREIGN_PRS = "GitHub PRs are from repository {}, not {}"


@dataclass(frozen=True)
class PRSelection:
    prs: list[dict[str, Any]] | None
    issue: str | None = None
    repo_name: str | None = None


def _short(slug: str) -> str:
    return slug.rsplit("/", 1)[-1]


def _wanted(data: dict[str, Any], slug: str, repo: str | None, github_repo: str | None) -> bool:
    """A slug without an owner can only be compared with --github-repo by name."""
    if repo and not resolve_repository(data, repo).overlaps(resolve_repository(data, _short(slug))):
        return False
    if not github_repo:
        return True
    expected = github_repo if "/" in slug else _short(github_repo)
    return slug.casefold() == expected.casefold()


def _only(prs: list[dict[str, Any]], slug: str) -> GitHubPRs:
    """The PRs of one repository, keeping what is known about the completeness of the export."""
    return GitHubPRs(
        [pr for pr in prs if pr_slug(pr).casefold() == slug.casefold()],
        repo_name=_short(slug),
        truncated=getattr(prs, "truncated", False),
        incomplete=getattr(prs, "incomplete", False),
        oldest_updated_at=getattr(prs, "oldest_updated_at", None),
    )


def select_repo_prs(
    data: dict[str, Any], prs: list[dict[str, Any]] | None, repo: str | None, github_repo: str | None,
) -> PRSelection:
    if prs is None:
        return PRSelection(None)
    own = [pr_slug(pr) for pr in prs]
    if any(own) and not all(own):
        return PRSelection(None, MISSING_UNLABELLED_PRS)
    named = own if any(own) else [getattr(prs, "repo_name", None) or github_repo]
    held = list({slug.casefold(): slug for slug in named if slug}.values())
    if not held:
        return PRSelection(prs)
    wanted = [slug for slug in held if _wanted(data, slug, repo, github_repo)]
    if not wanted:
        asked = " ".join(f"{flag} {value}" for flag, value in
                         (("--repo", repo), ("--github-repo", github_repo)) if value)
        return PRSelection(None, MISSING_FOREIGN_PRS.format(", ".join(held), asked))
    if len(wanted) > 1:
        return PRSelection(None, MISSING_SEVERAL_REPOS.format(", ".join(wanted)))
    return PRSelection(prs if len(held) == 1 else _only(prs, wanted[0]), repo_name=_short(wanted[0]))
