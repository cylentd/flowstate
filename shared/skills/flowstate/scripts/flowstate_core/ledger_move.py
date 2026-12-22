"""Move one ledger item to another repo key, leaving the key's other items alone."""
from flowstate_core.aliases import canon, reject_path_key
from flowstate_core.authority import authorize_decision, identify, require_scope_control
from flowstate_core.conductor_registry import Fail
from flowstate_core.constants import EXIT_INVALID_ITEM
from flowstate_core.holds import OWNER_CONSTRAINT, active


def authorize_move(data, item, target):
    """Both ends must be the caller's to change, and an item cannot leave a hold the user placed."""
    caller, source = identify(data), canon(data, item["repo"])
    for scope in (source, target):
        require_scope_control(data, caller, scope, f"move #{item['id']} between {source} and {target}")
        if item.get("decision"):
            authorize_decision(data, item, scope, caller, "move the decision")
    if held := next((hold for hold in active(data) if hold["tier"] == OWNER_CONSTRAINT and hold.get("item") is None
                     and canon(data, hold["scope"]) == source), None):
        raise Fail(f"#{item['id']} is under the user's hold {held['id']} on {source}; lift it before moving the item",
                   EXIT_INVALID_ITEM)


def register(sub, locked, load, save, find_item):
    def cmd_move(args):
        repo = args.repo.strip()
        if not repo:
            raise Fail("repo key is empty", EXIT_INVALID_ITEM)
        reject_path_key(repo)
        with locked():
            data = load()
            item = find_item(data, args.id)
            target = canon(data, repo)
            reject_path_key(target)
            if item["repo"] != target:
                authorize_move(data, item, target)
                item["repo"] = target
                save(data, expire_attempts=False)

    move = sub.add_parser("move", help="move one item to another repo key")
    move.add_argument("id", type=int)
    move.add_argument("--repo", required=True, help="destination ledger key")
    move.set_defaults(func=cmd_move)
