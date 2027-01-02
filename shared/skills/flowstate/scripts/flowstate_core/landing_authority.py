"""Read-only deployment preflight for a project with an explicit machine policy.

The `landing` block in ~/.flowstate/config.json maps Git project identities to action policies.
Each policy names an exact `target` and an absolute `evidence_dir` maintained by the landing gates.
Staging also needs `isolated: true` and `auto_promotes: false`. Evidence is read from
<evidence_dir>/<action>/<candidate>.json and must attest to the existing review, CI and QA gates
for that exact landing. The deploy adapter must still run the normal landing checks and pin the
actual operation to the returned target and commit. Ordinary repository land commands keep their
existing authority path.

Filing a `prod-release` ask runs the same gates for the configured production target, all but the Owner's yes.
"""
import json
from pathlib import Path

from .aliases import canon
from .authority import LEAD, ORCHESTRATOR, identify, leads, refuse, require_fresh_lead, require_role
from .conductor_registry import EA, Fail, bound_coordinator, chain_tokens, registration
from .git_metadata import discover_tree
from .owner_relay import RELEASE, approval_problem, check_sha
from .remote_attempt import run_git
from .store import configured_store, project_identity, read_user_config, store_dir

COMMAND = "landing-authority"
STAGING, PRODUCTION = ACTIONS = ("staging", "production")
GATES = ("review", "ci", "qa")


def project_binding(data, scope):
    return (data["conductors"].get(scope) or {}).get("project_binding")


def bind_release_ask(data, item, decision):
    """Refuse a release ask that could not land once approved, then pin its destination before the item can move."""
    if decision and decision["kind"] == RELEASE:
        try:
            ready = check_release(data, item["repo"], PRODUCTION, None, decision["candidate"])[0]
        except Fail as error:
            raise Fail(f"{RELEASE} ask not filed: {error}", error.code) from error
        decision.update(landing_scope=ready["repo"], landing_project=ready["project"])


def check_ea_launch(data, project, token, ea):
    """A reporting line is independent of the Owner-authorized launch of an Orchestrator."""
    if not any(row.get("status") == "registered" and row.get("project") == project and row.get("new") == token
               and row.get("by") == ea and row.get("authorized_by")
               for row in (data.get("orchestrator_launches") or {}).values()):
        refuse("landing grant chain has no Owner-authorized Orchestrator launch")


def check_chain(data, caller, scope, project):
    # Only this scope can supply a Lead registration. Unrelated live scopes cannot supply a grant.
    scoped = {**data, "conductors": {scope: data["conductors"][scope]}}
    try:
        chain = chain_tokens(scoped, caller.token)
    except Fail as error:
        refuse(f"landing grant chain failed: {error}")
    child, child_role = None, None
    for index, token in enumerate(chain):
        entry = registration(scoped, token)
        # Registrations written before roles were recorded still show what they were.
        orchestrated = token in (data.get("coordinators") or {}) or "coordinator_successor" in entry
        role = entry.get("role", ORCHESTRATOR if orchestrated else LEAD)
        if role == EA:
            if index != len(chain) - 1 or child_role != ORCHESTRATOR:
                refuse("landing grant chain contains an unexpected EA registration")
            check_ea_launch(scoped, project, child, token)
        elif entry.get("project_binding") not in (None, project) or entry.get("scope", scope) != scope:
            refuse("landing grant chain crosses a different scope or project")
        if index == 0 and role != caller.role:
            refuse("landing grant chain does not match the caller's registered role")
        if child_role == ORCHESTRATOR and role != EA and entry.get("coordinator_successor") != child:
            refuse("landing grant chain has no recorded Orchestrator transfer")
        child, child_role = token, role


def check_actor(data, scope, project):
    caller = identify(data)
    if caller.token in (data.get("settled") or {}):
        refuse(f"{caller.token} is retired and may not land")
    if caller.role == LEAD and leads(data, caller, scope):
        require_fresh_lead(data, caller, scope, "land")
    else:
        require_role(caller, (LEAD, ORCHESTRATOR), "land")
    if project_binding(data, scope) != project:
        refuse(f"{scope} needs an explicit binding to this project")
    if caller.role == LEAD and not leads(data, caller, scope):
        refuse(f"{caller.token} does not lead scope {scope}")
    if caller.role == ORCHESTRATOR and (caller.entry.get("project_binding") != project or
                                       bound_coordinator(data, scope, allow_unbound=False) != caller.token):
        refuse(f"{caller.token} needs an explicit binding to this scope and project")
    check_chain(data, caller, scope, project)
    return caller


