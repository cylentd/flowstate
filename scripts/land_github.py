"""GitHub PR landing with an explicit head precondition and host-enforced checks."""
import re

from land_worktree import BASE, ancestor, git, require_checkout, snapshot, verify_remote
from testsched import stack

GITHUB_ORIGIN = re.compile(
    r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
    r"([\w.-]+/[\w.-]+?)(?:\.git)?/?\Z", re.IGNORECASE
)
MERGE_METHODS = {"merge": "allow_merge_commit", "squash": "allow_squash_merge", "rebase": "allow_rebase_merge"}
OPEN = 2  # The PR is open and GitHub reports that it cannot be merged yet.


def repository(repo):
    origin = git(repo, "config", "--get", "remote.origin.url")
    match = GITHUB_ORIGIN.fullmatch(origin)
    if not match:
        raise ValueError("default landing requires a GitHub origin. Use --direct if direct landing is authorized")
    return match[1]


def api_for(repo, name, request):
    def api(endpoint, *args):
        return request("api", f"repos/{name}/{endpoint}".rstrip("/"), "--hostname", "github.com", *args, cwd=repo)
    return api


def strict_ruleset(api, rule):
    settings = rule.get("parameters") or {}
    if settings.get("strict_required_status_checks_policy") is not True or not settings.get("required_status_checks"):
        return False
    ruleset = api(f"rulesets/{rule['ruleset_id']}")
    return ruleset.get("enforcement") == "active" and ruleset.get("bypass_actors") == []


def strict_classic(api):
    protection = api(f"branches/{BASE}/protection")
    checks = protection.get("required_status_checks") or {}
    admins = protection.get("enforce_admins") or {}
    return (checks.get("strict") is True and bool(checks.get("checks") or checks.get("contexts"))
            and admins.get("enabled") is True)


PLAN_LIMIT = re.compile(
    r"(?:gh: )?Upgrade to GitHub Pro or make this repository public to enable this feature\. \(HTTP 403\)")


def branch_rules(api):
    """Rules on the base branch. A private repo on a free plan has no rulesets and GitHub answers 403."""
    try:
        return api(f"rules/branches/{BASE}", "--paginate", "--slurp")
    except ValueError as error:
        if PLAN_LIMIT.fullmatch(str(error).strip()):
            return [[]]
        raise


def direct_reason(api):
    """Return a reason for automatic direct landing, or None if normal PR merge is safe."""
    actions = api("actions/permissions").get("enabled")
    protected = api(f"branches/{BASE}").get("protected")
    pages = branch_rules(api)
    if (type(actions) is not bool or type(protected) is not bool or not isinstance(pages, list)
            or not pages or not all(isinstance(page, list) for page in pages)):
        raise ValueError("GitHub did not report complete Actions permissions and branch protection")
    rules = [rule for page in pages for rule in page]
    if any(rule["type"] == "merge_queue" for rule in rules):
        raise ValueError("GitHub requires a merge queue, which this landing runner cannot verify")
    if actions and (any(strict_ruleset(api, rule) for rule in rules if rule["type"] == "required_status_checks")
                    or protected and strict_classic(api)):
        return None
    reason = "GitHub Actions is disabled" if not actions else "GitHub does not enforce up-to-date required checks"
    if protected or rules:
        raise ValueError(f"{reason}. Active branch protection or rules block automatic direct landing")
    return reason


def require_pr_policy(api):
    if reason := direct_reason(api):
        raise ValueError(f"{reason}. Use the default landing command for the unprotected base")


def require_direct_policy(api):
    if direct_reason(api) is None:
        raise ValueError("GitHub now enforces PR freshness. Restart with the default landing command")


def merge_method(settings, preferred):
    if preferred:
        if settings.get(MERGE_METHODS[preferred]) is not True:
            raise ValueError(f"GitHub does not allow the configured {preferred} merge method")
        return preferred
    for method, permission in MERGE_METHODS.items():
        if settings.get(permission) is True:
            return method
    raise ValueError("GitHub reports no enabled merge method")


def exact_pull(pr, name, branch, base, head):
    if (pr["state"] != "open" or pr["head"]["ref"] != branch or pr["head"]["sha"] != head
            or (pr["head"].get("repo") or {}).get("full_name", "").lower() != name.lower()
            or pr["base"]["ref"] != BASE or pr["base"]["sha"] != base):
        raise ValueError("the GitHub PR no longer matches the verified head and base")


def find_or_open(api, repo, branch, base, head, name):
    owner = name.split("/", 1)[0]
    pulls = api("pulls", "--method", "GET", "-f", "state=open", "-f", f"head={owner}:{branch}")
    if len(pulls) > 1:
        raise ValueError("more than one open PR uses this task branch")
    if pulls:
        pr, = pulls
        previous = pr["head"]["sha"]
        exact_pull(pr, name, branch, base, previous)
        if previous != head and ancestor(repo, previous, head):
            require_checkout(repo, branch, head)
            git(repo, "push", "--no-follow-tags", "origin", f"{head}:refs/heads/{branch}")
            pr = api(f"pulls/{pr['number']}")
    else:
        require_checkout(repo, branch, head)
        git(repo, "push", "--no-follow-tags", "origin", f"{head}:refs/heads/{branch}")
        title = git(repo, "show", "-s", "--format=%s", head)
        body = git(repo, "show", "-s", "--format=%b", head)
        require_checkout(repo, branch, head)
        pr = api("pulls", "--method", "POST", "-f", f"head={branch}", "-f", f"base={BASE}",
                 "-f", f"title={title}", "-f", f"body={body}")
    print(pr["html_url"], flush=True)
    exact_pull(pr, name, branch, base, head)
    return pr


def land_pr(repo, branch, base, head, preferred, request, *, name, open_only=False):
    api = api_for(repo, name, request)
    require_pr_policy(api)
    if snapshot(repo, branch, base) != head:
        raise ValueError("the checked source changed. Reverify before opening the PR")
    pr = find_or_open(api, repo, branch, base, head, name)
    require_checkout(repo, branch, head)
    if open_only:
        return 0, None
    number = str(pr["number"])
    status = request("pr", "view", number, "--repo", f"github.com/{name}",
                     "--json", "headRefOid,mergeStateStatus", cwd=repo)
    if status["headRefOid"] != head:
        raise ValueError("the GitHub PR moved after verification")
    if pr["draft"] or status["mergeStateStatus"] != "CLEAN":
        print(f"PR still open. GitHub merge state: {status['mergeStateStatus']}", flush=True)
        return OPEN, None
    method = merge_method(api(""), preferred)
    require_pr_policy(api)
    exact_pull(api(f"pulls/{number}"), name, branch, base, head)
    if stack.fetch(repo, branch=BASE) != base or snapshot(repo, branch, base) != head:
        raise ValueError("the checked base or source changed. Reverify before merging")
    result = api(f"pulls/{number}/merge", "--method", "PUT", "-f", f"sha={head}", "-f", f"merge_method={method}")
    if result["merged"] is not True:
        raise ValueError(f"GitHub did not merge the PR: {result.get('message', 'no reason provided')}")
    return 0, verify_remote(repo, result["sha"], git(repo, "rev-parse", f"{head}^{{tree}}"), base)