def target_policy(config, request):
    deployments = config.get("landing")
    project = deployments.get(request["project"]) if isinstance(deployments, dict) else None
    block = project.get(request["action"]) if isinstance(project, dict) else None
    if not isinstance(block, dict) or not request["target"].strip() or block.get("target") != request["target"]:
        refuse("landing target is absent from the project's trusted configuration or does not match")
    if request["action"] == STAGING:
        if block.get("isolated") is not True or block.get("auto_promotes") is not False:
            refuse("staging requires positive isolation evidence and no automatic production promotion")
        production = project.get(PRODUCTION)
        if isinstance(production, dict) and production.get("target") == block["target"]:
            refuse("staging cannot use the configured production target")
    return block


def check_evidence(policy, request):
    directory = policy.get("evidence_dir")
    if not isinstance(directory, str) or not Path(directory).is_absolute():
        refuse("landing needs an absolute trusted evidence directory")
    path = Path(directory) / request["action"] / f"{request['candidate']}.json"
    try:
        path = path.resolve()
        if path.is_relative_to(discover_tree(Path.cwd().resolve())) or path.is_relative_to(Path(request["project"]).parent):
            refuse("landing evidence must be outside the project repository and candidate checkout")
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, RuntimeError, ValueError):
        refuse("cannot read trusted landing evidence for this candidate")
    if not isinstance(record, dict):
        refuse("landing evidence must be a JSON object")
    for field, expected in request.items():
        if record.get(field) != expected:
            refuse(f"landing evidence does not match {field}")
    for gate in GATES:
        if record.get(gate) != "pass":
            refuse(f"landing evidence needs a passing {gate} gate")


def check_approval(data, item, request):
    if canon(data, item["repo"]) != request["repo"]:
        refuse(f"#{item['id']} is outside the requested scope")
    if problem := approval_problem(item, request["candidate"], RELEASE):
        refuse(f"#{item['id']} is not approved for production: {problem}")
    decision = item["decision"]
    if decision.get("landing_project") != request["project"] or decision.get("landing_scope") != request["repo"]:
        refuse(f"#{item['id']} needs a fresh approval for this scope and project; check where the ask was bound")


def trusted_store(home, project):
    setting = configured_store(home)
    return Path(project).parent / ".flowstate" if setting == "repo" else setting or home / ".agent-conductor"


def configured_target(config, project, action):
    try:
        target = config["landing"][project][action]["target"]
    except (KeyError, TypeError):
        return ""
    return target if isinstance(target, str) else ""


def check_release(data, repo, action, target, candidate, approval=None):
    """Every landing gate for one commit. `approval` adds the Owner's yes, which filing the ask cannot have yet.
    A `target` of None takes the configured one."""
    home, project = Path.home(), project_identity()
    if store_dir().resolve() != trusted_store(home, project).resolve():
        refuse("landing requires the project's configured ledger store")
    scope = canon(data, repo)
    caller = check_actor(data, scope, project)
    config = read_user_config(home)
    if target is None:
        target = configured_target(config, project, action)
    request = dict(project=project, repo=scope, action=action, target=target, candidate=candidate)
    policy = target_policy(config, request)
    if approval:
        approval(request)
    commit = run_git(Path.cwd(), "rev-parse", "--verify", f"{candidate}^{{commit}}")
    if commit.returncode or commit.stdout.strip() != candidate:
        refuse("landing candidate must be the full ID of a commit in the project repository")
    check_evidence(policy, request)
    return request, caller


def register(sub, load, find_item):
    def run(args):
        candidate, data = check_sha(args.candidate), load()

        def approved(request):
            if args.item is None:
                refuse("production landing needs --item with the exact Owner release approval")
            check_approval(data, find_item(data, args.item), request)

        request, caller = check_release(data, args.repo, args.action, args.target, candidate,
                                        approved if args.action == PRODUCTION else None)
        print(json.dumps(dict(request, caller=caller.token, item=args.item)))

    parser = sub.add_parser(COMMAND, help="verify the live authority and evidence for a deployment target")
    parser.add_argument("--repo", required=True, help="the explicit Flowstate scope key")
    parser.add_argument("--action", choices=ACTIONS, required=True)
    parser.add_argument("--target", required=True, help="the exact configured deployment destination")
    parser.add_argument("--candidate", required=True, help="the full Git commit SHA to deploy")
    parser.add_argument("--item", type=int, help="the Owner's production release item")
    parser.set_defaults(func=run)
